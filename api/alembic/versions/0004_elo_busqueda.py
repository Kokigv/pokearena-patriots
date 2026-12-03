"""Sprint 3: Elo del jugador guardado en su búsqueda (US 127).

La cola compara el Elo con su propia columna en lugar de unirse a la tabla ``players`` de
Identidad: cada módulo consulta solo sus tablas (ADR-001, RNF-ARQ-03).

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE match_searches ADD COLUMN elo integer NOT NULL DEFAULT 0")
    op.execute(
        "CREATE INDEX ix_search_waiting_elo ON match_searches (elo) WHERE status = 'WAITING'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_search_waiting_elo")
    op.execute("ALTER TABLE match_searches DROP COLUMN IF EXISTS elo")
