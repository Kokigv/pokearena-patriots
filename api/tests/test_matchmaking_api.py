"""Buscar partida (US 127), bot después de 60 s (US 128) e inicio de partida (US 129)."""

import uuid

from sqlalchemy import text

from pokearena.shared.db import get_engine
from tests.conftest import token_for

CARDS = [f"C{i}" for i in range(12)]


def _seed_locations(count: int = 4, card_limit: int = 2, status: str = "READY") -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "INSERT INTO locations (id, name, description, card_limit, extra_energy_mode, "
                "extra_energy_amount, effect_type, image_key, image_status) VALUES (:i, :n, "
                "'Ubicación de prueba', :l, 'FIJA', 0, 'NINGUNO', 'x.png', :s)"
            ),
            [
                {"i": str(uuid.uuid4()), "n": f"Lugar {i}", "l": card_limit, "s": status}
                for i in range(count)
            ],
        )


def _ready_player(client, subject: str, cubes: int = 1000, elo: int = 0) -> tuple[dict, str]:
    """Jugador con 12 cartas, cubos y un deck válido. Devuelve (encabezados, deck_id)."""
    headers = token_for(client, subject)
    owner = client.get("/v1/me", headers=headers).json()["subject"]
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM collection_cards WHERE player_id=:p"), {"p": owner})
        conn.execute(
            text("INSERT INTO collection_cards(player_id,card_code,copies) VALUES (:p,:c,1)"),
            [{"p": owner, "c": code} for code in CARDS],
        )
        conn.execute(
            text(
                "INSERT INTO player_wallets(player_id,cubes) VALUES (:p,:c) "
                "ON CONFLICT (player_id) DO UPDATE SET cubes = :c"
            ),
            {"p": owner, "c": cubes},
        )
        conn.execute(text("UPDATE players SET elo=:e WHERE id=:p"), {"p": owner, "e": elo})
    deck = client.post(
        "/v1/me/decks",
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        json={"name": "Equipo", "card_codes": CARDS},
    )
    assert deck.status_code == 201, deck.text
    return headers, deck.json()["id"]


def _search(client, headers, deck_id):
    return client.post("/v1/matches/search", headers=headers, json={"deck_id": deck_id})


def test_two_players_are_matched_and_see_only_their_cards(client):
    _seed_locations()
    one, deck_one = _ready_player(client, "jugador-1")
    two, deck_two = _ready_player(client, "jugador-2")

    first = _search(client, one, deck_one)
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "WAITING" and "match_id" not in first.json()
    assert _search(client, one, deck_one).json() == first.json()  # reintento: misma búsqueda

    second = _search(client, two, deck_two)
    assert second.status_code == 201, second.text
    assert second.json()["status"] == "MATCHED"
    match_id = second.json()["match_id"]

    status = client.get(f"/v1/matches/search/{first.json()['search_id']}", headers=one).json()
    assert status == {
        "search_id": first.json()["search_id"],
        "status": "MATCHED",
        "match_id": match_id,
        "bot_available": False,
    }
    view = client.get(f"/v1/matches/{match_id}", headers=one)
    assert view.status_code == 200, view.text
    body = view.json()
    assert body["bot"] is False and body["status"] == "ACTIVE"
    assert len(body["locations"]) == 3 and len(body["my_hand"]) == 3
    assert body["my_draw_count"] == 9 and body["opponent_hand_count"] == 3
    assert "deck_order_one" not in body and "hand_two" not in body
    assert client.get(f"/v1/matches/{match_id}", headers=token_for(client, "otro")).status_code == (
        404
    )
    # Con partida activa no se puede volver a buscar ni cancelar la búsqueda emparejada.
    assert _search(client, one, deck_one).status_code == 409
    cancel = client.post(f"/v1/matches/search/{first.json()['search_id']}/cancel", headers=one)
    assert cancel.status_code == 409


def test_elo_window_keeps_distant_players_apart(client):
    _seed_locations()
    one, deck_one = _ready_player(client, "jugador-1", elo=0)
    two, deck_two = _ready_player(client, "jugador-2", elo=400)
    assert _search(client, one, deck_one).json()["status"] == "WAITING"
    assert _search(client, two, deck_two).json()["status"] == "WAITING"


def test_search_rules(client):
    _seed_locations()
    one, deck_one = _ready_player(client, "jugador-1", cubes=7)
    poor = _search(client, one, deck_one)
    assert poor.status_code == 422 and poor.json()["type"].endswith("not-enough-cubes")
    assert _search(client, one, str(uuid.uuid4())).status_code == 404
    _, deck_two = _ready_player(client, "jugador-2")
    assert _search(client, one, deck_two).status_code == 404  # deck ajeno

    rich, deck = _ready_player(client, "jugador-3")
    started = _search(client, rich, deck).json()
    other_deck = client.post(
        "/v1/me/decks",
        headers={**rich, "Idempotency-Key": str(uuid.uuid4())},
        json={"name": "Segundo", "card_codes": CARDS},
    ).json()["id"]
    assert _search(client, rich, other_deck).status_code == 409
    cancel = client.post(f"/v1/matches/search/{started['search_id']}/cancel", headers=rich)
    assert cancel.json() == {"search_id": started["search_id"], "status": "CANCELLED"}


def test_bot_after_sixty_seconds(client):
    _seed_locations()
    one, deck_one = _ready_player(client, "jugador-1")
    sid = _search(client, one, deck_one).json()["search_id"]
    early = client.post(f"/v1/matches/search/{sid}/bot", headers=one)
    assert early.status_code == 409 and early.json()["type"].endswith("bot-not-available")
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "UPDATE match_searches SET created_at = now() - interval '61 seconds' WHERE id=:i"
            ),
            {"i": sid},
        )
    assert client.get(f"/v1/matches/search/{sid}", headers=one).json()["bot_available"] is True
    accepted = client.post(f"/v1/matches/search/{sid}/bot", headers=one)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "MATCHED"
    match = client.get(f"/v1/matches/{accepted.json()['match_id']}", headers=one).json()
    assert match["bot"] is True
    again = client.post(f"/v1/matches/search/{sid}/bot", headers=one)
    assert again.json() == accepted.json()


def test_search_is_rejected_without_enough_locations(client):
    _seed_locations(count=3, card_limit=0)  # ninguna permite cartas
    _seed_locations(count=5, status="FAILED")  # sin imagen lista: no se asignan
    one, deck_one = _ready_player(client, "jugador-1")
    response = _search(client, one, deck_one)
    assert response.status_code == 409
    assert response.json()["type"].endswith("match-setup-failed")
    assert "ubicaciones" in response.json()["detail"]
    _seed_locations(count=2, card_limit=1)
    assert _search(client, one, deck_one).json()["status"] == "WAITING"


def test_bot_fails_cleanly_if_locations_disappear(client):
    _seed_locations()
    two, deck_two = _ready_player(client, "jugador-2")
    sid = _search(client, two, deck_two).json()["search_id"]
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE locations SET image_status='FAILED'"))
        conn.execute(
            text(
                "UPDATE match_searches SET created_at = now() - interval '61 seconds' WHERE id=:i"
            ),
            {"i": sid},
        )
    bot = client.post(f"/v1/matches/search/{sid}/bot", headers=two)
    assert bot.status_code == 409 and bot.json()["type"].endswith("match-setup-failed")
    assert client.get(f"/v1/matches/search/{sid}", headers=two).json()["status"] == "WAITING"
