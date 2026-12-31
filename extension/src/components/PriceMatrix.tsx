import { useMemo, useState } from "react";
import { day, daysBetween, money } from "../format";
import type { DatePrice, SearchRequest } from "../types";

interface Props {
  dates: DatePrice[];
  request: SearchRequest;
  onPick: (departure: string, back: string | null) => void;
}

/** Trip lengths down, departure days across. Stronger colour means cheaper. */
export function PriceMatrix({ dates, request, onPick }: Props) {
  const [picked, setPicked] = useState<DatePrice | null>(null);
  const { days, stays, cells, low, high } = useMemo(() => {
    const cells = new Map<string, DatePrice>();
    const stay = (d: DatePrice) => (d.return_date ? daysBetween(d.departure_date, d.return_date) : 0);
    for (const d of dates) {
      const key = `${stay(d)}|${d.departure_date}`;
      if (!cells.has(key) || cells.get(key)!.price > d.price) cells.set(key, d);
    }
    const prices = dates.map((d) => d.price);
    return {
      cells,
      days: [...new Set(dates.map((d) => d.departure_date))].sort(),
      stays: [...new Set(dates.map(stay))].sort((a, b) => a - b),
      low: Math.min(...prices),
      high: Math.max(...prices),
    };
  }, [dates]);

  const strength = (price: number) => (high === low ? 0 : Math.round(((high - price) / (high - low)) ** 2 * 45));
  const pair = (d: DatePrice) => day(d.departure_date) + (d.return_date ? ` to ${day(d.return_date)}` : "");
  const shown = picked && dates.includes(picked) ? picked : dates.reduce((a, b) => (b.price < a.price ? b : a));

  return (
    <section className="card p-4" aria-labelledby="matrix-title">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="matrix-title" className="font-semibold">Price by date</h2>
          <p className="text-sm text-soft">Lowest fare per departure day{request.return_date && " and trip length"}. Stronger colour is cheaper.</p>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span>
            {picked === shown ? "Selected" : "Cheapest"}: <strong>{pair(shown)}</strong>, {money(shown.price, request.currency)}
            {shown.freshness === "cached" && <span className="text-soft"> (cached)</span>}
          </span>
          <button className="btn btn-plain h-8 px-3" onClick={() => onPick(shown.departure_date, shown.return_date)}>Use these dates</button>
        </div>
      </div>
      <div className="mt-3 overflow-x-auto pb-1">
        <table className="border-separate border-spacing-0.5 text-xs tabular-nums">
          <thead>
            <tr>
              <th scope="col" className="sticky left-0 z-10 bg-card pr-2 text-left font-medium text-soft">{request.return_date ? "Days away" : ""}</th>
              {days.map((d) => (
                <th key={d} scope="col" className="min-w-13 px-1 pb-1 font-normal text-soft">
                  <span className="block">{day(d, { weekday: "short" })}</span>
                  <span className="block whitespace-nowrap text-ink">{day(d)}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {stays.map((s) => (
              <tr key={s}>
                <th scope="row" className="sticky left-0 z-10 bg-card pr-2 text-left font-medium">{request.return_date ? s : "One way"}</th>
                {days.map((d) => {
                  const cell = cells.get(`${s}|${d}`);
                  if (!cell) return <td key={d} className="h-9 text-center text-soft">–</td>;
                  const asked = cell.departure_date === request.departure_date && cell.return_date === request.return_date;
                  return (
                    <td key={d} className="p-0">
                      <button
                        onClick={() => setPicked(cell)}
                        title={`${pair(cell)}: ${money(cell.price, request.currency)}${asked ? " (your dates)" : ""}`}
                        aria-pressed={picked === cell}
                        className={`h-9 w-full cursor-pointer rounded px-1 ${cell.price === low ? "font-bold" : ""} ${
                          picked === cell ? "outline-2 outline-accent" : asked ? "outline-2 outline-dashed outline-soft" : ""}`}
                        style={{ background: `color-mix(in srgb, var(--accent) ${strength(cell.price)}%, var(--page))` }}
                      >
                        {Math.round(cell.price).toLocaleString("en-US")}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-soft">Prices in {request.currency} for the whole party. A dashed outline marks the dates you asked for.</p>
    </section>
  );
}
