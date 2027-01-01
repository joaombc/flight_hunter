import type { FoundSearch } from "./google/types";
import type { Airport, SearchRequest } from "./types";

export const inDays = (n: number) => new Date(Date.now() + n * 86_400_000).toISOString().slice(0, 10);

const WEIGHTS = { value_of_hour: 12, cost_per_stop: 25, self_transfer_risk: 120 };
type Weights = typeof WEIGHTS;

/** The user's own "Best value" weights, kept in this browser. */
export function loadWeights(): Weights {
  try {
    const kept = JSON.parse(localStorage.getItem("weights") ?? "{}");
    return Object.fromEntries(Object.entries(WEIGHTS).map(([k, normal]) => [k, typeof kept[k] === "number" && kept[k] >= 0 ? kept[k] : normal])) as Weights;
  } catch {
    return WEIGHTS;
  }
}

export const saveWeights = ({ value_of_hour, cost_per_stop, self_transfer_risk }: Weights) =>
  localStorage.setItem("weights", JSON.stringify({ value_of_hour, cost_per_stop, self_transfer_risk }));

export function initialRequest(found: FoundSearch): SearchRequest {
  return {
    origin: found.origin ?? "",
    destination: found.destination ?? "",
    departure_date: found.departure_date ?? inDays(60),
    return_date: found.return_date !== undefined ? found.return_date : inDays(74),
    return_from: null,
    adults: found.adults ?? 1,
    children: found.children ?? 0,
    infants_in_seat: found.infants_in_seat ?? 0,
    infants_on_lap: found.infants_on_lap ?? 0,
    cabin: found.cabin ?? "economy",
    max_stops: found.max_stops ?? null,
    currency: found.reference_currency ?? (navigator.language === "pt-BR" ? "BRL" : "USD"),
    market: "US",
    departure_days_before: 14,
    departure_days_after: 14,
    return_days_before: 14,
    return_days_after: 14,
    stay_tolerance: 3,
    any_dates: Boolean(found.origin && found.destination && !found.departure_date),
    stay_min: 7,
    stay_max: 30,
    deals: null,
    deals_month: 0,
    nearby_airports: true,
    separate_tickets: true,
    ...loadWeights(),
    reference_price: found.reference_price ?? null,
    reference_currency: found.reference_currency ?? null,
  };
}

/** The search passed by the extension in the address. Anything unreadable counts as an empty form. */
export function foundInHash(hash: string): FoundSearch & { saved?: number } {
  try {
    const value = JSON.parse(decodeURIComponent(hash.replace(/^#/, "")));
    return value && typeof value === "object" ? value : {};
  } catch {
    return {};
  }
}

const TRIP_FIELDS = [
  "origin", "destination", "departure_date", "return_date", "return_from", "cabin", "max_stops",
  "adults", "children", "infants_in_seat", "infants_on_lap",
] as const;

/** What changes in the form when the user says when, or where, to travel. */
export const MODES = {
  dates: ["I have dates", { any_dates: false, deals: null }],
  any: ["Any dates, find the cheapest", { any_dates: true, deals: null, stay_min: 7, stay_max: 30 }],
  deals: ["Deals to anywhere", { any_dates: false, deals: "country", stay_min: 7, stay_max: 7 }],
} as const;
export const modeOf = (r: SearchRequest): keyof typeof MODES => (r.deals ? "deals" : r.any_dates ? "any" : "dates");

/** The Google Flights price only applies to the trip it was read for. */
export function prepare(request: SearchRequest, asFound: SearchRequest, airports: Airport[]): SearchRequest {
  const sameTrip = TRIP_FIELDS.every((k) => request[k] === asFound[k]);
  return {
    ...request,
    market: airports.find((a) => a.code === request.origin)?.country ?? "US",
    return_from: (request.return_date && request.return_from) || null,
    // Hidden in the form when any date will do, so an emptied field must not block the search.
    ...((request.any_dates || request.deals) && { departure_date: request.departure_date || inDays(60) }),
    ...((!sameTrip || request.any_dates || request.deals) && { reference_price: null, reference_currency: null }),
  };
}
