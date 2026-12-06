"""Caché del estado final de las búsquedas en Redis (Sprint 4, caché de Buscar partida).

Implementa el puerto ``SearchStatusCache``. Mientras el jugador espera rival, la web consulta
``GET /v1/matches/search/{id}`` cada 3 segundos (y puede tener varias pestañas abiertas). Una
vez emparejada, cancelada o expirada, la búsqueda no vuelve a cambiar: se guarda aquí y esas
consultas ya no toman candados ni leen PostgreSQL.

- Clave ``cache:gameplay:v1:search:<id>`` con expiración ``SEARCH_STATUS_CACHE_SECONDS``
  (300 s por defecto; 0 lo desactiva).
- Se guarda el dueño de la búsqueda: si otro jugador pregunta por ella, el caché no responde y
  la base de datos devuelve el 404 de siempre (no se filtra información).
- Solo se guardan estados finales. Una búsqueda en espera siempre se lee de la base de datos.
- Si Redis falla se sigue sin caché.
"""

import json
import logging
from typing import Any

from redis.exceptions import RedisError

from pokearena.gameplay.domain.matchmaking import SearchResult, SearchStatus

log = logging.getLogger(__name__)
PREFIX = "cache:gameplay:v1:search"


def search_key(search_id: str) -> str:
    return f"{PREFIX}:{search_id}"


class RedisSearchStatusCache:
    def __init__(self, redis: Any, ttl_seconds: int) -> None:
        self._redis = redis
        self._ttl = ttl_seconds

    def get(self, search_id: str, player_id: str) -> SearchResult | None:
        if self._ttl <= 0:
            return None
        try:
            raw = self._redis.get(search_key(search_id))
        except RedisError:
            log.warning("Redis no disponible; el estado de la búsqueda se lee de la base")
            return None
        if raw is None:
            return None
        data = json.loads(raw)
        if data["player_id"] != player_id:
            return None
        return SearchResult(search_id, SearchStatus(data["status"]), data["match_id"])

    def put(self, player_id: str, result: SearchResult) -> None:
        if self._ttl <= 0 or not result.is_final:
            return
        payload = json.dumps(
            {"player_id": player_id, "status": result.status.value, "match_id": result.match_id}
        )
        try:
            self._redis.set(search_key(result.search_id), payload, ex=self._ttl)
        except RedisError:
            log.warning("No se pudo guardar el estado de la búsqueda %s", result.search_id)
