"""Manejo de secretos (Sprint 4): variables de entorno, archivos y Azure Key Vault."""

from pathlib import Path
from typing import Any

import pytest
from azure.core.exceptions import ResourceNotFoundError, ServiceRequestError

from pokearena.main import create_app
from pokearena.shared import secrets as secrets_module
from pokearena.shared.config import (
    DEV_JWT_SECRET,
    InsecureConfiguration,
    Settings,
)
from pokearena.shared.secrets import (
    AzureKeyVaultSecretProvider,
    ChainSecretProvider,
    EnvSecretProvider,
    FileSecretProvider,
    SecretsError,
    build_secret_provider,
    env_name,
    load_secrets,
)

PROD_JWT = "llave-de-produccion-con-mas-de-32-bytes-0123456789"
PROD_DB = "postgresql+psycopg://app:clave-segura@pokearena.postgres.database.azure.com/pokearena"


class FakeSecret:
    def __init__(self, value: str) -> None:
        self.value = value


class FakeKeyVault:
    """Doble de ``azure.keyvault.secrets.SecretClient``."""

    def __init__(self, secrets: dict[str, str], fail: bool = False) -> None:
        self.secrets = secrets
        self.fail = fail
        self.requested: list[str] = []

    def get_secret(self, name: str) -> FakeSecret:
        self.requested.append(name)
        if self.fail:
            raise ServiceRequestError("sin conexión con la bóveda")
        if name not in self.secrets:
            raise ResourceNotFoundError(f"{name} no existe")
        return FakeSecret(self.secrets[name])


def _vault(secrets: dict[str, str], fail: bool = False) -> AzureKeyVaultSecretProvider:
    return AzureKeyVaultSecretProvider(
        "https://pokearena-kv.vault.azure.net/", FakeKeyVault(secrets, fail)
    )


# ---------------------------------------------------------------- Proveedores


def test_env_names_follow_the_secret_names() -> None:
    assert env_name("database-url") == "DATABASE_URL"
    provider = EnvSecretProvider({"JWT_SECRET": "x" * 40, "REDIS_URL": ""})
    assert provider.get("jwt-secret") == "x" * 40
    assert provider.get("redis-url") is None  # vacío equivale a no definido


def test_file_provider_reads_one_file_per_secret(tmp_path: Path) -> None:
    (tmp_path / "jwt-secret").write_text(PROD_JWT + "\n")
    provider = FileSecretProvider(str(tmp_path))
    assert provider.get("jwt-secret") == PROD_JWT
    assert provider.get("database-url") is None


def test_key_vault_provider_reads_and_reports_missing_secrets() -> None:
    provider = _vault({"jwt-secret": PROD_JWT})
    assert provider.get("jwt-secret") == PROD_JWT
    assert provider.get("database-url") is None


def test_key_vault_unreachable_stops_startup() -> None:
    with pytest.raises(SecretsError, match="pokearena-kv"):
        _vault({}, fail=True).get("jwt-secret")


def test_key_vault_requires_url_and_valid_names() -> None:
    with pytest.raises(SecretsError, match="KEY_VAULT_URL"):
        AzureKeyVaultSecretProvider("", FakeKeyVault({}))
    with pytest.raises(SecretsError, match="no válido"):
        _vault({}).get("jwt_secret")


def test_chain_uses_the_first_provider_that_has_the_secret() -> None:
    chain = ChainSecretProvider(
        _vault({"jwt-secret": PROD_JWT}),
        EnvSecretProvider({"JWT_SECRET": "de-entorno", "REDIS_URL": "redis://cache:6379/0"}),
    )
    assert chain.get_with_source("jwt-secret") == (PROD_JWT, "azure-keyvault")
    assert chain.get_with_source("redis-url") == ("redis://cache:6379/0", "env")
    assert chain.get_with_source("s3-secret-key") == (None, None)


def test_build_provider_by_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert build_secret_provider({}).name == "env"
    file_chain = build_secret_provider({"SECRETS_BACKEND": "file", "SECRETS_DIR": str(tmp_path)})
    assert file_chain.name == "file+env"

    created: list[str] = []

    def fake_client(vault_url: str) -> Any:
        created.append(vault_url)
        return FakeKeyVault({})

    monkeypatch.setattr(
        secrets_module.AzureKeyVaultSecretProvider, "_default_client", staticmethod(fake_client)
    )
    vault_chain = build_secret_provider(
        {"SECRETS_BACKEND": "azure-keyvault", "KEY_VAULT_URL": "https://kv.vault.azure.net/"}
    )
    assert vault_chain.name == "azure-keyvault+env"
    assert created == ["https://kv.vault.azure.net/"]

    with pytest.raises(SecretsError, match="SECRETS_BACKEND"):
        build_secret_provider({"SECRETS_BACKEND": "vault-de-otro"})


# ---------------------------------------------------------------- Configuración


def test_settings_take_secrets_from_key_vault() -> None:
    vault = _vault({"database-url": PROD_DB, "jwt-secret": PROD_JWT})
    env = {"APP_ENV": "production", "SECRETS_BACKEND": "azure-keyvault"}
    settings = Settings.from_env(env, ChainSecretProvider(vault, EnvSecretProvider(env)))
    assert settings.database_url == PROD_DB
    assert settings.jwt_secret == PROD_JWT
    assert settings.secrets_backend == "azure-keyvault"
    assert settings.secret_sources == "database-url (azure-keyvault), jwt-secret (azure-keyvault)"
    settings.ensure_safe_for_production()


def test_file_secrets_win_over_environment(tmp_path: Path) -> None:
    (tmp_path / "jwt-secret").write_text(PROD_JWT)
    env = {"SECRETS_BACKEND": "file", "SECRETS_DIR": str(tmp_path), "JWT_SECRET": "otra"}
    settings = Settings.from_env(env)
    assert settings.jwt_secret == PROD_JWT
    assert "jwt-secret (file)" in settings.secret_sources


def test_secrets_never_appear_in_repr_or_in_the_description() -> None:
    env = {"JWT_SECRET": PROD_JWT, "DATABASE_URL": PROD_DB, "S3_SECRET_KEY": "s3-clave"}
    settings = Settings.from_env(env)
    text = repr(settings) + settings.secret_sources
    for value in (PROD_JWT, PROD_DB, "clave-segura", "s3-clave"):
        assert value not in text
    assert load_secrets(build_secret_provider(env)).describe() == (
        "database-url (env), jwt-secret (env), s3-secret-key (env)"
    )


@pytest.mark.parametrize(
    ("overrides", "problem"),
    [
        ({"jwt_secret": DEV_JWT_SECRET}, "jwt-secret"),
        ({"jwt_secret": "corta"}, "jwt-secret"),
        ({"database_url": Settings.database_url}, "database-url"),
        ({"storage_backend": "s3"}, "s3-access-key"),
    ],
)
def test_production_refuses_development_secrets(overrides: dict[str, str], problem: str) -> None:
    values = {"app_env": "production", "jwt_secret": PROD_JWT, "database_url": PROD_DB}
    settings = Settings(**{**values, **overrides})  # type: ignore[arg-type]
    with pytest.raises(InsecureConfiguration, match=problem):
        settings.ensure_safe_for_production()


def test_development_accepts_default_secrets() -> None:
    Settings().ensure_safe_for_production()


def test_app_does_not_start_in_production_with_development_secrets() -> None:
    with pytest.raises(InsecureConfiguration):
        create_app(Settings(app_env="production"))
