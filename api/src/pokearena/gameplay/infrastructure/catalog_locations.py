"""Adaptador del puerto ``LocationReader`` sobre la fachada pública del Catálogo."""

from pokearena.catalog.application.facade import CatalogFacade
from pokearena.gameplay.domain.match import MatchLocation


class CatalogLocationReader:
    def __init__(self, catalog: CatalogFacade) -> None:
        self._catalog = catalog

    def match_locations(self) -> list[MatchLocation]:
        return [MatchLocation(v.id, v.card_limit) for v in self._catalog.match_locations()]
