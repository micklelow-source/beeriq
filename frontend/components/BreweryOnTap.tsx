"use client";

import { useState } from "react";

import {
  AvailabilityBadge,
  ConfirmationBadge,
  abvIbu,
  formatDate,
  sourceLabel,
} from "@/components/TapBadges";
import { useBreweryTapList, useCatalog } from "@/hooks/useTapList";
import type { LocationTapList } from "@/services/tapList";

const STATUS_TEXT: Record<LocationTapList["status"], string> = {
  verified: "Verified from the brewery's official tap list",
  verified_third_party: "Verified from a recent third-party menu (not confirmed by the brewery)",
  stale: "This week's check failed: showing the last verified list, which may be stale",
  unverified: "Not verified yet",
  no_published_list: "This brewery doesn't publish a current tap list",
};

function LocationList({ loc }: { loc: LocationTapList }) {
  return (
    <div className="mb-4 last:mb-0">
      <div className="mb-2 text-sm">
        <p className="font-medium text-foreground">
          {[loc.location.city, loc.location.state].filter(Boolean).join(", ") || "Main location"}
        </p>
        <p className={loc.stale ? "text-destructive" : "text-muted-foreground"}>
          {STATUS_TEXT[loc.status]}
          {loc.last_verified_at && <> · last verified {formatDate(loc.last_verified_at)}</>}
          {loc.source_url && (
            <>
              {" "}·{" "}
              <a href={loc.source_url} target="_blank" rel="noreferrer" className="text-primary">
                {sourceLabel(loc.source_type)} ↗
              </a>
            </>
          )}
        </p>
      </div>
      {loc.entries.length > 0 && (
        <table className="w-full text-left text-sm">
          <tbody>
            {loc.entries.map((e) => (
              <tr key={e.entry_id} className="border-b border-border last:border-0">
                <td className="py-2 pr-3">
                  <span className="font-medium text-foreground">{e.beer.name}</span>
                  <span className="ml-2">
                    <ConfirmationBadge confirmation={e.confirmation} />
                  </span>
                </td>
                <td className="py-2 pr-3 text-muted-foreground">{e.beer.style ?? "—"}</td>
                <td className="py-2 text-right tabular-nums text-muted-foreground">
                  {abvIbu(e.beer.abv, e.beer.ibu)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

/** Currently on tap: verified entries only, per location, with verification state. */
export function BreweryOnTap({ breweryId }: { breweryId: string }) {
  const { data, isLoading } = useBreweryTapList(breweryId);
  const count = data?.locations.reduce((n, l) => n + l.entries.length, 0) ?? 0;

  return (
    <section className="rounded-xl border border-border bg-card p-6">
      <h2 className="mb-3 font-serif text-lg font-semibold">
        Currently on tap{count ? ` (${count})` : ""}
      </h2>
      {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
      {data && data.locations.length === 0 && (
        <p className="text-sm text-muted-foreground">Not verified yet.</p>
      )}
      {data?.locations.map((loc) => <LocationList key={loc.location.id} loc={loc} />)}
    </section>
  );
}

/** Discovered catalog for one brewery: everything ever found, with availability. */
export function BreweryCatalog({ breweryId }: { breweryId: string }) {
  const [open, setOpen] = useState(false);
  const { data } = useCatalog({ brewery_id: breweryId, limit: 200 }, Boolean(breweryId));
  const items = data?.items ?? [];

  return (
    <section className="rounded-xl border border-border bg-card p-6">
      <div className="mb-3 flex items-baseline justify-between">
        <h2 className="font-serif text-lg font-semibold">
          Discovered beer catalog{data ? ` (${data.total})` : ""}
        </h2>
        {items.length > 8 && (
          <button className="text-sm text-primary" onClick={() => setOpen(!open)}>
            {open ? "Show less" : "Show all"}
          </button>
        )}
      </div>
      <p className="mb-3 text-xs text-muted-foreground">
        Every beer found for this brewery from any source. Not a list of what&apos;s pouring now.
      </p>
      {items.length === 0 ? (
        <p className="text-sm text-muted-foreground">No beers discovered yet.</p>
      ) : (
        <ul className="space-y-1.5">
          {(open ? items : items.slice(0, 8)).map((i) => (
            <li key={i.beer.id} className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-medium text-foreground">{i.beer.name}</span>
              <AvailabilityBadge status={i.availability_status} />
              <span className="text-xs text-muted-foreground">
                found {formatDate(i.first_discovered_at)} via {sourceLabel(i.discovery_source)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
