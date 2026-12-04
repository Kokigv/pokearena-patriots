"""Configuración del logging de la aplicación (Sprint 4).

Una sola función, ``configure_logging``, decide a dónde van los logs según la configuración:

- ``LOG_OUTPUT=console`` (por defecto): salida estándar. Es lo que recoge Docker y, en Azure
  Container Apps, Azure Monitor / Log Analytics.
- ``LOG_OUTPUT=file``: archivos en un directorio **dedicado solo a logs** (``LOG_DIR``, por
  defecto ``/var/log/pokearena`` en el contenedor). Cada réplica escribe su propio archivo
  (``api-<host>.log``) y se rota cada día, para que otra herramienta (Azure Monitor Agent,
  Fluent Bit, etc.) los procese después sin mezclarlos con el código ni con los datos.

``LOG_FORMAT`` elige ``text`` (legible por personas) o ``json`` (una línea JSON por evento, fácil
de procesar). En archivos se usa ``json`` si no se indica otra cosa.

Todas las líneas llevan el ``correlation_id`` de la solicitud HTTP que las produjo, así se
puede seguir una solicitud completa entre los módulos y entre réplicas.
"""

import json
import logging
import socket
from contextvars import ContextVar
from datetime import UTC, datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any

OUTPUTS = ("console", "file")
FORMATS = ("text", "json")
# Loggers de terceros que traen sus propios manejadores: se redirigen al de la aplicación.
THIRD_PARTY_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
TEXT_FORMAT = "%(asctime)s %(levelname)s [%(correlation_id)s] %(name)s: %(message)s"

# Identificador de la solicitud en curso. Lo pone el middleware HTTP (``shared/http.py``).
correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")

# Atributos que trae todo LogRecord; lo demás son datos extra (``extra={...}``) del evento.
_STANDARD_ATTRS = set(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "correlation_id",
    "color_message",  # uvicorn: el mismo mensaje con colores de terminal
}


class LoggingConfigError(ValueError):
    """La configuración del logging no es válida: la aplicación no debe arrancar así."""


class CorrelationIdFilter(logging.Filter):
    """Agrega ``correlation_id`` a cada registro (``-`` fuera de una solicitud HTTP)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "correlation_id", None):
            record.correlation_id = correlation_id.get()
        return True


class JsonFormatter(logging.Formatter):
    """Una línea JSON por evento, con los campos ``extra`` del registro."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": getattr(record, "correlation_id", "-"),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_ATTRS and not key.startswith("_"):
                entry[key] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def log_file_path(log_dir: str) -> Path:
    """Archivo de esta réplica: varias réplicas pueden compartir el mismo directorio."""
    return Path(log_dir) / f"api-{socket.gethostname()}.log"


def _formatter(fmt: str) -> logging.Formatter:
    return JsonFormatter() if fmt == "json" else logging.Formatter(TEXT_FORMAT)


def _handler(output: str, fmt: str, log_dir: str, retention_days: int) -> logging.Handler:
    handler: logging.Handler
    if output == "file":
        path = log_file_path(log_dir)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise LoggingConfigError(f"No se puede crear el directorio de logs {log_dir}") from exc
        handler = TimedRotatingFileHandler(
            path, when="midnight", backupCount=retention_days, encoding="utf-8", utc=True
        )
    else:
        handler = logging.StreamHandler()
    handler.setFormatter(_formatter(fmt))
    handler.addFilter(CorrelationIdFilter())
    handler.set_name("pokearena")
    return handler


def configure_logging(
    level: str = "INFO",
    output: str = "console",
    fmt: str | None = None,
    log_dir: str = "./logs",
    retention_days: int = 14,
) -> logging.Handler:
    """Instala el manejador de logs de PokéArena. Se puede llamar varias veces (pruebas)."""
    output = output.lower()
    if output not in OUTPUTS:
        raise LoggingConfigError(f"LOG_OUTPUT debe ser uno de {OUTPUTS}, no {output!r}")
    fmt = (fmt or ("json" if output == "file" else "text")).lower()
    if fmt not in FORMATS:
        raise LoggingConfigError(f"LOG_FORMAT debe ser uno de {FORMATS}, no {fmt!r}")
    numeric_level = logging.getLevelName(level.upper())
    if not isinstance(numeric_level, int):
        raise LoggingConfigError(f"LOG_LEVEL no válido: {level!r}")

    handler = _handler(output, fmt, log_dir, retention_days)
    root = logging.getLogger()
    for old in [h for h in root.handlers if h.get_name() == "pokearena"]:
        root.removeHandler(old)
        old.close()
    root.addHandler(handler)
    root.setLevel(numeric_level)
    for name in THIRD_PARTY_LOGGERS:
        third_party = logging.getLogger(name)
        third_party.handlers.clear()
        third_party.propagate = True
    # El acceso de uvicorn se omite: el middleware ya registra cada solicitud con su id.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    return handler
