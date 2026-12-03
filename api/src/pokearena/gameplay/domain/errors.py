"""Errores del módulo Partidas (US 125, 127, 128 y 129).

Son subclases de ``AppError``: la capa HTTP los traduce a application/problem+json con el
mismo código de estado que ya devolvía cada operación.
"""

from pokearena.shared.errors import AppError, Conflict, FieldError, NotFound, ValidationFailed


class InvalidDeck(ValidationFailed):
    """El deck no cumple las reglas: 12 cartas, sin repetidas y todas poseídas."""

    def __init__(self, reason: str, field: str = "card_codes") -> None:
        super().__init__([FieldError(field, reason)], detail=reason)


class DeckNotFound(NotFound):
    def __init__(self, detail: str = "Deck no encontrado") -> None:
        super().__init__(detail)


class DeckNameTaken(Conflict):
    def __init__(self) -> None:
        super().__init__("Ya existe un deck con ese nombre.", type_="deck-name-taken")


class NotEnoughCubes(AppError):
    def __init__(self, minimum: int) -> None:
        super().__init__(
            detail=f"Se necesitan al menos {minimum} cubos",
            type="not-enough-cubes",
            title="Cubos insuficientes",
            status=422,
        )


class ActiveMatchExists(Conflict):
    def __init__(self, detail: str = "Ya tiene una partida activa") -> None:
        super().__init__(detail, type_="active-match")


class SearchWithOtherDeck(Conflict):
    def __init__(self) -> None:
        super().__init__("Ya existe una búsqueda con otro deck", type_="search-in-progress")


class SearchNotFound(NotFound):
    def __init__(self) -> None:
        super().__init__("Búsqueda inexistente o ajena")


class SearchAlreadyMatched(Conflict):
    def __init__(self, match_id: str | None) -> None:
        super().__init__(f"Partida encontrada: {match_id}", type_="search-matched")


class SearchClosed(Conflict):
    def __init__(self) -> None:
        super().__init__("La búsqueda ya no está abierta", type_="search-closed")


class BotNotAvailableYet(Conflict):
    def __init__(self, seconds: int) -> None:
        super().__init__(
            f"La opción de bot se habilita después de {seconds} segundos",
            type_="bot-not-available",
        )


class MatchSetupFailed(Conflict):
    """No se pudo preparar la partida (por ejemplo, no hay ubicaciones suficientes)."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail, type_="match-setup-failed")


class MatchNotFound(NotFound):
    def __init__(self) -> None:
        super().__init__("Partida no encontrada")
