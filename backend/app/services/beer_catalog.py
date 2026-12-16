"""Discovered beer catalog (requirements §1A).

Adds beers to the master catalog from any source and keeps them forever. This
service never changes a beer's *availability* to on tap; only
:mod:`app.services.tap_verification` does that, from a verified current list.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tap_list import (
    AvailabilityStatus,
    BeerAvailabilityHistory,
    BreweryBeer,
    DiscoveredBeer,
    SourceType,
)
from app.schemas.extraction import BeerExtraction

_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_DROPPED = re.compile(r"[.'\u2019]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def normalize_beer_name(name: str) -> str:
    """Case/accent/punctuation-insensitive key used to dedupe beers."""

    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return _NON_ALNUM.sub(" ", _DROPPED.sub("", ascii_name.lower())).strip()


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as UTC so comparisons work."""

    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _clean(value: str | None) -> str | None:
    return value.replace("\x00", "") if value is not None else None


def dedupe_beers(beers: list[BeerExtraction]) -> list[BeerExtraction]:
    seen: dict[str, BeerExtraction] = {}
    for beer in beers:
        # Binary pages (images, PDFs) mis-read as menus yield junk names with
        # control bytes; Postgres also rejects NUL in text columns.
        if not beer.name.strip() or _CONTROL.search(beer.name):
            continue
        key = normalize_beer_name(beer.name)
        if key and key not in seen:
            seen[key] = beer
    return list(seen.values())


class BeerCatalogService:
    """Upserts beers into the discovered catalog without touching availability."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, brewery_id: uuid.UUID, name: str) -> DiscoveredBeer | None:
        return await self.session.scalar(
            select(DiscoveredBeer).where(
                DiscoveredBeer.brewery_id == brewery_id,
                DiscoveredBeer.normalized_name == normalize_beer_name(name),
            )
        )

    async def upsert(
        self,
        brewery_id: uuid.UUID,
        beer: BeerExtraction,
        *,
        source_type: SourceType,
        source_url: str | None,
        seen_at: datetime | None = None,
    ) -> tuple[DiscoveredBeer, bool]:
        """Return ``(catalog beer, created)``.

        Existing beers are reused (never duplicated); missing attributes are
        filled in and ``last_seen_at`` advances, but first-discovery data and
        availability are left alone.
        """

        now = seen_at or datetime.now(UTC)
        existing = await self.get(brewery_id, beer.name)
        if existing is not None:
            existing.last_seen_at = max(as_utc(existing.last_seen_at) or now, now)
            existing.style = existing.style or _clean(beer.style)
            existing.abv = existing.abv if existing.abv is not None else beer.abv
            existing.ibu = existing.ibu if existing.ibu is not None else beer.ibu
            existing.description = existing.description or _clean(beer.description)
            existing.seasonal = existing.seasonal or beer.seasonal
            existing.limited = existing.limited or beer.limited
            await self._link(brewery_id, existing.id, now)
            return existing, False

        record = DiscoveredBeer(
            brewery_id=brewery_id,
            name=beer.name.strip()[:300],
            normalized_name=normalize_beer_name(beer.name)[:300],
            style=_clean(beer.style),
            abv=beer.abv,
            ibu=beer.ibu,
            description=_clean(beer.description),
            seasonal=beer.seasonal,
            limited=beer.limited,
            first_discovered_at=now,
            discovery_source=source_type.value,
            source_url=source_url,
            last_seen_at=now,
            availability_status=AvailabilityStatus.DISCOVERED_ONLY.value,
        )
        self.session.add(record)
        await self.session.flush()
        self.session.add(
            BeerAvailabilityHistory(
                beer_id=record.id,
                brewery_id=brewery_id,
                previous_status=None,
                status=AvailabilityStatus.DISCOVERED_ONLY.value,
                source_type=source_type.value,
                source_url=source_url,
                changed_at=now,
            )
        )
        await self._link(brewery_id, record.id, now)
        return record, True

    async def _link(self, brewery_id: uuid.UUID, beer_id: uuid.UUID, now: datetime) -> None:
        link = await self.session.scalar(
            select(BreweryBeer).where(
                BreweryBeer.brewery_id == brewery_id, BreweryBeer.beer_id == beer_id
            )
        )
        if link is None:
            self.session.add(
                BreweryBeer(
                    brewery_id=brewery_id,
                    beer_id=beer_id,
                    relationship_type="producer",
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
        else:
            link.last_seen_at = now
        await self.session.flush()
