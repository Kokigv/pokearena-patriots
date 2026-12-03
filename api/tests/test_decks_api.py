"""Crear y consultar decks (US 125): reglas, dueño e idempotencia como en Crear carta."""

import uuid

from sqlalchemy import text

from pokearena.shared.db import get_engine

PATH = "/v1/me/decks"


def _give_cards(owner: str, cards: list[str]) -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text("INSERT INTO collection_cards(player_id,card_code,copies) VALUES (:p,:c,1)"),
            [{"p": owner, "c": code} for code in cards],
        )


def test_deck_retry_and_owner(client, player, admin):
    owner = client.get("/v1/me", headers=player).json()["subject"]
    cards = [f"C{i}" for i in range(12)]
    _give_cards(owner, cards)
    headers = {**player, "Idempotency-Key": "retry"}
    body = {"name": "Equipo", "card_codes": cards}
    assert client.post(PATH, json=body).status_code == 401
    for invalid in (cards[:-1], cards + ["EXTRA"], cards[:-1] + [cards[0]], cards[:-1] + ["AJENA"]):
        response = client.post(PATH, headers=headers, json={**body, "card_codes": invalid})
        assert response.status_code == 422, response.text
        assert response.headers["content-type"] == "application/problem+json"
    assert client.get(PATH, headers=player).json() == []
    first = client.post(PATH, headers=headers, json=body)
    assert first.status_code == 201, first.text
    assert first.headers["Location"] == f"{PATH}/{first.json()['id']}"
    replay = client.post(PATH, headers=headers, json=body)
    assert replay.status_code == 201 and replay.json() == first.json()
    assert replay.headers["Idempotent-Replayed"] == "true"
    # Misma llave con otra solicitud: la llave no se puede reutilizar (como en Crear carta).
    reused = client.post(PATH, headers=headers, json={**body, "name": "Otro"})
    assert reused.status_code == 422
    assert reused.json()["type"].endswith("idempotency-key-reused")
    assert client.get(PATH, headers=player).json() == [first.json()]
    assert client.get(f"{PATH}/{first.json()['id']}", headers=player).json() == first.json()
    assert client.get(PATH, headers=admin).json() == []
    assert client.get(f"{PATH}/{first.json()['id']}", headers=admin).status_code == 404


def test_deck_requires_idempotency_key_and_unique_name(client, player):
    owner = client.get("/v1/me", headers=player).json()["subject"]
    cards = [f"C{i}" for i in range(12)]
    _give_cards(owner, cards)
    body = {"name": "Equipo", "card_codes": cards}
    missing = client.post(PATH, headers=player, json=body)
    assert missing.status_code == 422
    assert missing.json()["errors"][0]["field"] == "Idempotency-Key"
    blank = client.post(
        PATH, headers={**player, "Idempotency-Key": "a"}, json={**body, "name": " "}
    )
    assert blank.status_code == 422
    assert blank.json()["errors"][0]["field"] == "name"
    key = {"Idempotency-Key": str(uuid.uuid4())}
    assert client.post(PATH, headers={**player, **key}, json=body).status_code == 201
    other_key = {"Idempotency-Key": str(uuid.uuid4())}
    duplicate = client.post(PATH, headers={**player, **other_key}, json={**body, "name": "EQUIPO"})
    assert duplicate.status_code == 409
    assert duplicate.json()["type"].endswith("deck-name-taken")


def test_deck_retry_without_redis_uses_database_key(client, player, monkeypatch):
    """Si Redis no responde, la restricción única de la llave en la base impide duplicados."""
    from redis.exceptions import RedisError

    from pokearena.gameplay.api import wiring

    class DownStore:
        def reserve(self, *_):
            raise RedisError("caído")

    client.app.dependency_overrides[wiring.get_idempotency_store] = lambda: DownStore()
    owner = client.get("/v1/me", headers=player).json()["subject"]
    cards = [f"C{i}" for i in range(12)]
    _give_cards(owner, cards)
    headers = {**player, "Idempotency-Key": "sin-redis"}
    body = {"name": "Equipo", "card_codes": cards}
    first = client.post(PATH, headers=headers, json=body)
    second = client.post(PATH, headers=headers, json=body)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert len(client.get(PATH, headers=player).json()) == 1
