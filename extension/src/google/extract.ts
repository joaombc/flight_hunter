/**
 * Reads the search from a Google Flights page without relying on CSS class names.
 * 1. the `tfs` URL parameter; 2. accessibility labels, which screen readers depend on; 3. the user's form.
 */
import { decodeTfs } from "./tfs";
import type { FoundSearch } from "./types";

const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").replace(/\./g, "").toLowerCase();

/** "Wed, Mar 10" or "qua., 10 de mar." in the page's language. The year is not shown, so take the next one. */
export function parseShownDate(value: string, lang: string, today = new Date()): string | undefined {
  const day = Number(value.match(/\d{1,2}/)?.[0]);
  if (!day) return;
  const words = plain(value).split(/[^\p{L}]+/u);
  for (let month = 0; month < 12; month++) {
    const names = (["short", "long"] as const).map((style) =>
      plain(new Intl.DateTimeFormat(lang, { month: style }).format(new Date(2027, month, 1))),
    );
    if (!words.some((w) => names.includes(w))) continue;
    const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    let date = new Date(today.getFullYear(), month, day);
    if (date < start) date = new Date(today.getFullYear() + 1, month, day);
    if (date.getMonth() !== month) return;
    return `${date.getFullYear()}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
  }
}

const CABIN_WORDS: [RegExp, FoundSearch["cabin"]][] = [
  [/premium/, "premium_economy"],
  [/business|executiva|ejecutiva/, "business"],
  [/first|primeira|primera/, "first"],
  [/economy|economica|turista/, "economy"],
];

export function readLabels(doc: Document, today = new Date()): FoundSearch {
  const lang = doc.documentElement.lang || "en";
  const inputs = [...doc.querySelectorAll<HTMLInputElement>("input")];
  const found: FoundSearch = {};

  // "Where from? Brasília BSB": the label ends with the airport code in every language.
  const codes = inputs.flatMap((i) => i.getAttribute("aria-label")?.match(/\s([A-Z]{3})$/)?.[1] ?? []);
  [found.origin, found.destination] = codes;

  const dates = inputs.map((i) => i.value && parseShownDate(i.value, lang, today)).filter(Boolean) as string[];
  if (dates.length) {
    found.departure_date = dates[0];
    found.return_date = dates.find((d) => d > dates[0]) ?? null;
  }

  for (const box of doc.querySelectorAll('[role="combobox"]')) {
    const words = plain(box.textContent ?? "");
    const cabin = CABIN_WORDS.find(([pattern]) => pattern.test(words))?.[1];
    if (cabin) {
      found.cabin = cabin;
      break;
    }
  }
  // The label only gives the total. The form lets the user split it into adults and children.
  for (const button of doc.querySelectorAll("button[aria-label]")) {
    const total = button.getAttribute("aria-label")!.match(/^(\d) (?:passenger|passageiro|pasajero)/i)?.[1];
    if (total) {
      found.adults = Number(total);
      break;
    }
  }
  return found;
}

/** Lowest fare on the page, from labels such as "1273 US dollars". Only used when the currency is known too. */
export function readPrice(doc: Document): Pick<FoundSearch, "reference_price" | "reference_currency"> {
  const currency = [...doc.querySelectorAll("button")]
    .map((b) => b.textContent?.trim().match(/([A-Z]{3})$/)?.[1])
    .find(Boolean);
  const prices = [...doc.querySelectorAll("[aria-label]")]
    .map((e) => e.getAttribute("aria-label")!.match(/^(\d{2,7}) \p{L}[\p{L}\s]{3,30}$/u)?.[1])
    .filter(Boolean)
    .map(Number);
  return currency && prices.length ? { reference_price: Math.min(...prices), reference_currency: currency } : {};
}

export function readSearch(url: string, doc: Document, today = new Date()): FoundSearch {
  const tfs = new URL(url).searchParams.get("tfs");
  const known = (o: object) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined));
  return { ...known(readLabels(doc, today)), ...known((tfs && decodeTfs(tfs)) || {}), ...readPrice(doc) };
}
