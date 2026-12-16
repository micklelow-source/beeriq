"use client";

import Link from "next/link";
import { useState } from "react";

import { BeerFilterBar, Pager } from "@/components/BeerFilterBar";
import { AvailabilityBadge, abvIbu, formatDate, sourceLabel } from "@/components/TapBadges";
import { useCatalog } from "@/hooks/useTapList";
import type { BeerQuery } from "@/services/tapList";

export default function CatalogPage() {
  const [query, setQuery] = useState<BeerQuery>({ limit: 50, offset: 0 });
  const { data, isLoading, isError } = useCatalog(query);

  return (
    <main className="mx-auto max-w-6xl px-4 py-10">
      <header className="mb-6">
        <p className="eyebrow">Discovered beer catalog</p>
        <h1 className="mt-1 font-serif text-3xl font-bold tracking-tight">Every beer we&apos;ve found</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
          All beers discovered for each brewery, including past, seasonal and limited releases. Being
          in the catalog does <strong>not</strong> mean a beer is on tap; see{" "}
          <Link href="/on-tap" className="text-primary">
            On Tap
          </Link>{" "}
          for verified current lists.
        </p>
      </header>

      <BeerFilterBar value={query} onChange={setQuery} mode="catalog" />

      {isLoading && <p className="text-muted-foreground">Loading…</p>}
      {isError && <p className="text-destructive">Couldn&apos;t load the catalog.</p>}
      {data && data.items.length === 0 && (
        <p className="text-muted-foreground">No catalog beers match these filters.</p>
      )}

      {data && data.items.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground/70">
                <th className="px-3 py-2 font-medium">Beer</th>
                <th className="px-3 py-2 font-medium">Brewery</th>
                <th className="px-3 py-2 font-medium">Style</th>
                <th className="px-3 py-2 font-medium">ABV / IBU</th>
                <th className="px-3 py-2 font-medium">Availability</th>
                <th className="px-3 py-2 font-medium">Discovered</th>
                <th className="px-3 py-2 font-medium">Last verified on tap</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((item) => (
                <tr key={item.beer.id} className="border-b border-border last:border-0">
                  <td className="px-3 py-2">
                    <span className="font-medium text-foreground">{item.beer.name}</span>
                    {item.beer.seasonal && (
                      <span className="ml-2 rounded bg-primary/15 px-1.5 py-0.5 text-xs text-primary">
                        seasonal
                      </span>
                    )}
                    {item.beer.limited && (
                      <span className="ml-1 rounded bg-destructive/15 px-1.5 py-0.5 text-xs text-destructive">
                        limited
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <Link href={`/breweries/${item.brewery.id}`} className="text-primary">
                      {item.brewery.name}
                    </Link>
                    {item.brewery.state && (
                      <span className="text-muted-foreground"> · {item.brewery.state}</span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">{item.beer.style ?? "—"}</td>
                  <td className="px-3 py-2 tabular-nums text-muted-foreground">
                    {abvIbu(item.beer.abv, item.beer.ibu)}
                  </td>
                  <td className="px-3 py-2">
                    <AvailabilityBadge status={item.availability_status} />
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">
                    {formatDate(item.first_discovered_at)}
                    <span className="block text-xs">
                      {item.source_url ? (
                        <a href={item.source_url} target="_blank" rel="noreferrer" className="text-primary">
                          {sourceLabel(item.discovery_source)} ↗
                        </a>
                      ) : (
                        sourceLabel(item.discovery_source)
                      )}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">
                    {formatDate(item.last_verified_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && (
        <Pager
          total={data.total}
          limit={data.limit}
          offset={data.offset}
          onOffset={(offset) => setQuery({ ...query, offset })}
        />
      )}
    </main>
  );
}
