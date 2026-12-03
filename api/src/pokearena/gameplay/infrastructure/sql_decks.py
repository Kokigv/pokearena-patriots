"""Adaptador de PostgreSQL para los decks de los jugadores (US 125)."""

import uuid
from typing import Any

from sqlalchemy import Row, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pokearena.gameplay.application.ports import DuplicateRequest
from pokearena.gameplay.domain.deck import Deck, DeckDraft
from pokearena.gameplay.domain.errors import DeckNameTaken
from pokearena.gameplay.infrastructure.tables import player_decks


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _deck(row: Row[Any]) -> Deck:
    return Deck(
        id=str(row.id),
        player_id=str(row.player_id),
        name=row.name,
        card_codes=tuple(row.card_codes),
        created_at=row.created_at,
    )


class SqlDeckRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def find_by_idempotency_key(self, player_id: str, key: str) -> Deck | None:
        if not _is_uuid(player_id):
            return None
        stmt = select(player_decks).where(
            player_decks.c.player_id == player_id, player_decks.c.idempotency_key == key
        )
        row = self._session.execute(stmt).first()
        return _deck(row) if row else None

    def add(self, player_id: str, draft: DeckDraft, idempotency_key: str) -> Deck:
        try:
            row = self._session.execute(
                insert(player_decks)
                .values(
                    id=str(uuid.uuid4()),
                    player_id=player_id,
                    name=draft.name,
                    card_codes=list(draft.card_codes),
                    idempotency_key=idempotency_key,
                )
                .returning(*player_decks.c)
            ).one()
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            if "idempotency_key" in str(exc.orig):
                raise DuplicateRequest() from exc
            if "uq_deck_player_name" in str(exc.orig):
                raise DeckNameTaken() from exc
            raise
        return _deck(row)

    def list_of(self, player_id: str) -> list[Deck]:
        if not _is_uuid(player_id):  # credencial sin cuenta de jugador: no tiene decks
            return []
        stmt = (
            select(player_decks)
            .where(player_decks.c.player_id == player_id)
            .order_by(player_decks.c.created_at, player_decks.c.id)
        )
        return [_deck(row) for row in self._session.execute(stmt).all()]

    def get(self, deck_id: str, player_id: str) -> Deck | None:
        if not (_is_uuid(deck_id) and _is_uuid(player_id)):
            return None
        stmt = select(player_decks).where(
            player_decks.c.id == deck_id, player_decks.c.player_id == player_id
        )
        row = self._session.execute(stmt).first()
        return _deck(row) if row else None
