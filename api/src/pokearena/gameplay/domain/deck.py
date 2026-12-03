"""Deck de un jugador (US 125). Dominio puro: no conoce la base de datos ni HTTP."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from pokearena.gameplay.domain.errors import InvalidDeck

DECK_SIZE = 12
MAX_NAME_LENGTH = 60


@dataclass(frozen=True)
class DeckDraft:
    """Datos de un deck que llegan del cliente, con el nombre ya normalizado."""

    name: str
    card_codes: tuple[str, ...]

    @classmethod
    def parse(cls, name: str, card_codes: Sequence[str]) -> "DeckDraft":
        clean = name.strip()
        if not clean:
            raise InvalidDeck("El nombre es obligatorio", field="name")
        if len(clean) > MAX_NAME_LENGTH:
            raise InvalidDeck(f"máximo {MAX_NAME_LENGTH} caracteres", field="name")
        return cls(clean, tuple(card_codes))


@dataclass(frozen=True)
class Deck:
    id: str
    player_id: str
    name: str
    card_codes: tuple[str, ...]
    created_at: datetime | None = None


def validate_deck(cards: Sequence[str], owned: Collection[str]) -> None:
    """Un deck tiene exactamente 12 cartas distintas y todas pertenecen al jugador."""
    if len(cards) != DECK_SIZE:
        raise InvalidDeck(
            f"El deck requiere exactamente {DECK_SIZE} cartas; se recibieron {len(cards)}"
        )
    duplicates = sorted({c for c in cards if cards.count(c) > 1})
    if duplicates:
        raise InvalidDeck(f"Cartas repetidas: {', '.join(duplicates)}")
    missing = sorted(set(cards) - set(owned))
    if missing:
        raise InvalidDeck(f"Cartas no poseídas: {', '.join(missing)}")
