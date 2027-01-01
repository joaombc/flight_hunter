import { useState } from "react";
import { getBooking } from "../api";
import { ago, day, daysBetween, duration, money, stops, time } from "../format";
import { Markets } from "./Markets";
import type { BookingLink, Leg, Offer, Segment } from "../types";

const TICKETS = {
  single: ["One ticket", "The airline protects your connections."],
  separate: ["Separate tickets", "Connections between tickets are not protected."],
  unknown: ["Ticket type not stated", "The source does not say if connections are protected. Check before paying."],
} as const;

const bags = ({ carry_on, checked }: Offer["baggage"]) => {
  const part = (n: number | null, name: string) => (n === null ? `${name}: not stated` : n ? `${n} ${name}` : `no ${name}`);
  return carry_on === null && checked === null ? "Baggage not stated" : `${part(carry_on, "carry-on")}, ${part(checked, "checked bag")}`;
};

function Logo({ segment }: { segment: Segment }) {
  const [broken, setBroken] = useState(false);
  const code = segment.carrier_code ?? "";
  const src = segment.logo_url ?? (/^[A-Z0-9]{2}$/.test(code) ? `https://www.gstatic.com/flights/airline_logos/70px/${code}.png` : null);
  if (!src || broken) return <span className="grid size-8 place-items-center rounded bg-page text-xs font-semibold">{code || "?"}</span>;
  return <img src={src} alt="" className="size-8 rounded bg-white object-contain p-0.5" onError={() => setBroken(true)} />;
}

function LegRow({ leg }: { leg: Leg }) {
  const first = leg.segments[0];
  const last = leg.segments[leg.segments.length - 1];
  const later = daysBetween(first.departs_at, last.arrives_at);
  const airlines = [...new Set(leg.segments.map((s) => s.carrier_name ?? s.carrier_code ?? "Unknown airline"))].join(", ");
  return (
    <div className="grid grid-cols-[2rem_1fr] items-center gap-x-3 gap-y-1 sm:grid-cols-[2rem_1.5fr_1fr_1.3fr]">
      <Logo segment={first} />
      <div className="min-w-0">
        <p className="font-medium tabular-nums">
          {time(first.departs_at)} – {time(last.arrives_at)}
          {later !== 0 && <sup className="ml-0.5 text-soft">{later > 0 && "+"}{later}</sup>}
          <span className="ml-2 font-normal text-soft">{day(first.departs_at, { weekday: "short", month: "short", day: "numeric" })}</span>
        </p>
        <p className="truncate text-xs text-soft" title={airlines}>{airlines}</p>
      </div>
      <div className="col-start-2 text-sm sm:col-start-auto">
        <p className="tabular-nums">{duration(leg.duration_minutes)}</p>
        <p className="text-xs text-soft">{first.origin} – {last.destination}</p>
      </div>
      <div className="col-start-2 text-sm sm:col-start-auto">
        <p>{stops(leg.stops)}</p>
        <p className="text-xs text-soft">
          {leg.layovers.map((l) => `${duration(l.minutes)} ${l.airport}${l.self_transfer ? " (self-transfer)" : ""}`).join(", ")}
        </p>
      </div>
    </div>
  );
}

const ACTION = {
  airline: "Book Direct with Airline",
  agency: "Open agency",
  search_page: "Open Google Flights",
  airline_home: "Go to airline website",
} as const;

function Links({ links, problems }: { links: BookingLink[]; problems: string[] }) {
  return (
    <div className="mt-3 space-y-2">
      {problems.map((p) => <p key={p} className="text-sm text-warn">Some links could not be loaded. {p}</p>)}
      {!links.length && <p className="text-sm">No booking link was found. Search for these flight numbers on the airline's own website.</p>}
      <ul className="divide-y divide-line">
        {links.map((l, i) => (
          <li key={i} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <div className="text-sm">
              <strong>{l.seller}</strong> <span className="text-soft">{l.covers}</span>
              {l.note && <p className="text-xs text-soft">{l.note}</p>}
            </div>
            <div className="flex items-center gap-3">
              {l.price !== null && l.currency && <span className="text-sm tabular-nums">{money(l.price, l.currency)}</span>}
              <a className={`btn h-9 ${l.kind === "airline" ? "btn-main" : "btn-plain"}`} href={l.url} target="_blank" rel="noreferrer">{ACTION[l.kind]}</a>
            </div>
          </li>
        ))}
      </ul>
      <p className="text-xs text-soft">The price on the seller's checkout page is the final one.</p>
    </div>
  );
}

export function OfferCard({ offer, searchId, tags, place }: { offer: Offer; searchId: string; tags: string[]; place?: string }) {
  const [open, setOpen] = useState(false);
  const [booking, setBooking] = useState<{ links: BookingLink[]; problems: string[] } | "loading" | string | null>(null);
  const [ticket, ticketNote] = TICKETS[offer.ticketing];

  const [out, home] = offer.legs;
  const homeFrom = home && home.segments[0].origin !== out.segments[out.segments.length - 1].destination ? home.segments[0].origin : null;

  const loadLinks = () => {
    setBooking("loading");
    getBooking(searchId, offer.id).then(setBooking, (e: Error) => setBooking(e.message));
  };

  return (
    <li className="card p-4" id={`offer-${offer.id}`}>
      <div className="flex flex-col gap-4 lg:flex-row">
        <div className="min-w-0 flex-1 space-y-3">
          {tags.length > 0 && <p className="text-xs font-semibold text-accent">{tags.join(" · ")}</p>}
          {place && <h3 className="font-semibold">{place}</h3>}
          {offer.legs.map((leg, i) => <LegRow key={i} leg={leg} />)}
        </div>
        <div className="flex items-end justify-between gap-3 border-line lg:w-52 lg:flex-col lg:border-l lg:pl-4 lg:text-right">
          <div className="lg:w-full">
            <p className="text-2xl font-semibold tabular-nums">{money(offer.price, offer.currency)}</p>
            <p className="text-xs text-soft">
              {offer.legs.length === 2 ? (homeFrom ? `home from ${homeFrom}` : "round trip") : "one way"}
              {offer.travellers > 1 && `, ${money(offer.price_per_traveller, offer.currency)} each`}
            </p>
            {offer.ground_cost > 0 && <p className="text-xs text-soft">+ about {money(offer.ground_cost, offer.currency)} ground transport (estimate)</p>}
            {offer.below_usual !== null && offer.usual_low !== null && (
              <p className="text-sm font-medium text-good">{offer.below_usual}% below the usual low of {money(offer.usual_low, offer.currency)}</p>
            )}
            {offer.savings !== null && Math.abs(offer.savings) >= 1 && (
              <p className={`text-sm font-medium ${offer.savings > 0 ? "text-good" : "text-soft"}`}>
                {money(Math.abs(offer.savings), offer.currency)} {offer.savings > 0 ? "less" : "more"} than your original search
              </p>
            )}
          </div>
          {!booking || booking === "loading" ? (
            <button className="btn btn-main" onClick={loadLinks} disabled={booking === "loading"}>{booking ? "Finding links…" : "Booking options"}</button>
          ) : null}
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        <span className={`chip ${offer.ticketing === "separate" ? "border-warn text-warn" : ""}`} title={ticketNote}>{ticket}</span>
        <span className="chip">{offer.verified ? "Fare verified by source" : "Fare not verified"}</span>
        <span className="chip">{offer.freshness === "live" ? "Live" : "Cached"}, checked {ago(offer.checked_at)}</span>
        <span className="chip">{bags(offer.baggage)}</span>
        <span className="chip">Source: {offer.source}</span>
        <button className="ml-auto cursor-pointer text-sm text-accent" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide details" : "Details"}</button>
      </div>

      {(offer.warnings.length > 0 || offer.ground_note) && (
        <ul className="mt-3 space-y-1 rounded-lg bg-warn-bg px-3 py-2 text-sm text-warn">
          {[offer.ground_note, ...offer.warnings].filter(Boolean).map((w) => <li key={w}>{w}</li>)}
        </ul>
      )}

      {open && (
        <div className="mt-3 grid gap-4 border-t border-line pt-3 text-sm md:grid-cols-2">
          {offer.legs.map((leg, i) => (
            <ol key={i} className="space-y-1.5">
              <li className="font-medium">{i ? "Return" : "Outbound"}</li>
              {leg.segments.map((s, j) => (
                <li key={j} className="tabular-nums">
                  {s.carrier_code} {s.flight_number}: {s.origin} {day(s.departs_at)} {time(s.departs_at)} – {s.destination} {day(s.arrives_at)} {time(s.arrives_at)}
                  {s.operated_by && s.operated_by !== s.carrier_name && <span className="text-soft">, operated by {s.operated_by}</span>}
                </li>
              ))}
            </ol>
          ))}
          <div className="space-y-1 text-soft md:col-span-2">
            <p>{ticketNote}</p>
            {offer.usual_low !== null && offer.usual_high !== null && (
              <p>Usual price on this route: {money(offer.usual_low, offer.currency)} to {money(offer.usual_high, offer.currency)}, estimated by {offer.source} for any travel date.</p>
            )}
            {offer.tickets.length > 1 && <p>Tickets: {offer.tickets.map((t) => `${t.route} ${money(t.price, offer.currency)} (${t.source})`).join(" + ")}</p>}
            {offer.converted && offer.original_currency !== "mixed" && (
              <p>Converted from {money(offer.original_price, offer.original_currency)} at the ECB daily rate. Your card will use its own rate and may add fees.</p>
            )}
            {offer.converted && offer.original_currency === "mixed" && <p>Converted at the ECB daily rate. Your card will use its own rate and may add fees.</p>}
            {offer.also_seen.map((s) => <p key={s.source}>Also seen at {s.source} for {money(s.price, s.currency)}</p>)}
            {offer.ticketing !== "separate" && <Markets offer={offer} searchId={searchId} onLinks={setBooking} />}
          </div>
        </div>
      )}

      {booking && booking !== "loading" && (typeof booking === "string"
        ? <p className="mt-3 text-sm text-warn">{booking} <button className="cursor-pointer underline" onClick={loadLinks}>Try again</button></p>
        : <Links {...booking} />)}
    </li>
  );
}
