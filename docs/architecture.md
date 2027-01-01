# Architecture

```
Google Flights tab                    Extension page                     Local backend (FastAPI)
+--------------------+  search  +----------------------+   HTTP    +-----------------------------+
| content script     | -------> | dashboard (React)    | --------> | hunt engine                 |
| URL -> ARIA -> form|          | form, matrix, cards  | <-------- |  dates / airports / hubs    |
+--------------------+          +----------------------+  polling  |  rank + verify              |
                                                                   +--------------+--------------+
                                                                                  | Provider interface
                                                     Ignav | SerpApi | Duffel | Travelpayouts
                                                                                  |
                                                            SQLite: cache, usage, price history
```

## Decisions that differ from the brief

| Brief | Chosen | Why |
|---|---|---|
| PostgreSQL + Redis | SQLite | One user, one process. No server to run, and caching and quotas fit in two tables. All SQL is in `storage.py`, so a later move is contained. |
| Sample a few date offsets | Scan the whole ±14-day window | A calendar request covers up to 31 departures, so sampling would save nothing. |
| LLM decides where to search | Deterministic planner | Hubs come from geography and from connections seen in real results. It is testable and free. `planner.py` can add suggestions from Claude, off by default: codes must be in our airport list and pass the distance rules, and prices stay in code. |
| CSS extraction | Google's `tfs` URL parameter, then ARIA labels, then a form | The URL carries airports, dates, passengers and cabin in a structure that does not depend on page layout. |

## How a hunt runs

1. **Baseline**: exact airports and dates, on every provider that returns full itineraries. Asked twice, without and
   with a two-stop limit, because sources return incomplete lists and the limit surfaces cheaper fares.
2. **Date matrix**: one calendar request per trip length.
3. **Verify dates**: real itinerary searches for the cheapest date pairs. A calendar price alone is never listed as a result.
4. **Alternative airports**: calendars for nearby airports. Estimated ground transport is added before comparing. Then
   at most two searches use a nearby airport in one direction only, on the best dates so far.
5. **Separate tickets**: for up to four hubs, estimate `origin<->hub` + `hub<->destination` from calendars, then
   verify only pairs that could beat the best fare by 5% or more. Pairs that miss the minimum connection are dropped.
   Then **three tickets**: a hub by each end with the long flight between them, verified only for the best plan.
6. **Rank** and pick Cheapest, Best value and Fastest.
7. **Booking links** are fetched when you ask for them, because each lookup is billed.

**Any dates** (`any_dates`) replaces steps 1 to 5. One trip length from the middle of the allowed range is priced for
every departure day in the next 11 months (11 calendar requests on Ignav). The four cheapest windows are then priced for
up to four other lengths, and real flights are searched for the six cheapest date pairs, at most two per month. It uses
about 33 requests. Nearby airports and separate tickets are left for the dated search. Calendar prices without a matching
flight are shown as not confirmed.

**Flying home from another city** (`return_from`) has no calendar at any source, so dates are ranked by adding two one-way
calendars, and the sum is shown with a note. Real searches then try one ticket (Ignav's `legs`, Duffel's slices) and two
one-way tickets. SerpApi is skipped for the single ticket. Nearby airports and hubs are not added on top, and these sums
stay out of the price history. About 16 requests with dates, 34 without.

**Deals** (`deals`) asks for no destination. One calendar per destination covers 31 departure days for up to 27 cities.
The eight most promising (a day far below the route's median, or a low price for the distance) get a real search, and the
fare is compared with the usual price range that Ignav reports for the route. `below_usual` is the discount from the low
end of that range, which is Ignav's estimate and ignores the season. Airlines do not publish unsold seats, so this finds
sales by their price, whatever the reason. About 30 requests.

Every stage checks the request budget. When it runs out, the hunt stops and says so.

## Saved searches and alerts

`tracking.py` runs inside the backend and looks for due checks every ten minutes, so nothing is checked while the
backend is off. A search with dates is checked daily (one calendar request) and an any-dates search weekly (11 requests).
A search for deals is also weekly (about 30 requests): it runs in full and tells each deal once, with a booking link.
`MAX_TRACKING_REQUESTS_PER_MONTH` caps these separately, inside the monthly limit.

A lower calendar price is never announced on its own: up to three real searches must first find a flight at a price that
still deserves the alert (target reached, 10% drop, or another date 10% cheaper). The extension asks for new alerts every
five minutes and shows them as browser notifications. With SMTP settings, the backend also emails them, always over TLS.
An alert that could not be sent is tried again every ten minutes for a day.

**Prices by country** are requested per offer, on demand, for at most three countries: departure, destination and the
United States. Only an identical set of flights counts as the same offer.

## Price honesty

| Field | Meaning |
|---|---|
| `freshness: live` | The provider retrieved it for this search or within its own short reuse window |
| `freshness: cached` | Served from our cache, or by a provider that only sells old data |
| `verified` | The provider itself reports the fare as verified/bookable. SerpApi has no such flag, so its fares stay unverified |
| `ticketing` | `single`, `separate` or `unknown`. Unknown is shown as unknown |
| `converted` | Converted with the ECB daily rate. Your card will use another rate |
| `ground_cost` | Our own distance-based estimate, always labelled as an estimate |

"Best value" is a visible formula: price + ground cost + travel hours x value of time + a cost per stop + a self-transfer risk charge.
Weights are in `ranking.py`.

## Security

- API keys live only in the backend's `.env`; the extension never sees them.
- The backend listens on `127.0.0.1`, accepts only known `Host` headers (DNS rebinding) and only extension/dev origins.
- Booking URLs are passed on only if a provider returned them and they are `https`. They are never constructed.
