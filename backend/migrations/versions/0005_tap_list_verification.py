"""Separate the discovered beer catalog from verified current tap lists.

Additive only: creates brewery_locations, discovered_beers, brewery_beers,
sync_runs, tap_list_verifications, tap_list_entries and
beer_availability_history, and backfills one primary location per existing
brewery from its city/state/lat/lon. No existing table or column is changed.

Existing extractions are NOT turned into on-tap records here: they were never
verified under the new rules. Run ``python -m app.seeds.backfill_beer_catalog``
to load them into the catalog as "discovered only"; the next weekly
verification decides what is actually on tap.

Revision ID: 0005_tap_list_verification
Revises: 0004_brewery_type
Create Date: 2026-12-16
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_tap_list_verification"
down_revision: str | None = "0004_brewery_type"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "brewery_locations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("brewery_id", sa.Uuid(), sa.ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=True),
        sa.Column("address", sa.String(300), nullable=True),
        sa.Column("city", sa.String(120), nullable=True),
        sa.Column("state", sa.String(2), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("tap_list_status", sa.String(40), nullable=False, server_default="unverified"),
        sa.Column("tap_list_last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tap_list_last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tap_list_source_url", sa.String(1000), nullable=True),
        sa.Column("tap_list_source_type", sa.String(40), nullable=True),
        sa.Column("tap_list_consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
    )
    op.create_index("ix_brewery_locations_brewery_id", "brewery_locations", ["brewery_id"])
    op.create_index("ix_brewery_locations_state", "brewery_locations", ["state"])
    op.create_index("ix_brewery_locations_tap_list_last_attempt_at", "brewery_locations", ["tap_list_last_attempt_at"])

    op.create_table(
        "discovered_beers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("brewery_id", sa.Uuid(), sa.ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("normalized_name", sa.String(300), nullable=False),
        sa.Column("style", sa.String(200), nullable=True),
        sa.Column("abv", sa.Float(), nullable=True),
        sa.Column("ibu", sa.Float(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("seasonal", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("limited", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("first_discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("discovery_source", sa.String(40), nullable=False),
        sa.Column("source_url", sa.String(1000), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("availability_status", sa.String(40), nullable=False, server_default="discovered_only"),
        *_timestamps(),
        sa.UniqueConstraint("brewery_id", "normalized_name", name="uq_discovered_beers_brewery_name"),
    )
    op.create_index("ix_discovered_beers_brewery_id", "discovered_beers", ["brewery_id"])
    op.create_index("ix_discovered_beers_style", "discovered_beers", ["style"])
    op.create_index("ix_discovered_beers_availability_status", "discovered_beers", ["availability_status"])

    op.create_table(
        "brewery_beers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("brewery_id", sa.Uuid(), sa.ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("beer_id", sa.Uuid(), sa.ForeignKey("discovered_beers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("relationship_type", sa.String(20), nullable=False, server_default="producer"),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("brewery_id", "beer_id", name="uq_brewery_beers_pair"),
    )
    op.create_index("ix_brewery_beers_brewery_id", "brewery_beers", ["brewery_id"])
    op.create_index("ix_brewery_beers_beer_id", "brewery_beers", ["beer_id"])

    op.create_table(
        "sync_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scope", sa.String(500), nullable=True),
        sa.Column("stats", sa.JSON(), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_sync_runs_kind", "sync_runs", ["kind"])

    op.create_table(
        "tap_list_verifications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("brewery_id", sa.Uuid(), sa.ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("location_id", sa.Uuid(), sa.ForeignKey("brewery_locations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sync_run_id", sa.Uuid(), sa.ForeignKey("sync_runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_type", sa.String(40), nullable=True),
        sa.Column("source_url", sa.String(1000), nullable=True),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("confirmation", sa.String(20), nullable=True),
        sa.Column("beer_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("location_city", sa.String(120), nullable=True),
        sa.Column("location_state", sa.String(2), nullable=True),
        sa.Column("error", sa.String(1000), nullable=True),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_tap_list_verifications_brewery_id", "tap_list_verifications", ["brewery_id"])
    op.create_index("ix_tap_list_verifications_location_id", "tap_list_verifications", ["location_id"])
    op.create_index("ix_tap_list_verifications_sync_run_id", "tap_list_verifications", ["sync_run_id"])

    op.create_table(
        "tap_list_entries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("beer_id", sa.Uuid(), sa.ForeignKey("discovered_beers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brewery_id", sa.Uuid(), sa.ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("location_id", sa.Uuid(), sa.ForeignKey("brewery_locations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("confirmation", sa.String(20), nullable=False),
        sa.Column("source_type", sa.String(40), nullable=False),
        sa.Column("source_url", sa.String(1000), nullable=True),
        sa.Column("first_verification_id", sa.Uuid(), sa.ForeignKey("tap_list_verifications.id", ondelete="SET NULL"), nullable=True),
        sa.Column("last_verification_id", sa.Uuid(), sa.ForeignKey("tap_list_verifications.id", ondelete="SET NULL"), nullable=True),
        sa.Column("first_listed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_tap_list_entries_beer_id", "tap_list_entries", ["beer_id"])
    op.create_index("ix_tap_list_entries_brewery_id", "tap_list_entries", ["brewery_id"])
    op.create_index("ix_tap_list_entries_location_id", "tap_list_entries", ["location_id"])
    op.create_index("ix_tap_list_entries_removed_at", "tap_list_entries", ["removed_at"])

    op.create_table(
        "beer_availability_history",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("beer_id", sa.Uuid(), sa.ForeignKey("discovered_beers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brewery_id", sa.Uuid(), sa.ForeignKey("breweries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("location_id", sa.Uuid(), sa.ForeignKey("brewery_locations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("verification_id", sa.Uuid(), sa.ForeignKey("tap_list_verifications.id", ondelete="SET NULL"), nullable=True),
        sa.Column("previous_status", sa.String(40), nullable=True),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("source_type", sa.String(40), nullable=True),
        sa.Column("source_url", sa.String(1000), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_beer_availability_history_beer_id", "beer_availability_history", ["beer_id"])
    op.create_index("ix_beer_availability_history_brewery_id", "beer_availability_history", ["brewery_id"])
    op.create_index("ix_beer_availability_history_location_id", "beer_availability_history", ["location_id"])
    op.create_index("ix_beer_availability_history_changed_at", "beer_availability_history", ["changed_at"])

    # One primary location per existing brewery. Postgres generates the UUIDs
    # (gen_random_uuid is built in from PG13); other dialects get them lazily
    # from LocationService.ensure_primary_locations() on the next sync.
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            INSERT INTO brewery_locations
                (id, brewery_id, name, city, state, latitude, longitude, is_primary,
                 tap_list_status, tap_list_consecutive_failures)
            SELECT gen_random_uuid(), b.id, b.name, b.city, b.state, b.latitude, b.longitude,
                   true, 'unverified', 0
            FROM breweries b
            """
        )


def downgrade() -> None:
    op.drop_table("beer_availability_history")
    op.drop_table("tap_list_entries")
    op.drop_table("tap_list_verifications")
    op.drop_table("sync_runs")
    op.drop_table("brewery_beers")
    op.drop_table("discovered_beers")
    op.drop_table("brewery_locations")
