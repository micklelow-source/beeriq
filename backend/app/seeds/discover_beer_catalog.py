"""Grow the discovered beer catalog (requirements §1A, §7).

    python -m app.seeds.discover_beer_catalog                 # live: beer/menu pages
    python -m app.seeds.discover_beer_catalog --from-history  # one-off backfill

Separate from weekly tap verification on purpose. Everything this job finds
is catalogued as "discovered only" (or keeps whatever status verification
already gave it); it never puts a beer on tap.

* Live mode scrapes each brewery's known general beer / menu pages (not its
  tap-list pages, which verification owns) and any configured discovery
  sources (Untappd, API.SH, … once adapters exist).
* ``--from-history`` loads every beer ever extracted into ``extractions`` into
  the catalog, dated by when it was extracted. Run it once after migrating.
"""

from __future__ import annotations

import argparse
import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import session_scope
from app.core.logging import get_logger
from app.integrations.ai import AIProvider, build_ai_provider
from app.integrations.fetcher import Fetcher, HttpxFetcher
from app.models.brewery import Brewery
from app.models.discovered_url import DiscoveredURL, PageType
from app.models.extraction import Extraction
from app.models.tap_list import SourceType, SyncRun, SyncRunStatus
from app.schemas.extraction import TapListExtraction
from app.services.beer_catalog import BeerCatalogService, as_utc, dedupe_beers
from app.services.extraction import ExtractionService
from app.services.scrape import ScrapeService

logger = get_logger(__name__)

SYNC_KIND = "catalog_discovery"
_CATALOG_PAGE_TYPES = (PageType.BEER, PageType.MENU)


async def backfill_from_history(batch: int = 200) -> dict[str, int]:
    """Catalog every beer in stored extractions. Idempotent."""

    stats = {"extractions": 0, "beers_seen": 0, "new_beers": 0}
    offset = 0
    while True:
        async with session_scope() as session:
            rows = (
                await session.execute(
                    select(Extraction, DiscoveredURL)
                    .join(DiscoveredURL, DiscoveredURL.id == Extraction.discovered_url_id)
                    .order_by(Extraction.created_at.asc(), Extraction.id)
                    .limit(batch)
                    .offset(offset)
                )
            ).all()
            if not rows:
                break
            catalog = BeerCatalogService(session)
            for extraction, url in rows:
                stats["extractions"] += 1
                data = TapListExtraction.model_validate(extraction.payload)
                for beer in dedupe_beers(data.beers):
                    stats["beers_seen"] += 1
                    _, created = await catalog.upsert(
                        url.brewery_id,
                        beer,
                        source_type=SourceType.OFFICIAL_WEBSITE,
                        source_url=url.url,
                        seen_at=as_utc(extraction.created_at),
                    )
                    stats["new_beers"] += int(created)
        offset += batch
        logger.info("Backfill progress", extra=stats)
    return stats


async def _discover_one(
    brewery_id: uuid.UUID, *, fetcher: Fetcher, provider: AIProvider
) -> tuple[int, bool]:
    try:
        async with session_scope() as session:
            pages = list(
                await session.scalars(
                    select(DiscoveredURL)
                    .where(
                        DiscoveredURL.brewery_id == brewery_id,
                        DiscoveredURL.page_type.in_(_CATALOG_PAGE_TYPES),
                    )
                    .order_by(DiscoveredURL.confidence.desc())
                    .limit(2)
                )
            )
            scrape = ScrapeService(session, fetcher)
            extractor = ExtractionService(provider)
            catalog = BeerCatalogService(session)
            created = 0
            for page in pages:
                snapshot, _, live = await scrape.scrape_checked(page)
                if not live or not snapshot.html:
                    continue
                extraction = await extractor.extract_from_html(snapshot.html)
                for beer in dedupe_beers(extraction.beers):
                    _, new = await catalog.upsert(
                        brewery_id,
                        beer,
                        source_type=SourceType.OFFICIAL_WEBSITE,
                        source_url=page.url,
                    )
                    created += int(new)
            return created, False
    except Exception as exc:
        logger.warning(
            "Catalog discovery failed", extra={"brewery": str(brewery_id), "error": str(exc)}
        )
        return 0, True


async def discover_catalog(
    states: list[str] | None = None,
    *,
    concurrency: int = 15,
    limit: int | None = None,
    fetcher: Fetcher | None = None,
    provider: AIProvider | None = None,
) -> dict[str, Any]:
    started = datetime.now(UTC)
    async with session_scope() as session:
        run = SyncRun(
            kind=SYNC_KIND, status=SyncRunStatus.RUNNING.value, started_at=started,
            scope=",".join(states) if states else "ALL", stats={},
        )
        session.add(run)
        await session.flush()
        run_id = run.id
        stmt = (
            select(Brewery.id)
            .where(
                select(DiscoveredURL.id)
                .where(
                    DiscoveredURL.brewery_id == Brewery.id,
                    DiscoveredURL.page_type.in_(_CATALOG_PAGE_TYPES),
                )
                .exists()
            )
            .order_by(Brewery.name)
        )
        if states:
            stmt = stmt.where(Brewery.state.in_([s.upper() for s in states]))
        if limit is not None:
            stmt = stmt.limit(limit)
        brewery_ids = list(await session.scalars(stmt))

    provider = provider or build_ai_provider(get_settings())
    semaphore = asyncio.Semaphore(concurrency)
    stats = {"breweries": len(brewery_ids), "new_beers": 0, "errors": 0}

    async def guarded(bid: uuid.UUID, active: Fetcher) -> None:
        async with semaphore:
            created, err = await _discover_one(bid, fetcher=active, provider=provider)
            stats["new_beers"] += created
            stats["errors"] += int(err)

    if fetcher is not None:
        await asyncio.gather(*(guarded(b, fetcher) for b in brewery_ids))
    else:
        run_settings = get_settings().model_copy(update={"http_timeout_seconds": 8.0})
        async with HttpxFetcher(run_settings) as http:
            await asyncio.gather(*(guarded(b, http) for b in brewery_ids))

    async with session_scope() as session:
        done = await session.get(SyncRun, run_id)
        assert done is not None
        done.status = SyncRunStatus.COMPLETED.value
        done.finished_at = datetime.now(UTC)
        done.stats = dict(stats)
    logger.info("Catalog discovery finished", extra=stats)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Grow the discovered beer catalog.")
    parser.add_argument("--state", nargs="+", default=None)
    parser.add_argument("--concurrency", type=int, default=15)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--from-history", action="store_true", help="Backfill from stored extractions."
    )
    args = parser.parse_args()
    if args.from_history:
        stats: dict[str, Any] = asyncio.run(backfill_from_history())
    else:
        states = None if not args.state or args.state == ["ALL"] else args.state
        stats = asyncio.run(
            discover_catalog(states, concurrency=args.concurrency, limit=args.limit)
        )
    logger.info("Done: %s", stats)


if __name__ == "__main__":
    main()
