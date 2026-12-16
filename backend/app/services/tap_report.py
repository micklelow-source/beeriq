"""Locations bootstrap and weekly reporting (requirements §4, §6).

Catalog metrics and tap-list metrics are computed from different tables and
kept separate, so a newly *discovered* beer is never counted as a newly
*on-tap* beer unless a verified list added it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.brewery import Brewery
from app.models.tap_list import (
    BreweryLocation,
    DiscoveredBeer,
    SyncRun,
    TapListEntry,
    TapListStatus,
)
from app.services.tap_verification import STALE_AFTER


async def ensure_primary_locations(session: AsyncSession) -> int:
    """Create a primary location for every brewery that has none. Returns count."""

    missing = await session.scalars(
        select(Brewery).where(
            ~select(BreweryLocation.id)
            .where(BreweryLocation.brewery_id == Brewery.id)
            .exists()
        )
    )
    created = 0
    for brewery in missing:
        session.add(
            BreweryLocation(
                brewery_id=brewery.id,
                name=brewery.name,
                city=brewery.city,
                state=brewery.state,
                latitude=brewery.latitude,
                longitude=brewery.longitude,
                is_primary=True,
                tap_list_status=TapListStatus.UNVERIFIED.value,
                tap_list_consecutive_failures=0,
            )
        )
        created += 1
    await session.flush()
    return created


async def _count(session: AsyncSession, stmt: Any) -> int:
    return int(await session.scalar(stmt) or 0)


async def weekly_report(
    session: AsyncSession, *, since: datetime | None = None, now: datetime | None = None
) -> dict[str, Any]:
    """The weekly metrics, for the 7 days up to ``now`` (or since ``since``)."""

    now = now or datetime.now(UTC)
    since = since or now - timedelta(days=7)
    stale_cutoff = now - STALE_AFTER

    loc = BreweryLocation
    verified_states = (TapListStatus.VERIFIED.value, TapListStatus.VERIFIED_THIRD_PARTY.value)
    fresh_verified = select(func.count(func.distinct(loc.brewery_id))).where(
        loc.tap_list_status.in_(verified_states), loc.tap_list_last_verified_at >= stale_cutoff
    )
    stale_or_unverified = select(func.count(func.distinct(loc.brewery_id))).where(
        (loc.tap_list_status.in_((TapListStatus.STALE.value, TapListStatus.UNVERIFIED.value)))
        | (
            loc.tap_list_status.in_(verified_states)
            & (loc.tap_list_last_verified_at < stale_cutoff)
        )
    )
    no_list = select(func.count(func.distinct(loc.brewery_id))).where(
        loc.tap_list_status == TapListStatus.NO_PUBLISHED_LIST.value
    )

    return {
        "period_start": since.isoformat(),
        "period_end": now.isoformat(),
        # Discovered catalog
        "total_discovered_beers": await _count(
            session, select(func.count()).select_from(DiscoveredBeer)
        ),
        "new_beers_discovered": await _count(
            session,
            select(func.count())
            .select_from(DiscoveredBeer)
            .where(DiscoveredBeer.first_discovered_at >= since),
        ),
        # Currently on tap (verified only)
        "total_on_tap": await _count(
            session,
            select(func.count()).select_from(TapListEntry).where(TapListEntry.removed_at.is_(None)),
        ),
        "beers_added_to_tap_lists": await _count(
            session,
            select(func.count())
            .select_from(TapListEntry)
            .where(TapListEntry.first_listed_at >= since),
        ),
        "beers_removed_from_tap_lists": await _count(
            session,
            select(func.count())
            .select_from(TapListEntry)
            .where(TapListEntry.removed_at >= since),
        ),
        # Breweries
        "breweries_verified": await _count(session, fresh_verified),
        "breweries_stale_or_unverified": await _count(session, stale_or_unverified),
        "breweries_no_published_list": await _count(session, no_list),
    }


async def latest_sync_run(session: AsyncSession, kind: str) -> SyncRun | None:
    return await session.scalar(
        select(SyncRun).where(SyncRun.kind == kind).order_by(SyncRun.started_at.desc()).limit(1)
    )
