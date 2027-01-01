# Flight Hunter

A Chrome extension and local search engine that take the trip you are viewing on Google Flights and look for a cheaper one:
other dates, nearby airports, other sellers and separate tickets.

> **Status:** built and run with a real Ignav key. The SerpApi, Duffel and Travelpayouts connectors are only tested against
> the published formats ([#16](https://github.com/joaombc/flight_hunter/issues/16)), and so is the AI planner
> ([#20](https://github.com/joaombc/flight_hunter/issues/20)). Email alerts have not been sent through a real mail server yet.

## Set up

You need [uv](https://docs.astral.sh/uv/) and Node.js 22 or later.

**1. Get an API key.** One is enough to start.

| Source | How to get the key | Variable |
|---|---|---|
| **Ignav** (start here) | Sign up at [ignav.com](https://ignav.com) and copy the key from the dashboard. 1,000 free requests, no card. | `IGNAV_API_KEY` |
| SerpApi, for Google Flights data | [Register](https://serpapi.com/users/sign_up), then copy the key from [Manage API key](https://serpapi.com/manage-api-key). 250 free searches a month. | `SERPAPI_API_KEY` |
| Duffel, optional | [Sign up](https://app.duffel.com/join), activate live mode and create a **live** access token. Test tokens are refused because their fares are made up. Searches are billed. | `DUFFEL_ACCESS_TOKEN` |
| Travelpayouts, optional | [Sign up](https://www.travelpayouts.com), join the Aviasales programme and copy the API token from your profile. | `TRAVELPAYOUTS_TOKEN` |

**2. Start the backend.**

```bash
cd backend
uv run python -m flight_hunter.setkey IGNAV_API_KEY   # asks for the key without showing it, and saves it in .env
uv run uvicorn flight_hunter.api:app
```

**3. Build and load the extension.**

```bash
cd extension
npm install
npm run build
```

Open `chrome://extensions`, turn on **Developer mode**, choose **Load unpacked** and select `extension/dist`.

**4. Search.** Open Google Flights, search for a trip and press **Find Better Flights**. The toolbar icon opens an empty form. With no dates in mind, choose **Any dates, find the cheapest**: only the
route is needed, and the next 11 months are compared.

## What it does

- Scans up to 29 departure days for seven trip lengths in about seven requests, then checks the best dates with real searches.
- Tries nearby airports and adds an estimated ground transport cost.
- Finds **deals to anywhere**: give only the departure airport, and it looks for fares below the usual price to up to 27
  destinations, in the same country, nearby or far away.
- Uses a nearby airport in one direction only when that is cheaper.
- Tries two and three separate tickets through connection hubs. These are always marked, with the risks listed.
- Flies home from another city if you want: fill in **Fly home from**, with or without dates. One ticket and two one-way
  tickets are both tried.
- Shows the source, check time, baggage and ticket type of every fare, and says so when a source does not state one.
- Puts airline links first. Links come from the provider and are never made up.

A search uses at most 40 requests per source (6 for SerpApi). Change the limits in `backend/.env`.

## Price alerts

Under **Saved searches and price alerts**, save the search in the form, set a target price if you have one and tick
**Alert me**. Checks only happen while the backend is running. After updating the extension, press reload on
`chrome://extensions`: notifications need the new version.

**Deals:** choose **Deals to anywhere**, save the search and tick **Alert me**. Every week you get up to three new fares at
least 10% below their usual price, each with a link. A check uses about 30 requests.

**By email too:** run `uv run python -m flight_hunter.setkey NAME` in `backend` for `SMTP_HOST`, `SMTP_USER`,
`SMTP_PASSWORD` and `EMAIL_TO`, restart the backend and press **Send a test email**. For Gmail the host is
`smtp.gmail.com`, and the password is an [app password](https://myaccount.google.com/apppasswords), not your normal one.

## AI planner (optional)

Claude can suggest hubs and nearby airports to try. It never sees or calculates a price, and everything works without it.
Set `LLM_PLANNER=true` in `backend/.env` and sign in. Each route costs one call a day at most, billed by Anthropic.

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

The default model, Claude Opus 5.6, needs an organization with 30-day data retention. `LLM_MODEL` changes it.

## Development

```bash
cd backend && uv run pytest && uv run ruff check .
cd extension && npm test && npm run dev   # http://127.0.0.1:5173/dashboard.html
```

To add a source, subclass `Provider` in `backend/flight_hunter/providers/` and add it to the list in `__init__.py`.

More: [provider research and costs](docs/research.md), [architecture](docs/architecture.md), [roadmap](docs/roadmap.md).
