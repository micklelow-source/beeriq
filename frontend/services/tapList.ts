/**
 * Currently On Tap vs. Discovered Beer Catalog.
 *
 * `/on-tap` only ever returns beers from a latest verified tap list (official,
 * or validated third-party, flagged by `confirmation`). `/beers` is the full
 * discovered catalog and says nothing about what is pouring now.
 */

import { apiGet } from "@/lib/api";

export type AvailabilityStatus =
  | "confirmed_on_tap"
  | "third_party_listing"
  | "discovered_only"
  | "previously_on_tap"
  | "availability_unknown";

export type TapListStatus =
  | "verified"
  | "verified_third_party"
  | "stale"
  | "unverified"
  | "no_published_list";

export interface BeerFields {
  id: string;
  name: string;
  style: string | null;
  abv: number | null;
  ibu: number | null;
  description: string | null;
  seasonal: boolean;
  limited: boolean;
}

export interface BreweryRef {
  id: string;
  name: string;
  slug: string;
  state: string | null;
}

export interface LocationRef {
  id: string;
  name: string | null;
  city: string | null;
  state: string | null;
}

export interface OnTapItem {
  entry_id: string;
  beer: BeerFields;
  brewery: BreweryRef;
  location: LocationRef;
  confirmation: "official" | "third_party";
  availability_status: AvailabilityStatus;
  source_type: string;
  source_url: string | null;
  first_listed_at: string;
  last_verified_at: string;
  list_status: TapListStatus;
  list_stale: boolean;
}

export interface CatalogItem {
  beer: BeerFields;
  brewery: BreweryRef;
  availability_status: AvailabilityStatus;
  discovery_source: string;
  source_url: string | null;
  first_discovered_at: string;
  last_seen_at: string;
  last_verified_at: string | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface LocationTapList {
  location: LocationRef;
  status: TapListStatus;
  last_verified_at: string | null;
  last_attempt_at: string | null;
  stale: boolean;
  source_url: string | null;
  source_type: string | null;
  entries: OnTapItem[];
}

export interface BreweryTapList {
  brewery_id: string;
  locations: LocationTapList[];
}

export interface WeeklyReport {
  period_start: string;
  period_end: string;
  total_discovered_beers: number;
  new_beers_discovered: number;
  total_on_tap: number;
  beers_added_to_tap_lists: number;
  beers_removed_from_tap_lists: number;
  breweries_verified: number;
  breweries_stale_or_unverified: number;
  breweries_no_published_list: number;
  last_sync_started_at: string | null;
  last_sync_finished_at: string | null;
  last_sync_status: string | null;
}

export interface BeerQuery {
  brewery_id?: string;
  state?: string;
  style?: string;
  abv_min?: number;
  abv_max?: number;
  status?: AvailabilityStatus;
  confirmation?: "official" | "third_party";
  q?: string;
  limit?: number;
  offset?: number;
}

function clean(query: BeerQuery): Record<string, string | number | undefined> {
  const out: Record<string, string | number | undefined> = {};
  for (const [k, v] of Object.entries(query)) {
    if (v !== undefined && v !== "" && !(typeof v === "number" && Number.isNaN(v))) out[k] = v;
  }
  return out;
}

export function fetchOnTap(query: BeerQuery): Promise<Page<OnTapItem>> {
  return apiGet<Page<OnTapItem>>("/on-tap", clean(query));
}

export function fetchCatalog(query: BeerQuery): Promise<Page<CatalogItem>> {
  return apiGet<Page<CatalogItem>>("/beers", clean(query));
}

export function fetchBreweryTapList(breweryId: string): Promise<BreweryTapList> {
  return apiGet<BreweryTapList>(`/breweries/${breweryId}/tap-list`);
}

export function fetchWeeklyReport(): Promise<WeeklyReport> {
  return apiGet<WeeklyReport>("/reports/weekly");
}

export const AVAILABILITY_LABELS: Record<AvailabilityStatus, string> = {
  confirmed_on_tap: "Confirmed on tap",
  third_party_listing: "Third-party listing",
  discovered_only: "Discovered only",
  previously_on_tap: "Previously on tap",
  availability_unknown: "Availability unknown",
};

export const SOURCE_LABELS: Record<string, string> = {
  official_website: "Brewery website",
  beermenus: "BeerMenus",
  taphunter: "TapHunter",
  live_tap_list: "Live Tap Lists",
  untappd: "Untappd",
  api_sh: "API.SH",
  other: "Other source",
};
