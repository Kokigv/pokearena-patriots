"""Manejo de secretos (Sprint 4): de dónde salen los datos sensibles de la configuración.

Los secretos (cadena de conexión de PostgreSQL, URL de Redis con contraseña, llave para firmar
los JWT y llaves del almacenamiento de imágenes) **nunca** se escriben en el código ni en la
imagen de Docker. ``SECRETS_BACKEND`` elige el proveedor (patrón estrategia):

- ``env`` (desarrollo y CI): variables de entorno (``DATABASE_URL``, ``JWT_SECRET``, ...).
- ``file``: un archivo por secreto en ``SECRETS_DIR`` (``/run/secrets`` por defecto). Es como
  Docker Swarm/Compose y Azure Container Apps montan secretos como volumen.
- ``azure-keyvault`` (producción en Azure): **Azure Key Vault**. La API se autentica con la
  *identidad administrada* del Container App (``DefaultAzureCredential``), así que no hay
  ninguna contraseña para llegar al Key Vault. ``KEY_VAULT_URL`` indica la bóveda.

Los nombres de los secretos usan guiones porque Key Vault no acepta ``_``: ``database-url``,
``redis-url``, ``jwt-secret``, ``s3-access-key`` y ``s3-secret-key``. En ``env`` se buscan como
``DATABASE_URL``, etc. Si un secreto no está en el proveedor elegido se usa el de las variables
de entorno o, fuera de producción, el valor por defecto de desarrollo.

Los valores se leen una sola vez al arrancar y nunca se escriben en los logs: solo se registra
de qué proveedor salió cada secreto (``LoadedSecrets.describe``).
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

BACKENDS = ("env", "file", "azure-keyvault")
# Campo de ``Settings`` -> nombre del secreto (válido en Key Vault: letras, números y guiones).
SECRET_NAMES: dict[str, str] = {
    "database_url": "database-url",
    "redis_url": "redis-url",
    "jwt_secret": "jwt-secret",
    "s3_access_key": "s3-access-key",
    "s3_secret_key": "s3-secret-key",
}
_VALID_NAME = re.compile(r"^[0-9A-Za-z-]{1,127}$")


class SecretsError(RuntimeError):
    """No se pudieron leer los secretos: la aplicación no debe arrancar a medias."""


def env_name(secret_name: str) -> str:
    """``database-url`` -> ``DATABASE_URL``."""
    return secret_name.replace("-", "_").upper()


class SecretProvider(Protocol):
    name: str

    def get(self, secret_name: str) -> str | None:
        """El valor del secreto o ``None`` si este proveedor no lo tiene."""
        ...


class EnvSecretProvider:
    name = "env"

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self._environ = os.environ if environ is None else environ

    def get(self, secret_name: str) -> str | None:
        return self._environ.get(env_name(secret_name)) or None


class FileSecretProvider:
    """Un archivo por secreto (``/run/secrets/jwt-secret``). Se ignora el salto de línea final."""

    name = "file"

    def __init__(self, directory: str) -> None:
        self._directory = Path(directory)

    def get(self, secret_name: str) -> str | None:
        path = self._directory / secret_name
        try:
            value = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise SecretsError(f"No se pudo leer el secreto {secret_name} en {path}") from exc
        return value or None


class AzureKeyVaultSecretProvider:
    """Secretos en Azure Key Vault, leídos con la identidad administrada del Container App.

    ``client`` permite inyectar un ``SecretClient`` (o un doble en las pruebas). Si no se da, se
    crea con ``DefaultAzureCredential``: en Azure usa la identidad administrada y en una
    máquina de desarrollo, la sesión de ``az login``.
    """

    name = "azure-keyvault"

    def __init__(self, vault_url: str, client: Any | None = None) -> None:
        if not vault_url:
            raise SecretsError("SECRETS_BACKEND=azure-keyvault requiere KEY_VAULT_URL")
        self._vault_url = vault_url
        self._client = client if client is not None else self._default_client(vault_url)

    @staticmethod
    def _default_client(vault_url: str) -> Any:
        # Importación diferida: solo la imagen que corre en Azure necesita el SDK.
        from azure.identity import DefaultAzureCredential
        from azure.keyvault.secrets import SecretClient

        return SecretClient(vault_url=vault_url, credential=DefaultAzureCredential())

    def get(self, secret_name: str) -> str | None:
        from azure.core.exceptions import AzureError, ResourceNotFoundError

        if not _VALID_NAME.match(secret_name):
            raise SecretsError(f"Nombre de secreto no válido para Key Vault: {secret_name}")
        try:
            return self._client.get_secret(secret_name).value or None
        except ResourceNotFoundError:
            return None
        except AzureError as exc:
            raise SecretsError(
                f"No se pudo leer el secreto {secret_name} de {self._vault_url}"
            ) from exc


class ChainSecretProvider:
    """Busca en cada proveedor en orden y devuelve el primer valor encontrado."""

    def __init__(self, *providers: SecretProvider) -> None:
        self._providers = providers
        self.name = "+".join(p.name for p in providers)

    def get_with_source(self, secret_name: str) -> tuple[str | None, str | None]:
        for provider in self._providers:
            value = provider.get(secret_name)
            if value is not None:
                return value, provider.name
        return None, None

    def get(self, secret_name: str) -> str | None:
        return self.get_with_source(secret_name)[0]


def build_secret_provider(environ: Mapping[str, str] | None = None) -> ChainSecretProvider:
    """Proveedor según ``SECRETS_BACKEND``, con las variables de entorno como respaldo."""
    env = os.environ if environ is None else environ
    backend = env.get("SECRETS_BACKEND", "env").lower()
    fallback = EnvSecretProvider(env)
    if backend == "env":
        return ChainSecretProvider(fallback)
    if backend == "file":
        return ChainSecretProvider(
            FileSecretProvider(env.get("SECRETS_DIR", "/run/secrets")), fallback
        )
    if backend == "azure-keyvault":
        return ChainSecretProvider(
            AzureKeyVaultSecretProvider(env.get("KEY_VAULT_URL", "")), fallback
        )
    raise SecretsError(f"SECRETS_BACKEND debe ser uno de {BACKENDS}, no {backend!r}")


@dataclass(frozen=True)
class LoadedSecrets:
    values: dict[str, str]  # campo de Settings -> valor
    sources: dict[str, str]  # nombre del secreto -> proveedor del que salió (sin el valor)

    def describe(self) -> str:
        """Texto seguro para los logs: qué secreto vino de dónde, nunca su valor."""
        return ", ".join(f"{n} ({s})" for n, s in self.sources.items()) or "ninguno"


def load_secrets(provider: ChainSecretProvider) -> LoadedSecrets:
    """Lee los secretos conocidos (``SECRET_NAMES``) del proveedor."""
    values: dict[str, str] = {}
    sources: dict[str, str] = {}
    for field_name, secret_name in SECRET_NAMES.items():
        value, source = provider.get_with_source(secret_name)
        if value is not None and source is not None:
            values[field_name] = value
            sources[secret_name] = source
    return LoadedSecrets(values, sources)
