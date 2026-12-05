"""Guardado de la imagen original y generación de la versión pequeña (ADR-002).

Manejo de errores (Sprint 4): si el almacenamiento no responde al guardar o leer la imagen
original, se registra la causa y se responde 503 (``image-storage-unavailable``). Si solo falla
la miniatura, la carta o ubicación se crea igual en estado FAILED y se puede reintentar.
"""

import logging
import uuid

from pokearena.catalog.application.ports import (
    ImageProcessor,
    ImageStorage,
    StorageUnavailable,
    StoredImages,
)
from pokearena.catalog.domain.enums import ImageStatus
from pokearena.catalog.domain.images import ImageInfo, ImageSpec, size_error, validate_image
from pokearena.shared.errors import ServiceUnavailable, ValidationFailed

log = logging.getLogger(__name__)

THUMBNAIL_ATTEMPTS = 3
_CONTENT_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
_EXTENSIONS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}


class ImageStorageUnavailable(ServiceUnavailable):
    def __init__(self) -> None:
        super().__init__(
            "No se pudo guardar o leer la imagen en este momento. No se creó nada; "
            "intente de nuevo en unos minutos.",
            type_="image-storage-unavailable",
        )


class ImageService:
    def __init__(self, processor: ImageProcessor, storage: ImageStorage) -> None:
        self._processor = processor
        self._storage = storage

    def validate(self, data: bytes, spec: ImageSpec) -> ImageInfo:
        too_big = size_error(len(data))
        if too_big:  # se revisa antes de decodificar para no procesar archivos enormes
            raise ValidationFailed([too_big])
        info = self._processor.inspect(data)
        errors = validate_image(info, spec)
        if errors:
            raise ValidationFailed(errors)
        return info

    def store(self, folder: str, data: bytes, info: ImageInfo, spec: ImageSpec) -> StoredImages:
        assert info.format is not None
        base = f"{folder}/{uuid.uuid4().hex}"
        image_key = f"{base}.{_EXTENSIONS[info.format]}"
        try:
            self._storage.put(image_key, data, _CONTENT_TYPES[info.format])
        except StorageUnavailable as exc:
            log.error("No se pudo guardar la imagen original %s", image_key, exc_info=exc)
            raise ImageStorageUnavailable() from exc
        thumb_key = self.make_thumbnail(image_key, data, spec)
        status = ImageStatus.READY if thumb_key else ImageStatus.FAILED
        if status is ImageStatus.FAILED:
            log.warning(
                "La miniatura de %s quedó pendiente (FAILED); se puede reintentar",
                image_key,
                extra={"image_key": image_key},
            )
        return StoredImages(image_key, thumb_key, status)

    def make_thumbnail(self, image_key: str, data: bytes, spec: ImageSpec) -> str | None:
        """Genera la versión pequeña con reintentos. Devuelve None si no se pudo."""
        thumb_key = image_key.rsplit(".", 1)[0] + "_small.webp"
        for attempt in range(1, THUMBNAIL_ATTEMPTS + 1):
            try:
                thumb = self._processor.thumbnail(data, spec.thumb_width, spec.thumb_height)
                self._storage.put(thumb_key, thumb, "image/webp")
                return thumb_key
            except Exception:  # noqa: BLE001 - cualquier falla deja la imagen en FAILED
                log.exception("Falló la miniatura de %s (intento %d)", image_key, attempt)
        return None

    def regenerate(self, image_key: str, spec: ImageSpec) -> str | None:
        try:
            data, _ = self._storage.get(image_key)
        except StorageUnavailable as exc:
            log.error("No se pudo leer la imagen original %s", image_key, exc_info=exc)
            raise ImageStorageUnavailable() from exc
        return self.make_thumbnail(image_key, data, spec)

    def read(self, key: str) -> tuple[bytes, str]:
        """Descarga una imagen guardada (original o miniatura)."""
        try:
            return self._storage.get(key)
        except StorageUnavailable as exc:
            log.error("No se pudo leer la imagen %s", key, exc_info=exc)
            raise ImageStorageUnavailable() from exc

    def discard(self, images: StoredImages) -> None:
        for key in (images.image_key, images.thumb_key):
            if key:
                try:
                    self._storage.delete(key)
                except Exception:  # noqa: BLE001
                    log.warning("No se pudo borrar la imagen huérfana %s", key, exc_info=True)
