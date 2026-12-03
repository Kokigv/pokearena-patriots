"""Adaptadores de PostgreSQL para la cola de búsqueda y las partidas (US 127, 128 y 129).

Las reglas de concurrencia se apoyan en la base de datos:
- un candado de transacción por jugador (``pg_advisory_xact_lock``) serializa las solicitudes
  simultáneas del mismo jugador;
- ``FOR UPDATE SKIP LOCKED`` evita que dos emparejamientos elijan al mismo rival;
- los índices únicos parciales garantizan una sola búsqueda en espera y una sola partida activa
  por jugador.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Row, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from pokearena.gameplay.domain.match import GameMatch, MatchState, MatchStatus
from pokearena.gameplay.domain.matchmaking import SEARCH_TIMEOUT, MatchSearch, SearchStatus
from pokearena.gameplay.infrastructure.tables import game_matches, match_searches

RANKED = "RANKED"


def _search(row: Row[Any]) -> MatchSearch:
    return MatchSearch(
        id=str(row.id),
        player_id=str(row.player_id),
        deck_id=str(row.deck_id),
        status=SearchStatus(row.status),
        created_at=row.created_at,
        last_seen_at=row.last_seen_at,
        elo=row.elo,
        match_id=str(row.match_id) if row.match_id else None,
    )


def _match(row: Row[Any]) -> GameMatch:
    return GameMatch(
        id=str(row.id),
        player_one=str(row.player_one),
        player_two=str(row.player_two) if row.player_two else None,
        bot=row.bot,
        status=row.status,
        state=dict(row.state),
    )


class SqlUnitOfWork:
    def __init__(self, session: Session) -> None:
        self._session = session

    def commit(self) -> None:
        self._session.commit()

    def rollback(self) -> None:
        self._session.rollback()

    @contextmanager
    def savepoint(self) -> Iterator[None]:
        with self._session.begin_nested():
            yield


class SqlMatchSearchRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def lock_player(self, player_id: str) -> None:
        self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(f"search:{player_id}", 0)))
        )

    def expire_stale(self, player_id: str) -> None:
        self._session.execute(
            update(match_searches)
            .where(
                match_searches.c.player_id == player_id,
                match_searches.c.status == SearchStatus.WAITING.value,
                match_searches.c.last_seen_at < func.now() - SEARCH_TIMEOUT,
            )
            .values(status=SearchStatus.EXPIRED.value)
        )

    def waiting_of(self, player_id: str) -> MatchSearch | None:
        stmt = (
            select(match_searches)
            .where(
                match_searches.c.player_id == player_id,
                match_searches.c.status == SearchStatus.WAITING.value,
            )
            .with_for_update()
        )
        row = self._session.execute(stmt).first()
        return _search(row) if row else None

    def add(self, player_id: str, deck_id: str, elo: int) -> MatchSearch:
        row = self._session.execute(
            insert(match_searches)
            .values(
                id=str(uuid.uuid4()),
                player_id=player_id,
                deck_id=deck_id,
                mode=RANKED,
                status=SearchStatus.WAITING.value,
                elo=elo,
            )
            .returning(*match_searches.c)
        ).one()
        return _search(row)

    def get_owned(self, search_id: str, player_id: str) -> MatchSearch | None:
        stmt = (
            select(match_searches)
            .where(match_searches.c.id == search_id, match_searches.c.player_id == player_id)
            .with_for_update()
        )
        row = self._session.execute(stmt).first()
        return _search(row) if row else None

    def find_candidate(self, search: MatchSearch, window: int) -> MatchSearch | None:
        stmt = (
            select(match_searches)
            .where(
                match_searches.c.status == SearchStatus.WAITING.value,
                match_searches.c.last_seen_at >= func.now() - SEARCH_TIMEOUT,
                match_searches.c.player_id != search.player_id,
                func.abs(match_searches.c.elo - search.elo) <= window,
            )
            .order_by(match_searches.c.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        row = self._session.execute(stmt).first()
        return _search(row) if row else None

    def set_status(self, search_id: str, status: SearchStatus) -> None:
        self._session.execute(
            update(match_searches)
            .where(match_searches.c.id == search_id)
            .values(status=status.value)
        )

    def touch(self, search_id: str) -> None:
        self._session.execute(
            update(match_searches)
            .where(match_searches.c.id == search_id)
            .values(last_seen_at=func.now())
        )

    def mark_matched(self, search_ids: list[str], match_id: str) -> None:
        self._session.execute(
            update(match_searches)
            .where(match_searches.c.id.in_(search_ids))
            .values(status=SearchStatus.MATCHED.value, match_id=match_id)
        )


class SqlMatchRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def has_active(self, player_id: str) -> bool:
        stmt = select(
            select(game_matches.c.id)
            .where(
                game_matches.c.status == MatchStatus.ACTIVE.value,
                or_(game_matches.c.player_one == player_id, game_matches.c.player_two == player_id),
            )
            .exists()
        )
        return bool(self._session.execute(stmt).scalar())

    def add(
        self,
        player_one: str,
        deck_one: str,
        player_two: str | None,
        deck_two: str | None,
        state: MatchState,
    ) -> str:
        match_id = str(uuid.uuid4())
        self._session.execute(
            insert(game_matches).values(
                id=match_id,
                player_one=player_one,
                player_two=player_two,
                bot=player_two is None,
                deck_one=deck_one,
                deck_two=deck_two,
                state=state,
            )
        )
        return match_id

    def get_for_player(self, match_id: str, player_id: str) -> GameMatch | None:
        stmt = select(game_matches).where(
            game_matches.c.id == match_id,
            or_(game_matches.c.player_one == player_id, game_matches.c.player_two == player_id),
        )
        row = self._session.execute(stmt).first()
        return _match(row) if row else None
