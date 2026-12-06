"""Casos de uso: Buscar partida (US 127), consultar y cancelar la búsqueda (US 128) y jugar
contra el bot después de 60 segundos.

Las reglas de concurrencia viven en PostgreSQL: un candado por jugador serializa sus propias
solicitudes, ``SKIP LOCKED`` impide que dos emparejamientos elijan al mismo rival y los índices
únicos garantizan una sola búsqueda en espera y una sola partida activa por jugador.

Caché (Sprint 4): la web consulta el estado de la búsqueda cada 3 segundos y cada consulta toma
un candado en PostgreSQL. Cuando la búsqueda ya terminó (emparejada, cancelada o expirada) su
estado no vuelve a cambiar, así que se guarda en ``SearchStatusCache`` y las consultas
siguientes no tocan la base de datos. Una búsqueda en espera nunca se guarda: siempre se lee de
PostgreSQL, que sigue siendo la fuente de verdad.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from pokearena.gameplay.application.matches import StartMatch
from pokearena.gameplay.application.ports import (
    CollectionReader,
    DeckRepository,
    MatchRepository,
    MatchSearchRepository,
    PlayerDirectory,
    SearchStatusCache,
    UnitOfWork,
)
from pokearena.gameplay.domain.deck import validate_deck
from pokearena.gameplay.domain.errors import (
    ActiveMatchExists,
    BotNotAvailableYet,
    DeckNotFound,
    NotEnoughCubes,
    SearchAlreadyMatched,
    SearchClosed,
    SearchNotFound,
    SearchWithOtherDeck,
)
from pokearena.gameplay.domain.matchmaking import (
    BOT_OFFER_AFTER,
    MIN_CUBES_TO_SEARCH,
    MatchSearch,
    SearchResult,
    SearchStatus,
    elo_window,
)

log = logging.getLogger(__name__)
Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class NoSearchStatusCache:
    """Sin caché (valor por defecto y pruebas de los casos de uso)."""

    def get(self, search_id: str, player_id: str) -> SearchResult | None:
        return None

    def put(self, player_id: str, result: SearchResult) -> None:
        return None


class StartSearch:
    def __init__(
        self,
        uow: UnitOfWork,
        searches: MatchSearchRepository,
        matches: MatchRepository,
        decks: DeckRepository,
        collection: CollectionReader,
        players: PlayerDirectory,
        start_match: StartMatch,
        clock: Clock = _utc_now,
    ) -> None:
        self._uow = uow
        self._searches = searches
        self._matches = matches
        self._decks = decks
        self._collection = collection
        self._players = players
        self._start_match = start_match
        self._clock = clock

    def execute(self, player_id: str, deck_id: str) -> SearchResult:
        try:
            return self._execute(player_id, deck_id)
        except Exception:
            self._uow.rollback()
            raise

    def _execute(self, player_id: str, deck_id: str) -> SearchResult:
        self._searches.lock_player(player_id)
        if self._matches.has_active(player_id):
            raise ActiveMatchExists()
        self._searches.expire_stale(player_id)
        active = self._searches.waiting_of(player_id)
        if active is not None:
            # Reintento: se devuelve la búsqueda en espera sin crear otra.
            self._uow.rollback()
            if active.deck_id != deck_id:
                raise SearchWithOtherDeck()
            return SearchResult(active.id, SearchStatus.WAITING)
        self._ensure_valid_deck(player_id, deck_id)
        if self._collection.cubes(player_id) < MIN_CUBES_TO_SEARCH:
            raise NotEnoughCubes(MIN_CUBES_TO_SEARCH)
        # Sin ubicaciones suficientes ninguna partida puede empezar: se avisa en lugar de dejar
        # al jugador esperando en la cola.
        self._start_match.ensure_possible()

        own = self._searches.add(player_id, deck_id, self._players.elo(player_id) or 0)
        candidate = self._candidate(own)
        if candidate is not None:
            match_id = self._try_match(own, candidate)
            if match_id is not None:
                self._uow.commit()
                log.info(
                    "Búsqueda %s emparejada con %s en la partida %s",
                    own.id,
                    candidate.id,
                    match_id,
                    extra={"search_id": own.id, "match_id": match_id},
                )
                return SearchResult(own.id, SearchStatus.MATCHED, match_id)
        self._uow.commit()
        log.info(
            "Búsqueda %s en espera (Elo %d)",
            own.id,
            own.elo,
            extra={"search_id": own.id, "player_id": player_id},
        )
        return SearchResult(own.id, SearchStatus.WAITING)

    def _ensure_valid_deck(self, player_id: str, deck_id: str) -> None:
        deck = self._decks.get(deck_id, player_id)
        if deck is None:
            raise DeckNotFound("Deck inexistente o ajeno")
        validate_deck(deck.card_codes, self._collection.owned_codes(player_id))

    def _candidate(self, own: MatchSearch) -> MatchSearch | None:
        wait = max(0.0, (self._clock() - own.created_at).total_seconds())
        return self._searches.find_candidate(own, elo_window(wait))

    def _try_match(self, own: MatchSearch, candidate: MatchSearch) -> str | None:
        """Empareja dentro de un punto de guardado: si la partida no se puede crear, se
        deshace solo el emparejamiento y esta búsqueda sigue en la cola."""
        try:
            with self._uow.savepoint():
                match_id = self._start_match.execute(own, candidate)
                self._searches.mark_matched([own.id, candidate.id], match_id)
                return match_id
        except Exception:
            log.exception(
                "No se pudo emparejar la búsqueda %s; queda en espera",
                own.id,
                extra={"search_id": own.id},
            )
            return None


class _OwnedSearch:
    """Base de las operaciones sobre una búsqueda propia (bloqueada hasta el COMMIT)."""

    def __init__(
        self,
        uow: UnitOfWork,
        searches: MatchSearchRepository,
        clock: Clock = _utc_now,
        cache: SearchStatusCache | None = None,
    ) -> None:
        self._uow = uow
        self._searches = searches
        self._clock = clock
        self._cache = cache or NoSearchStatusCache()

    def _owned(self, search_id: str, player_id: str) -> MatchSearch:
        search = self._searches.get_owned(search_id, player_id)
        if search is None:
            self._uow.rollback()
            raise SearchNotFound()
        return search


class GetSearchStatus(_OwnedSearch):
    def execute(self, search_id: str, player_id: str) -> SearchResult:
        cached = self._cache.get(search_id, player_id)
        if cached is not None:
            return cached  # búsqueda terminada: sin candado ni consulta a PostgreSQL
        search = self._owned(search_id, player_id)
        now = self._clock()
        status = search.status
        if status is SearchStatus.WAITING:
            # Expira por ausencia de consultas durante el plazo definido (5 minutos).
            if search.is_stale(now):
                self._searches.set_status(search.id, SearchStatus.EXPIRED)
                status = SearchStatus.EXPIRED
                log.info("Búsqueda %s expirada por inactividad", search.id)
            else:
                self._searches.touch(search.id)
        self._uow.commit()
        result = SearchResult(
            search.id,
            status,
            search.match_id,
            bot_available=status is SearchStatus.WAITING and search.bot_available(now),
        )
        self._cache.put(player_id, result)
        return result


class CancelSearch(_OwnedSearch):
    def execute(self, search_id: str, player_id: str) -> SearchResult:
        search = self._owned(search_id, player_id)
        if search.status is SearchStatus.MATCHED:
            self._uow.rollback()
            raise SearchAlreadyMatched(search.match_id)
        status = search.status
        if status is SearchStatus.WAITING:
            status = (
                SearchStatus.EXPIRED if search.is_stale(self._clock()) else SearchStatus.CANCELLED
            )
            self._searches.set_status(search.id, status)
            log.info("Búsqueda %s cerrada: %s", search.id, status.value)
        self._uow.commit()
        result = SearchResult(search.id, status)
        self._cache.put(player_id, result)
        return result


class AcceptBot(_OwnedSearch):
    def __init__(
        self,
        uow: UnitOfWork,
        searches: MatchSearchRepository,
        matches: MatchRepository,
        start_match: StartMatch,
        clock: Clock = _utc_now,
        cache: SearchStatusCache | None = None,
    ) -> None:
        super().__init__(uow, searches, clock, cache)
        self._matches = matches
        self._start_match = start_match

    def execute(self, search_id: str, player_id: str) -> SearchResult:
        search = self._owned(search_id, player_id)
        try:
            return self._execute(search, player_id)
        except Exception:
            self._uow.rollback()
            raise

    def _execute(self, search: MatchSearch, player_id: str) -> SearchResult:
        if search.status is SearchStatus.MATCHED:
            self._uow.rollback()
            return SearchResult(search.id, SearchStatus.MATCHED, search.match_id)
        if search.status is not SearchStatus.WAITING:
            raise SearchClosed()
        if self._clock() - search.created_at < BOT_OFFER_AFTER:
            raise BotNotAvailableYet(int(BOT_OFFER_AFTER.total_seconds()))
        if self._matches.has_active(player_id):
            raise ActiveMatchExists("Ya existe una partida activa")
        match_id = self._start_match.execute(search)
        self._searches.mark_matched([search.id], match_id)
        self._uow.commit()
        result = SearchResult(search.id, SearchStatus.MATCHED, match_id)
        self._cache.put(player_id, result)
        return result
