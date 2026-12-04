"""Logging de los eventos de Colección y Partidas (Sprint 4): cada operación importante deja
un registro con sus identificadores, y los problemas de configuración se registran como ERROR."""

import logging

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login_as, seed_commons
from tests.test_matchmaking_api import _ready_player, _search, _seed_locations


def _records_with(caplog: pytest.LogCaptureFixture, attr: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, attr, None) is not None]


def test_initial_collection_grant_is_logged(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    seed_commons(20)
    with caplog.at_level(logging.INFO, logger="pokearena.collection"):
        session = login_as(client, "jugador-nuevo")
    record = next(r for r in _records_with(caplog, "outcome") if r.outcome == "GRANTED")  # type: ignore[attr-defined]
    assert record.player_id == session["player"]["id"]  # type: ignore[attr-defined]
    assert record.levelno == logging.INFO


def test_initial_collection_without_catalog_is_a_warning(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="pokearena.collection"):
        login_as(client, "jugador-sin-cartas")
    record = next(r for r in _records_with(caplog, "outcome"))
    assert record.outcome == "NOT_ENOUGH_CARDS"  # type: ignore[attr-defined]
    assert record.levelno == logging.WARNING


def test_deck_creation_is_logged(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="pokearena.gameplay"):
        _, deck_id = _ready_player(client, "jugador-deck")
    assert any(getattr(r, "deck_id", None) == deck_id for r in caplog.records)


def test_search_and_match_are_logged_with_their_ids(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _seed_locations()
    one, deck_one = _ready_player(client, "jugador-1")
    two, deck_two = _ready_player(client, "jugador-2")
    with caplog.at_level(logging.INFO, logger="pokearena.gameplay"):
        first = _search(client, one, deck_one).json()
        second = _search(client, two, deck_two).json()
    search_ids = {getattr(r, "search_id", None) for r in caplog.records}
    assert first["search_id"] in search_ids
    assert second["search_id"] in search_ids
    match_logs = [r for r in caplog.records if getattr(r, "match_id", None)]
    assert {r.match_id for r in match_logs} == {second["match_id"]}  # type: ignore[attr-defined]


def test_missing_locations_are_logged_as_error(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    headers, deck_id = _ready_player(client, "jugador-1")
    with caplog.at_level(logging.INFO):
        resp = _search(client, headers, deck_id)
    assert resp.status_code == 409
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert any(r.name == "pokearena.gameplay.application.matches" for r in errors)
    # La respuesta HTTP también queda registrada, con su tipo de error.
    assert any(getattr(r, "error_type", None) == "match-setup-failed" for r in caplog.records)


def test_cancelled_search_is_logged(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    _seed_locations()
    headers, deck_id = _ready_player(client, "jugador-1")
    search_id = _search(client, headers, deck_id).json()["search_id"]
    with caplog.at_level(logging.INFO, logger="pokearena.gameplay"):
        resp = client.post(f"/v1/matches/search/{search_id}/cancel", headers=headers)
    assert resp.json()["status"] == "CANCELLED"
    assert any("CANCELLED" in r.getMessage() for r in caplog.records)
