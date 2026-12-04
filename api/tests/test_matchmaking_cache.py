"""Caché de Buscar partida (Sprint 4): ubicaciones de partida en Redis."""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from pokearena.gameplay.domain.match import MatchLocation
from pokearena.gameplay.infrastructure.cached_locations import (
    LOCATIONS_KEY,
    CachedLocationReader,
)
from pokearena.shared.config import get_settings
from tests.test_matchmaking_api import _ready_player, _search, _seed_locations

PLAYABLE = [MatchLocation(f"loc-{i}", 2) for i in range(4)]


class CountingReader:
    def __init__(self, locations: list[MatchLocation]) -> None:
        self.locations = locations
        self.calls = 0

    def match_locations(self) -> list[MatchLocation]:
        self.calls += 1
        return list(self.locations)


class DownRedis:
    def get(self, *_: object) -> None:
        raise RedisConnectionError("caído")

    def set(self, *_: object, **__: object) -> None:
        raise RedisConnectionError("caído")


@pytest.fixture
def redis() -> Redis:
    return Redis.from_url(os.environ["REDIS_URL"])


@pytest.fixture
def cache_enabled(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("MATCH_LOCATIONS_CACHE_SECONDS", "60")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ---------------------------------------------------------------- Ubicaciones


def test_locations_are_read_once_and_shared_between_requests(redis: Redis) -> None:
    inner = CountingReader(PLAYABLE)
    first = CachedLocationReader(inner, redis, 60)
    assert first.match_locations() == PLAYABLE
    assert first.match_locations() == PLAYABLE  # misma solicitud: sin ir a Redis
    second = CachedLocationReader(inner, redis, 60)  # otra solicitud u otra réplica
    assert second.match_locations() == PLAYABLE
    assert inner.calls == 1
    assert 0 < redis.ttl(LOCATIONS_KEY) <= 60


def test_unplayable_locations_are_not_cached(redis: Redis) -> None:
    inner = CountingReader(PLAYABLE[:2])
    CachedLocationReader(inner, redis, 60).match_locations()
    assert redis.get(LOCATIONS_KEY) is None
    inner.locations = PLAYABLE  # el administrador crea la ubicación que faltaba
    assert CachedLocationReader(inner, redis, 60).match_locations() == PLAYABLE


def test_cache_can_be_disabled(redis: Redis) -> None:
    inner = CountingReader(PLAYABLE)
    CachedLocationReader(inner, redis, 0).match_locations()
    CachedLocationReader(inner, redis, 0).match_locations()
    assert inner.calls == 2
    assert redis.get(LOCATIONS_KEY) is None


def test_redis_down_falls_back_to_the_catalog() -> None:
    inner = CountingReader(PLAYABLE)
    assert CachedLocationReader(inner, DownRedis(), 60).match_locations() == PLAYABLE
    assert inner.calls == 1


def test_search_fills_the_locations_cache(
    cache_enabled: None, client: TestClient, redis: Redis
) -> None:
    _seed_locations()
    one, deck_one = _ready_player(client, "jugador-1")
    two, deck_two = _ready_player(client, "jugador-2")
    assert _search(client, one, deck_one).json()["status"] == "WAITING"
    assert redis.get(LOCATIONS_KEY) is not None
    second = _search(client, two, deck_two)  # empareja con las ubicaciones del caché
    assert second.json()["status"] == "MATCHED"
    match = client.get(f"/v1/matches/{second.json()['match_id']}", headers=two)
    assert match.status_code == 200
