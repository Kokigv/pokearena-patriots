"""Caché de Buscar partida (Sprint 4): ubicaciones de partida y estado final de las búsquedas
en Redis."""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import text

from pokearena.gameplay.application.matchmaking import GetSearchStatus
from pokearena.gameplay.domain.match import MatchLocation
from pokearena.gameplay.domain.matchmaking import SearchResult, SearchStatus
from pokearena.gameplay.infrastructure.cached_locations import (
    LOCATIONS_KEY,
    CachedLocationReader,
)
from pokearena.gameplay.infrastructure.search_status_cache import (
    RedisSearchStatusCache,
    search_key,
)
from pokearena.shared.config import get_settings
from pokearena.shared.db import get_engine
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
    monkeypatch.setenv("SEARCH_STATUS_CACHE_SECONDS", "300")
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


# ---------------------------------------------------------------- Estado final de la búsqueda

MATCHED = SearchResult("s-1", SearchStatus.MATCHED, "m-1")


def test_final_status_is_cached_only_for_its_owner(redis: Redis) -> None:
    cache = RedisSearchStatusCache(redis, 300)
    cache.put("jugador-1", MATCHED)
    assert cache.get("s-1", "jugador-1") == MATCHED
    assert cache.get("s-1", "jugador-2") is None  # otro jugador: decide la base (404)
    assert 0 < redis.ttl(search_key("s-1")) <= 300


def test_waiting_status_is_never_cached(redis: Redis) -> None:
    cache = RedisSearchStatusCache(redis, 300)
    cache.put("jugador-1", SearchResult("s-2", SearchStatus.WAITING, bot_available=True))
    assert redis.get(search_key("s-2")) is None


def test_search_cache_disabled_or_redis_down() -> None:
    disabled = RedisSearchStatusCache(DownRedis(), 0)
    disabled.put("jugador-1", MATCHED)
    assert disabled.get("s-1", "jugador-1") is None
    down = RedisSearchStatusCache(DownRedis(), 300)
    down.put("jugador-1", MATCHED)  # no lanza
    assert down.get("s-1", "jugador-1") is None


def test_cached_status_does_not_touch_the_database(redis: Redis) -> None:
    class NoDatabase:
        def __getattr__(self, name: str) -> None:
            raise AssertionError(f"no debía usar la base de datos ({name})")

    cache = RedisSearchStatusCache(redis, 300)
    cache.put("jugador-1", MATCHED)
    use_case = GetSearchStatus(NoDatabase(), NoDatabase(), cache=cache)  # type: ignore[arg-type]
    assert use_case.execute("s-1", "jugador-1") == MATCHED


def _clear_searches() -> None:
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE match_searches SET status = 'EXPIRED'"))


def test_polling_a_matched_search_is_served_from_cache(
    cache_enabled: None, client: TestClient, redis: Redis
) -> None:
    _seed_locations()
    one, deck_one = _ready_player(client, "jugador-1")
    two, deck_two = _ready_player(client, "jugador-2")
    search_id = _search(client, one, deck_one).json()["search_id"]
    match_id = _search(client, two, deck_two).json()["match_id"]

    url = f"/v1/matches/search/{search_id}"
    assert client.get(url, headers=one).json()["status"] == "MATCHED"
    assert redis.get(search_key(search_id)) is not None
    _clear_searches()  # si la consulta fuera a la base, vería otro estado
    cached = client.get(url, headers=one).json()
    assert cached == {
        "search_id": search_id,
        "status": "MATCHED",
        "match_id": match_id,
        "bot_available": False,
    }
    assert client.get(url, headers=two).status_code == 404  # sigue siendo privada


def test_waiting_search_is_always_read_from_the_database(
    cache_enabled: None, client: TestClient, redis: Redis
) -> None:
    _seed_locations()
    one, deck_one = _ready_player(client, "jugador-1")
    search_id = _search(client, one, deck_one).json()["search_id"]
    url = f"/v1/matches/search/{search_id}"
    assert client.get(url, headers=one).json()["status"] == "WAITING"
    assert redis.get(search_key(search_id)) is None
    cancel = client.post(f"{url}/cancel", headers=one)
    assert cancel.json()["status"] == "CANCELLED"
    assert redis.get(search_key(search_id)) is not None
    assert client.get(url, headers=one).json()["status"] == "CANCELLED"
