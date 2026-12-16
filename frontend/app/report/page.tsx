"use client";

import { formatDate } from "@/components/TapBadges";
import { useWeeklyReport } from "@/hooks/useTapList";

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <p className="eyebrow">{label}</p>
      <p className="mt-1 font-serif text-3xl font-bold tabular-nums text-primary">{value}</p>
    </div>
  );
}

export default function WeeklyReportPage() {
  const { data, isLoading, isError } = useWeeklyReport();

  return (
    <main className="mx-auto max-w-5xl px-4 py-10">
      <header className="mb-6">
        <p className="eyebrow">Weekly sync</p>
        <h1 className="mt-1 font-serif text-3xl font-bold tracking-tight">Weekly report</h1>
        {data && (
          <p className="mt-1 text-sm text-muted-foreground">
            {formatDate(data.period_start)} – {formatDate(data.period_end)}
            {data.last_sync_started_at && (
              <>
                {" "}· last verification run {formatDate(data.last_sync_started_at)} (
                {data.last_sync_status})
              </>
            )}
          </p>
        )}
      </header>

      {isLoading && <p className="text-muted-foreground">Loading…</p>}
      {isError && <p className="text-destructive">Couldn&apos;t load the report.</p>}

      {data && (
        <div className="space-y-8">
          <section>
            <h2 className="mb-3 font-serif text-lg font-semibold">Currently on tap</h2>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
              <Stat label="Beers on tap" value={data.total_on_tap} />
              <Stat label="Added to tap lists" value={data.beers_added_to_tap_lists} />
              <Stat label="Removed from tap lists" value={data.beers_removed_from_tap_lists} />
            </div>
          </section>
          <section>
            <h2 className="mb-3 font-serif text-lg font-semibold">Discovered catalog</h2>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
              <Stat label="Discovered beers" value={data.total_discovered_beers} />
              <Stat label="New this week" value={data.new_beers_discovered} />
            </div>
          </section>
          <section>
            <h2 className="mb-3 font-serif text-lg font-semibold">Breweries</h2>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
              <Stat label="Verified current lists" value={data.breweries_verified} />
              <Stat label="Stale or unverified" value={data.breweries_stale_or_unverified} />
              <Stat label="No published tap list" value={data.breweries_no_published_list} />
            </div>
          </section>
        </div>
      )}
    </main>
  );
}
