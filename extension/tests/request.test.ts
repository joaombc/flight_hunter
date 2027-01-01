import { expect, test } from "vitest";
import { duration, money, SORTS } from "../src/format";
import { cheapestByMonth, isConfirmed } from "../src/components/MonthPrices";
import { describe as describeSearch } from "../src/components/SavedSearches";
import { foundInHash, initialRequest, loadWeights, MODES, modeOf, prepare, saveWeights } from "../src/request";
import type { DatePrice, Offer } from "../src/types";

const found = {
  origin: "BSB", destination: "HKG", departure_date: "2027-03-10", return_date: "2027-03-24",
  reference_price: 7276, reference_currency: "BRL",
};

test("the search travels through the address", () => {
  expect(foundInHash("#" + encodeURIComponent(JSON.stringify(found)))).toEqual(found);
  for (const bad of ["", "#", "#%", "#null", "#5"]) expect(foundInHash(bad)).toEqual({});
});

test("the Google Flights price is dropped when the trip changes, but not when flexibility does", () => {
  const first = initialRequest(found);
  const airports = [{ code: "BSB", city: "Brasilia", country: "BR" }];
  expect(prepare({ ...first, stay_tolerance: 1 }, first, airports)).toMatchObject({ reference_price: 7276, market: "BR" });
  expect(prepare({ ...first, departure_date: "2027-03-11" }, first, airports).reference_price).toBeNull();
});

test("a route without dates starts in any-dates mode, which never compares with a page price", () => {
  expect(initialRequest({ origin: "BSB", destination: "HKG" }).any_dates).toBe(true);
  expect(initialRequest({}).any_dates).toBe(false);
  const first = initialRequest(found);
  expect(first.any_dates).toBe(false);
  const sent = prepare({ ...first, any_dates: true, departure_date: "" }, first, []);
  expect(sent.reference_price).toBeNull();
  expect(sent.departure_date).toMatch(/^\d{4}-\d\d-\d\d$/);
});

test("the cheapest fare of each month, in date order", () => {
  const fare = (departure_date: string, price: number) => ({ departure_date, price }) as DatePrice;
  const months = cheapestByMonth([fare("2027-05-02", 300), fare("2027-04-09", 500), fare("2027-04-20", 400)]);
  expect(months.map((m) => m.price)).toEqual([400, 300]);
});

test("a calendar price is confirmed only by a flight on the same days at that price", () => {
  const fare = { departure_date: "2027-08-22", return_date: "2027-09-15", price: 7271 } as DatePrice;
  const flight = (price: number, back: string) =>
    ({ price, legs: ["2027-08-22", back].map((d) => ({ segments: [{ departs_at: `${d}T10:00:00` }] })) }) as Offer;
  expect(isConfirmed(fare, [flight(8755, "2027-09-15")])).toBe(false);
  expect(isConfirmed(fare, [flight(7271, "2027-09-16")])).toBe(false);
  expect(isConfirmed(fare, [flight(7271, "2027-09-15")])).toBe(true);
});

test("weights are kept in the browser and bad ones are ignored", () => {
  saveWeights({ value_of_hour: 40, cost_per_stop: 0, self_transfer_risk: 300 });
  expect(initialRequest({})).toMatchObject({ value_of_hour: 40, cost_per_stop: 0, self_transfer_risk: 300 });
  localStorage.setItem("weights", '{"value_of_hour":"x","cost_per_stop":-1}');
  expect(loadWeights()).toEqual({ value_of_hour: 12, cost_per_stop: 25, self_transfer_risk: 120 });
  localStorage.setItem("weights", "broken");
  expect(loadWeights().value_of_hour).toBe(12);
  localStorage.clear();
});

test("saved searches read as a sentence", () => {
  const first = initialRequest(found);
  expect(describeSearch(first)).toBe("BSB to HKG, around Mar 10 to Mar 24");
  expect(describeSearch({ ...first, any_dates: true })).toBe("BSB to HKG, any dates, 7 to 30 days");
  expect(describeSearch({ ...first, any_dates: true, return_date: null })).toBe("BSB to HKG, any dates, one way");
});

test("flying home from another city only applies to trips that return", () => {
  const first = initialRequest(found);
  const jaw = { ...first, return_from: "BKK" };
  expect(prepare(jaw, first, [])).toMatchObject({ return_from: "BKK", reference_price: null });
  expect(prepare({ ...jaw, return_date: null }, first, []).return_from).toBeNull();
  expect(describeSearch(jaw)).toBe("BSB to HKG, home from BKK, around Mar 10 to Mar 24");
});

test("modes replace each other and deals never compare with a page price", () => {
  const first = initialRequest(found);
  for (const mode of ["deals", "any", "dates"] as const) expect(modeOf({ ...first, ...MODES[mode][1] })).toBe(mode);
  const deals = { ...first, ...MODES.deals[1], departure_date: "" };
  expect(modeOf({ ...deals, ...MODES.any[1] })).toBe("any");
  expect(prepare(deals, first, [])).toMatchObject({ reference_price: null, deals: "country" });
  expect(prepare(deals, first, []).departure_date).not.toBe("");
});

test("the biggest discount comes first, then the lowest price", () => {
  const offer = (below_usual: number | null, total_cost: number) => ({ below_usual, total_cost }) as Offer;
  expect([offer(null, 100), offer(20, 900), offer(40, 950), offer(null, 90)].sort(SORTS.deal[1]).map((o) => o.total_cost)).toEqual([950, 900, 90, 100]);
});

test("saved deals say from where, how far and when", () => {
  const deals = { ...initialRequest(found), ...MODES.deals[1] };
  expect(describeSearch(deals)).toBe("Deals from BSB, the same country, leaving in the next 30 days, 7 days");
  expect(describeSearch({ ...deals, deals: "far", deals_month: 2, return_date: null })).toBe("Deals from BSB, far away, leaving in 2 to 3 months, one way");
});

test("one way stays one way", () => {
  expect(initialRequest({ return_date: null }).return_date).toBeNull();
  expect(initialRequest({}).return_date).not.toBeNull();
});

test("formats", () => {
  expect([duration(60), duration(1505), duration(0)]).toEqual(["1h", "25h 5m", "0m"]);
  expect(money(1273.4, "USD")).toBe("$1,273");
});

test("price sorting counts ground transport", () => {
  const offer = (total_cost: number, stops: number) => ({ total_cost, stops }) as Offer;
  expect([offer(900, 0), offer(800, 2)].sort(SORTS.price[1])[0].total_cost).toBe(800);
  expect([offer(800, 2), offer(900, 0)].sort(SORTS.stops[1])[0].stops).toBe(0);
});
