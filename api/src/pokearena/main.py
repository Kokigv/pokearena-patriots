"""Punto de entrada de la API de PokéArena."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from pokearena.catalog.api.router import images_router
from pokearena.catalog.api.router import router as catalog_router
from pokearena.collection.api.onboarding import onboarding_factory
from pokearena.collection.api.router import router as collection_router
from pokearena.gameplay.api.router import decks_router, matches_router, matchmaking_router
from pokearena.identity.api.dependencies import ONBOARDING_FACTORY
from pokearena.identity.api.router import auth_router, dev_router, me_router
from pokearena.shared import http
from pokearena.shared.config import Settings, get_settings
from pokearena.shared.logging_config import configure_logging

log = logging.getLogger("pokearena")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    # Los secretos ya vienen del proveedor elegido (SECRETS_BACKEND); en producción no se
    # arranca con valores de desarrollo.
    settings.ensure_safe_for_production()
    configure_logging(
        level=settings.log_level,
        output=settings.log_output,
        fmt=settings.log_format,
        log_dir=settings.log_dir,
        retention_days=settings.log_retention_days,
    )
    app = FastAPI(
        title="PokéArena API",
        version="0.4.0",
        description=(
            "Sprint 4: manejo de errores con logging, secretos en Azure Key Vault y caché de "
            "Buscar partida. Contrato en api/openapi.yaml."
        ),
    )
    # Raíz de composición: Identidad expone el puerto PlayerOnboarding y Colección lo
    # implementa (colección inicial, US 123). Así ningún módulo importa al otro al revés.
    setattr(app.state, ONBOARDING_FACTORY, onboarding_factory)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Location", "X-Correlation-Id", "Idempotent-Replayed"],
    )
    http.install(app)
    app.include_router(auth_router)
    app.include_router(me_router)
    app.include_router(collection_router)
    app.include_router(decks_router)
    app.include_router(matchmaking_router)  # antes de /matches/{match_id}
    app.include_router(matches_router)
    app.include_router(catalog_router)
    app.include_router(images_router)
    # RNF-SEG-10: el mecanismo de usuarios de prueba no existe en producción.
    if not settings.is_production:
        app.include_router(dev_router)

    log.info(
        "API lista (ambiente %s, logs en %s, secretos desde %s: %s)",
        settings.app_env,
        settings.log_output,
        settings.secrets_backend,
        settings.secret_sources,
        extra={"app_env": settings.app_env},
    )

    @app.get("/health", tags=["Operación"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
