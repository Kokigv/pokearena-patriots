"""Caché de las ubicaciones de partida en Redis (Sprint 4, caché de Buscar partida).

Cada ``POST /v1/matches/search`` revisa que haya ubicaciones suficientes y, al emparejar, las
vuelve a leer para preparar la partida. Esa lista cambia muy poco (solo cuando un administrador
crea una ubicación) y es igual para todos los jugadores, así que se guarda en Redis con el
patrón *cache-aside* como decorador del puerto ``LocationReader`` (igual que
``CachedCatalogReader`` en Colección):

- Clave ``cache:gameplay:v1:match-locations`` y expiración corta
  (``MATCH_LOCATIONS_CACHE_SECONDS``, 60 s por defecto; 0 lo desactiva). Una ubicación nueva
  puede tardar ese tiempo en salir en las partidas.
- No se guarda una lista con la que no se puede jugar: apenas el administrador agregue las
  ubicaciones que faltan, la siguiente búsqueda las ve.
- Si Redis falla, se lee el catálogo directamente: el caché nunca rompe la búsqueda.
"""

import json
import logging
from typing import Any

from redis.exceptions import RedisError

from pokearena.gameplay.application.ports import LocationReader
from pokearena.gameplay.domain.errors import MatchSetupFailed
from pokearena.gameplay.domain.match import MatchLocation, ensure_playable_locations

log = logging.getLogger(__name__)
LOCATIONS_KEY = "cache:gameplay:v1:match-locations"


class CachedLocationReader:
    def __init__(self, inner: LocationReader, redis: Any, ttl_seconds: int) -> None:
        self._inner = inner
        self._redis = redis
        self._ttl = ttl_seconds
        self._local: list[MatchLocation] | None = None  # una sola lectura por solicitud

    def match_locations(self) -> list[MatchLocation]:
        if self._local is not None:
            return self._local
        cached = self._read()
        if cached is not None:
            self._local = cached
            return cached
        locations = self._inner.match_locations()
        self._write(locations)
        self._local = locations
        return locations

    def _read(self) -> list[MatchLocation] | None:
        if self._ttl <= 0:
            return None
        try:
            raw = self._redis.get(LOCATIONS_KEY)
        except RedisError:
            log.warning("Redis no disponible; se leen las ubicaciones sin caché", exc_info=True)
            return None
        if raw is None:
            return None
        return [MatchLocation(item["id"], item["card_limit"]) for item in json.loads(raw)]

    def _write(self, locations: list[MatchLocation]) -> None:
        if self._ttl <= 0:
            return
        try:
            ensure_playable_locations(locations)
        except MatchSetupFailed:
            return  # no se guarda una lista con la que no se puede jugar
        payload = json.dumps([{"id": v.id, "card_limit": v.card_limit} for v in locations])
        try:
            self._redis.set(LOCATIONS_KEY, payload, ex=self._ttl)
        except RedisError:
            log.warning("No se pudo guardar el caché de ubicaciones", exc_info=True)
