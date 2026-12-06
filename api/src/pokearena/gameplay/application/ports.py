"""Puertos del módulo Partidas. Los implementan infrastructure/ o las fachadas públicas de
Identidad, Colección y Catálogo (ADR-001, regla 2): Partidas nunca lee sus tablas."""

from contextlib import AbstractContextManager
from typing import Protocol

from pokearena.gameplay.domain.deck import Deck, DeckDraft
from pokearena.gameplay.domain.match import GameMatch, MatchLocation, MatchState
from pokearena.gameplay.domain.matchmaking import MatchSearch, SearchResult, SearchStatus


class DeckRepository(Protocol):
    def find_by_idempotency_key(self, player_id: str, key: str) -> Deck | None: ...

    def add(self, player_id: str, draft: DeckDraft, idempotency_key: str) -> Deck:
        """Guarda el deck. Lanza ``DeckNameTaken`` si el jugador ya tiene uno con ese nombre y
        ``DuplicateRequest`` si otra solicitud con la misma llave ganó la carrera."""
        ...

    def list_of(self, player_id: str) -> list[Deck]: ...

    def get(self, deck_id: str, player_id: str) -> Deck | None: ...


class MatchSearchRepository(Protocol):
    def lock_player(self, player_id: str) -> None:
        """Serializa en la transacción actual las solicitudes simultáneas del mismo jugador."""
        ...

    def expire_stale(self, player_id: str) -> None: ...

    def waiting_of(self, player_id: str) -> MatchSearch | None:
        """La búsqueda en espera del jugador, bloqueada hasta el fin de la transacción."""
        ...

    def add(self, player_id: str, deck_id: str, elo: int) -> MatchSearch: ...

    def get_owned(self, search_id: str, player_id: str) -> MatchSearch | None:
        """La búsqueda si es del jugador, bloqueada hasta el fin de la transacción."""
        ...

    def find_candidate(self, search: MatchSearch, window: int) -> MatchSearch | None:
        """Rival en espera dentro de la ventana de Elo, bloqueado con SKIP LOCKED para que dos
        emparejamientos simultáneos nunca elijan al mismo jugador."""
        ...

    def set_status(self, search_id: str, status: SearchStatus) -> None: ...

    def touch(self, search_id: str) -> None: ...

    def mark_matched(self, search_ids: list[str], match_id: str) -> None: ...


class MatchRepository(Protocol):
    def has_active(self, player_id: str) -> bool: ...

    def add(
        self,
        player_one: str,
        deck_one: str,
        player_two: str | None,
        deck_two: str | None,
        state: MatchState,
    ) -> str: ...

    def get_for_player(self, match_id: str, player_id: str) -> GameMatch | None: ...


class UnitOfWork(Protocol):
    """Las operaciones de Partidas tocan varias tablas: se confirman o deshacen juntas."""

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def savepoint(self) -> AbstractContextManager[None]:
        """Punto de guardado: si el bloque falla, solo se deshace lo hecho dentro de él."""
        ...


class CollectionReader(Protocol):
    """Lo que Partidas necesita de Colección (fachada pública de Colección)."""

    def owned_codes(self, player_id: str) -> frozenset[str]: ...

    def cubes(self, player_id: str) -> int: ...


class PlayerDirectory(Protocol):
    """Lo que Partidas necesita de Identidad (API pública de Identidad)."""

    def elo(self, player_id: str) -> int | None: ...


class LocationReader(Protocol):
    """Ubicaciones habilitadas para partidas (fachada pública del Catálogo)."""

    def match_locations(self) -> list[MatchLocation]: ...


class SearchStatusCache(Protocol):
    """Caché del estado final de las búsquedas (Sprint 4, caché de Buscar partida)."""

    def get(self, search_id: str, player_id: str) -> SearchResult | None:
        """El estado guardado, solo si la búsqueda es de ese jugador."""
        ...

    def put(self, player_id: str, result: SearchResult) -> None:
        """Guarda el estado si ya es final. Nunca lanza errores: el caché es opcional."""
        ...


class SeedSource(Protocol):
    def next_seed(self) -> int: ...


class DuplicateRequest(Exception):
    """La llave de idempotencia ya fue usada para crear un registro."""
