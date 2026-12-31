import { useEffect, useState } from "react";
import { getHistory } from "../api";
import { day, daysBetween, money } from "../format";
import type { PricePoint, SearchRequest } from "../types";

const W = 720, H = 180, LEFT = 64, RIGHT = 16, TOP = 14, BOTTOM = 26;

/** Lowest fare seen on each day this route was searched. */
export function HistoryChart({ request }: { request: SearchRequest }) {
  const [points, setPoints] = useState<PricePoint[]>([]);
  const [active, setActive] = useState<number | null>(null);
  useEffect(() => {
    let live = true;
    getHistory(request).then((p) => live && setPoints(p), () => {});
    return () => { live = false; };
  }, [request]);

  if (!points.length) return null;
  if (points.length === 1) {
    return <p className="text-sm text-soft">Price history for this route starts today. A chart appears once it has been searched on two different days.</p>;
  }

  const prices = points.map((p) => p.price);
  const [min, max] = [Math.min(...prices), Math.max(...prices)];
  const pad = (max - min || max) * 0.15;
  const [low, high] = [Math.max(0, min - pad), max + pad];
  const span = daysBetween(points[0].day, points[points.length - 1].day);
  const x = (p: PricePoint) => LEFT + (daysBetween(points[0].day, p.day) / span) * (W - LEFT - RIGHT);
  const y = (price: number) => TOP + ((high - price) / (high - low)) * (H - TOP - BOTTOM);
  const shown = active === null ? null : points[active];
  const nearest = (clientX: number, box: DOMRect) => {
    const at = ((clientX - box.left) / box.width) * W;
    return points.reduce((best, p, i) => (Math.abs(x(p) - at) < Math.abs(x(points[best]) - at) ? i : best), 0);
  };

  return (
    <section className="card p-4" aria-labelledby="history-title">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 id="history-title" className="font-semibold">Price history</h2>
          <p className="text-sm text-soft">Lowest fare seen on each day you searched {request.origin} to {request.destination}, whatever the travel dates.</p>
        </div>
        <p className="text-sm tabular-nums" aria-live="polite">
          {shown ? <>{day(shown.day)}: <strong>{money(shown.price, request.currency)}</strong></> : <>Lowest so far: <strong>{money(min, request.currency)}</strong></>}
        </p>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="mt-2 w-full max-w-4xl" role="img" aria-label={`Prices from ${money(min, request.currency)} to ${money(max, request.currency)}`}
        onPointerMove={(e) => setActive(nearest(e.clientX, e.currentTarget.getBoundingClientRect()))} onPointerLeave={() => setActive(null)}>
        {[...new Set([max, min])].map((p) => (
          <g key={p}>
            <line x1={LEFT} x2={W - RIGHT} y1={y(p)} y2={y(p)} stroke="var(--line)" />
            <text x={LEFT - 8} y={y(p) + 4} textAnchor="end" fontSize="12" fill="var(--soft)">{money(p, request.currency)}</text>
          </g>
        ))}
        {shown && <line x1={x(shown)} x2={x(shown)} y1={TOP} y2={H - BOTTOM} stroke="var(--soft)" />}
        <polyline points={points.map((p) => `${x(p)},${y(p.price)}`).join(" ")} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" />
        {points.map((p, i) => <circle key={p.day} cx={x(p)} cy={y(p.price)} r={i === active ? 6 : 4} fill="var(--accent)" stroke="var(--card)" strokeWidth="2" />)}
        <text x={LEFT} y={H - 6} fontSize="12" fill="var(--soft)">{day(points[0].day)}</text>
        <text x={W - RIGHT} y={H - 6} textAnchor="end" fontSize="12" fill="var(--soft)">{day(points[points.length - 1].day)}</text>
      </svg>
      <details className="text-sm">
        <summary className="cursor-pointer text-soft">Show as a table</summary>
        <table className="mt-2 tabular-nums">
          <thead><tr className="text-left text-soft"><th scope="col" className="pr-6 font-medium">Day searched</th><th scope="col" className="font-medium">Lowest fare</th></tr></thead>
          <tbody>{points.map((p) => <tr key={p.day}><td className="pr-6">{day(p.day, { year: "numeric", month: "short", day: "numeric" })}</td><td>{money(p.price, request.currency)}</td></tr>)}</tbody>
        </table>
      </details>
    </section>
  );
}
