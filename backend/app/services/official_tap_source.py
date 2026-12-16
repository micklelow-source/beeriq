"""Official brewery website as a tap-list source (checked first, requirements §1B).

Reads the brewery's own *tap list* pages (``PageType.TAP``: by URL, link text,
or "what's on tap"-style content). General beer pages (``/beers``) and menus
without tap markers are catalog pages: they feed the discovered catalog via
``app.seeds.discover_beer_catalog`` and never verify what is pouring.

Known tap pages are tried first so the weekly run stays fast; the site is
re-discovered only when none are known or none of them answer.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.integrations.ai.base import AIProvider
from app.integrations.fetcher import Fetcher, FetchRequest
from app.integrations.tap_sources import ResultStatus, SourceResult
from app.models.brewery import Brewery
from app.models.discovered_url import DiscoveredURL, PageType
from app.models.tap_list import BreweryLocation, SourceType
from app.repositories.discovered_url import DiscoveredURLRepository
from app.services.diff import DiffService
from app.services.discovery import DiscoveryService, _normalize_base
from app.services.extraction import ExtractionService
from app.services.scrape import ScrapeService

logger = get_logger(__name__)

_MAX_PAGES = 3


class OfficialWebsiteSource:
    source_type = SourceType.OFFICIAL_WEBSITE

    def __init__(
        self,
        session: AsyncSession,
        fetcher: Fetcher,
        provider: AIProvider,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.fetcher = fetcher
        self.settings = settings
        self.urls = DiscoveredURLRepository(session)
        self.scrape = ScrapeService(session, fetcher)
        self.extractor = ExtractionService(provider)
        self.diff = DiffService(session)

    async def fetch(self, brewery: Brewery, location: BreweryLocation) -> list[SourceResult]:
        if not brewery.website:
            return [SourceResult(self.source_type, ResultStatus.NO_SOURCE, error="No website")]

        known = self._tap_pages(await self.urls.list_for_brewery(brewery.id))
        result, any_live = await self._try_pages(known)
        if result is not None and result.beers:
            return [result]

        if not known or not any_live:
            try:
                discovered = await DiscoveryService(
                    self.session, self.fetcher, self.settings
                ).discover(brewery)
            except Exception as exc:  # network failure must not abort the run
                return [self._failed(brewery, f"Discovery failed: {exc}")]
            fresh = [d for d in self._tap_pages(discovered) if d.id not in {k.id for k in known}]
            retry, retry_live = await self._try_pages(fresh or self._tap_pages(discovered))
            if retry is not None:
                result = retry
            any_live = any_live or retry_live

        if result is not None:
            return [result]
        if await self._site_reachable(brewery.website):
            return [
                SourceResult(self.source_type, ResultStatus.NO_LIST, source_url=brewery.website)
            ]
        return [self._failed(brewery, "Website unreachable")]

    @staticmethod
    def _tap_pages(urls: list[DiscoveredURL]) -> list[DiscoveredURL]:
        return sorted(
            (u for u in urls if u.page_type == PageType.TAP), key=lambda u: -u.confidence
        )[:_MAX_PAGES]

    async def _try_pages(
        self, pages: list[DiscoveredURL]
    ) -> tuple[SourceResult | None, bool]:
        """Return the first tap page with beers (or a readable-but-empty one /
        a failure for the last page tried) and whether any page answered live."""

        best: SourceResult | None = None
        any_live = False
        for page in pages:
            try:
                snapshot, _, live = await self.scrape.scrape_checked(page)
            except Exception as exc:
                best = best or SourceResult(
                    self.source_type, ResultStatus.FAILED, source_url=page.url,
                    is_current_list=True, error=str(exc)[:500],
                )
                continue
            if not live:
                # An old snapshot is not evidence of what is pouring this week.
                best = best or SourceResult(
                    self.source_type, ResultStatus.FAILED, source_url=page.url,
                    is_current_list=True, error="Tap list page did not respond",
                )
                continue
            any_live = True
            if not snapshot.html:
                continue
            extraction = await self.extractor.extract_from_html(snapshot.html)
            if extraction.beers:
                # Keep the change feed/scoring history in step with verification.
                await self.diff.record(page, extraction)
                return (
                    SourceResult(
                        self.source_type, ResultStatus.OK, source_url=page.url,
                        beers=extraction.beers, is_current_list=True,
                    ),
                    True,
                )
            best = SourceResult(
                self.source_type, ResultStatus.OK, source_url=page.url, is_current_list=True
            )
        return best, any_live

    async def _site_reachable(self, website: str) -> bool:
        try:
            response = await self.fetcher.fetch(FetchRequest(url=_normalize_base(website)))
        except Exception:
            return False
        return response.ok

    def _failed(self, brewery: Brewery, error: str) -> SourceResult:
        return SourceResult(
            self.source_type, ResultStatus.FAILED, source_url=brewery.website,
            is_current_list=True, error=error[:500],
        )
