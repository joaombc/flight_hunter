import type { Airport, Alert, BookingLink, Features, MarketPrice, PricePoint, ProviderStatus, SavedSearch, SearchReport, SearchRequest } from "./types";

const BASE = "http://127.0.0.1:8000/api";

export class BackendOffline extends Error {}

async function call<T>(path: string, body?: object, method = body ? "POST" : "GET"): Promise<T> {
  let response: Response;
  try {
    response = await fetch(BASE + path, {
      method,
      ...(body && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    });
  } catch {
    throw new BackendOffline("The Flight Hunter backend is not running.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    // FastAPI returns a list for invalid input and text otherwise.
    const text = Array.isArray(detail)
      ? detail.map((d) => [d.loc?.slice(1).join(" "), d.msg].filter(Boolean).join(": ")).join(". ")
      : detail;
    throw new Error(text || `The backend answered with an error (${response.status}).`);
  }
  return data as T;
}

export const getProviders = () => call<ProviderStatus[]>("/providers");
export const getAirports = () => call<Airport[]>("/airports");
export const startSearch = (request: SearchRequest) => call<SearchReport>("/searches", request);
export const getSearch = (id: string) => call<SearchReport>(`/searches/${id}`);
export const getBooking = (id: string, offer: string) =>
  call<{ links: BookingLink[]; problems: string[] }>(`/searches/${id}/offers/${offer}/booking`, {});
export const compareMarkets = (id: string, offer: string) =>
  call<{ markets: MarketPrice[]; problems: string[] }>(`/searches/${id}/offers/${offer}/markets`, {});
export const getHistory = (r: SearchRequest) =>
  call<PricePoint[]>("/history?" + new URLSearchParams({
    origin: r.origin, destination: r.destination, currency: r.currency, cabin: r.cabin,
    travellers: String(r.adults + r.children + r.infants_in_seat + r.infants_on_lap), one_way: String(!r.return_date),
  }));
export const getSaved = () => call<SavedSearch[]>("/saved");
export const saveSearch = (request: SearchRequest) => call<SavedSearch>("/saved", { request });
export const changeSaved = (id: number, target_price: number | null, watch: boolean) =>
  call<SavedSearch>(`/saved/${id}`, { target_price, watch }, "PATCH");
export const checkSaved = (id: number) => call<SavedSearch>(`/saved/${id}/check`, {});
export const deleteSaved = (id: number) => call<null>(`/saved/${id}`, undefined, "DELETE");
export const getFeatures = () => call<Features>("/features");
export const sendTestEmail = () => call<null>("/email/test", {});
export const getAlerts = () => call<Alert[]>("/alerts");
