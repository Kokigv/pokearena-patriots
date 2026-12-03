"""Reglas puras de Partidas (US 125, 127 y 129), sin servicios externos."""

import pytest

from pokearena.gameplay.domain.deck import validate_deck
from pokearena.gameplay.domain.errors import InvalidDeck, MatchSetupFailed
from pokearena.gameplay.domain.match import MatchLocation, prepare_state, turn_start
from pokearena.gameplay.domain.matchmaking import elo_window


def test_deck_validates_count_duplicates_and_ownership():
    valid = [f"C{i}" for i in range(12)]
    validate_deck(valid, set(valid))
    with pytest.raises(InvalidDeck, match="12 cartas"):
        validate_deck(valid[:-1], set(valid))
    with pytest.raises(InvalidDeck, match="repetidas"):
        validate_deck(valid[:-1] + [valid[0]], set(valid))
    with pytest.raises(InvalidDeck, match="no poseídas"):
        validate_deck(valid, set(valid[:-1]))


def test_window_is_bounded():
    assert elo_window(0) == 100
    assert elo_window(15) == 150
    assert elo_window(9999) == 500


def test_match_initial_state_and_turn():
    cards = [f"C{i}" for i in range(12)]
    locations = [MatchLocation(str(i), card_limit=i) for i in range(1, 5)]
    state = prepare_state(cards, cards, locations, 123)
    assert len(set(state["locations"])) == 3
    assert len(state["hand_one"]) == len(state["hand_two"]) == 3
    assert state["energy"] == 2 and state["turn_seconds"] == 30
    assert state == prepare_state(cards, cards, locations, 123)
    next_state = turn_start(state, 1)
    assert len(next_state["hand_one"]) == 4
    assert next_state["energy"] == 3


def test_location_requirements():
    cards = [str(i) for i in range(12)]
    places = [MatchLocation(str(i), card_limit=0) for i in range(3)]
    with pytest.raises(MatchSetupFailed, match="dos ubicaciones"):
        prepare_state(cards, cards, places, 4)


def test_hand_size_never_exceeds_seven():
    cards = [str(i) for i in range(12)]
    places = [MatchLocation(str(i), card_limit=2) for i in range(3)]
    state = prepare_state(cards, cards, places, 3)
    for _ in range(20):
        state = turn_start(state, 1)
    assert len(state["hand_one"]) == 7
    assert state["energy"] == 7


def test_draw_does_not_exceed_deck_and_protected_placements():
    cards = [f"C{i}" for i in range(12)]
    places = [MatchLocation(str(i), card_limit=1 if i < 2 else 0) for i in range(6)]
    state = prepare_state(cards, None, places, 92)
    assert len(set(state["locations"])) == 3
    assert (
        sum(next(p.card_limit for p in places if p.id == loc) > 0 for loc in state["locations"])
        >= 2
    )
    assert len(state["deck_order_one"]) == 12
    assert set(state["hand_one"]).isdisjoint(set(state["draw_pile_one"]))
