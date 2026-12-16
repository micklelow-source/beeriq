"""Discovered catalog vs. currently-on-tap: rules, persistence, API, weekly job."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.ai.base import SchemaT
from app.integrations.tap_sources import ResultStatus, SourceResult
from app.models.brewery import Brewery
from app.models.discovered_url import DiscoveredURL, PageType
from app.models.tap_list import (
    AvailabilityStatus,
    BeerAvailabilityHistory,
    BreweryLocation,
    DiscoveredBeer,
    SourceType,
    SyncRun,
    TapListEntry,
    TapListStatus,
    TapListVerification,
    VerificationStatus,
)
from app.schemas.extraction import BeerExtraction, TapListExtraction
from app.seeds.verify_tap_lists import verify_tap_lists
from app.services.beer_catalog import dedupe_beers, normalize_beer_name
from app.services.tap_report import ensure_primary_locations, weekly_report
from app.services.tap_verification import TapVerificationService, decide

NOW = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)


def _beers(*names: str) -> list[BeerExtraction]:
    return [BeerExtraction(name=n, style="IPA", abv=6.5) for n in names]


def _official(*names: str) -> SourceResult:
    return SourceResult(
        SourceType.OFFICIAL_WEBSITE, ResultStatus.OK, source_url="https://b.com/taps",
        beers=_beers(*names), is_current_list=True,
    )


def _third(*names: str, age_days: float = 2) -> SourceResult:
    return SourceResult(
        SourceType.BEERMENUS, ResultStatus.OK, source_url="https://menus.example/b",
        beers=_beers(*names), is_current_list=True, listed_at=NOW - timedelta(days=age_days),
    )


# --- pure rules ---------------------------------------------------------------


def test_official_list_wins_and_third_party_extras_are_unconfirmed() -> None:
    d = decide([_official("A", "B"), _third("B", "C")], NOW)
    assert d.outcome == VerificationStatus.VERIFIED
    assert d.confirmation == "official"
    assert [b.name for b in d.beers] == ["A", "B"]
    assert [b.name for b in d.unconfirmed] == ["C"]


def test_recent_third_party_menu_verifies_when_official_unavailable() -> None:
    failed = SourceResult(SourceType.OFFICIAL_WEBSITE, ResultStatus.FAILED, error="timeout")
    d = decide([failed, _third("X")], NOW)
    assert d.outcome == VerificationStatus.VERIFIED_THIRD_PARTY
    assert d.confirmation == "third_party"


def test_outdated_third_party_menu_never_verifies() -> None:
    d = decide([_third("Old", age_days=60)], NOW)
    assert d.outcome == VerificationStatus.FAILED
    assert [b.name for b in d.unconfirmed] == ["Old"]


def test_third_party_without_date_is_not_validated() -> None:
    r = _third("Undated")
    r.listed_at = None
    assert decide([r], NOW).outcome == VerificationStatus.FAILED


def test_untappd_checkins_and_beer_catalog_pages_never_put_beers_on_tap() -> None:
    untappd = SourceResult(
        SourceType.UNTAPPD, ResultStatus.OK, beers=_beers("Checked In"), is_current_list=True,
        listed_at=NOW,
    )
    catalog_page = SourceResult(
        SourceType.OFFICIAL_WEBSITE, ResultStatus.OK, beers=_beers("Our Beers"),
        is_current_list=False,
    )
    d = decide([untappd, catalog_page], NOW)
    assert d.outcome == VerificationStatus.NO_PUBLISHED_LIST
    assert d.beers == []


def test_empty_tap_page_is_a_failure_not_an_empty_list() -> None:
    empty = SourceResult(SourceType.OFFICIAL_WEBSITE, ResultStatus.OK, is_current_list=True)
    assert decide([empty], NOW).outcome == VerificationStatus.FAILED


def test_normalize_beer_name() -> None:
    assert normalize_beer_name("  Hazy  I.P.A. ") == normalize_beer_name("hazy ipa")
    assert normalize_beer_name("Café Stout") == "cafe stout"


# --- persistence ----------------------------------------------------------------


async def _brewery(session: AsyncSession, name: str = "Tap Co", state: str = "NH") -> Brewery:
    brewery = Brewery(
        name=name, slug=name.lower().replace(" ", "-"), website="https://b.com",
        city="Concord", state=state,
    )
    session.add(brewery)
    await session.flush()
    await ensure_primary_locations(session)
    await session.commit()
    return brewery


async def _location(session: AsyncSession, brewery: Brewery) -> BreweryLocation:
    loc = await session.scalar(
        select(BreweryLocation).where(BreweryLocation.brewery_id == brewery.id)
    )
    assert loc is not None
    return loc


async def _status(session: AsyncSession, brewery: Brewery, name: str) -> str:
    beer = await session.scalar(
        select(DiscoveredBeer).where(
            DiscoveredBeer.brewery_id == brewery.id,
            DiscoveredBeer.normalized_name == normalize_beer_name(name),
        )
    )
    assert beer is not None
    return beer.availability_status


async def _current(session: AsyncSession, loc: BreweryLocation) -> set[str]:
    rows = await session.execute(
        select(DiscoveredBeer.name)
        .join(TapListEntry, TapListEntry.beer_id == DiscoveredBeer.id)
        .where(TapListEntry.location_id == loc.id, TapListEntry.removed_at.is_(None))
    )
    return {r[0] for r in rows}


async def test_weekly_verification_lifecycle(session: AsyncSession) -> None:
    brewery = await _brewery(session)
    loc = await _location(session, brewery)
    svc = TapVerificationService(session)

    # Discovery alone: catalogued, not on tap.
    beer_page = SourceResult(
        SourceType.OFFICIAL_WEBSITE, ResultStatus.OK, beers=_beers("Flagship", "Winter Ale"),
        is_current_list=False,
    )
    out = await svc.verify_location(brewery, loc, [beer_page], now=NOW - timedelta(days=14))
    assert out.outcome == VerificationStatus.NO_PUBLISHED_LIST
    assert out.new_discovered == 2 and out.added == 0
    assert await _current(session, loc) == set()
    assert await _status(session, brewery, "Flagship") == AvailabilityStatus.DISCOVERED_ONLY

    # Week 1: official list. Flagship moves onto tap without being duplicated.
    out = await svc.verify_location(brewery, loc, [_official("Flagship", "Hazy")], now=NOW)
    assert (out.added, out.removed, out.new_discovered) == (2, 0, 1)
    assert await _current(session, loc) == {"Flagship", "Hazy"}
    count = await session.scalar(
        select(func.count()).select_from(DiscoveredBeer).where(DiscoveredBeer.name == "Flagship")
    )
    assert count == 1
    assert await _status(session, brewery, "Flagship") == AvailabilityStatus.CONFIRMED_ON_TAP
    assert loc.tap_list_status == TapListStatus.VERIFIED
    assert loc.tap_list_source_url == "https://b.com/taps"

    # Week 2: Hazy disappears from the verified list -> archived, previously on tap.
    week2 = NOW + timedelta(days=7)
    out = await svc.verify_location(brewery, loc, [_official("Flagship", "Stout")], now=week2)
    assert (out.added, out.removed) == (1, 1)
    assert await _current(session, loc) == {"Flagship", "Stout"}
    assert await _status(session, brewery, "Hazy") == AvailabilityStatus.PREVIOUSLY_ON_TAP
    archived = await session.scalar(
        select(TapListEntry)
        .join(DiscoveredBeer, DiscoveredBeer.id == TapListEntry.beer_id)
        .where(DiscoveredBeer.name == "Hazy")
    )
    assert archived is not None and archived.removed_at is not None

    # Week 3: site down -> last list preserved, marked stale, date unchanged.
    week3 = NOW + timedelta(days=14)
    failed = SourceResult(
        SourceType.OFFICIAL_WEBSITE, ResultStatus.FAILED, is_current_list=True, error="HTTP 503"
    )
    out = await svc.verify_location(brewery, loc, [failed], now=week3)
    assert out.outcome == VerificationStatus.FAILED
    assert await _current(session, loc) == {"Flagship", "Stout"}
    assert loc.tap_list_status == TapListStatus.STALE
    assert loc.tap_list_last_verified_at == week2
    assert loc.tap_list_consecutive_failures == 1
    fails = await session.scalar(
        select(func.count())
        .select_from(TapListVerification)
        .where(TapListVerification.status == "failed")
    )
    assert fails == 1

    # Hazy returns in week 4: a new entry, so each stint keeps its own dates.
    week4 = NOW + timedelta(days=21)
    await svc.verify_location(brewery, loc, [_official("Flagship", "Hazy")], now=week4)
    hazy_entries = await session.scalar(
        select(func.count())
        .select_from(TapListEntry)
        .join(DiscoveredBeer, DiscoveredBeer.id == TapListEntry.beer_id)
        .where(DiscoveredBeer.name == "Hazy")
    )
    assert hazy_entries == 2
    assert loc.tap_list_status == TapListStatus.VERIFIED
    history = await session.scalar(select(func.count()).select_from(BeerAvailabilityHistory))
    assert history and history >= 6


async def test_conflicting_third_party_beer_is_availability_unknown(
    session: AsyncSession,
) -> None:
    brewery = await _brewery(session)
    loc = await _location(session, brewery)
    await TapVerificationService(session).verify_location(
        brewery, loc, [_official("A"), _third("A", "Ghost")], now=NOW
    )
    assert await _current(session, loc) == {"A"}
    assert await _status(session, brewery, "Ghost") == AvailabilityStatus.AVAILABILITY_UNKNOWN


async def test_first_failure_without_prior_list_is_unverified(session: AsyncSession) -> None:
    brewery = await _brewery(session)
    loc = await _location(session, brewery)
    failed = SourceResult(SourceType.OFFICIAL_WEBSITE, ResultStatus.FAILED, error="x")
    await TapVerificationService(session).verify_location(brewery, loc, [failed], now=NOW)
    assert loc.tap_list_status == TapListStatus.UNVERIFIED
    assert loc.tap_list_last_verified_at is None


async def test_weekly_report_separates_discovery_from_tap_additions(
    session: AsyncSession,
) -> None:
    brewery = await _brewery(session)
    loc = await _location(session, brewery)
    svc = TapVerificationService(session)
    catalog_only = SourceResult(
        SourceType.OFFICIAL_WEBSITE, ResultStatus.OK, beers=_beers("Cat 1", "Cat 2", "Cat 3"),
    )
    await svc.verify_location(brewery, loc, [catalog_only, _official("Tap 1")], now=NOW)
    other = await _brewery(session, "Quiet Co")
    other_loc = await _location(session, other)
    await svc.verify_location(
        other, other_loc,
        [SourceResult(SourceType.OFFICIAL_WEBSITE, ResultStatus.NO_LIST)], now=NOW,
    )
    await session.commit()

    report = await weekly_report(session, since=NOW - timedelta(days=1), now=NOW)
    assert report["total_discovered_beers"] == 4
    assert report["new_beers_discovered"] == 4
    assert report["total_on_tap"] == 1
    assert report["beers_added_to_tap_lists"] == 1
    assert report["breweries_verified"] == 1
    assert report["breweries_no_published_list"] == 1


# --- API ------------------------------------------------------------------------


async def test_on_tap_and_catalog_endpoints(session: AsyncSession, client: AsyncClient) -> None:
    brewery = await _brewery(session)
    loc = await _location(session, brewery)
    svc = TapVerificationService(session)
    catalog_only = SourceResult(
        SourceType.UNTAPPD, ResultStatus.OK, beers=_beers("Retired Porter"),
    )
    now = datetime.now(UTC)
    await svc.verify_location(brewery, loc, [catalog_only, _official("Live IPA")], now=now)
    await session.commit()

    on_tap = (await client.get("/api/v1/on-tap", params={"state": "NH"})).json()
    assert [i["beer"]["name"] for i in on_tap["items"]] == ["Live IPA"]
    item = on_tap["items"][0]
    assert item["confirmation"] == "official"
    assert item["source_url"] == "https://b.com/taps"
    assert item["location"]["city"] == "Concord"
    assert item["list_stale"] is False

    catalog = (await client.get("/api/v1/beers")).json()
    by_name = {i["beer"]["name"]: i for i in catalog["items"]}
    assert set(by_name) == {"Live IPA", "Retired Porter"}
    assert by_name["Retired Porter"]["availability_status"] == "discovered_only"
    assert by_name["Retired Porter"]["discovery_source"] == "untappd"

    filtered = (await client.get("/api/v1/beers", params={"status": "discovered_only"})).json()
    assert [i["beer"]["name"] for i in filtered["items"]] == ["Retired Porter"]
    none = (await client.get("/api/v1/on-tap", params={"abv_min": 9})).json()
    assert none["total"] == 0

    tap_list = (await client.get(f"/api/v1/breweries/{brewery.id}/tap-list")).json()
    assert tap_list["locations"][0]["status"] == "verified"
    assert len(tap_list["locations"][0]["entries"]) == 1

    beer_id = by_name["Live IPA"]["beer"]["id"]
    history = (await client.get(f"/api/v1/beers/{beer_id}/history")).json()
    assert [h["status"] for h in history] == ["confirmed_on_tap", "discovered_only"]

    report = (await client.get("/api/v1/reports/weekly")).json()
    assert report["total_on_tap"] == 1 and report["total_discovered_beers"] == 2


# --- weekly job end to end ------------------------------------------------------


class _LineProvider:
    """Extracts one beer per ``BEER:`` line in the page text."""

    async def extract(self, prompt: str, *, schema: type[SchemaT]) -> SchemaT:
        names = re.findall(r"BEER: ([^\n<]+)", prompt)
        result: BaseModel = TapListExtraction(beers=_beers(*[n.strip() for n in names]))
        assert isinstance(result, schema)
        return result


async def test_verify_tap_lists_job(session: AsyncSession, fake_fetcher) -> None:  # type: ignore[no-untyped-def]
    brewery = await _brewery(session, "Job Co")
    session.add(
        DiscoveredURL(
            brewery_id=brewery.id, url="https://b.com/taps", page_type=PageType.TAP, confidence=0.9
        )
    )
    session.add(Brewery(name="No Site", slug="no-site", state="NH"))
    await session.commit()

    fake_fetcher.set("https://b.com/taps", "<p>On tap</p><p>BEER: Alpha</p><p>BEER: Beta</p>")
    stats = await verify_tap_lists(["NH"], fetcher=fake_fetcher, provider=_LineProvider())
    assert stats["attempted"] == 2
    assert stats["verified"] == 1
    assert stats["no_published_list"] == 1
    assert stats["report"]["total_on_tap"] == 2

    # Next week the page is down: list is kept and marked stale.
    from app.integrations.fetcher import FetchResponse

    fake_fetcher.set("https://b.com/taps", FetchResponse("https://b.com/taps", 503, "", {}))
    stats = await verify_tap_lists(["NH"], fetcher=fake_fetcher, provider=_LineProvider())
    assert stats["failed"] == 1
    assert stats["report"]["total_on_tap"] == 2

    status = await session.scalar(
        select(BreweryLocation.tap_list_status).where(BreweryLocation.brewery_id == brewery.id)
    )
    assert status == TapListStatus.STALE
    runs = await session.scalar(select(func.count()).select_from(SyncRun))
    assert runs == 2


def test_dedupe_drops_binary_garbage_names() -> None:
    beers = [
        BeerExtraction(name="IHDR\x00\x01junk"),
        BeerExtraction(name="  "),
        BeerExtraction(name="Hazy IPA"),
    ]
    assert [b.name for b in dedupe_beers(beers)] == ["Hazy IPA"]
