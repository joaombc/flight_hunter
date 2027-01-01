import type { Offer } from "./types";

export const money = (amount: number, currency: string) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency, maximumFractionDigits: 0 }).format(amount);

export const duration = (minutes: number) => {
  const h = Math.floor(minutes / 60);
  return [h && `${h}h`, minutes % 60 && `${minutes % 60}m`].filter(Boolean).join(" ") || "0m";
};

export const time = (iso: string) => iso.slice(11, 16);

/** Dates are plain calendar days: parse and print in UTC so that the user's time zone cannot shift them. */
export const day = (iso: string, options: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" }) =>
  new Date(iso.slice(0, 10) + "T00:00:00Z").toLocaleDateString("en-US", { timeZone: "UTC", ...options });

export const daysBetween = (from: string, to: string) =>
  Math.round((Date.parse(to.slice(0, 10)) - Date.parse(from.slice(0, 10))) / 86_400_000);

export const stops = (n: number) => (n === 0 ? "Nonstop" : n === 1 ? "1 stop" : `${n} stops`);

export const ago = (iso: string) => {
  const minutes = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 60_000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 48 * 60) return `${Math.round(minutes / 60)} h ago`;
  return `${Math.round(minutes / 1440)} days ago`;
};

export const SORTS = {
  price: ["Cheapest", (a: Offer, b: Offer) => a.total_cost - b.total_cost],
  deal: ["Biggest discount", (a: Offer, b: Offer) => (b.below_usual ?? 0) - (a.below_usual ?? 0) || a.total_cost - b.total_cost],
  value: ["Best value", (a: Offer, b: Offer) => a.value_score - b.value_score],
  duration: ["Shortest", (a: Offer, b: Offer) => a.duration_minutes - b.duration_minutes],
  stops: ["Fewest stops", (a: Offer, b: Offer) => a.stops - b.stops || a.total_cost - b.total_cost],
  date: [
    "Departure date",
    (a: Offer, b: Offer) =>
      a.legs[0].segments[0].departs_at.localeCompare(b.legs[0].segments[0].departs_at) || a.total_cost - b.total_cost,
  ],
} as const;
export type Sort = keyof typeof SORTS;
