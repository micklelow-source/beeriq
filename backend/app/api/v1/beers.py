"""Currently On Tap, Discovered Beer Catalog, and weekly report endpoints.

``/on-tap`` returns only beers on a latest verified list (official or validated
third-party, flagged separately). ``/beers`` is the full discovered catalog and
makes no claim about current availability.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep
from app.models.brewery import Brewery
from app.models.tap_list import (
    AvailabilityStatus,
    BreweryLocation,
    ConfirmationLevel,
    DiscoveredBeer,
    TapListEntry,
)
from app.repositories.tap_list import BeerFilters, TapListRepository
from app.schemas.tap_list import (
    AvailabilityEvent,
    BeerFields,
    BreweryRef,
    BreweryTapList,
    CatalogItem,
    CatalogPage,
    LocationRef,
    LocationTapList,
    OnTapItem,
    OnTapPage,
    WeeklyReport,
)
from app.services.brewery import BreweryService
from app.services.tap_report import latest_sync_run, weekly_report
from app.services.tap_verification import is_stale

router = APIRouter(tags=["beers"])


def _beer(b: DiscoveredBeer) -> BeerFields:
    return BeerFields(
        id=b.id, name=b.name, style=b.style, abv=b.abv, ibu=b.ibu,
        description=b.description, seasonal=b.seasonal, limited=b.limited,
    )


def _brewery(b: Brewery) -> BreweryRef:
    return BreweryRef(id=b.id, name=b.name, slug=b.slug, state=b.state)


def _location(loc: BreweryLocation) -> LocationRef:
    return LocationRef(id=loc.id, name=loc.name, city=loc.city, state=loc.state)


def _on_tap_item(
    e: TapListEntry, beer: DiscoveredBeer, brewery: Brewery, loc: BreweryLocation, now: datetime
) -> OnTapItem:
    return OnTapItem(
        entry_id=e.id,
        beer=_beer(beer),
        brewery=_brewery(brewery),
        location=_location(loc),
        confirmation=e.confirmation,
        availability_status=beer.availability_status,
        source_type=e.source_type,
        source_url=e.source_url,
        first_listed_at=e.first_listed_at,
        last_verified_at=e.last_verified_at,
        list_status=loc.tap_list_status,
        list_stale=is_stale(loc, now),
    )


@router.get("/on-tap", response_model=OnTapPage, summary="Currently on tap (verified only)")
async def list_on_tap(
    session: AsyncSession = SessionDep,
    brewery_id: uuid.UUID | None = None,
    state: str | None = Query(default=None, min_length=2, max_length=2),
    location_id: uuid.UUID | None = None,
    style: str | None = None,
    abv_min: float | None = Query(default=None, ge=0),
    abv_max: float | None = Query(default=None, ge=0),
    confirmation: ConfirmationLevel | None = None,
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> OnTapPage:
    filters = BeerFilters(
        brewery_id=brewery_id, state=state, location_id=location_id, style=style,
        abv_min=abv_min, abv_max=abv_max,
        confirmation=confirmation.value if confirmation else None, q=q,
    )
    rows, total = await TapListRepository(session).on_tap(filters, limit=limit, offset=offset)
    now = datetime.now(UTC)
    return OnTapPage(
        items=[_on_tap_item(*row, now) for row in rows], total=total, limit=limit, offset=offset
    )


@router.get("/beers", response_model=CatalogPage, summary="Discovered beer catalog")
async def list_catalog(
    session: AsyncSession = SessionDep,
    brewery_id: uuid.UUID | None = None,
    state: str | None = Query(default=None, min_length=2, max_length=2),
    location_id: uuid.UUID | None = None,
    style: str | None = None,
    abv_min: float | None = Query(default=None, ge=0),
    abv_max: float | None = Query(default=None, ge=0),
    status: AvailabilityStatus | None = None,
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> CatalogPage:
    filters = BeerFilters(
        brewery_id=brewery_id, state=state, location_id=location_id, style=style,
        abv_min=abv_min, abv_max=abv_max, status=status.value if status else None, q=q,
    )
    rows, total = await TapListRepository(session).catalog(filters, limit=limit, offset=offset)
    return CatalogPage(
        items=[
            CatalogItem(
                beer=_beer(beer),
                brewery=_brewery(brewery),
                availability_status=beer.availability_status,
                discovery_source=beer.discovery_source,
                source_url=beer.source_url,
                first_discovered_at=beer.first_discovered_at,
                last_seen_at=beer.last_seen_at,
                last_verified_at=beer.last_verified_at,
            )
            for beer, brewery in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/beers/{beer_id}/history",
    response_model=list[AvailabilityEvent],
    summary="Availability history of a catalog beer",
)
async def beer_history(
    beer_id: uuid.UUID, session: AsyncSession = SessionDep
) -> list[AvailabilityEvent]:
    return [
        AvailabilityEvent(
            status=h.status,
            previous_status=h.previous_status,
            changed_at=h.changed_at,
            source_type=h.source_type,
            source_url=h.source_url,
            location=_location(loc) if loc else None,
        )
        for h, loc in await TapListRepository(session).history(beer_id)
    ]


@router.get(
    "/breweries/{brewery_id}/tap-list",
    response_model=BreweryTapList,
    summary="A brewery's verified tap list per location, with verification state",
)
async def brewery_tap_list(
    brewery_id: uuid.UUID, session: AsyncSession = SessionDep
) -> BreweryTapList:
    brewery = await BreweryService(session).get(brewery_id)  # 404 if unknown
    repo = TapListRepository(session)
    now = datetime.now(UTC)
    locations = []
    for loc in await repo.locations_for_brewery(brewery_id):
        rows, _ = await repo.on_tap(BeerFilters(location_id=loc.id), limit=500, offset=0)
        locations.append(
            LocationTapList(
                location=_location(loc),
                status=loc.tap_list_status,
                last_verified_at=loc.tap_list_last_verified_at,
                last_attempt_at=loc.tap_list_last_attempt_at,
                stale=is_stale(loc, now),
                source_url=loc.tap_list_source_url,
                source_type=loc.tap_list_source_type,
                entries=[_on_tap_item(*row, now) for row in rows],
            )
        )
    return BreweryTapList(brewery_id=brewery.id, locations=locations)


@router.get("/reports/weekly", response_model=WeeklyReport, summary="Weekly sync metrics")
async def get_weekly_report(session: AsyncSession = SessionDep) -> WeeklyReport:
    run = await latest_sync_run(session, "tap_verification")
    report = await weekly_report(session)
    return WeeklyReport(
        **report,
        last_sync_started_at=run.started_at if run else None,
        last_sync_finished_at=run.finished_at if run else None,
        last_sync_status=run.status if run else None,
        last_sync_stats={k: v for k, v in run.stats.items() if k != "report"} if run else None,
    )
