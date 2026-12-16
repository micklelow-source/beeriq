"""Weekly current tap-list verification (requirements §1B, §3, §7).

    python -m app.seeds.verify_tap_lists                      # every brewery
    python -m app.seeds.verify_tap_lists --state CT ME MA     # some states
    python -m app.seeds.verify_tap_lists --time-budget-minutes 320

Every brewery location gets an attempt, least-recently-attempted first, so if
a run hits its time budget the next run picks up where this one stopped. Per
location: official website first, then any configured third-party menu
sources; then :class:`TapVerificationService` applies the verification rules.
A location whose list can't be read keeps its last verified list and is
marked stale — it is never replaced with an empty list.

This job only verifies what is on tap. Growing the historical catalog from
beer pages and discovery sources is a separate job
(``app.seeds.discover_beer_catalog``).
"""

from __future__ import annotations

import argparse
import asyncio
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import session_scope
from app.core.logging import get_logger
from app.integrations.ai import AIProvider, build_ai_provider
from app.integrations.fetcher import Fetcher, HttpxFetcher
from app.integrations.tap_sources import (
    ResultStatus,
    SourceResult,
    TapListSource,
    build_third_party_sources,
)
from app.models.brewery import Brewery
from app.models.tap_list import (
    BreweryLocation,
    SourceType,
    SyncRun,
    SyncRunStatus,
    VerificationStatus,
)
from app.services.official_tap_source import OfficialWebsiteSource
from app.services.scoring import ScoringService
from app.services.tap_report import ensure_primary_locations, weekly_report
from app.services.tap_verification import TapVerificationService

logger = get_logger(__name__)

SYNC_KIND = "tap_verification"


async def _verify_one(
    location_id: uuid.UUID,
    *,
    fetcher: Fetcher,
    provider: AIProvider,
    third_party: list[TapListSource],
    sync_run_id: uuid.UUID,
) -> dict[str, Any]:
    settings = get_settings().model_copy(
        update={"http_timeout_seconds": 8.0, "discovery_max_concurrency": 8}
    )
    try:
        async with session_scope() as session:
            location = await session.get(BreweryLocation, location_id)
            assert location is not None
            brewery = await session.get(Brewery, location.brewery_id)
            assert brewery is not None
            results: list[SourceResult] = await OfficialWebsiteSource(
                session, fetcher, provider, settings
            ).fetch(brewery, location)
            for source in third_party:
                try:
                    results.extend(await source.fetch(brewery, location))
                except Exception as exc:
                    results.append(
                        SourceResult(source.source_type, ResultStatus.FAILED, error=str(exc)[:500])
                    )
            outcome = await TapVerificationService(session).verify_location(
                brewery, location, results, sync_run_id=sync_run_id
            )
            if outcome.added or outcome.removed:
                await ScoringService(session).compute_and_store(brewery.id)
            return {
                "outcome": outcome.outcome.value,
                "added": outcome.added,
                "removed": outcome.removed,
                "new_discovered": outcome.new_discovered,
                "error": False,
            }
    except Exception as exc:
        logger.warning(
            "Tap verification crashed; recording failure",
            extra={"location": str(location_id), "error": str(exc)},
        )
        # Record the failure in a fresh transaction; the list itself is untouched.
        try:
            await _record_crash(location_id, exc, sync_run_id)
        except Exception:
            logger.exception("Could not record verification failure")
        return {"outcome": VerificationStatus.FAILED.value, "error": True}


async def _record_crash(location_id: uuid.UUID, exc: Exception, sync_run_id: uuid.UUID) -> None:
    async with session_scope() as session:
        location = await session.get(BreweryLocation, location_id)
        brewery = await session.get(Brewery, location.brewery_id) if location else None
        if location is not None and brewery is not None:
            await TapVerificationService(session).verify_location(
                brewery,
                location,
                [
                    SourceResult(
                        SourceType.OFFICIAL_WEBSITE,
                        ResultStatus.FAILED,
                        source_url=brewery.website,
                        is_current_list=True,
                        error=f"Unexpected error: {exc}"[:500],
                    )
                ],
                sync_run_id=sync_run_id,
            )


async def verify_tap_lists(
    states: list[str] | None = None,
    *,
    concurrency: int = 15,
    time_budget_minutes: float | None = None,
    limit: int | None = None,
    fetcher: Fetcher | None = None,
    provider: AIProvider | None = None,
    third_party: list[TapListSource] | None = None,
) -> dict[str, Any]:
    started = datetime.now(UTC)
    deadline = time.monotonic() + time_budget_minutes * 60 if time_budget_minutes else None

    async with session_scope() as session:
        await ensure_primary_locations(session)
        run = SyncRun(
            kind=SYNC_KIND,
            status=SyncRunStatus.RUNNING.value,
            started_at=started,
            scope=",".join(states) if states else "ALL",
            stats={},
        )
        session.add(run)
        await session.flush()
        run_id = run.id

        stmt = select(BreweryLocation.id).order_by(
            BreweryLocation.tap_list_last_attempt_at.is_(None).desc(),
            BreweryLocation.tap_list_last_attempt_at.asc(),
        )
        if states:
            stmt = stmt.where(BreweryLocation.state.in_([s.upper() for s in states]))
        if limit is not None:
            stmt = stmt.limit(limit)
        location_ids = list(await session.scalars(stmt))

    counters: dict[str, int] = {
        "locations_targeted": len(location_ids),
        "attempted": 0,
        "skipped_time_budget": 0,
        "errors": 0,
        **{status.value: 0 for status in VerificationStatus},
        "beers_added": 0,
        "beers_removed": 0,
        "new_beers_discovered": 0,
    }
    provider = provider or build_ai_provider(get_settings())
    third_party = build_third_party_sources() if third_party is None else third_party
    semaphore = asyncio.Semaphore(concurrency)

    async def guarded(location_id: uuid.UUID, active_fetcher: Fetcher) -> None:
        async with semaphore:
            if deadline is not None and time.monotonic() > deadline:
                counters["skipped_time_budget"] += 1
                return
            result = await _verify_one(
                location_id,
                fetcher=active_fetcher,
                provider=provider,
                third_party=third_party,
                sync_run_id=run_id,
            )
            counters["attempted"] += 1
            counters[result["outcome"]] += 1
            counters["errors"] += int(result["error"])
            counters["beers_added"] += result.get("added", 0)
            counters["beers_removed"] += result.get("removed", 0)
            counters["new_beers_discovered"] += result.get("new_discovered", 0)

    status = SyncRunStatus.COMPLETED
    try:
        if fetcher is not None:
            await asyncio.gather(*(guarded(lid, fetcher) for lid in location_ids))
        else:
            run_settings = get_settings().model_copy(update={"http_timeout_seconds": 8.0})
            async with HttpxFetcher(run_settings) as http:
                await asyncio.gather(*(guarded(lid, http) for lid in location_ids))
        if counters["skipped_time_budget"]:
            status = SyncRunStatus.PARTIAL
    except BaseException:
        status = SyncRunStatus.FAILED
        raise
    finally:
        async with session_scope() as session:
            done = await session.get(SyncRun, run_id)
            assert done is not None
            done.status = status.value
            done.finished_at = datetime.now(UTC)
            done.stats = {**counters, "report": await weekly_report(session, since=started)}
            stats = dict(done.stats)
    logger.info("Tap verification finished", extra={"status": status.value, **counters})
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Weekly current tap-list verification.")
    parser.add_argument("--state", nargs="+", default=None, help="USPS codes; omit for all.")
    parser.add_argument("--concurrency", type=int, default=15)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--time-budget-minutes",
        type=float,
        default=None,
        help="Stop starting new locations after this long (rest go first next run).",
    )
    args = parser.parse_args()
    states = None if not args.state or args.state == ["ALL"] else args.state
    stats = asyncio.run(
        verify_tap_lists(
            states,
            concurrency=args.concurrency,
            time_budget_minutes=args.time_budget_minutes,
            limit=args.limit,
        )
    )
    report = stats["report"]
    logger.info(
        "Weekly report: %d discovered (%d new) | %d on tap (+%d / -%d) | breweries: "
        "%d verified, %d stale/unverified, %d no published list",
        report["total_discovered_beers"],
        report["new_beers_discovered"],
        report["total_on_tap"],
        report["beers_added_to_tap_lists"],
        report["beers_removed_from_tap_lists"],
        report["breweries_verified"],
        report["breweries_stale_or_unverified"],
        report["breweries_no_published_list"],
    )


if __name__ == "__main__":
    main()
