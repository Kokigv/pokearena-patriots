"""API pública del módulo Colección para otros módulos: construye la fachada con sus adaptadores.

Otros módulos importan solo este archivo y ``collection.application.facade`` (RNF-ARQ-03).
"""

from sqlalchemy.orm import Session

from pokearena.collection.application.facade import CollectionFacade
from pokearena.collection.infrastructure.sql_collection import SqlCollectionRepository


def build_collection_facade(session: Session) -> CollectionFacade:
    return CollectionFacade(SqlCollectionRepository(session))
