"""Fachada pública de Identidad para otros módulos (ADR-001, regla de dependencia 2).

Partidas consulta el Elo de un jugador solo a través de esta clase: nunca lee la tabla
``players`` ni importa los adaptadores de Identidad.
"""

from pokearena.identity.application.login import PlayerRepository


class PlayerFacade:
    def __init__(self, players: PlayerRepository) -> None:
        self._players = players

    def elo(self, player_id: str) -> int | None:
        """Elo actual del jugador, o ``None`` si la cuenta no existe."""
        player = self._players.get(player_id)
        return player.elo if player else None
