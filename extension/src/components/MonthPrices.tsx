import { day, daysBetween, money } from "../format";
import type { DatePrice, Offer, SearchRequest } from "../types";

interface Props {
  dates: DatePrice[];
  offers: Offer[];
  request: SearchRequest;
  onPick: (departure: string, back: string | null) => void;
}

/** The cheapest fare of each departure month, in date order. */
export function cheapestByMonth(dates: DatePrice[]): DatePrice[] {
  const months = new Map<string, DatePrice>();
  for (const d of dates) {
    const key = d.departure_date.slice(0, 7);
    if (!months.has(key) || months.get(key)!.price > d.price) months.set(key, d);
  }
  return [...months.values()].sort((a, b) => a.departure_date.localeCompare(b.departure_date));
}

/** Calendar prices can be out of date: only a real flight on those days, at that price, confirms one. */
export const isConfirmed = (d: DatePrice, offers: Offer[]) =>
  offers.some((o) =>
    o.price <= d.price + 1 &&
    o.legs[0].segments[0].departs_at.slice(0, 10) === d.departure_date &&
    (o.legs[1]?.segments[0].departs_at.slice(0, 10) ?? null) === d.return_date);

export function MonthPrices({ dates, offers, request, onPick }: Props) {
  const months = cheapestByMonth(dates);
  const low = Math.min(...months.map((m) => m.price));
  return (
    <section className="card p-4" aria-labelledby="months-title">
      <h2 id="months-title" className="font-semibold">Cheapest by month</h2>
      <p className="text-sm text-soft">Lowest fare found for each departure month, in {request.currency} for the whole party. Unconfirmed prices come from a fare calendar and may be gone: pick one to check it.</p>
      <ul className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {months.map((m) => (
          <li key={m.departure_date}>
            <button className={`h-full w-full cursor-pointer rounded border p-3 text-left hover:border-accent ${m.price === low ? "border-accent" : "border-line"}`}
              onClick={() => onPick(m.departure_date, m.return_date)}>
              <span className="block text-sm text-soft">{day(m.departure_date, { month: "long", year: "numeric" })}</span>
              <span className={`block font-semibold ${m.price === low ? "text-good" : ""}`}>{money(m.price, request.currency)}</span>
              <span className="block text-xs text-soft">
                {day(m.departure_date)}{m.return_date && ` to ${day(m.return_date)}, ${daysBetween(m.departure_date, m.return_date)} days`}
              </span>
              <span className={`block text-xs ${isConfirmed(m, offers) ? "text-good" : "text-warn"}`}>
                {isConfirmed(m, offers) ? "Flight found" : "Not confirmed"}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
