"use client";

import Link from "next/link";
import { useState } from "react";

import { BeerFilterBar, Pager } from "@/components/BeerFilterBar";
import { ConfirmationBadge, abvIbu, formatDate, sourceLabel } from "@/components/TapBadges";
import { useOnTap } from "@/hooks/useTapList";
import type { BeerQuery } from "@/services/tapList";

export default function OnTapPage() {
  const [query, setQuery] = useState<BeerQuery>({ limit: 50, offset: 0 });
  const { data, isLoading, isError } = useOnTap(query);

  return (
    <main className="mx-auto max-w-6xl px-4 py-10">
      <header className="mb-6">
        <p className="eyebrow">Currently on tap</p>
        <h1 className="mt-1 font-serif text-3xl font-bold tracking-tight">What&apos;s pouring now</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
          Only beers on each location&apos;s latest verified tap list. <strong>Official</strong>{" "}
          means the brewery&apos;s own current list; <strong>Third-party</strong> means a recent
          menu the brewery hasn&apos;t confirmed. Past beers and catalog-only beers are in the{" "}
          <Link href="/catalog" className="text-primary">
            Beer Catalog
          </Link>
          .
        </p>
      </header>

      <BeerFilterBar value={query} onChange={setQuery} mode="on-tap" />

      {isLoading && <p className="text-muted-foreground">Loading…</p>}
      {isError && <p className="text-destructive">Couldn&apos;t load tap lists.</p>}
      {data && data.items.length === 0 && (
        <p className="text-muted-foreground">No verified tap-list beers match these filters.</p>
      )}

      {data && data.items.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground/70">
                <th className="px-3 py-2 font-medium">Beer</th>
                <th className="px-3 py-2 font-medium">Brewery · location</th>
                <th className="px-3 py-2 font-medium">Style</th>
                <th className="px-3 py-2 font-medium">ABV / IBU</th>
                <th className="px-3 py-2 font-medium">Source</th>
                <th className="px-3 py-2 font-medium">Last verified</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((item) => (
                <tr key={item.entry_id} className="border-b border-border last:border-0">
                  <td className="px-3 py-2">
                    <span className="font-medium text-foreground">{item.beer.name}</span>
                    <span className="ml-2">
                      <ConfirmationBadge confirmation={item.confirmation} />
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <Link href={`/breweries/${item.brewery.id}`} className="text-primary">
                      {item.brewery.name}
                    </Link>
                    <span className="text-muted-foreground">
                      {" "}
                      · {[item.location.city, item.location.state].filter(Boolean).join(", ")}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">{item.beer.style ?? "—"}</td>
                  <td className="px-3 py-2 tabular-nums text-muted-foreground">
                    {abvIbu(item.beer.abv, item.beer.ibu)}
                  </td>
                  <td className="px-3 py-2">
                    {item.source_url ? (
                      <a href={item.source_url} target="_blank" rel="noreferrer" className="text-primary">
                        {sourceLabel(item.source_type)} ↗
                      </a>
                    ) : (
                      sourceLabel(item.source_type)
                    )}
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">
                    {formatDate(item.last_verified_at)}
                    {item.list_stale && (
                      <span
                        className="ml-1 rounded bg-destructive/10 px-1 text-xs text-destructive"
                        title="This week's check failed; showing the last verified list"
                      >
                        may be stale
                      </span>
                    )}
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
