"""Construcción de los casos de uso de Partidas con sus adaptadores.

Partidas usa Identidad, Colección y Catálogo solo a través de sus API públicas (fachadas).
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
from pokearena.gameplay.infrastructure.catalog_locations import CatalogLocationReader
from pokearena.gameplay.infrastructure.randomness import SystemSeedSource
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


def _start_match(session: Session) -> StartMatch:
    return StartMatch(
        SqlDeckRepository(session),
        SqlMatchRepository(session),
        CatalogLocationReader(build_catalog_facade(session)),
        SystemSeedSource(),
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
    return GetSearchStatus(SqlUnitOfWork(session), SqlMatchSearchRepository(session))


def cancel_search_uc(session: Session = Depends(get_session)) -> CancelSearch:
    return CancelSearch(SqlUnitOfWork(session), SqlMatchSearchRepository(session))


def accept_bot_uc(session: Session = Depends(get_session)) -> AcceptBot:
    return AcceptBot(
        SqlUnitOfWork(session),
        SqlMatchSearchRepository(session),
        SqlMatchRepository(session),
        _start_match(session),
    )


# ---------------------------------------------------------------- Partidas


def match_view_uc(session: Session = Depends(get_session)) -> GetMatchView:
    return GetMatchView(SqlMatchRepository(session))
