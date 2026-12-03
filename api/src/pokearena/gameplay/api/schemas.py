"""Modelos HTTP de Partidas: decks, búsqueda de rival y partida (coinciden con api/openapi.yaml)."""

import uuid

from pydantic import BaseModel, Field

from pokearena.gameplay.application.matchmaking import SearchResult
from pokearena.gameplay.domain.deck import MAX_NAME_LENGTH, Deck
from pokearena.gameplay.domain.match import PlayerView


class DeckIn(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NAME_LENGTH)
    card_codes: list[str]


class DeckOut(BaseModel):
    id: str
    name: str
    card_codes: list[str]

    @classmethod
    def of(cls, deck: Deck) -> "DeckOut":
        return cls(id=deck.id, name=deck.name, card_codes=list(deck.card_codes))


class SearchIn(BaseModel):
    deck_id: uuid.UUID


class SearchOut(BaseModel):
    """Respuesta de iniciar, cancelar o aceptar el bot. ``match_id`` solo viene si hay partida."""

    search_id: str
    status: str
    match_id: str | None = None

    @classmethod
    def of(cls, result: SearchResult) -> "SearchOut":
        return cls(search_id=result.search_id, status=result.status, match_id=result.match_id)


class SearchStatusOut(BaseModel):
    search_id: str
    status: str
    match_id: str | None
    bot_available: bool

    @classmethod
    def of(cls, result: SearchResult) -> "SearchStatusOut":
        return cls(
            search_id=result.search_id,
            status=result.status,
            match_id=result.match_id,
            bot_available=result.bot_available,
        )


class MatchOut(BaseModel):
    """Estado de la partida visible para el jugador: nunca incluye el orden del deck, las
    cartas en mano ni la pila del contrincante."""

    id: str
    status: str
    bot: bool
    locations: list[str]
    energy: int
    turn: int
    turn_seconds: int
    cube_stake: int
    my_hand: list[str]
    my_draw_count: int
    opponent_hand_count: int
    my_cemetery: list[str]

    @classmethod
    def of(cls, view: PlayerView) -> "MatchOut":
        return cls(**view.__dict__)
