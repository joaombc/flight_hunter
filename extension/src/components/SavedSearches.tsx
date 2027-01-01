import { useCallback, useEffect, useState } from "react";
import { changeSaved, checkSaved, deleteSaved, getAlerts, getFeatures, getSaved, saveSearch, sendTestEmail } from "../api";
import { ago, day, money } from "../format";
import type { Alert, SavedSearch, SearchRequest } from "../types";

const SCOPES = { country: "the same country", near: "nearby countries", far: "far away" };

export const describe = (r: SearchRequest) => {
  if (r.deals) {
    const leaving = r.deals_month ? `leaving in ${r.deals_month} to ${r.deals_month + 1} months` : "leaving in the next 30 days";
    return `Deals from ${r.origin}, ${SCOPES[r.deals]}, ${leaving}, ${r.return_date ? `${r.stay_min} days` : "one way"}`;
  }
  const length = r.stay_min === r.stay_max ? `${r.stay_min} days` : `${r.stay_min} to ${r.stay_max} days`;
  const when = r.any_dates
    ? `any dates, ${r.return_date ? length : "one way"}`
    : `around ${day(r.departure_date)}${r.return_date ? ` to ${day(r.return_date)}` : ", one way"}`;
  return `${r.origin} to ${r.destination}, ${r.return_from ? `home from ${r.return_from}, ` : ""}${when}`;
};

interface Props {
  current: SearchRequest;
  onOpen: (request: SearchRequest) => void;
}

export function SavedSearches({ current, onOpen }: Props) {
  const [saved, setSaved] = useState<SavedSearch[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [busy, setBusy] = useState<number | null>(null);
  const [email, setEmail] = useState<"off" | "on" | "sent">("off");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [s, a] = await Promise.all([getSaved(), getAlerts()]);
    setSaved(s);
    setAlerts(a);
  }, []);
  /** Runs a change, then shows what the backend now holds. */
  const run = useCallback(async (job?: () => Promise<unknown>) => {
    setError(null);
    try {
      await job?.();
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(null);
  }, [load]);
  useEffect(() => {
    void run();
    getFeatures().then((f) => setEmail(f.email ? "on" : "off"), () => {});
  }, [run]);

  const check = (id: number) => {
    setBusy(id);
    return checkSaved(id);
  };
  const complete = /^[A-Z]{3}$/.test(current.origin) && (current.deals !== null || /^[A-Z]{3}$/.test(current.destination));

  return (
    <details className="card p-4" open={saved.length > 0}>
      <summary className="cursor-pointer text-sm font-semibold">Saved searches and price alerts{saved.length > 0 && ` (${saved.length})`}</summary>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-soft">Alerts are checked while the backend is running: daily with dates, weekly for any dates and for deals.</p>
        <button className="btn btn-plain h-9" disabled={!complete} onClick={() => run(() => saveSearch(current))}>Save the search above</button>
      </div>
      <p className="mt-1 text-sm text-soft">
        {email === "off" && <>Alerts appear in this browser. To get them by email too, add the SMTP settings to <code>backend/.env</code>.</>}
        {email === "on" && <>Alerts appear in this browser and go to your email. <button className="cursor-pointer text-accent underline"
          onClick={() => run(async () => { await sendTestEmail(); setEmail("sent"); })}>Send a test email</button></>}
        {email === "sent" && "Test email sent. Check your inbox, and the spam folder if it is not there."}
      </p>
      {error && <p className="mt-2 text-sm text-warn">{error}</p>}
      {alerts.length > 0 && (
        <ul className="mt-3 space-y-1 rounded-lg bg-page px-3 py-2 text-sm" aria-label="Recent alerts">
          {alerts.slice(0, 5).map((a) => <li key={a.id}>{a.message} {a.url && <><a className="text-accent underline" href={a.url} target="_blank" rel="noreferrer">Open offer</a> </>}<span className="text-soft">{ago(a.created_at)}</span></li>)}
        </ul>
      )}
      <ul className="mt-2 divide-y divide-line">
        {saved.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
            <div>
              <p className="font-medium">{describe(s.request)}</p>
              <p className="text-soft">
                {s.price !== null && s.currency && s.departure_date
                  ? `${s.place ? `${s.place} for ` : ""}${money(s.price, s.currency)}, ${day(s.departure_date)}${s.return_date ? ` to ${day(s.return_date)}` : ""} (${s.confirmed ? "flight found" : "calendar price"})`
                  : "No price yet"}
                {s.checked_at && `, checked ${ago(s.checked_at)}`}
              </p>
              {s.problem && <p className="text-warn">{s.problem}</p>}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-2">
                <input type="checkbox" className="accent-accent" checked={s.watch}
                  onChange={(e) => {
                    const watch = e.target.checked;
                    void run(async () => {
                      await changeSaved(s.id, s.target_price, watch);
                      if (watch && !s.checked_at) await check(s.id);
                    });
                  }} />
                Alert me
              </label>
              {!s.request.deals && <input className="field h-9 w-36" type="number" min={1} step="any" placeholder={`Target, ${s.request.currency}`} aria-label={`Target price in ${s.request.currency}`}
                key={s.target_price} defaultValue={s.target_price ?? ""}
                onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
                onBlur={(e) => {
                  const target = e.target.valueAsNumber > 0 ? e.target.valueAsNumber : null;
                  if (target !== s.target_price) void run(() => changeSaved(s.id, target, s.watch));
                }} />}
              <button className="btn btn-plain h-9 px-3" disabled={busy !== null} onClick={() => run(() => check(s.id))}>{busy === s.id ? "Checking…" : "Check now"}</button>
              <button className="btn btn-plain h-9 px-3" onClick={() => onOpen(s.request)}>Open</button>
              <button className="btn btn-plain h-9 px-3" aria-label={`Delete ${describe(s.request)}`} onClick={() => run(() => deleteSaved(s.id))}>Delete</button>
            </div>
          </li>
        ))}
      </ul>
    </details>
  );
}
