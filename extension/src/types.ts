// Mirrors backend/flight_hunter/models.py
import type { FoundSearch } from "./google/types";

export type Cabin = NonNullable<FoundSearch["cabin"]>;

export interface SearchRequest {
  origin: string;
  destination: string;
  departure_date: string;
  return_date: string | null;
  return_from: string | null;
  adults: number;
  children: number;
  infants_in_seat: number;
  infants_on_lap: number;
  cabin: Cabin;
  max_stops: number | null;
  currency: string;
  market: string;
  departure_days_before: number;
  departure_days_after: number;
  return_days_before: number;
  return_days_after: number;
  stay_tolerance: number;
  any_dates: boolean;
  stay_min: number;
  stay_max: number;
  deals: "country" | "near" | "far" | null;
  deals_month: number;
  nearby_airports: boolean;
  separate_tickets: boolean;
  value_of_hour: number;
  cost_per_stop: number;
  self_transfer_risk: number;
  reference_price: number | null;
  reference_currency: string | null;
}

export interface Segment {
  origin: string;
  destination: string;
  departs_at: string;
  arrives_at: string;
  carrier_code: string | null;
  carrier_name: string | null;
  flight_number: string | null;
  operated_by: string | null;
  logo_url: string | null;
}

export interface Leg {
  segments: Segment[];
  duration_minutes: number;
  stops: number;
  layovers: { airport: string; minutes: number; self_transfer: boolean; changes_airport: boolean }[];
}

export interface Offer {
  id: string;
  legs: Leg[];
  price: number;
  price_per_traveller: number;
  total_cost: number;
  currency: string;
  converted: boolean;
  original_price: number;
  original_currency: string;
  travellers: number;
  source: string;
  checked_at: string;
  freshness: "live" | "cached";
  verified: boolean;
  ticketing: "single" | "separate" | "unknown";
  baggage: { carry_on: number | null; checked: number | null };
  tickets: { source: string; route: string; price: number }[];
  ground_cost: number;
  ground_note: string | null;
  warnings: string[];
  also_seen: { source: string; price: number; currency: string }[];
  usual_low: number | null;
  usual_high: number | null;
  below_usual: number | null;
  savings: number | null;
  value_score: number;
  duration_minutes: number;
  stops: number;
}

export interface DatePrice {
  departure_date: string;
  return_date: string | null;
  price: number;
  source: string;
  freshness: "live" | "cached";
}

export interface SearchReport {
  id: string;
  request: SearchRequest;
  status: "running" | "done" | "failed";
  stage: string;
  baseline: { price: number; currency: string; origin: "google_flights_page" | "search"; source: string } | null;
  offers: Offer[];
  dates: DatePrice[];
  highlights: { cheapest: string | null; best_value: string | null; fastest: string | null };
  notices: string[];
  provider_errors: Record<string, string>;
  requests_used: Record<string, number>;
}

export interface MarketPrice {
  market: string;
  price: number | null;
  currency: string | null;
  original_price: number | null;
  original_currency: string | null;
  offer_id: string | null;
}

export interface SavedSearch {
  id: number;
  request: SearchRequest;
  target_price: number | null;
  watch: boolean;
  price: number | null;
  currency: string | null;
  departure_date: string | null;
  return_date: string | null;
  confirmed: boolean;
  place: string | null;
  checked_at: string | null;
  problem: string | null;
}

export interface Alert {
  id: number;
  saved_id: number;
  message: string;
  created_at: string;
  url: string | null;
}

export interface Features {
  email: boolean;
  planner: boolean;
}

export interface PricePoint {
  day: string;
  price: number;
}

export interface BookingLink {
  seller: string;
  kind: "airline" | "agency" | "search_page" | "airline_home";
  url: string;
  price: number | null;
  currency: string | null;
  covers: string;
  exact_flight: boolean;
  note: string | null;
}

export interface ProviderStatus {
  name: string;
  label: string;
  configured: boolean;
  signup_url: string;
  env_var: string;
  used_this_month: number;
  monthly_limit: number;
}

export interface Airport {
  code: string;
  city: string;
  country: string;
}
