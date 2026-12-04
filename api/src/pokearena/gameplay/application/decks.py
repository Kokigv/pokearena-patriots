"""Casos de uso: Crear y consultar decks (US 125)."""

import logging
from dataclasses import dataclass

from pokearena.gameplay.application.ports import (
    CollectionReader,
    DeckRepository,
    DuplicateRequest,
)
from pokearena.gameplay.domain.deck import Deck, DeckDraft, validate_deck
from pokearena.gameplay.domain.errors import DeckNotFound

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CreateDeckCommand:
    player_id: str
    draft: DeckDraft
    idempotency_key: str


class CreateDeck:
    def __init__(self, decks: DeckRepository, collection: CollectionReader) -> None:
        self._decks = decks
        self._collection = collection

    def execute(self, command: CreateDeckCommand) -> Deck:
        existing = self._decks.find_by_idempotency_key(command.player_id, command.idempotency_key)
        if existing is not None:
            log.info("Reintento de Crear deck: se devuelve %s", existing.id)
            return existing
        validate_deck(command.draft.card_codes, self._collection.owned_codes(command.player_id))
        try:
            deck = self._decks.add(command.player_id, command.draft, command.idempotency_key)
        except DuplicateRequest:
            # Otra solicitud con la misma llave ganó la carrera: se devuelve ese deck.
            winner = self._decks.find_by_idempotency_key(command.player_id, command.idempotency_key)
            assert winner is not None
            log.info("Crear deck simultáneo con la misma llave: se devuelve %s", winner.id)
            return winner
        log.info(
            "Deck %s creado por %s",
            deck.id,
            command.player_id,
            extra={"deck_id": deck.id, "player_id": command.player_id},
        )
        return deck


class ListDecks:
    def __init__(self, decks: DeckRepository) -> None:
        self._decks = decks

    def execute(self, player_id: str) -> list[Deck]:
        return self._decks.list_of(player_id)


class GetDeck:
    def __init__(self, decks: DeckRepository) -> None:
        self._decks = decks

    def execute(self, deck_id: str, player_id: str) -> Deck:
        deck = self._decks.get(deck_id, player_id)
        if deck is None:
            raise DeckNotFound()
        return deck
