"""API pública del módulo Identidad para otros módulos: construye la fachada con sus adaptadores.

Otros módulos importan este archivo, ``identity.api.dependencies`` (autenticación) y
``identity.application.facade`` (RNF-ARQ-03).
"""

from sqlalchemy.orm import Session

from pokearena.identity.application.facade import PlayerFacade
from pokearena.identity.infrastructure.sql_players import SqlPlayerRepository


def build_player_facade(session: Session) -> PlayerFacade:
    return PlayerFacade(SqlPlayerRepository(session))
