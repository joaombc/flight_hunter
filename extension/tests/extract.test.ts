import { expect, test } from "vitest";
import { parseShownDate, readSearch } from "../src/google/extract";
import { decodeTfs } from "../src/google/tfs";

// Copied from the address bar of Google Flights on 2026-12-31.
const ROUND_TRIP =
  "CBwQAhoeEgoyMDI3LTAzLTEwagcIARIDQlNCcgcIARIDSEtHGh4SCjIwMjctMDMtMjNqBwgBEgNIS0dyBwgBEgNCU0JAAUgBcAGCAQsI____________AZgBAQ";
const FAMILY_BUSINESS = "CBwQAhoeEgoyMDI3LTAzLTEwagcIARIDQlNCcgcIARIDSEtHQAFAAkAESANwAYIBCwj___________8BmAEC";
const TODAY = new Date(2026, 11, 31);

function page(lang: string, [from, to]: string[], dates: string[], cabin: string, pax: string, prices: string[], cur: string) {
  const doc = document.implementation.createHTMLDocument();
  doc.documentElement.lang = lang;
  doc.body.innerHTML = `
    <div role="combobox">x</div><div role="combobox">${cabin}</div>
    <button aria-label="${pax}">1</button>
    <input aria-label="${from}"><input aria-label="Where else?"><input aria-label="${to}">
    ${dates.map(() => "<input>").join("")}
    ${prices.map((p) => `<span aria-label="${p}"></span>`).join("")}
    <button>${cur}</button>`;
  const inputs = [...doc.querySelectorAll("input")].slice(3);
  dates.forEach((d, i) => (inputs[i].value = d));
  return doc;
}
const english = (dates: string[]) =>
  page("en", ["Where from? Brasília BSB", "Where to? Hong Kong HKG"], dates, "Economy",
    "1 passenger, change number of passengers.", ["1603 US dollars", "1273 US dollars", "3 stops"], "Currency USD");

test("decodes a round trip from the URL", () => {
  expect(decodeTfs(ROUND_TRIP)).toEqual({
    origin: "BSB", destination: "HKG", departure_date: "2027-03-10", return_date: "2027-03-23", cabin: "economy",
    adults: 1, children: 0, infants_in_seat: 0, infants_on_lap: 0,
  });
});

test("decodes travellers, cabin and one way from the URL", () => {
  expect(decodeTfs(FAMILY_BUSINESS)).toMatchObject({
    return_date: null, cabin: "business", adults: 1, children: 1, infants_on_lap: 1,
  });
});

test("returns nothing for damaged URLs", () => {
  for (const bad of ["", "!!!", "AAAA", ROUND_TRIP.slice(0, 40)]) expect(decodeTfs(bad)).toBeNull();
});

test("reads an English page without tfs", () => {
  const doc = english(["Wed, Mar 10", "Wed, Mar 24", "Wed, Mar 10", "Wed, Mar 24"]);
  expect(readSearch("https://www.google.com/travel/flights?q=x", doc, TODAY)).toEqual({
    origin: "BSB", destination: "HKG", departure_date: "2027-03-10", return_date: "2027-03-24",
    cabin: "economy", adults: 1, reference_price: 1273, reference_currency: "USD",
  });
});

test("reads a Portuguese page without tfs", () => {
  const doc = page("pt-BR", ["De onde? Brasília BSB", "Para onde? Hong Kong HKG"], ["qua., 10 de mar.", "qua., 24 de mar."],
    "Executiva", "2 passageiros, mudar número de passageiros", ["7276 Reais brasileiros"], "MoedaBRL");
  expect(readSearch("https://www.google.com/travel/flights", doc, TODAY)).toMatchObject({
    departure_date: "2027-03-10", return_date: "2027-03-24", cabin: "business", adults: 2,
    reference_price: 7276, reference_currency: "BRL",
  });
});

test("the URL wins over labels, and an empty page gives an empty search", () => {
  const url = `https://www.google.com/travel/flights/search?tfs=${ROUND_TRIP}`;
  expect(readSearch(url, english(["Wed, Mar 10", "Wed, Mar 24"]), TODAY).return_date).toBe("2027-03-23");
  const blank = document.implementation.createHTMLDocument();
  expect(readSearch("https://www.google.com/travel/flights", blank, TODAY)).toEqual({});
});

test("shown dates roll over to next year", () => {
  expect(parseShownDate("Thu, Dec 31", "en", TODAY)).toBe("2026-12-31");
  expect(parseShownDate("Fri, Jan 1", "en", TODAY)).toBe("2027-01-01");
  expect(parseShownDate("Brasília", "pt-BR", TODAY)).toBeUndefined();
});
