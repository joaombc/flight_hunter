import type { ProviderStatus } from "../types";

export function BackendHelp({ onRetry }: { onRetry: () => void }) {
  return (
    <section className="card p-5">
      <h2 className="font-semibold">The search engine is not running</h2>
      <p className="mt-1 text-sm text-soft">Flight Hunter searches from a small program on your computer. In the project folder, run:</p>
      <pre className="mt-3 overflow-x-auto rounded-lg bg-page p-3 text-sm">cd backend{"\n"}uv run uvicorn flight_hunter.api:app</pre>
      <button className="btn btn-plain mt-3" onClick={onRetry}>Try again</button>
    </section>
  );
}

export function Sources({ providers }: { providers: ProviderStatus[] }) {
  const ready = providers.some((p) => p.configured);
  return (
    <details className="card p-4" open={!ready}>
      <summary className="cursor-pointer text-sm font-semibold">
        {ready ? `Sources: ${providers.filter((p) => p.configured).map((p) => p.label).join(", ")}` : "Add a flight source to start searching"}
      </summary>
      {!ready && <p className="mt-2 text-sm text-soft">Create a free key at one of these services, put it in <code>backend/.env</code> and restart the backend. Ignav is the best one to start with.</p>}
      <ul className="mt-3 divide-y divide-line text-sm">
        {providers.map((p) => (
          <li key={p.name} className="flex flex-wrap justify-between gap-2 py-2">
            <span><strong>{p.label}</strong> <span className="text-soft">{p.env_var}</span></span>
            {p.configured
              ? <span className="text-soft tabular-nums">{p.used_this_month} of {p.monthly_limit} requests this month</span>
              : <a className="text-accent underline" href={p.signup_url} target="_blank" rel="noreferrer">Get a key</a>}
          </li>
        ))}
      </ul>
    </details>
  );
}
