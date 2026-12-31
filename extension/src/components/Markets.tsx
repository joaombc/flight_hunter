import { useState } from "react";
import { compareMarkets, getBooking } from "../api";
import { money } from "../format";
import type { BookingLink, MarketPrice, Offer } from "../types";

const country = (code: string) => new Intl.DisplayNames(["en"], { type: "region" }).of(code) ?? code;
type Booking = { links: BookingLink[]; problems: string[] };

/** The same flights priced as if bought in other countries. */
export function Markets({ offer, searchId, onLinks }: { offer: Offer; searchId: string; onLinks: (b: Booking) => void }) {
  const [state, setState] = useState<{ markets: MarketPrice[]; problems: string[] } | "loading" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const compare = () => {
    setState("loading");
    setError(null);
    compareMarkets(searchId, offer.id).then(setState, (e: Error) => { setError(e.message); setState(null); });
  };
  const open = (id: string) => {
    setError(null);
    getBooking(searchId, id).then(onLinks, (e: Error) => setError(e.message));
  };

  if (!state || state === "loading") {
    return (
      <div>
        <button className="btn btn-plain h-9 px-3" disabled={state === "loading"} onClick={compare}>{state ? "Comparing…" : "Compare prices by country"}</button>
        {error && <p className="mt-1 text-warn">{error}</p>}
      </div>
    );
  }
  return (
    <div className="text-ink">
      <p className="font-medium">Price by country of purchase</p>
      <ul className="mt-1 divide-y divide-line">
        {state.markets.map((m) => (
          <li key={m.market} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
            <span>{country(m.market)}</span>
            {m.price !== null && m.currency && m.offer_id ? (
              <span className="flex items-center gap-3 tabular-nums">
                {money(m.price, m.currency)}
                {m.original_currency && m.original_currency !== m.currency && m.original_price !== null && <span className="text-soft">{money(m.original_price, m.original_currency)}</span>}
                <button className="cursor-pointer text-accent underline" onClick={() => open(m.offer_id!)}>Booking options</button>
              </span>
            ) : <span className="text-soft">These flights were not offered</span>}
          </li>
        ))}
      </ul>
      {[...state.problems, error].filter(Boolean).map((p) => <p key={p} className="text-warn">{p}</p>)}
      <p className="mt-1 text-xs text-soft">Buying in another currency can add card fees and taxes such as Brazil's IOF, and some sellers only accept cards from their own country.</p>
    </div>
  );
}
