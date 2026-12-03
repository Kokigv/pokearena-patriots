"""Fachada pública de Colección para otros módulos (ADR-001, regla de dependencia 2).

Partidas consulta las cartas y los cubos de un jugador solo a través de esta clase: nunca lee
las tablas de Colección ni importa sus adaptadores.
"""

from pokearena.collection.application.ports import CollectionRepository


class CollectionFacade:
    def __init__(self, collection: CollectionRepository) -> None:
        self._collection = collection

    def owned_codes(self, player_id: str) -> frozenset[str]:
        """Códigos de las cartas que posee el jugador (al menos una copia)."""
        return frozenset(self._collection.copies_by_card(player_id))

    def cubes(self, player_id: str) -> int:
        """Saldo de cubos del jugador; 0 si todavía no recibió su colección inicial."""
        return self._collection.summary(player_id).cubes
