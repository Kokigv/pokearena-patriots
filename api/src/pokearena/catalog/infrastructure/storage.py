"""Adaptadores de almacenamiento de imágenes: disco local o S3 (MinIO / compatible).

Las fallas del disco o del servicio se traducen a ``StorageUnavailable`` (Sprint 4), así los
casos de uso responden 503 con un mensaje claro en lugar de un 500 genérico.
"""

import mimetypes
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from pokearena.catalog.application.ports import StorageUnavailable
from pokearena.shared.errors import NotFound


class LocalImageStorage:
    def __init__(self, root: str) -> None:
        self._root = Path(root).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root):
            raise NotFound("Imagen no encontrada.")
        return path

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        except OSError as exc:
            raise StorageUnavailable(f"No se pudo escribir {key}") from exc

    def get(self, key: str) -> tuple[bytes, str]:
        path = self._path(key)
        if not path.is_file():
            raise NotFound("Imagen no encontrada.")
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        try:
            return path.read_bytes(), content_type
        except OSError as exc:
            raise StorageUnavailable(f"No se pudo leer {key}") from exc

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageUnavailable(f"No se pudo borrar {key}") from exc


class S3ImageStorage:
    def __init__(self, client: Any, bucket: str) -> None:
        self._s3 = client
        self._bucket = bucket

    def put(self, key: str, data: bytes, content_type: str) -> None:
        try:
            self._s3.put_object(Bucket=self._bucket, Key=key, Body=data, ContentType=content_type)
        except (BotoCoreError, ClientError) as exc:
            raise StorageUnavailable(f"No se pudo subir {key}") from exc

    def get(self, key: str) -> tuple[bytes, str]:
        try:
            obj = self._s3.get_object(Bucket=self._bucket, Key=key)
            return obj["Body"].read(), obj.get("ContentType", "application/octet-stream")
        except self._s3.exceptions.NoSuchKey as exc:
            raise NotFound("Imagen no encontrada.") from exc
        except (BotoCoreError, ClientError) as exc:
            raise StorageUnavailable(f"No se pudo descargar {key}") from exc

    def delete(self, key: str) -> None:
        try:
            self._s3.delete_object(Bucket=self._bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            raise StorageUnavailable(f"No se pudo borrar {key}") from exc
