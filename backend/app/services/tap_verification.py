"""Weekly current tap-list verification (requirements §1B, §2, §3).

:func:`decide` is a pure function turning what the sources reported into a
verdict. :class:`TapVerificationService` applies that verdict to the database:

* Every beer any source reported goes into the discovered catalog
  (:class:`~app.services.beer_catalog.BeerCatalogService`), always as
  "discovered only" unless a verified list says otherwise.
* Only a successfully verified *current* list changes what is on tap. Beers on
  it get (or keep) a :class:`TapListEntry` that references the catalog beer;
  beers that dropped off are archived and become "previously on tap".
* A failed check never empties a list: the last verified list is kept, its
  verification date is untouched, and the location is marked stale.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.tap_sources import ResultStatus, SourceResult
from app.models.brewery import Brewery
from app.models.tap_list import (
    DISCOVERY_ONLY_SOURCES,
    AvailabilityStatus,
    BeerAvailabilityHistory,
    BreweryLocation,
    ConfirmationLevel,
    DiscoveredBeer,
    SourceType,
    TapListEntry,
    TapListStatus,
    TapListVerification,
    VerificationStatus,
)
from app.schemas.extraction import BeerExtraction
from app.services.beer_catalog import (
    BeerCatalogService,
    as_utc,
    dedupe_beers,
    normalize_beer_name,
)

#: A third-party menu older than this is "outdated" and cannot verify a list.
THIRD_PARTY_MAX_AGE = timedelta(days=14)
#: A verified list older than this is shown as potentially stale even if no
#: failure was recorded (e.g. the weekly run did not reach it).
STALE_AFTER = timedelta(days=8)


@dataclass(slots=True)
class TapDecision:
    """The verdict for one location this week."""

    outcome: VerificationStatus
    confirmation: ConfirmationLevel | None = None
    source_type: SourceType | None = None
    source_url: str | None = None
    beers: list[BeerExtraction] = field(default_factory=list)
    # Beers a third party lists that a verified/official list does not, or that
    # come only from outdated listings: conflicting/outdated evidence.
    unconfirmed: list[BeerExtraction] = field(default_factory=list)
    error: str | None = None


def _union(results: list[SourceResult]) -> list[BeerExtraction]:
    return dedupe_beers([b for r in results for b in r.beers])


def decide(results: list[SourceResult], now: datetime) -> TapDecision:
    """Apply the verification rules to what the sources reported.

    Official current lists win. Validated (recent) third-party menus count only
    when no official list could be read. Discovery-only sources (Untappd,
    API.SH) and general beer catalogs never put anything on tap.
    """

    current = [
        r
        for r in results
        if r.status == ResultStatus.OK
        and r.is_current_list
        and r.beers
        and r.source_type not in DISCOVERY_ONLY_SOURCES
    ]
    official = [r for r in current if r.source_type == SourceType.OFFICIAL_WEBSITE]
    third = [r for r in current if r.source_type != SourceType.OFFICIAL_WEBSITE]
    fresh_third = [
        r
        for r in third
        if r.listed_at is not None and now - (as_utc(r.listed_at) or now) <= THIRD_PARTY_MAX_AGE
    ]
    outdated_third = [r for r in third if r not in fresh_third]

    if official:
        beers = _union(official)
        keys = {normalize_beer_name(b.name) for b in beers}
        return TapDecision(
            outcome=VerificationStatus.VERIFIED,
            confirmation=ConfirmationLevel.OFFICIAL,
            source_type=SourceType.OFFICIAL_WEBSITE,
            source_url=official[0].source_url,
            beers=beers,
            unconfirmed=[b for b in _union(third) if normalize_beer_name(b.name) not in keys],
        )

    if fresh_third:
        beers = _union(fresh_third)
        keys = {normalize_beer_name(b.name) for b in beers}
        return TapDecision(
            outcome=VerificationStatus.VERIFIED_THIRD_PARTY,
            confirmation=ConfirmationLevel.THIRD_PARTY,
            source_type=fresh_third[0].source_type,
            source_url=fresh_third[0].source_url,
            beers=beers,
            unconfirmed=[
                b for b in _union(outdated_third) if normalize_beer_name(b.name) not in keys
            ],
        )

    errors = [r.error for r in results if r.status == ResultStatus.FAILED and r.error]
    unreadable = any(r.status == ResultStatus.FAILED for r in results) or any(
        r.status == ResultStatus.OK and r.is_current_list and not r.beers for r in results
    )
    if unreadable or outdated_third:
        if outdated_third and not errors:
            errors.append("Only outdated third-party listings were found")
        if not errors:
            errors.append("Tap list page could not be read (no beers extracted)")
        return TapDecision(
            outcome=VerificationStatus.FAILED,
            unconfirmed=_union(outdated_third),
            error="; ".join(errors)[:1000],
        )
    return TapDecision(outcome=VerificationStatus.NO_PUBLISHED_LIST)


@dataclass(slots=True)
class LocationOutcome:
    outcome: VerificationStatus
    added: int = 0
    removed: int = 0
    new_discovered: int = 0
    on_tap: int = 0


def is_stale(location: BreweryLocation, now: datetime | None = None) -> bool:
    """Whether a location's displayed list should carry a "may be stale" flag."""

    now = now or datetime.now(UTC)
    if location.tap_list_status == TapListStatus.STALE.value:
        return True
    verified = as_utc(location.tap_list_last_verified_at)
    return verified is not None and now - verified > STALE_AFTER


class TapVerificationService:
    """Applies weekly verification results for one location."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.catalog = BeerCatalogService(session)

    async def verify_location(
        self,
        brewery: Brewery,
        location: BreweryLocation,
        results: list[SourceResult],
        *,
        sync_run_id: uuid.UUID | None = None,
        now: datetime | None = None,
    ) -> LocationOutcome:
        now = now or datetime.now(UTC)
        stats = LocationOutcome(outcome=VerificationStatus.FAILED)

        # 1. Discovery: every reported beer enters the catalog (never on tap here).
        for result in results:
            if result.status != ResultStatus.OK:
                continue
            for beer in dedupe_beers(result.beers):
                _, created = await self.catalog.upsert(
                    brewery.id,
                    beer,
                    source_type=result.source_type,
                    source_url=result.source_url,
                    seen_at=now,
                )
                stats.new_discovered += int(created)

        # 2. Verification verdict, recorded whatever the outcome.
        decision = decide(results, now)
        stats.outcome = decision.outcome
        verification = TapListVerification(
            brewery_id=brewery.id,
            location_id=location.id,
            sync_run_id=sync_run_id,
            source_type=decision.source_type.value if decision.source_type else None,
            source_url=decision.source_url,
            status=decision.outcome.value,
            confirmation=decision.confirmation.value if decision.confirmation else None,
            beer_count=len(decision.beers),
            location_city=location.city,
            location_state=location.state,
            error=decision.error,
            attempted_at=now,
        )
        self.session.add(verification)
        await self.session.flush()
        location.tap_list_last_attempt_at = now

        if decision.outcome in (
            VerificationStatus.VERIFIED,
            VerificationStatus.VERIFIED_THIRD_PARTY,
        ):
            await self._apply_verified_list(brewery, location, decision, verification, now, stats)
        else:
            self._record_unverified(location, decision)

        # 3. Conflicting / outdated evidence never counts as on tap.
        for beer in decision.unconfirmed:
            record = await self.catalog.get(brewery.id, beer.name)
            if record is not None and record.availability_status in (
                AvailabilityStatus.DISCOVERED_ONLY.value,
            ):
                self._set_status(
                    record, AvailabilityStatus.AVAILABILITY_UNKNOWN, location, verification, now
                )

        stats.on_tap = int(
            await self.session.scalar(
                select(func.count())
                .select_from(TapListEntry)
                .where(TapListEntry.location_id == location.id, TapListEntry.removed_at.is_(None))
            )
            or 0
        )
        await self.session.flush()
        return stats

    async def _apply_verified_list(
        self,
        brewery: Brewery,
        location: BreweryLocation,
        decision: TapDecision,
        verification: TapListVerification,
        now: datetime,
        stats: LocationOutcome,
    ) -> None:
        assert decision.confirmation is not None and decision.source_type is not None
        status = (
            AvailabilityStatus.CONFIRMED_ON_TAP
            if decision.confirmation == ConfirmationLevel.OFFICIAL
            else AvailabilityStatus.THIRD_PARTY_LISTING
        )
        current = {
            e.beer_id: e
            for e in await self.session.scalars(
                select(TapListEntry).where(
                    TapListEntry.location_id == location.id, TapListEntry.removed_at.is_(None)
                )
            )
        }

        listed: set[uuid.UUID] = set()
        for beer in decision.beers:
            record = await self.catalog.get(brewery.id, beer.name)
            if record is None:  # pragma: no cover - step 1 always catalogs it
                record, _ = await self.catalog.upsert(
                    brewery.id, beer, source_type=decision.source_type,
                    source_url=decision.source_url, seen_at=now,
                )
            listed.add(record.id)
            entry = current.get(record.id)
            if entry is None:
                self.session.add(
                    TapListEntry(
                        beer_id=record.id,
                        brewery_id=brewery.id,
                        location_id=location.id,
                        confirmation=decision.confirmation.value,
                        source_type=decision.source_type.value,
                        source_url=decision.source_url,
                        first_verification_id=verification.id,
                        last_verification_id=verification.id,
                        first_listed_at=now,
                        last_verified_at=now,
                    )
                )
                stats.added += 1
            else:
                entry.confirmation = decision.confirmation.value
                entry.source_type = decision.source_type.value
                entry.source_url = decision.source_url
                entry.last_verification_id = verification.id
                entry.last_verified_at = now
            record.last_verified_at = now
            if record.availability_status != status.value:
                self._set_status(record, status, location, verification, now)

        # Archive beers that disappeared from this successfully verified list.
        for beer_id, entry in current.items():
            if beer_id in listed:
                continue
            entry.removed_at = now
            stats.removed += 1
            still_on_elsewhere = await self.session.scalar(
                select(func.count())
                .select_from(TapListEntry)
                .where(
                    TapListEntry.beer_id == beer_id,
                    TapListEntry.removed_at.is_(None),
                    TapListEntry.location_id != location.id,
                )
            )
            record = await self.session.get(DiscoveredBeer, beer_id)
            if record is not None and not still_on_elsewhere:
                self._set_status(
                    record, AvailabilityStatus.PREVIOUSLY_ON_TAP, location, verification, now
                )

        location.tap_list_status = (
            TapListStatus.VERIFIED.value
            if decision.confirmation == ConfirmationLevel.OFFICIAL
            else TapListStatus.VERIFIED_THIRD_PARTY.value
        )
        location.tap_list_last_verified_at = now
        location.tap_list_source_url = decision.source_url
        location.tap_list_source_type = decision.source_type.value
        location.tap_list_consecutive_failures = 0
        await self.session.flush()

    @staticmethod
    def _record_unverified(location: BreweryLocation, decision: TapDecision) -> None:
        """Keep the last verified list untouched; only the status changes."""

        had_list = location.tap_list_last_verified_at is not None
        if decision.outcome == VerificationStatus.FAILED:
            location.tap_list_consecutive_failures = (
                location.tap_list_consecutive_failures or 0
            ) + 1
        if had_list:
            location.tap_list_status = TapListStatus.STALE.value
        elif decision.outcome == VerificationStatus.NO_PUBLISHED_LIST:
            location.tap_list_status = TapListStatus.NO_PUBLISHED_LIST.value
        else:
            location.tap_list_status = TapListStatus.UNVERIFIED.value

    def _set_status(
        self,
        record: DiscoveredBeer,
        status: AvailabilityStatus,
        location: BreweryLocation,
        verification: TapListVerification,
        now: datetime,
    ) -> None:
        self.session.add(
            BeerAvailabilityHistory(
                beer_id=record.id,
                brewery_id=record.brewery_id,
                location_id=location.id,
                verification_id=verification.id,
                previous_status=record.availability_status,
                status=status.value,
                source_type=verification.source_type,
                source_url=verification.source_url,
                changed_at=now,
            )
        )
        record.availability_status = status.value
