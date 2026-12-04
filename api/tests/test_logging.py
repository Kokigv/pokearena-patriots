"""Manejo de errores y logging (Sprint 4): salida a consola o a archivos en un directorio
dedicado, id de correlación en cada línea y respuestas problem+json para cada tipo de falla."""

import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError

from pokearena.gameplay.api import wiring as gameplay_wiring
from pokearena.main import create_app
from pokearena.shared.config import Settings
from pokearena.shared.logging_config import (
    LoggingConfigError,
    configure_logging,
    correlation_id,
    log_file_path,
)
from tests.conftest import token_for


@pytest.fixture(autouse=True)
def restore_console_logging() -> Iterator[None]:
    yield
    configure_logging()


def _failing(exc: Exception) -> Callable[[], None]:
    def dependency() -> None:
        raise exc

    return dependency


# ---------------------------------------------------------------- Configuración


def test_file_output_writes_json_lines_in_dedicated_directory(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    configure_logging(output="file", log_dir=str(log_dir))
    token = correlation_id.set("abc-123")
    try:
        logging.getLogger("pokearena.prueba").info("Carta creada", extra={"card_code": "X"})
    finally:
        correlation_id.reset(token)

    path = log_file_path(str(log_dir))
    assert path.parent == log_dir  # los logs viven solos en su directorio
    entry = json.loads(path.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert entry["message"] == "Carta creada"
    assert entry["level"] == "INFO"
    assert entry["logger"] == "pokearena.prueba"
    assert entry["correlation_id"] == "abc-123"
    assert entry["card_code"] == "X"
    assert "timestamp" in entry


def test_json_lines_include_the_exception_trace(tmp_path: Path) -> None:
    configure_logging(output="file", log_dir=str(tmp_path))
    try:
        raise RuntimeError("falla de prueba")
    except RuntimeError:
        logging.getLogger("pokearena.prueba").exception("Algo falló")
    entry = json.loads(log_file_path(str(tmp_path)).read_text().strip().splitlines()[-1])
    assert entry["level"] == "ERROR"
    assert "RuntimeError: falla de prueba" in entry["exception"]


def test_console_text_format_includes_correlation_id(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(output="console", fmt="text")
    logging.getLogger("pokearena.prueba").warning("Aviso de prueba")
    assert "WARNING [-] pokearena.prueba: Aviso de prueba" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"output": "syslog"}, "LOG_OUTPUT"),
        ({"fmt": "xml"}, "LOG_FORMAT"),
        ({"level": "MUCHO"}, "LOG_LEVEL"),
    ],
)
def test_invalid_configuration_stops_startup(kwargs: dict[str, str], message: str) -> None:
    with pytest.raises(LoggingConfigError, match=message):
        configure_logging(**kwargs)


def test_settings_read_logging_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_OUTPUT", "file")
    monkeypatch.setenv("LOG_DIR", "/var/log/pokearena")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    settings = Settings.from_env()
    assert settings.log_output == "file"
    assert settings.log_dir == "/var/log/pokearena"
    assert settings.log_level == "DEBUG"
    assert settings.log_format is None


def test_app_writes_request_logs_to_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LOG_OUTPUT", "file")
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    with TestClient(create_app(Settings.from_env())) as c:
        resp = c.get("/health", headers={"X-Correlation-Id": "req-1"})
    assert resp.status_code == 200
    lines = [json.loads(line) for line in log_file_path(str(tmp_path)).read_text().splitlines()]
    request_log = next(e for e in lines if e.get("path") == "/health")
    assert request_log["correlation_id"] == "req-1"
    assert request_log["status"] == 200
    assert request_log["duration_ms"] >= 0


# ---------------------------------------------------------------- Id de correlación


def test_correlation_id_is_returned_and_reused(client: TestClient) -> None:
    generated = client.get("/health")
    assert len(generated.headers["X-Correlation-Id"]) == 32
    reused = client.get("/health", headers={"X-Correlation-Id": "mi-id.1"})
    assert reused.headers["X-Correlation-Id"] == "mi-id.1"


def test_unsafe_correlation_id_is_replaced(client: TestClient) -> None:
    resp = client.get("/health", headers={"X-Correlation-Id": "x\r\nFalso: log" + "a" * 80})
    assert resp.headers["X-Correlation-Id"] != "x"
    assert len(resp.headers["X-Correlation-Id"]) == 32


# ---------------------------------------------------------------- Errores y su nivel de log


def test_client_errors_are_logged_as_info(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    headers = token_for(client, "jugador-1")
    with caplog.at_level(logging.INFO, logger="pokearena.http"):
        resp = client.get(
            "/v1/me/decks/00000000-0000-0000-0000-000000000000",
            headers={**headers, "X-Correlation-Id": "cid-404"},
        )
    assert resp.status_code == 404
    record = next(r for r in caplog.records if getattr(r, "status", None) == 404)
    assert record.levelno == logging.INFO
    assert record.correlation_id == "cid-404"


def test_authentication_errors_are_logged_as_warning(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="pokearena.http"):
        resp = client.get("/v1/me/decks")
    assert resp.status_code == 401
    record = next(r for r in caplog.records if getattr(r, "error_type", None))
    assert record.levelno == logging.WARNING


def test_database_down_returns_503_and_logs_the_cause(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    headers = token_for(client, "jugador-1")
    error = OperationalError("SELECT 1", {}, Exception("connection refused"))
    client.app.dependency_overrides[gameplay_wiring.list_decks_uc] = _failing(error)
    with caplog.at_level(logging.ERROR, logger="pokearena.http"):
        resp = client.get("/v1/me/decks", headers=headers)
    assert resp.status_code == 503
    assert resp.headers["Retry-After"] == "5"
    assert resp.headers["content-type"] == "application/problem+json"
    assert resp.json()["type"].endswith("/service-unavailable")
    assert "connection refused" not in resp.text  # el detalle interno no sale al cliente
    record = next(r for r in caplog.records if getattr(r, "dependency", None) == "Base de datos")
    assert record.exc_info is not None


def test_redis_down_returns_503(client: TestClient) -> None:
    headers = token_for(client, "jugador-1")
    client.app.dependency_overrides[gameplay_wiring.list_decks_uc] = _failing(
        RedisConnectionError("sin conexión")
    )
    resp = client.get("/v1/me/decks", headers=headers)
    assert resp.status_code == 503
    assert resp.json()["type"].endswith("/service-unavailable")


def test_unexpected_error_returns_500_with_tracking_code(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    headers = token_for(client, "jugador-1")
    client.app.dependency_overrides[gameplay_wiring.list_decks_uc] = _failing(
        RuntimeError("defecto interno")
    )
    with caplog.at_level(logging.ERROR, logger="pokearena.http"):
        resp = client.get("/v1/me/decks", headers={**headers, "X-Correlation-Id": "cid-500"})
    assert resp.status_code == 500
    assert resp.headers["X-Correlation-Id"] == "cid-500"
    assert "cid-500" in resp.json()["detail"]
    assert "defecto interno" not in resp.text
    record = next(r for r in caplog.records if r.getMessage().startswith("Error no controlado"))
    assert "defecto interno" in str(record.exc_info[1])
