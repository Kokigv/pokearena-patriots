"""Semillas de partida del servidor (adaptador del puerto ``SeedSource``)."""

import secrets


class SystemSeedSource:
    """Usa el generador criptográfico del sistema: el cliente no puede predecir ni influir en
    las ubicaciones ni en el orden de los mazos. La semilla se guarda con la partida."""

    def next_seed(self) -> int:
        return secrets.randbits(63)
