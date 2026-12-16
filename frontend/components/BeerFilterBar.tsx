"use client";

import { AVAILABILITY_LABELS, type AvailabilityStatus, type BeerQuery } from "@/services/tapList";

const input =
  "rounded-lg border border-border bg-background px-2.5 py-1.5 text-sm text-foreground placeholder:text-muted-foreground/60";

/** Filters shared by the On Tap and Catalog views: brewery/beer name, location
 * (state), style, ABV range, and availability status (or confirmation level). */
export function BeerFilterBar({
  value,
  onChange,
  mode,
}: {
  value: BeerQuery;
  onChange: (next: BeerQuery) => void;
  mode: "on-tap" | "catalog";
}) {
  const set = (patch: Partial<BeerQuery>) => onChange({ ...value, ...patch, offset: 0 });
  const num = (s: string) => (s === "" ? undefined : Number(s));

  return (
    <div className="mb-5 grid grid-cols-2 gap-2 sm:grid-cols-6">
      <input
        className={`${input} col-span-2`}
        placeholder="Beer name"
        value={value.q ?? ""}
        onChange={(e) => set({ q: e.target.value || undefined })}
      />
      <input
        className={input}
        placeholder="State (e.g. NH)"
        maxLength={2}
        value={value.state ?? ""}
        onChange={(e) => {
          const s = e.target.value.toUpperCase();
          set({ state: s.length === 2 ? s : undefined });
        }}
      />
      <input
        className={input}
        placeholder="Style"
        value={value.style ?? ""}
        onChange={(e) => set({ style: e.target.value || undefined })}
      />
      <div className="flex gap-1">
        <input
          className={`${input} w-1/2`}
          placeholder="ABV min"
          inputMode="decimal"
          value={value.abv_min ?? ""}
          onChange={(e) => set({ abv_min: num(e.target.value) })}
        />
        <input
          className={`${input} w-1/2`}
          placeholder="max"
          inputMode="decimal"
          value={value.abv_max ?? ""}
          onChange={(e) => set({ abv_max: num(e.target.value) })}
        />
      </div>
      {mode === "on-tap" ? (
        <select
          className={input}
          value={value.confirmation ?? ""}
          onChange={(e) =>
            set({ confirmation: (e.target.value || undefined) as BeerQuery["confirmation"] })
          }
        >
          <option value="">Official + third-party</option>
          <option value="official">Official only</option>
          <option value="third_party">Third-party only</option>
        </select>
      ) : (
        <select
          className={input}
          value={value.status ?? ""}
          onChange={(e) =>
            set({ status: (e.target.value || undefined) as AvailabilityStatus | undefined })
          }
        >
          <option value="">Any availability</option>
          {(Object.keys(AVAILABILITY_LABELS) as AvailabilityStatus[]).map((s) => (
            <option key={s} value={s}>
              {AVAILABILITY_LABELS[s]}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}

export function Pager({
  total,
  limit,
  offset,
  onOffset,
}: {
  total: number;
  limit: number;
  offset: number;
  onOffset: (offset: number) => void;
}) {
  if (total <= limit) return null;
  return (
    <div className="mt-4 flex items-center justify-between text-sm text-muted-foreground">
      <span>
        {offset + 1}–{Math.min(offset + limit, total)} of {total}
      </span>
      <div className="flex gap-2">
        <button
          className="rounded border border-border px-3 py-1 disabled:opacity-40"
          disabled={offset === 0}
          onClick={() => onOffset(Math.max(0, offset - limit))}
        >
          Previous
        </button>
        <button
          className="rounded border border-border px-3 py-1 disabled:opacity-40"
          disabled={offset + limit >= total}
          onClick={() => onOffset(offset + limit)}
        >
          Next
        </button>
      </div>
    </div>
  );
}
