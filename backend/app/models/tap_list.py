"""Discovered beer catalog vs. currently-on-tap data model.

Beer-IQ keeps two separate but related classifications:

* **Discovered beer catalog** (:class:`DiscoveredBeer`, :class:`BreweryBeer`):
  every beer ever seen for a brewery, from any source. Existence here never
  implies the beer is currently pouring.
* **Currently on tap** (:class:`TapListEntry` with ``removed_at IS NULL``):
  location-specific entries backed by a successful, recent verification
  (:class:`TapListVerification`). Entries reference the catalog beer rather
  than duplicating it, and are archived (never deleted) when a beer drops off a
  verified list, so tap-list history is preserved.

Every status change is written to :class:`BeerAvailabilityHistory`, and every
weekly run to :class:`SyncRun`.

Status-like columns are stored as plain strings (validated by the enums below)
so new values never need a Postgres ``ALTER TYPE`` migration.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class AvailabilityStatus(enum.StrEnum):
    """Availability classification of a beer (requirements §2)."""

    CONFIRMED_ON_TAP = "confirmed_on_tap"
    THIRD_PARTY_LISTING = "third_party_listing"
    DISCOVERED_ONLY = "discovered_only"
    PREVIOUSLY_ON_TAP = "previously_on_tap"
    AVAILABILITY_UNKNOWN = "availability_unknown"


#: Only these may appear in the current tap-list interface.
ON_TAP_STATUSES = frozenset(
    {AvailabilityStatus.CONFIRMED_ON_TAP, AvailabilityStatus.THIRD_PARTY_LISTING}
)


class SourceType(enum.StrEnum):
    """Where a beer or tap list came from."""

    OFFICIAL_WEBSITE = "official_website"
    BEERMENUS = "beermenus"
    TAPHUNTER = "taphunter"
    LIVE_TAP_LIST = "live_tap_list"
    UNTAPPD = "untappd"
    API_SH = "api_sh"
    OTHER = "other"


#: Sources that can only ever add to the catalog / supply supporting evidence.
#: They can never put a beer on tap (requirements §1B step 4, §2).
DISCOVERY_ONLY_SOURCES = frozenset({SourceType.UNTAPPD, SourceType.API_SH})


class ConfirmationLevel(enum.StrEnum):
    """Who confirmed a current tap-list entry."""

    OFFICIAL = "official"
    THIRD_PARTY = "third_party"


class VerificationStatus(enum.StrEnum):
    """Outcome of one weekly verification attempt for one location."""

    VERIFIED = "verified"  # official current list confirmed
    VERIFIED_THIRD_PARTY = "verified_third_party"  # validated third-party menu only
    FAILED = "failed"  # list exists/existed but could not be read this week
    NO_PUBLISHED_LIST = "no_published_list"  # no current tap list published anywhere


class TapListStatus(enum.StrEnum):
    """Current state of a location's tap list, as shown to users."""

    VERIFIED = "verified"
    VERIFIED_THIRD_PARTY = "verified_third_party"
    STALE = "stale"  # last verified list kept, but this week's check failed
    UNVERIFIED = "unverified"  # never successfully verified
    NO_PUBLISHED_LIST = "no_published_list"


class SyncRunStatus(enum.StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"  # time budget hit before every location was attempted
    FAILED = "failed"


class BreweryLocation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A physical taproom/location of a brewery, holding its tap-list state."""

    __tablename__ = "brewery_locations"

    brewery_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[str | None] = mapped_column(String(2), nullable=True, index=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Tap-list verification state (requirements §3).
    tap_list_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default=TapListStatus.UNVERIFIED.value
    )
    tap_list_last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    tap_list_last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    tap_list_source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    tap_list_source_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tap_list_consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )


class DiscoveredBeer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A beer in the master discovered catalog (requirements §1A).

    ``brewery_id`` is the producing brewery; ``normalized_name`` dedupes within
    it so a beer is never duplicated when it moves onto a tap list.
    """

    __tablename__ = "discovered_beers"
    __table_args__ = (
        UniqueConstraint("brewery_id", "normalized_name", name="uq_discovered_beers_brewery_name"),
    )

    brewery_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(300), nullable=False)
    style: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    abv: Mapped[float | None] = mapped_column(Float, nullable=True)
    ibu: Mapped[float | None] = mapped_column(Float, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    seasonal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    limited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    first_discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    discovery_source: Mapped[str] = mapped_column(String(40), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Last time this beer was confirmed on a verified current tap list.
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    availability_status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default=AvailabilityStatus.DISCOVERED_ONLY.value,
        index=True,
    )


class BreweryBeer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Brewery ↔ beer relationship (producer, or guest beer at another brewery)."""

    __tablename__ = "brewery_beers"
    __table_args__ = (UniqueConstraint("brewery_id", "beer_id", name="uq_brewery_beers_pair"),)

    brewery_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    beer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovered_beers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    relationship_type: Mapped[str] = mapped_column(String(20), nullable=False, default="producer")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SyncRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One weekly synchronization run (tap verification or catalog discovery)."""

    __tablename__ = "sync_runs"

    kind: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SyncRunStatus.RUNNING.value
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scope: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class TapListVerification(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Source & verification history: one attempt for one location from one source."""

    __tablename__ = "tap_list_verifications"

    brewery_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("brewery_locations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sync_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sync_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    confirmation: Mapped[str | None] = mapped_column(String(20), nullable=True)
    beer_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    location_city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    location_state: Mapped[str | None] = mapped_column(String(2), nullable=True)
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TapListEntry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A beer on a location's tap list. ``removed_at IS NULL`` means current.

    When a beer leaves a verified list the entry is archived (``removed_at``
    set), never deleted. If it returns later a new entry is created, so every
    stint on tap keeps its own dates.
    """

    __tablename__ = "tap_list_entries"

    beer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovered_beers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    brewery_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("brewery_locations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    confirmation: Mapped[str] = mapped_column(String(20), nullable=False)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    first_verification_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tap_list_verifications.id", ondelete="SET NULL"), nullable=True
    )
    last_verification_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tap_list_verifications.id", ondelete="SET NULL"), nullable=True
    )
    first_listed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    removed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class BeerAvailabilityHistory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Every availability-status transition for a beer at a location."""

    __tablename__ = "beer_availability_history"

    beer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovered_beers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    brewery_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("brewery_locations.id", ondelete="CASCADE"), nullable=True, index=True
    )
    verification_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tap_list_verifications.id", ondelete="SET NULL"), nullable=True
    )
    previous_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    source_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
