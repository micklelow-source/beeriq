"use client";

import { useCurrent } from "@/hooks/useCurrent";

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-border bg-card p-6">
      <h2 className="mb-3 font-serif text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export function CurrentInfo({ breweryId }: { breweryId: string }) {
  const { data, isLoading } = useCurrent(breweryId);

  if (isLoading) return <p className="text-muted-foreground">Loading current data…</p>;
  if (!data) return null;

  return (
    <div className="space-y-6">
      {(data.hours || data.amenities.length > 0) && (
        <Panel title="Hours & amenities">
          <div className="text-sm text-muted-foreground">
            {data.hours && (
              <p>
                <span className="opacity-70">Hours:</span> {data.hours}
              </p>
            )}
            {data.amenities.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {data.amenities.map((a) => (
                  <span key={a} className="rounded-full bg-muted px-2 py-0.5 text-xs">
                    {a}
                  </span>
                ))}
              </div>
            )}
          </div>
        </Panel>
      )}

      <div className="grid gap-6 sm:grid-cols-2">
        <Panel title="Events">
          {data.events.length === 0 ? (
            <p className="text-sm text-muted-foreground">No events listed.</p>
          ) : (
            <ul className="space-y-2">
              {data.events.map((e) => (
                <li key={e.title} className="text-sm">
                  <span className="font-medium text-foreground">{e.title}</span>
                  {e.date && <span className="text-muted-foreground"> · {e.date}</span>}
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="Food trucks">
          {data.food_trucks.length === 0 ? (
            <p className="text-sm text-muted-foreground">No food trucks listed.</p>
          ) : (
            <ul className="space-y-2">
              {data.food_trucks.map((t) => (
                <li key={t.name} className="text-sm">
                  <span className="font-medium text-foreground">{t.name}</span>
                  {t.schedule && <span className="text-muted-foreground"> · {t.schedule}</span>}
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </div>
  );
}
