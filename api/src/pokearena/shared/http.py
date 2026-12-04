"""Traducción de errores a application/problem+json (RFC 9457) y middleware transversal.

Estrategia de manejo de errores (Sprint 4):

1. Los módulos lanzan subclases de ``AppError``; aquí se traducen a ``problem+json`` y se
   registran con un nivel según quién causó el error:
   - 4xx (datos inválidos, conflicto, no encontrado): ``INFO``, es un caso esperado;
   - 401 y 403: ``WARNING``, porque interesan para seguridad;
   - 5xx: ``ERROR``.
2. Si la base de datos o Redis no responden, se responde ``503`` con ``Retry-After`` en lugar
   de un ``500`` genérico, y se registra la causa con su traza.
3. Cualquier otra excepción se registra con su traza y se responde ``500`` sin detalles
   internos. El cliente recibe el ``X-Correlation-Id`` para que soporte encuentre el log.
"""

import logging
import re
import time
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.exc import InterfaceError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from pokearena.shared.errors import AppError, ServiceUnavailable
from pokearena.shared.logging_config import correlation_id

log = logging.getLogger("pokearena.http")
PROBLEM_JSON = "application/problem+json"
ERROR_BASE = "https://pokearena.dev/errors/"
RETRY_AFTER_SECONDS = "5"
# Un id que llega del cliente se acepta solo si es corto y seguro de escribir en los logs.
_VALID_CORRELATION_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def problem(
    status: int,
    type_: str,
    title: str,
    detail: str,
    instance: str,
    errors: list[dict[str, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": ERROR_BASE + type_ if type_ != "about:blank" else type_,
        "title": title,
        "status": status,
        "detail": detail,
        "instance": instance,
    }
    if errors:
        body["errors"] = errors
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


def _level_for(status: int) -> int:
    if status >= 500:
        return logging.ERROR
    if status in (401, 403):
        return logging.WARNING
    return logging.INFO


def _incoming_correlation_id(request: Request) -> str:
    value = request.headers.get("X-Correlation-Id", "")
    return value if _VALID_CORRELATION_ID.match(value) else uuid.uuid4().hex


def _unavailable(request: Request, exc: Exception, what: str) -> JSONResponse:
    error = ServiceUnavailable()
    log.error(
        "%s no disponible en %s %s",
        what,
        request.method,
        request.url.path,
        exc_info=exc,
        extra={"error_type": error.type, "dependency": what},
    )
    return problem(
        error.status,
        error.type,
        error.title,
        error.detail,
        request.url.path,
        headers={"Retry-After": RETRY_AFTER_SECONDS},
    )


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError) -> JSONResponse:
        log.log(
            _level_for(exc.status),
            "%s %s rechazada: %s %s (%s)",
            request.method,
            request.url.path,
            exc.status,
            exc.type,
            exc.detail,
            extra={"error_type": exc.type, "status": exc.status},
        )
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        if exc.status == 503:
            headers = {"Retry-After": RETRY_AFTER_SECONDS}
        return problem(
            exc.status,
            exc.type,
            exc.title,
            exc.detail,
            request.url.path,
            [{"field": e.field, "reason": e.reason} for e in exc.errors],
            headers,
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "field": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]),
                "reason": e["msg"],
            }
            for e in exc.errors()
        ]
        log.info(
            "%s %s rechazada: 422 validation-error (%s)",
            request.method,
            request.url.path,
            ", ".join(e["field"] for e in errors),
            extra={"error_type": "validation-error", "status": 422},
        )
        return problem(
            422,
            "validation-error",
            "Datos inválidos",
            "La solicitud tiene campos inválidos.",
            request.url.path,
            errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return problem(
            exc.status_code, "about:blank", str(exc.detail), str(exc.detail), request.url.path
        )

    # Solo los errores de conexión son 503; un SQL inválido sigue siendo un 500 (es un defecto).
    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    async def database_error(request: Request, exc: Exception) -> JSONResponse:
        return _unavailable(request, exc, "Base de datos")

    @app.exception_handler(RedisError)
    async def redis_error(request: Request, exc: RedisError) -> JSONResponse:
        return _unavailable(request, exc, "Redis")

    @app.middleware("http")
    async def correlation(request: Request, call_next: Any) -> Any:
        cid = _incoming_correlation_id(request)
        token = correlation_id.set(cid)
        started = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                log.exception(
                    "Error no controlado en %s %s",
                    request.method,
                    request.url.path,
                    extra={"error_type": "internal-error"},
                )
                response = problem(
                    500,
                    "internal-error",
                    "Error interno",
                    "Ocurrió un error inesperado. Indique el código "
                    f"{cid} a soporte si el problema continúa.",
                    request.url.path,
                )
            response.headers["X-Correlation-Id"] = cid
            log.info(
                "%s %s -> %s",
                request.method,
                request.url.path,
                response.status_code,
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            return response
        finally:
            correlation_id.reset(token)
