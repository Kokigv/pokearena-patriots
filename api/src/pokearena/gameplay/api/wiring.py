"""Construcción de los casos de uso de Partidas con sus adaptadores.

Partidas usa Identidad, Colección y Catálogo solo a través de sus API públicas (fachadas).
Sprint 4: las ubicaciones de partida y el estado final de las búsquedas se leen a través del
caché de Redis.
"""

from functools import lru_cache

from fastapi import Depends
from redis import Redis
from sqlalchemy.orm import Session

from pokearena.catalog.api.public import build_catalog_facade
from pokearena.collection.api.public import build_collection_facade
from pokearena.gameplay.application.decks import CreateDeck, GetDeck, ListDecks
from pokearena.gameplay.application.matches import GetMatchView, StartMatch
from pokearena.gameplay.application.matchmaking import (
    AcceptBot,
    CancelSearch,
    GetSearchStatus,
    StartSearch,
)
from pokearena.gameplay.infrastructure.cached_locations import CachedLocationReader
from pokearena.gameplay.infrastructure.catalog_locations import CatalogLocationReader
from pokearena.gameplay.infrastructure.randomness import SystemSeedSource
from pokearena.gameplay.infrastructure.search_status_cache import RedisSearchStatusCache
from pokearena.gameplay.infrastructure.sql_decks import SqlDeckRepository
from pokearena.gameplay.infrastructure.sql_matchmaking import (
    SqlMatchRepository,
    SqlMatchSearchRepository,
    SqlUnitOfWork,
)
from pokearena.identity.api.public import build_player_facade
from pokearena.shared.config import get_settings
from pokearena.shared.db import get_session
from pokearena.shared.idempotency import IdempotencyStore, RedisIdempotencyStore


@lru_cache
def get_idempotency_store() -> IdempotencyStore:
    settings = get_settings()
    return RedisIdempotencyStore(
        Redis.from_url(settings.redis_url), settings.idempotency_ttl_seconds
    )


@lru_cache
def _cache_redis() -> Redis:
    # Tiempo de espera corto: si Redis no responde, se sigue sin caché en lugar de esperar.
    return Redis.from_url(get_settings().redis_url, socket_timeout=0.5)


def _search_cache() -> RedisSearchStatusCache:
    return RedisSearchStatusCache(_cache_redis(), get_settings().search_status_cache_seconds)


def _start_match(session: Session) -> StartMatch:
    locations = CachedLocationReader(
        CatalogLocationReader(build_catalog_facade(session)),
        _cache_redis(),
        get_settings().match_locations_cache_seconds,
    )
    return StartMatch(
        SqlDeckRepository(session), SqlMatchRepository(session), locations, SystemSeedSource()
    )


# ---------------------------------------------------------------- Decks


def create_deck_uc(session: Session = Depends(get_session)) -> CreateDeck:
    return CreateDeck(SqlDeckRepository(session), build_collection_facade(session))


def list_decks_uc(session: Session = Depends(get_session)) -> ListDecks:
    return ListDecks(SqlDeckRepository(session))


def get_deck_uc(session: Session = Depends(get_session)) -> GetDeck:
    return GetDeck(SqlDeckRepository(session))


# ---------------------------------------------------------------- Búsqueda de rival


def start_search_uc(session: Session = Depends(get_session)) -> StartSearch:
    return StartSearch(
        SqlUnitOfWork(session),
        SqlMatchSearchRepository(session),
        SqlMatchRepository(session),
        SqlDeckRepository(session),
        build_collection_facade(session),
        build_player_facade(session),
        _start_match(session),
    )


def search_status_uc(session: Session = Depends(get_session)) -> GetSearchStatus:
    return GetSearchStatus(
        SqlUnitOfWork(session), SqlMatchSearchRepository(session), cache=_search_cache()
    )


def cancel_search_uc(session: Session = Depends(get_session)) -> CancelSearch:
    return CancelSearch(
        SqlUnitOfWork(session), SqlMatchSearchRepository(session), cache=_search_cache()
    )


def accept_bot_uc(session: Session = Depends(get_session)) -> AcceptBot:
    return AcceptBot(
        SqlUnitOfWork(session),
        SqlMatchSearchRepository(session),
        SqlMatchRepository(session),
        _start_match(session),
        cache=_search_cache(),
    )


# ---------------------------------------------------------------- Partidas


def match_view_uc(session: Session = Depends(get_session)) -> GetMatchView:
    return GetMatchView(SqlMatchRepository(session))
