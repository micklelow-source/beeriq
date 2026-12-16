"""API schemas for the Currently On Tap and Discovered Beer Catalog views."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class BreweryRef(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    state: str | None = None


class LocationRef(BaseModel):
    id: uuid.UUID
    name: str | None = None
    city: str | None = None
    state: str | None = None


class BeerFields(BaseModel):
    id: uuid.UUID
    name: str
    style: str | None = None
    abv: float | None = None
    ibu: float | None = None
    description: str | None = None
    seasonal: bool = False
    limited: bool = False


class OnTapItem(BaseModel):
    """A beer on a latest-verified tap list."""

    entry_id: uuid.UUID
    beer: BeerFields
    brewery: BreweryRef
    location: LocationRef
    confirmation: str  # "official" | "third_party"
    availability_status: str
    source_type: str
    source_url: str | None
    first_listed_at: datetime
    last_verified_at: datetime
    list_status: str
    list_stale: bool


class OnTapPage(BaseModel):
    items: list[OnTapItem]
    total: int
    limit: int
    offset: int


class CatalogItem(BaseModel):
    """A beer in the discovered catalog (not a claim it is on tap)."""

    beer: BeerFields
    brewery: BreweryRef
    availability_status: str
    discovery_source: str
    source_url: str | None
    first_discovered_at: datetime
    last_seen_at: datetime
    last_verified_at: datetime | None


class CatalogPage(BaseModel):
    items: list[CatalogItem]
    total: int
    limit: int
    offset: int


class LocationTapList(BaseModel):
    location: LocationRef
    status: str
    last_verified_at: datetime | None
    last_attempt_at: datetime | None
    stale: bool
    source_url: str | None
    source_type: str | None
    entries: list[OnTapItem]


class BreweryTapList(BaseModel):
    brewery_id: uuid.UUID
    locations: list[LocationTapList]


class AvailabilityEvent(BaseModel):
    status: str
    previous_status: str | None
    changed_at: datetime
    source_type: str | None
    source_url: str | None
    location: LocationRef | None


class WeeklyReport(BaseModel):
    period_start: str
    period_end: str
    total_discovered_beers: int
    new_beers_discovered: int
    total_on_tap: int
    beers_added_to_tap_lists: int
    beers_removed_from_tap_lists: int
    breweries_verified: int
    breweries_stale_or_unverified: int
    breweries_no_published_list: int
    last_sync_started_at: datetime | None = None
    last_sync_finished_at: datetime | None = None
    last_sync_status: str | None = None
    last_sync_stats: dict[str, Any] | None = None
