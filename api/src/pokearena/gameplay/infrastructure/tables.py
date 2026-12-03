"""Tablas del módulo Partidas. Ningún otro módulo las consulta directamente (RNF-ARQ-03).

No hay llaves foráneas hacia ``players``, ``collection_cards`` ni ``locations``: son tablas de
otros módulos y cada módulo es dueño de las suyas (ADR-001). La integridad la garantizan los
casos de uso a través de las fachadas públicas.
"""

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

metadata = MetaData()

# El nombre es único por jugador sin distinguir mayúsculas (índice uq_deck_player_name) y la
# llave de idempotencia es única por jugador: un reintento nunca duplica el deck.
player_decks = Table(
    "player_decks",
    metadata,
    Column("id", UUID(as_uuid=False), primary_key=True),
    Column("player_id", UUID(as_uuid=False), nullable=False),
    Column("name", String(60), nullable=False),
    Column("card_codes", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("idempotency_key", Text),
    UniqueConstraint("player_id", "idempotency_key"),
    Index("uq_deck_player_name", "player_id", func.lower(text("name")), unique=True),
)

# Una sola búsqueda en espera por jugador (índice parcial ux_search_active_player).
match_searches = Table(
    "match_searches",
    metadata,
    Column("id", UUID(as_uuid=False), primary_key=True),
    Column("player_id", UUID(as_uuid=False), nullable=False),
    Column("deck_id", UUID(as_uuid=False), nullable=False),
    Column("mode", String(16), nullable=False, server_default="RANKED"),
    Column("status", String(20), nullable=False, server_default="WAITING"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("last_seen_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("match_id", UUID(as_uuid=False)),
    Column("elo", Integer, nullable=False, server_default="0"),
    Column("bot_offered", Boolean, nullable=False, server_default="false"),
)

# Una sola partida activa por jugador (índices parciales ux_active_match_one/_two).
game_matches = Table(
    "game_matches",
    metadata,
    Column("id", UUID(as_uuid=False), primary_key=True),
    Column("player_one", UUID(as_uuid=False), nullable=False),
    Column("player_two", UUID(as_uuid=False)),
    Column("bot", Boolean, nullable=False, server_default="false"),
    Column("status", String(16), nullable=False, server_default="ACTIVE"),
    Column("deck_one", UUID(as_uuid=False), nullable=False),
    Column("deck_two", UUID(as_uuid=False)),
    Column("state", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
