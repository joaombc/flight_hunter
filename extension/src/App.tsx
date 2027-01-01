import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { BackendOffline, getAirports, getProviders, getSaved, getSearch, startSearch } from "./api";
import { CATEGORIES, Highlights } from "./components/Highlights";
import { HistoryChart } from "./components/HistoryChart";
import { MonthPrices } from "./components/MonthPrices";
import { OfferCard } from "./components/OfferCard";
import { PriceMatrix } from "./components/PriceMatrix";
import { SavedSearches } from "./components/SavedSearches";
import { SearchForm } from "./components/SearchForm";
import { BackendHelp, Sources } from "./components/Setup";
import { money, SORTS, type Sort } from "./format";
import { foundInHash, initialRequest, loadWeights, prepare, saveWeights } from "./request";
import type { Airport, Offer, ProviderStatus, SearchReport, SearchRequest } from "./types";

const PAGE = 20;
const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

function useTheme() {
  const [theme, setTheme] = useState(
    () => localStorage.getItem("theme") ?? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),
  );
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  return [theme, () => {
    const next = theme === "dark" ? "light" : "dark";
    localStorage.setItem("theme", next);
    setTheme(next);
  }] as const;
}

export function App() {
  const [theme, toggleTheme] = useTheme();
  const asFound = useMemo(() => initialRequest(foundInHash(location.hash)), []);
  const [form, setForm] = useState<SearchRequest>(asFound);
  const [providers, setProviders] = useState<ProviderStatus[] | null>(null);
  const [airports, setAirports] = useState<Airport[]>([]);
  const [offline, setOffline] = useState(false);
  const [report, setReport] = useState<SearchReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sort, setSort] = useState<Sort>("price");
  const [limit, setLimit] = useState(PAGE);
  const run = useRef(0);

  const connect = useCallback(async () => {
    try {
      const [p, a] = await Promise.all([getProviders(), getAirports()]);
      setProviders(p);
      setAirports(a);
      setOffline(false);
    } catch (e) {
      if (e instanceof BackendOffline) setOffline(true);
      else setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    void connect();
  }, [connect]);
  useEffect(() => {
    // Opened from a price alert.
    const { saved } = foundInHash(location.hash);
    if (saved) getSaved().then((all) => all.filter((s) => s.id === saved).forEach((s) => setForm({ ...s.request, ...loadWeights() })), () => {});
  }, []);

  const search = async () => {
    const mine = ++run.current;
    setBusy(true);
    setError(null);
    setReport(null);
    setLimit(PAGE);
    setSort(form.deals ? "deal" : "price");
    saveWeights(form);
    try {
      let next = await startSearch(prepare(form, asFound, airports));
      while (mine === run.current) {
        setReport(next);
        if (next.status !== "running") break;
        await pause(1000);
        next = await getSearch(next.id);
      }
    } catch (e) {
      if (e instanceof BackendOffline) setOffline(true);
      else setError((e as Error).message);
    }
    if (mine === run.current) {
      setBusy(false);
      getProviders().then(setProviders, () => {});
    }
  };

  const offers = useMemo(() => [...(report?.offers ?? [])].sort(SORTS[sort][1]), [report, sort]);
  const cityOf = (o: Offer) => {
    const code = o.legs[0].segments[o.legs[0].segments.length - 1].destination;
    return airports.find((a) => a.code === code)?.city ?? code;
  };
  const openOffer = (id: string) => {
    setLimit((n) => Math.max(n, offers.findIndex((o) => o.id === id) + 1));
    requestAnimationFrame(() => document.getElementById(`offer-${id}`)?.scrollIntoView({ block: "center" }));
  };
  const useDates = (departure_date: string, return_date: string | null) => {
    setForm({ ...form, any_dates: false, departure_date, return_date });
    scrollTo({ top: 0 });
  };
  const ready = providers?.some((p) => p.configured);

  return (
    <div className="mx-auto max-w-7xl space-y-4 px-4 py-5">
      <header className="flex items-center justify-between">
        <h1 className="text-lg font-semibold">Flight Hunter</h1>
        <button className="btn btn-plain h-8 px-3" onClick={toggleTheme}>{theme === "dark" ? "Light theme" : "Dark theme"}</button>
      </header>

      {offline && <BackendHelp onRetry={connect} />}
      <SearchForm value={form} airports={airports} busy={busy || !ready} onChange={setForm} onSubmit={search} />
      {!form.any_dates && !form.deals && form.reference_price && form.reference_currency && (
        <p className="text-sm text-soft">Google Flights showed {money(form.reference_price, form.reference_currency)} for this trip.</p>
      )}
      {providers && !offline && (
        <SavedSearches current={prepare(form, asFound, airports)}
          onOpen={(request) => { setForm({ ...request, ...loadWeights() }); scrollTo({ top: 0 }); }} />
      )}
      {providers && !offline && <Sources providers={providers} />}

      <div aria-live="polite">
        {error && <p className="card border-warn p-4 text-sm text-warn">{error}</p>}
        {report?.status === "failed" && <p className="card border-warn p-4 text-sm text-warn">{report.stage}</p>}
        {report?.status === "running" && <p className="text-sm text-soft">{report.stage}… Results appear as they are found.</p>}
      </div>

      {report && (
        <>
          {!report.request.deals && <Highlights report={report} onOpen={openOffer} />}
          {report.dates.length > 0 && (report.request.any_dates
            ? <MonthPrices dates={report.dates} offers={report.offers} request={report.request} onPick={useDates} />
            : <PriceMatrix dates={report.dates} request={report.request} onPick={useDates} />
          )}
          {report.status === "done" && !report.request.return_from && !report.request.deals && <HistoryChart request={report.request} />}
          {offers.length > 0 && (
            <section>
              <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="font-semibold">{report.request.deals ? `${offers.length} destinations` : `${offers.length} options`}</h2>
                  {report.request.deals && <p className="text-sm text-soft">Deals can sell out within hours. Open the booking options to see if the price is still there.</p>}
                  {report.baseline && (
                    <p className="text-sm text-soft">
                      Compared with {money(report.baseline.price, report.baseline.currency)},{" "}
                      {report.baseline.origin === "google_flights_page" ? "the lowest fare Google Flights showed" : `the lowest fare found for your exact dates (${report.baseline.source}). Google Flights may show a lower one`}
                    </p>
                  )}
                </div>
                <label className="flex items-center gap-2 text-sm text-soft">
                  Sort by
                  <select className="field w-auto" value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
                    {Object.entries(SORTS).map(([key, [label]]) => <option key={key} value={key}>{label}</option>)}
                  </select>
                </label>
              </div>
              <ul className="space-y-3">
                {offers.slice(0, limit).map((o) => (
                  <OfferCard key={o.id} offer={o} searchId={report.id} place={report.request.deals ? cityOf(o) : undefined}
                    tags={CATEGORIES.filter(([key]) => report.highlights[key] === o.id).map(([, title]) => title)} />
                ))}
              </ul>
              {offers.length > limit && <button className="btn btn-plain mt-3 w-full" onClick={() => setLimit(limit + PAGE)}>Show more</button>}
            </section>
          )}
          {report.status === "done" && !offers.length && (
            <p className="card p-4 text-sm">No flights were found. Try other dates, allow more stops or check the airport codes.</p>
          )}
          {report.status !== "running" && (
            <footer className="space-y-1 text-sm text-soft">
              {report.notices.map((n) => <p key={n}>{n}</p>)}
              {report.status === "done" && Object.values(report.provider_errors).map((e) => <p key={e}>Source problem: {e}</p>)}
              <p>Requests used: {Object.entries(report.requests_used).map(([k, n]) => `${k} ${n}`).join(", ") || "none"}</p>
            </footer>
          )}
        </>
      )}
    </div>
  );
}
