import type { Airport, BookingLink, ProviderStatus, SearchReport, SearchRequest } from "./types";

const BASE = "http://127.0.0.1:8000/api";

export class BackendOffline extends Error {}

async function call<T>(path: string, body?: object): Promise<T> {
  let response: Response;
  try {
    response = await fetch(BASE + path, {
      method: body ? "POST" : "GET",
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
