import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from pokearena.gameplay.domain.matchmaking import MatchSearch, SearchStatus
from pokearena.gameplay.infrastructure.sql_matchmaking import SqlMatchSearchRepository
from pokearena.shared.db import get_engine


@pytest.mark.parametrize("action", ["status", "cancel"])
def test_stale_search_expires_and_cannot_match(client, player, admin, action):
    owner = client.get("/v1/me", headers=player).json()["subject"]
    other = client.get("/v1/me", headers=admin).json()["subject"]
    sid = str(uuid.uuid4())
    with Session(get_engine()) as session:
        session.execute(
            text("""INSERT INTO match_searches(id, player_id, deck_id, last_seen_at)
                VALUES (:s, :p, :d, now() - interval '6 minutes')"""),
            {"s": sid, "p": owner, "d": str(uuid.uuid4())},
        )
        session.commit()
        own = session.execute(text("SELECT now()")).scalar_one()
        search = MatchSearch(
            str(uuid.uuid4()), other, str(uuid.uuid4()), SearchStatus.WAITING, own, own
        )
        assert SqlMatchSearchRepository(session).find_candidate(search, 500) is None
    path = f"/v1/matches/search/{sid}"
    assert client.get(path, headers=admin).status_code == 404
    response = (
        client.post(path + "/cancel", headers=player)
        if action == "cancel"
        else client.get(path, headers=player)
    )
    assert response.status_code == 200
    assert response.json()["status"] == "EXPIRED"
    assert client.get(path, headers=player).json()["status"] == "EXPIRED"
