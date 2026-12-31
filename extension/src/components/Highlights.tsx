import { day, duration, money, stops } from "../format";
import type { Offer, SearchReport } from "../types";

export const CATEGORIES = [
  ["cheapest", "Cheapest", "Lowest total cost"],
  ["best_value", "Best value", "Price, time and hassle combined"],
  ["fastest", "Fastest", "Least time travelling"],
] as const;

export function Highlights({ report, onOpen }: { report: SearchReport; onOpen: (id: string) => void }) {
  const find = (id: string | null) => report.offers.find((o) => o.id === id);
  return (
    <section className="grid gap-3 md:grid-cols-3" aria-label="Best options">
      {CATEGORIES.map(([key, title, hint]) => {
        const offer: Offer | undefined = find(report.highlights[key]);
        if (!offer) return null;
        const ends = offer.legs.map((l) => day(l.segments[0].departs_at)).join(" to ");
        return (
          <button key={key} onClick={() => onOpen(offer.id)} className="card cursor-pointer p-4 text-left hover:border-accent">
            <span className="text-sm font-semibold">{title}</span>
            <span className="block text-xs text-soft">{hint}</span>
            <span className="mt-2 block text-3xl font-semibold tabular-nums">{money(offer.total_cost, offer.currency)}</span>
            {offer.ground_cost > 0 && (
              <span className="block text-xs text-soft">includes about {money(offer.ground_cost, offer.currency)} ground transport</span>
            )}
            <span className="mt-1 block text-sm">{ends}</span>
            <span className="block text-sm text-soft">
              {duration(offer.duration_minutes)} in total, {stops(offer.stops).toLowerCase()}
              {offer.ticketing === "separate" && <span className="text-warn">, separate tickets</span>}
              {!offer.verified && ", not verified"}
            </span>
          </button>
        );
      })}
    </section>
  );
}
