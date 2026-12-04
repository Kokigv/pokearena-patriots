"""Manejo de errores y logging en Catálogo e Identidad (Sprint 4)."""

import logging
from pathlib import Path

import pytest
from botocore.exceptions import EndpointConnectionError
from fastapi.testclient import TestClient
from sqlalchemy import text

from pokearena.catalog.api import wiring as catalog_wiring
from pokearena.catalog.application.ports import StorageUnavailable
from pokearena.catalog.infrastructure.storage import LocalImageStorage, S3ImageStorage
from pokearena.shared.db import get_engine
from tests.conftest import create_card, login_as
from tests.test_create_location import create_location


class DownStorage:
    """Almacenamiento que no responde (disco lleno, Blob/S3 caído)."""

    def put(self, key: str, data: bytes, content_type: str) -> None:
        raise StorageUnavailable(f"sin conexión al guardar {key}")

    def get(self, key: str) -> tuple[bytes, str]:
        raise StorageUnavailable(f"sin conexión al leer {key}")

    def delete(self, key: str) -> None:
        raise StorageUnavailable(f"sin conexión al borrar {key}")


def _count(table: str) -> int:
    with get_engine().connect() as conn:
        return int(conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


# ---------------------------------------------------------------- Catálogo


def test_create_card_with_storage_down_returns_503_and_creates_nothing(
    client: TestClient, admin: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    client.app.dependency_overrides[catalog_wiring.get_image_storage] = DownStorage
    with caplog.at_level(logging.ERROR):
        resp = create_card(client, admin)
    assert resp.status_code == 503
    assert resp.json()["type"].endswith("/image-storage-unavailable")
    assert resp.headers["Retry-After"] == "5"
    assert _count("cards") == 0
    assert any(r.name == "pokearena.catalog.application.images" for r in caplog.records)


def test_create_location_with_storage_down_returns_503(
    client: TestClient, admin: dict[str, str]
) -> None:
    client.app.dependency_overrides[catalog_wiring.get_image_storage] = DownStorage
    resp = create_location(client, admin)
    assert resp.status_code == 503
    assert resp.json()["type"].endswith("/image-storage-unavailable")
    assert _count("locations") == 0


def test_download_image_with_storage_down_returns_503(client: TestClient) -> None:
    client.app.dependency_overrides[catalog_wiring.get_image_storage] = DownStorage
    resp = client.get("/v1/images/cards/x.png")
    assert resp.status_code == 503
    assert resp.json()["type"].endswith("/image-storage-unavailable")


def test_created_card_is_logged_with_its_code(
    client: TestClient, admin: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="pokearena.catalog"):
        resp = create_card(client, admin)
    assert resp.status_code == 201
    code = resp.json()["code"]
    record = next(r for r in caplog.records if getattr(r, "card_code", None) == code)
    assert record.levelno == logging.INFO


def test_local_storage_translates_disk_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = LocalImageStorage(str(tmp_path))

    def disk_full(self: Path, data: bytes) -> int:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", disk_full)
    with pytest.raises(StorageUnavailable):
        storage.put("cards/a.png", b"x", "image/png")


def test_s3_storage_translates_connection_errors() -> None:
    class DownS3:
        class exceptions:  # noqa: N801 - imita el atributo del cliente de boto3
            NoSuchKey = KeyError

        def put_object(self, **_: object) -> None:
            raise EndpointConnectionError(endpoint_url="https://blob.example")

        def get_object(self, **_: object) -> None:
            raise EndpointConnectionError(endpoint_url="https://blob.example")

        def delete_object(self, **_: object) -> None:
            raise EndpointConnectionError(endpoint_url="https://blob.example")

    storage = S3ImageStorage(DownS3(), "imagenes")
    for call in (
        lambda: storage.put("k", b"x", "image/png"),
        lambda: storage.get("k"),
        lambda: storage.delete("k"),
    ):
        with pytest.raises(StorageUnavailable):
            call()


# ---------------------------------------------------------------- Identidad


def test_login_is_logged_without_personal_data_or_token(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="pokearena.identity"):
        session = login_as(client, "jugador-logs")
    record = next(r for r in caplog.records if getattr(r, "provider", None))
    assert record.player_id == session["player"]["id"]  # type: ignore[attr-defined]
    assert record.provider == "test"  # type: ignore[attr-defined]
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert session["access_token"] not in logged


def test_pending_initial_collection_is_logged_as_warning(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="pokearena.identity"):
        session = login_as(client, "jugador-sin-catalogo")
    assert session["onboarding"]["status"] == "PENDING_CATALOG"
    assert any("quedó pendiente" in r.getMessage() for r in caplog.records)
