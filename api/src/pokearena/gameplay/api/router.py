"""Rutas HTTP de Partidas: Crear deck (US 125), Buscar partida (US 127), consultar y cancelar
la búsqueda (US 128) e Iniciar partida (US 129)."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from pokearena.gameplay.api import wiring
from pokearena.gameplay.api.schemas import (
    DeckIn,
    DeckOut,
    MatchOut,
    SearchIn,
    SearchOut,
    SearchStatusOut,
)
from pokearena.gameplay.application.decks import (
    CreateDeck,
    CreateDeckCommand,
    GetDeck,
    ListDecks,
)
from pokearena.gameplay.application.matches import GetMatchView
from pokearena.gameplay.application.matchmaking import (
    AcceptBot,
    CancelSearch,
    GetSearchStatus,
    StartSearch,
)
from pokearena.gameplay.domain.deck import DeckDraft
from pokearena.identity.api.dependencies import current_principal
from pokearena.identity.domain.principal import Principal
from pokearena.shared.idempotency import IdempotencyStore, fingerprint
from pokearena.shared.idempotent import require_key, run_idempotent

decks_router = APIRouter(prefix="/v1", tags=["Decks"])
matchmaking_router = APIRouter(prefix="/v1", tags=["Matchmaking"])
matches_router = APIRouter(prefix="/v1", tags=["Partidas"])


# ---------------------------------------------------------------- Decks


@decks_router.post(
    "/me/decks",
    status_code=201,
    response_model=DeckOut,
    summary="Crear deck",
    responses={401: {}, 409: {}, 422: {}},
)
def create_deck(
    payload: DeckIn,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    principal: Principal = Depends(current_principal),
    use_case: CreateDeck = Depends(wiring.create_deck_uc),
    store: IdempotencyStore = Depends(wiring.get_idempotency_store),
) -> JSONResponse:
    key = require_key(idempotency_key)
    draft = DeckDraft.parse(payload.name, payload.card_codes)
    fp = fingerprint(principal.subject, repr(draft))

    def action() -> tuple[int, dict[str, Any], dict[str, str]]:
        deck = use_case.execute(CreateDeckCommand(principal.subject, draft, key))
        body = jsonable_encoder(DeckOut.of(deck))
        return 201, body, {"Location": f"/v1/me/decks/{deck.id}"}

    return run_idempotent(store, f"decks:{principal.subject}", key, fp, action)


@decks_router.get(
    "/me/decks", response_model=list[DeckOut], summary="Mis decks", responses={401: {}}
)
def list_decks(
    principal: Principal = Depends(current_principal),
    use_case: ListDecks = Depends(wiring.list_decks_uc),
) -> list[DeckOut]:
    return [DeckOut.of(deck) for deck in use_case.execute(principal.subject)]


@decks_router.get(
    "/me/decks/{deck_id}",
    response_model=DeckOut,
    summary="Consultar un deck propio",
    responses={401: {}, 404: {}},
)
def get_deck(
    deck_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    use_case: GetDeck = Depends(wiring.get_deck_uc),
) -> DeckOut:
    return DeckOut.of(use_case.execute(str(deck_id), principal.subject))


# ---------------------------------------------------------------- Búsqueda de rival


@matchmaking_router.post(
    "/matches/search",
    status_code=201,
    response_model=SearchOut,
    response_model_exclude_none=True,
    summary="Buscar partida clasificatoria",
    responses={401: {}, 404: {}, 409: {}, 422: {}},
)
def start_search(
    payload: SearchIn,
    principal: Principal = Depends(current_principal),
    use_case: StartSearch = Depends(wiring.start_search_uc),
) -> SearchOut:
    return SearchOut.of(use_case.execute(principal.subject, str(payload.deck_id)))


@matchmaking_router.get(
    "/matches/search/{search_id}",
    response_model=SearchStatusOut,
    summary="Consultar el estado de una búsqueda propia",
    responses={401: {}, 404: {}, 422: {}},
)
def search_status(
    search_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    use_case: GetSearchStatus = Depends(wiring.search_status_uc),
) -> SearchStatusOut:
    return SearchStatusOut.of(use_case.execute(str(search_id), principal.subject))


@matchmaking_router.post(
    "/matches/search/{search_id}/cancel",
    response_model=SearchOut,
    response_model_exclude_none=True,
    summary="Cancelar una búsqueda propia",
    responses={401: {}, 404: {}, 409: {}, 422: {}},
)
def cancel_search(
    search_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    use_case: CancelSearch = Depends(wiring.cancel_search_uc),
) -> SearchOut:
    return SearchOut.of(use_case.execute(str(search_id), principal.subject))


@matchmaking_router.post(
    "/matches/search/{search_id}/bot",
    response_model=SearchOut,
    response_model_exclude_none=True,
    summary="Jugar contra el bot después de 60 segundos",
    responses={401: {}, 404: {}, 409: {}},
)
def accept_bot(
    search_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    use_case: AcceptBot = Depends(wiring.accept_bot_uc),
) -> SearchOut:
    return SearchOut.of(use_case.execute(str(search_id), principal.subject))


# ---------------------------------------------------------------- Partidas


@matches_router.get(
    "/matches/{match_id}",
    response_model=MatchOut,
    summary="Estado de la partida visible para el jugador",
    responses={401: {}, 404: {}},
)
def read_match(
    match_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    use_case: GetMatchView = Depends(wiring.match_view_uc),
) -> MatchOut:
    return MatchOut.of(use_case.execute(str(match_id), principal.subject))
