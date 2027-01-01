import type { ReactNode } from "react";
import { inDays, MODES, modeOf } from "../request";
import type { Airport, SearchRequest } from "../types";

interface Props {
  value: SearchRequest;
  airports: Airport[];
  busy: boolean;
  onChange: (value: SearchRequest) => void;
  onSubmit: () => void;
}

const Field = ({ label, className = "", children }: { label: string; className?: string; children: ReactNode }) => (
  <label className={`block ${className}`}>
    <span className="label">{label}</span>
    {children}
  </label>
);

export function SearchForm({ value, airports, busy, onChange, onSubmit }: Props) {
  const set = (change: Partial<SearchRequest>) => onChange({ ...value, ...change });
  const flexible = value.any_dates || value.deals !== null;
  const today = new Date().toISOString().slice(0, 10);
  const place = (key: "origin" | "destination", label: string) => (
    <Field label={label}>
      <input
        className="field uppercase"
        value={value[key]}
        onChange={(e) => set({ [key]: e.target.value.trim().toUpperCase() })}
        list="airports"
        placeholder="Airport code"
        pattern="[A-Za-z]{3}"
        maxLength={3}
        title="Three-letter airport code, such as BSB"
        required
      />
    </Field>
  );
  const number = (key: "adults" | "children" | "infants_in_seat" | "infants_on_lap", label: string, min = 0) => (
    <Field label={label}>
      <input className="field" type="number" min={min} max={9} value={value[key]} required
        onChange={(e) => set({ [key]: e.target.valueAsNumber || 0 })} />
    </Field>
  );
  const flex = (before: "departure_days_before" | "return_days_before", after: "departure_days_after" | "return_days_after", label: string) => (
    <fieldset className="flex gap-3">
      <legend className="label">{label}</legend>
      {([[before, "before"], [after, "after"]] as const).map(([key, word]) => (
        <select key={key} className="field" aria-label={`${label}, days ${word}`} value={value[key]}
          onChange={(e) => set({ [key]: Number(e.target.value) })}>
          {[0, 1, 3, 7, 14].map((n) => <option key={n} value={n}>{n === 0 ? `None ${word}` : `${n} days ${word}`}</option>)}
        </select>
      ))}
    </fieldset>
  );

  return (
    <form className="card p-4" onSubmit={(e) => { e.preventDefault(); onSubmit(); }}>
      <datalist id="airports">
        {airports.map((a) => <option key={a.code} value={a.code}>{a.city}, {a.country}</option>)}
      </datalist>
      <div role="radiogroup" aria-label="What to look for" className="mb-3 flex flex-wrap gap-4 text-sm">
        {(Object.entries(MODES) as [keyof typeof MODES, (typeof MODES)[keyof typeof MODES]][]).map(([mode, [label, change]]) => (
          <label key={label} className="flex cursor-pointer items-center gap-2">
            <input type="radio" name="when" className="accent-accent" checked={modeOf(value) === mode} onChange={() => set(change)} />
            {label}
          </label>
        ))}
      </div>
      <div className="grid grid-cols-2 items-end gap-3 md:grid-cols-4 xl:grid-cols-[1fr_1fr_1.2fr_1.2fr_1fr_1fr_auto]">
        {place("origin", "From")}
        {value.deals ? (
          <Field label="Where to">
            <select className="field" value={value.deals} onChange={(e) => set({ deals: e.target.value as SearchRequest["deals"] })}>
              <option value="country">Same country</option>
              <option value="near">Nearby countries</option>
              <option value="far">Far away</option>
            </select>
          </Field>
        ) : place("destination", "To")}
        {flexible ? (
          <>
            {value.deals && (
              <Field label="Leaving">
                <select className="field" value={value.deals_month} onChange={(e) => set({ deals_month: Number(e.target.value) })}>
                  <option value={0}>In the next 30 days</option>
                  {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{`In ${n} to ${n + 1} months`}</option>)}
                </select>
              </Field>
            )}
            <Field label="Trip">
              <select className="field" value={value.return_date ? "round" : "one"}
                onChange={(e) => set({ return_date: e.target.value === "round" ? inDays(74) : null })}>
                <option value="round">Round trip</option>
                <option value="one">One way</option>
              </select>
            </Field>
            {value.deals ? value.return_date && (
              <Field label="Days away">
                <input className="field" type="number" min={1} max={60} required value={value.stay_min || ""}
                  onChange={(e) => set({ stay_min: e.target.valueAsNumber || 0, stay_max: e.target.valueAsNumber || 0 })} />
              </Field>
            ) : value.return_date ? (
              <fieldset className="flex items-center gap-2">
                <legend className="label">Days away, from and to</legend>
                <input className="field" type="number" aria-label="Shortest trip in days" min={1} max={value.stay_max || 60} required
                  value={value.stay_min || ""} onChange={(e) => set({ stay_min: e.target.valueAsNumber || 0 })} />
                <input className="field" type="number" aria-label="Longest trip in days" min={value.stay_min || 1} max={60} required
                  value={value.stay_max || ""} onChange={(e) => set({ stay_max: e.target.valueAsNumber || 0 })} />
              </fieldset>
            ) : <span className="hidden md:block" />}
          </>
        ) : (<>
        <Field label="Departure">
          <input className="field" type="date" min={today} value={value.departure_date} required
            onChange={(e) => set({ departure_date: e.target.value })} />
        </Field>
        <Field label="Return (empty for one way)">
          <input className="field" type="date" min={value.departure_date} value={value.return_date ?? ""}
            onChange={(e) => set({ return_date: e.target.value || null })} />
        </Field>
        </>)}
        <Field label="Cabin">
          <select className="field" value={value.cabin} onChange={(e) => set({ cabin: e.target.value as SearchRequest["cabin"] })}>
            <option value="economy">Economy</option>
            <option value="premium_economy">Premium economy</option>
            <option value="business">Business</option>
            <option value="first">First</option>
          </select>
        </Field>
        {number("adults", "Adults", 1)}
        <button className="btn btn-main col-span-2 md:col-span-1" disabled={busy}>{busy ? "Searching…" : value.deals ? "Find deals" : "Find better flights"}</button>
      </div>
      <details className="mt-3">
        <summary className="cursor-pointer text-sm text-soft">Flexibility, flying home from another city, travellers and other options</summary>
        <div className="mt-3 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {value.return_date && !value.deals && (
            <Field label="Fly home from (only if it is another city)">
              <input className="field uppercase" value={value.return_from ?? ""} list="airports" placeholder="Same as To"
                pattern="[A-Za-z]{3}" maxLength={3} title="Three-letter airport code, such as BKK"
                onChange={(e) => set({ return_from: e.target.value.trim().toUpperCase() || null })} />
            </Field>
          )}
          {!flexible && flex("departure_days_before", "departure_days_after", "Departure flexibility")}
          {!flexible && value.return_date && flex("return_days_before", "return_days_after", "Return flexibility")}
          <div className="grid grid-cols-3 gap-3">
            {!flexible && value.return_date && (
              <Field label="Trip length ±">
                <select className="field" value={value.stay_tolerance} onChange={(e) => set({ stay_tolerance: Number(e.target.value) })}>
                  {[0, 1, 2, 3, 5, 7].map((n) => <option key={n} value={n}>{n} days</option>)}
                </select>
              </Field>
            )}
            <Field label="Stops">
              <select className="field" value={value.max_stops ?? ""}
                onChange={(e) => set({ max_stops: e.target.value === "" ? null : Number(e.target.value) })}>
                <option value="">Any</option>
                <option value="0">Nonstop</option>
                <option value="1">Up to 1</option>
                <option value="2">Up to 2</option>
              </select>
            </Field>
            <Field label="Currency">
              <select className="field" value={value.currency} onChange={(e) => set({ currency: e.target.value })}>
                {[...new Set(["USD", "BRL", "EUR", "GBP", value.currency])].map((c) => <option key={c}>{c}</option>)}
              </select>
            </Field>
          </div>
          <div className="grid grid-cols-3 gap-3">
            {number("children", "Children")}
            {number("infants_in_seat", "Infants, seat")}
            {number("infants_on_lap", "Infants, lap")}
          </div>
          <fieldset className="grid grid-cols-3 gap-3">
            <legend className="label">What counts for Best value, in US$ per traveller</legend>
            {([["value_of_hour", "Hour of travel"], ["cost_per_stop", "Each stop"], ["self_transfer_risk", "Self-transfer"]] as const).map(([key, label]) => (
              <Field key={key} label={label}>
                <input className="field" type="number" min={0} max={1000} value={value[key]} required
                  onChange={(e) => set({ [key]: e.target.valueAsNumber || 0 })} />
              </Field>
            ))}
          </fieldset>
          {!flexible && <div className="flex flex-col justify-end gap-2 text-sm">
            <label className="flex items-center gap-2">
              <input type="checkbox" className="accent-accent" checked={value.nearby_airports} onChange={(e) => set({ nearby_airports: e.target.checked })} />
              Try nearby airports
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" className="accent-accent" checked={value.separate_tickets} onChange={(e) => set({ separate_tickets: e.target.checked })} />
              Try separate tickets
            </label>
          </div>}
        </div>
      </details>
    </form>
  );
}
