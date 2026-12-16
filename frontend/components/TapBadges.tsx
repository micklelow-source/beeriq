import {
  AVAILABILITY_LABELS,
  type AvailabilityStatus,
  SOURCE_LABELS,
} from "@/services/tapList";

/** Official vs. third-party confirmation, always shown next to an on-tap beer. */
export function ConfirmationBadge({ confirmation }: { confirmation: "official" | "third_party" }) {
  return confirmation === "official" ? (
    <span
      className="rounded bg-accent/15 px-1.5 py-0.5 text-xs font-medium text-accent"
      title="Listed on the brewery's own current tap list"
    >
      ✓ Official
    </span>
  ) : (
    <span
      className="rounded bg-primary/15 px-1.5 py-0.5 text-xs font-medium text-primary"
      title="Listed on a recent third-party menu, not confirmed by the brewery"
    >
      Third-party
    </span>
  );
}

const STATUS_CLASSES: Record<AvailabilityStatus, string> = {
  confirmed_on_tap: "bg-accent/15 text-accent",
  third_party_listing: "bg-primary/15 text-primary",
  discovered_only: "bg-muted text-muted-foreground",
  previously_on_tap: "bg-muted text-muted-foreground",
  availability_unknown: "bg-destructive/10 text-destructive",
};

export function AvailabilityBadge({ status }: { status: AvailabilityStatus }) {
  return (
    <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${STATUS_CLASSES[status]}`}>
      {AVAILABILITY_LABELS[status]}
    </span>
  );
}

export function sourceLabel(source: string | null): string {
  if (!source) return "Unknown source";
  return SOURCE_LABELS[source] ?? source;
}

export function formatDate(iso: string | null): string {
  if (!iso) return "Never";
  return new Date(iso).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export function abvIbu(abv: number | null, ibu: number | null): string {
  const parts = [];
  if (abv != null) parts.push(`${abv}% ABV`);
  if (ibu != null) parts.push(`${ibu} IBU`);
  return parts.join(" · ") || "—";
}
