"""Read queries for the on-tap list, the beer catalog, and availability history."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.brewery import Brewery
from app.models.tap_list import (
    ON_TAP_STATUSES,
    BeerAvailabilityHistory,
    BreweryLocation,
    DiscoveredBeer,
    TapListEntry,
)


@dataclass(slots=True)
class BeerFilters:
    brewery_id: uuid.UUID | None = None
    state: str | None = None
    location_id: uuid.UUID | None = None
    style: str | None = None
    abv_min: float | None = None
    abv_max: float | None = None
    status: str | None = None
    confirmation: str | None = None
    q: str | None = None


def _beer_filters(stmt: Select[Any], f: BeerFilters) -> Select[Any]:
    if f.brewery_id:
        stmt = stmt.where(DiscoveredBeer.brewery_id == f.brewery_id)
    if f.style:
        stmt = stmt.where(func.lower(DiscoveredBeer.style).contains(f.style.lower()))
    if f.abv_min is not None:
        stmt = stmt.where(DiscoveredBeer.abv >= f.abv_min)
    if f.abv_max is not None:
        stmt = stmt.where(DiscoveredBeer.abv <= f.abv_max)
    if f.q:
        stmt = stmt.where(func.lower(DiscoveredBeer.name).contains(f.q.lower()))
    return stmt


class TapListRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def on_tap(
        self, f: BeerFilters, *, limit: int, offset: int
    ) -> tuple[list[tuple[TapListEntry, DiscoveredBeer, Brewery, BreweryLocation]], int]:
        """Current entries only, and only for beers in an on-tap status."""

        stmt: Any = (
            select(TapListEntry, DiscoveredBeer, Brewery, BreweryLocation)
            .join(DiscoveredBeer, DiscoveredBeer.id == TapListEntry.beer_id)
            .join(Brewery, Brewery.id == TapListEntry.brewery_id)
            .join(BreweryLocation, BreweryLocation.id == TapListEntry.location_id)
            .where(
                TapListEntry.removed_at.is_(None),
                DiscoveredBeer.availability_status.in_([s.value for s in ON_TAP_STATUSES]),
            )
        )
        stmt = _beer_filters(stmt, f)
        if f.state:
            stmt = stmt.where(BreweryLocation.state == f.state.upper())
        if f.location_id:
            stmt = stmt.where(TapListEntry.location_id == f.location_id)
        if f.confirmation:
            stmt = stmt.where(TapListEntry.confirmation == f.confirmation)
        if f.status:
            stmt = stmt.where(DiscoveredBeer.availability_status == f.status)

        total = int(
            await self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        )
        rows = (
            await self.session.execute(
                stmt.order_by(
                    TapListEntry.last_verified_at.desc(), Brewery.name, DiscoveredBeer.name
                )
                .limit(limit)
                .offset(offset)
            )
        ).all()
        return [tuple(r) for r in rows], total

    async def catalog(
        self, f: BeerFilters, *, limit: int, offset: int
    ) -> tuple[list[tuple[DiscoveredBeer, Brewery]], int]:
        stmt: Any = select(DiscoveredBeer, Brewery).join(
            Brewery, Brewery.id == DiscoveredBeer.brewery_id
        )
        stmt = _beer_filters(stmt, f)
        if f.state:
            stmt = stmt.where(Brewery.state == f.state.upper())
        if f.status:
            stmt = stmt.where(DiscoveredBeer.availability_status == f.status)
        if f.location_id:
            stmt = stmt.where(
                select(TapListEntry.id)
                .where(
                    TapListEntry.beer_id == DiscoveredBeer.id,
                    TapListEntry.location_id == f.location_id,
                )
                .exists()
            )
        total = int(
            await self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        )
        rows = (
            await self.session.execute(
                stmt.order_by(Brewery.name, DiscoveredBeer.name).limit(limit).offset(offset)
            )
        ).all()
        return [tuple(r) for r in rows], total

    async def locations_for_brewery(self, brewery_id: uuid.UUID) -> list[BreweryLocation]:
        return list(
            await self.session.scalars(
                select(BreweryLocation)
                .where(BreweryLocation.brewery_id == brewery_id)
                .order_by(BreweryLocation.is_primary.desc(), BreweryLocation.city)
            )
        )

    async def history(
        self, beer_id: uuid.UUID
    ) -> list[tuple[BeerAvailabilityHistory, BreweryLocation | None]]:
        rows = await self.session.execute(
            select(BeerAvailabilityHistory, BreweryLocation)
            .outerjoin(BreweryLocation, BreweryLocation.id == BeerAvailabilityHistory.location_id)
            .where(BeerAvailabilityHistory.beer_id == beer_id)
            .order_by(
                BeerAvailabilityHistory.changed_at.desc(),
                BeerAvailabilityHistory.previous_status.is_(None).asc(),
            )
        )
        return [(h, loc) for h, loc in rows.all()]
