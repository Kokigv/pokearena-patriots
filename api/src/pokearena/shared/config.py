"""Configuración de la aplicación.

Los valores comunes salen de variables de entorno. Los **secretos** (base de datos, Redis,
llave de los JWT y llaves del almacenamiento) salen del proveedor de secretos elegido con
``SECRETS_BACKEND``: variables de entorno, archivos o Azure Key Vault (``shared/secrets.py``).
Los campos secretos no aparecen en ``repr(settings)``, así no terminan en un log por error.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache

from pokearena.shared.secrets import ChainSecretProvider, build_secret_provider, load_secrets

DEV_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/pokearena"
DEV_JWT_SECRET = "dev-secret-change-me-at-least-32-bytes!!"
MIN_JWT_SECRET_BYTES = 32


class InsecureConfiguration(RuntimeError):
    """En producción falta un secreto o se está usando un valor de desarrollo."""


def _csv(value: str) -> frozenset[str]:
    return frozenset(item.strip() for item in value.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    app_env: str = "development"
    database_url: str = field(default=DEV_DATABASE_URL, repr=False)
    redis_url: str = field(default="redis://localhost:6379/0", repr=False)
    jwt_secret: str = field(default=DEV_JWT_SECRET, repr=False)
    jwt_issuer: str = "pokearena"
    access_token_minutes: int = 15
    admin_subjects: frozenset[str] = field(default_factory=frozenset)
    storage_backend: str = "local"  # "local" o "s3"
    storage_local_path: str = "./data/images"
    s3_endpoint_url: str | None = None
    s3_bucket: str = "pokearena-images"
    s3_access_key: str | None = field(default=None, repr=False)
    s3_secret_key: str | None = field(default=None, repr=False)
    idempotency_ttl_seconds: int = 86_400
    cors_origins: tuple[str, ...] = ("http://localhost:5173",)
    google_client_id: str | None = None
    google_jwks_url: str | None = None
    catalog_cache_seconds: int = 30
    # Caché de Buscar partida (Sprint 4): ubicaciones de partida en Redis.
    match_locations_cache_seconds: int = 60
    search_status_cache_seconds: int = 300  # estado final de las búsquedas
    # Logging (Sprint 4): consola o archivos en un directorio dedicado (shared/logging_config).
    log_level: str = "INFO"
    log_output: str = "console"  # "console" o "file"
    log_format: str | None = None  # "text" o "json"; en archivos, json por defecto
    log_dir: str = "./logs"
    log_retention_days: int = 14
    # Manejo de secretos (Sprint 4): de dónde salió cada secreto, sin su valor.
    secrets_backend: str = "env"
    secret_sources: str = "ninguno"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        secrets: ChainSecretProvider | None = None,
    ) -> "Settings":
        env = os.environ if environ is None else environ
        loaded = load_secrets(secrets or build_secret_provider(env))
        secret = loaded.values
        return cls(
            app_env=env.get("APP_ENV", cls.app_env),
            database_url=secret.get("database_url", DEV_DATABASE_URL),
            redis_url=secret.get("redis_url", "redis://localhost:6379/0"),
            jwt_secret=secret.get("jwt_secret", DEV_JWT_SECRET),
            access_token_minutes=int(env.get("ACCESS_TOKEN_MINUTES", cls.access_token_minutes)),
            admin_subjects=_csv(env.get("ADMIN_SUBJECTS", "")),
            storage_backend=env.get("STORAGE_BACKEND", cls.storage_backend),
            storage_local_path=env.get("STORAGE_LOCAL_PATH", cls.storage_local_path),
            s3_endpoint_url=env.get("S3_ENDPOINT_URL") or None,
            s3_bucket=env.get("S3_BUCKET", cls.s3_bucket),
            s3_access_key=secret.get("s3_access_key"),
            s3_secret_key=secret.get("s3_secret_key"),
            cors_origins=tuple(_csv(env.get("CORS_ORIGINS", "http://localhost:5173"))),
            google_client_id=env.get("GOOGLE_CLIENT_ID") or None,
            google_jwks_url=env.get("GOOGLE_JWKS_URL") or None,
            catalog_cache_seconds=int(env.get("CATALOG_CACHE_SECONDS", cls.catalog_cache_seconds)),
            match_locations_cache_seconds=int(
                env.get("MATCH_LOCATIONS_CACHE_SECONDS", cls.match_locations_cache_seconds)
            ),
            search_status_cache_seconds=int(
                env.get("SEARCH_STATUS_CACHE_SECONDS", cls.search_status_cache_seconds)
            ),
            log_level=env.get("LOG_LEVEL", cls.log_level),
            log_output=env.get("LOG_OUTPUT", cls.log_output),
            log_format=env.get("LOG_FORMAT") or None,
            log_dir=env.get("LOG_DIR", cls.log_dir),
            log_retention_days=int(env.get("LOG_RETENTION_DAYS", cls.log_retention_days)),
            secrets_backend=env.get("SECRETS_BACKEND", cls.secrets_backend).lower(),
            secret_sources=loaded.describe(),
        )

    def ensure_safe_for_production(self) -> None:
        """En producción no se arranca con secretos de desarrollo (falla rápido y claro)."""
        if not self.is_production:
            return
        problems = []
        if self.jwt_secret == DEV_JWT_SECRET or len(self.jwt_secret) < MIN_JWT_SECRET_BYTES:
            problems.append(
                f"jwt-secret debe ser propio y de al menos {MIN_JWT_SECRET_BYTES} bytes"
            )
        if self.database_url == DEV_DATABASE_URL:
            problems.append("falta el secreto database-url")
        if self.storage_backend == "s3" and not (self.s3_access_key and self.s3_secret_key):
            problems.append("faltan los secretos s3-access-key y s3-secret-key")
        if problems:
            raise InsecureConfiguration(
                "Configuración insegura para producción: " + "; ".join(problems)
            )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
