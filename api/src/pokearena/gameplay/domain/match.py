"""Preparación de una partida y su estado inicial (US 129). Dominio puro y determinista.

La semilla y los órdenes se guardan en el servidor para auditoría y reproducción.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from random import Random
from typing import Any

from pokearena.gameplay.domain.errors import MatchSetupFailed

LOCATIONS_PER_MATCH = 3
INITIAL_HAND = 3
MAX_HAND = 7
INITIAL_ENERGY = 2
MAX_ENERGY = 7
TURN_SECONDS = 30
CUBE_STAKE = 4

MatchState = dict[str, Any]


class MatchStatus(StrEnum):
    ACTIVE = "ACTIVE"


@dataclass(frozen=True)
class MatchLocation:
    """Ubicación habilitada para partidas, tal como la entrega la fachada del catálogo."""

    id: str
    card_limit: int


@dataclass(frozen=True)
class GameMatch:
    id: str
    player_one: str
    player_two: str | None
    bot: bool
    status: str
    state: MatchState


NOT_ENOUGH_LOCATIONS = (
    "Todavía no se pueden jugar partidas: el catálogo necesita al menos 3 ubicaciones con "
    "imagen lista y al menos 2 de ellas deben admitir cartas."
)


def ensure_playable_locations(locations: Sequence[MatchLocation]) -> None:
    """Con estas ubicaciones se puede preparar una partida (antes de entrar a la cola)."""
    if len(locations) < LOCATIONS_PER_MATCH or sum(v.card_limit > 0 for v in locations) < 2:
        raise MatchSetupFailed(NOT_ENOUGH_LOCATIONS)


def _pick_locations(valid: Sequence[MatchLocation], rng: Random) -> list[MatchLocation]:
    if len(valid) < LOCATIONS_PER_MATCH:
        raise MatchSetupFailed("No hay tres ubicaciones habilitadas para la partida")
    selected = rng.sample(list(valid), LOCATIONS_PER_MATCH)
    if sum(v.card_limit > 0 for v in selected) >= 2:
        return selected
    candidates = [v for v in valid if v.card_limit > 0]
    if len(candidates) < 2:
        raise MatchSetupFailed("Se necesitan al menos dos ubicaciones que permitan cartas")
    first_two = rng.sample(candidates, 2)
    chosen = {x.id for x in first_two}
    third = rng.choice([v for v in valid if v.id not in chosen])
    return first_two + [third]


def prepare_state(
    deck_one: Sequence[str],
    deck_two: Sequence[str] | None,
    locations: Sequence[MatchLocation],
    seed: int,
) -> MatchState:
    """Estado inicial: 3 ubicaciones (al menos 2 admiten cartas), mazos barajados y manos de 3.

    Contra el bot (``deck_two`` es ``None``) el bot juega con una copia del deck del jugador.
    """
    rng = Random(seed)
    selected = _pick_locations(locations, rng)
    one = list(deck_one)
    rng.shuffle(one)
    two = list(deck_two) if deck_two is not None else list(deck_one)
    rng.shuffle(two)
    return {
        "seed": seed,
        "locations": [str(v.id) for v in selected],
        "deck_order_one": one,
        "deck_order_two": two,
        "hand_one": one[:INITIAL_HAND],
        "hand_two": two[:INITIAL_HAND],
        "draw_pile_one": one[INITIAL_HAND:],
        "draw_pile_two": two[INITIAL_HAND:],
        "energy": INITIAL_ENERGY,
        "energy_max": MAX_ENERGY,
        "turn": 1,
        "turn_seconds": TURN_SECONDS,
        "cube_stake": CUBE_STAKE,
        "cemetery_one": [],
        "cemetery_two": [],
    }


def turn_start(state: MatchState, player: int) -> MatchState:
    """Robar como máximo una carta si la mano tiene menos de siete; reiniciar energía."""
    result = dict(state)
    suffix = "one" if player == 1 else "two"
    hand, deck = list(result[f"hand_{suffix}"]), list(result[f"draw_pile_{suffix}"])
    if len(hand) < MAX_HAND and deck:
        hand.append(deck.pop(0))
    result[f"hand_{suffix}"] = hand
    result[f"draw_pile_{suffix}"] = deck
    result["turn"] = int(result["turn"]) + 1
    result["energy"] = min(MAX_ENERGY, INITIAL_ENERGY + result["turn"] - 1)
    return result


@dataclass(frozen=True)
class PlayerView:
    """Lo que un jugador puede ver de la partida. Nunca incluye el orden del deck, las cartas
    en mano ni la pila del contrincante."""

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


def player_view(match: GameMatch, player_id: str) -> PlayerView:
    data = match.state
    mine, other = ("one", "two") if match.player_one == player_id else ("two", "one")
    return PlayerView(
        id=match.id,
        status=match.status,
        bot=match.bot,
        locations=list(data["locations"]),
        energy=data["energy"],
        turn=data["turn"],
        turn_seconds=data["turn_seconds"],
        cube_stake=data["cube_stake"],
        my_hand=list(data[f"hand_{mine}"]),
        my_draw_count=len(data[f"draw_pile_{mine}"]),
        opponent_hand_count=len(data[f"hand_{other}"]),
        my_cemetery=list(data[f"cemetery_{mine}"]),
    )
