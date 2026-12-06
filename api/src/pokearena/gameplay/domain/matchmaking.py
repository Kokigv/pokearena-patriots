"""Reglas de la búsqueda de rival en clasificatoria (US 127 y 128)."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

MIN_CUBES_TO_SEARCH = 8
# Sin consultas del jugador durante este plazo la búsqueda expira y deja de emparejarse.
SEARCH_TIMEOUT = timedelta(minutes=5)
# Después de este tiempo en espera se ofrece jugar contra un bot.
BOT_OFFER_AFTER = timedelta(seconds=60)


class SearchStatus(StrEnum):
    WAITING = "WAITING"
    MATCHED = "MATCHED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class MatchSearch:
    id: str
    player_id: str
    deck_id: str
    status: SearchStatus
    created_at: datetime
    last_seen_at: datetime
    elo: int = 0  # Elo del jugador al registrarse en la cola
    match_id: str | None = None

    def is_stale(self, now: datetime) -> bool:
        """Sin consultas durante más de ``SEARCH_TIMEOUT``."""
        return now - self.last_seen_at > SEARCH_TIMEOUT

    def bot_available(self, now: datetime) -> bool:
        return self.status is SearchStatus.WAITING and now - self.created_at >= BOT_OFFER_AFTER


@dataclass(frozen=True)
class SearchResult:
    """Lo que ve el jugador de su búsqueda."""

    search_id: str
    status: SearchStatus
    match_id: str | None = None
    bot_available: bool = False

    @property
    def is_final(self) -> bool:
        """Emparejada, cancelada o expirada: ya no cambia (se puede guardar en caché)."""
        return self.status is not SearchStatus.WAITING


def elo_window(wait_seconds: float, start: int = 100, step: int = 50, cap: int = 500) -> int:
    """Aumenta en 50 puntos cada 15 segundos, hasta ±500 puntos."""
    return min(cap, start + max(0, int(wait_seconds // 15)) * step)
