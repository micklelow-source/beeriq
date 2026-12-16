"""Tap-list / beer source abstraction.

Every place Beer-IQ learns about beers is a *source* that returns
:class:`SourceResult` objects. A result says what the source saw, not what
Beer-IQ concludes: the verification rules in
:mod:`app.services.tap_verification` decide whether anything is on tap.

* Official brewery websites are implemented in
  :mod:`app.services.official_tap_source`.
* BeerMenus, TapHunter and Live Tap Lists (current location menus) and Untappd /
  API.SH (discovery and supporting evidence only) plug in by implementing
  :class:`TapListSource`. None ship enabled yet: each needs credentials or a
  usage agreement with the provider, so :func:`build_third_party_sources`
  returns only what is configured.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.models.brewery import Brewery
from app.models.tap_list import BreweryLocation, SourceType
from app.schemas.extraction import BeerExtraction


class ResultStatus(enum.StrEnum):
    OK = "ok"  # source answered and returned a list (possibly a catalog)
    FAILED = "failed"  # source exists but could not be read this time
    NO_LIST = "no_list"  # source answered but publishes no list for this location
    NO_SOURCE = "no_source"  # nothing to check (e.g. no website on file)


@dataclass(slots=True)
class SourceResult:
    """What one source reported for one location."""

    source_type: SourceType
    status: ResultStatus
    source_url: str | None = None
    beers: list[BeerExtraction] = field(default_factory=list)
    # True for a menu of what is pouring now; False for a general beer
    # catalog / beer page, which only ever feeds the discovered catalog.
    is_current_list: bool = False
    # When a third-party menu says it was last updated, if it says.
    listed_at: datetime | None = None
    error: str | None = None


class TapListSource(Protocol):
    """A pluggable beer source (BeerMenus, TapHunter, Untappd, …)."""

    source_type: SourceType

    async def fetch(self, brewery: Brewery, location: BreweryLocation) -> list[SourceResult]: ...


def build_third_party_sources() -> list[TapListSource]:
    """Return the third-party sources that are configured for this deployment.

    Empty until an adapter with credentials is added; the verification rules
    already handle third-party and discovery-only results.
    """

    return []
