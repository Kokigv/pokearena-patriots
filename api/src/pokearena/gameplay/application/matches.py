"""Casos de uso: Iniciar partida y ver su estado (US 129)."""

from pokearena.gameplay.application.ports import (
    DeckRepository,
    LocationReader,
    MatchRepository,
    SeedSource,
)
from pokearena.gameplay.domain.errors import DeckNotFound, MatchNotFound
from pokearena.gameplay.domain.match import (
    PlayerView,
    ensure_playable_locations,
    player_view,
    prepare_state,
)
from pokearena.gameplay.domain.matchmaking import MatchSearch


class StartMatch:
    """Crea la partida dentro de la transacción del llamador, que decide COMMIT o ROLLBACK.

    Con ``second`` en ``None`` el rival es el bot.
    """

    def __init__(
        self,
        decks: DeckRepository,
        matches: MatchRepository,
        locations: LocationReader,
        seeds: SeedSource,
    ) -> None:
        self._decks = decks
        self._matches = matches
        self._locations = locations
        self._seeds = seeds

    def _cards(self, search: MatchSearch) -> list[str]:
        deck = self._decks.get(search.deck_id, search.player_id)
        if deck is None:
            raise DeckNotFound("Deck inexistente o ajeno")
        return list(deck.card_codes)

    def ensure_possible(self) -> None:
        """Falla con ``MatchSetupFailed`` si el catálogo no permite preparar ninguna partida."""
        ensure_playable_locations(self._locations.match_locations())

    def execute(self, first: MatchSearch, second: MatchSearch | None = None) -> str:
        deck_one = self._cards(first)
        deck_two = self._cards(second) if second else None
        state = prepare_state(
            deck_one, deck_two, self._locations.match_locations(), self._seeds.next_seed()
        )
        return self._matches.add(
            first.player_id,
            first.deck_id,
            second.player_id if second else None,
            second.deck_id if second else None,
            state,
        )


class GetMatchView:
    def __init__(self, matches: MatchRepository) -> None:
        self._matches = matches

    def execute(self, match_id: str, player_id: str) -> PlayerView:
        match = self._matches.get_for_player(match_id, player_id)
        if match is None:
            raise MatchNotFound()
        return player_view(match, player_id)
