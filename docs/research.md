# Provider research

Checked on 2026-12-31. Prices and access rules change: re-check the linked page before paying for anything.
"Official" means the figure was read on the provider's own site. "Secondary" means it came from third-party reporting.

## Which sources are usable

| Source | Can a private person get in? | Data | Cost | Role here |
|---|---|---|---|---|
| **Ignav** | Yes, self-serve ([docs](https://ignav.com/docs)) | Live search (reused up to 30 min), 31-day fare calendar in one request, airline/agency booking links | 1,000 requests free once, then $2 per 1,000 ([official](https://ignav.com/pricing)) | **Primary** |
| **Google Flights via SerpApi** | Yes, self-serve ([docs](https://serpapi.com/google-flights-api)) | What Google Flights shows, seller prices, fare calendar of up to 200 days in one request | 250/month free; $25 for 1,000; $75 for 5,000 ([official](https://serpapi.com/pricing)) | **Second opinion and baseline** |
| **Duffel** | Yes, self-serve; live mode needs account activation ([docs](https://duffel.com/docs)) | Bookable NDC/GDS offers with baggage and expiry | $3 per order; $0.005 per search beyond 1,500 per order ([official](https://duffel.com/pricing)) | **Optional**, bookable fares |
| **Travelpayouts / Aviasales Data API** | Yes, free affiliate account ([docs](https://travelpayouts.github.io/slate/)) | Fares other users found recently (cached) | Free | **Optional**, date hints only |
| Amadeus Self-Service | **No.** Portal closed 17 July 2026 ([secondary](https://www.phocuswire.com/amadeus-shut-down-self-service-apis-portal-developers)) | n/a | n/a | Rejected |
| Skyscanner | Partners only; asks for over 100k monthly traffic ([official](https://skyscannerpartnersupport.zendesk.com/hc/en-us/articles/10881149122717-What-is-the-acceptance-criteria-for-the-Travel-API)) | Live and indicative | Free to partners | Rejected |
| Kiwi Tequila | Partners only since May 2024 ([secondary](https://www.vervotech.com/hub/integrations/tequila-api/)) | Virtual interlining | n/a | Rejected; we do our own separate-ticket search |
| KAYAK / Momondo | Affiliate application ([official](https://affiliates.kayak.com/apis)) | Metasearch | n/a | Rejected for now |
| Expedia (XAP) | Partner programme ([official](https://developers.expediagroup.com/xap/products/xap/flight)) | OTA fares | n/a | Rejected for now |
| Booking.com Demand API | Partner programme; its pages disagree on whether flights are live ([official](https://developers.booking.com/demand)) | OTA fares | n/a | Rejected for now |
| Trip.com | Nothing public found | n/a | n/a | Not established |
| Airline websites | No common API. Scraping them is fragile and often against their terms | n/a | n/a | Reached through booking links instead |

Agencies we cannot query directly still appear as *sellers* in Ignav booking links and Google Flights booking options.

## The finding that shaped the design

Both main providers sell a **fare calendar**: one request returns the lowest price for every departure date
in a window at a fixed trip length. ±14 days of departures is 29 dates, so:

| Way of searching 29 departures x 7 trip lengths | Requests | Cost on Ignav |
|---|---|---|
| One search per date pair | 203 | $0.41 |
| Calendar per trip length | **7** | **$0.014** |

Flexible dates are therefore scanned completely instead of being sampled, and the saved budget goes to
alternative airports and separate tickets, which Google Flights does not do for you across dates.

## Expected cost

A standard search is capped at 40 requests per provider (`MAX_REQUESTS_PER_SEARCH`).

| Use | Ignav requests/month | API cost/month |
|---|---|---|
| 30 searches | up to 1,200 | up to $2.40 (first 1,000 ever are free) |
| 200 searches | up to 8,000 | up to $16 |
| 10 monitored routes, 2 calendar checks a day | 600 | $1.20 |

SerpApi's free tier (250/month) is protected by a separate, smaller cap (`SERPAPI_MAX_REQUESTS_PER_SEARCH`, default 6).

Infrastructure: **$0** when run on your own computer (one process and a SQLite file). A small always-on
VPS, needed only for price alerts while the computer is off, is typically $5 to $10 a month (estimate, not quoted).

## Limits to know about

- **No source has every fare.** Some low-cost carriers and airline-only promotions are missing everywhere.
- **Ignav is a young vendor** and its documentation does not say where fares come from. This is why it is never the only connector.
- **SerpApi scrapes Google.** A US court dismissed Google's DMCA claims against it in July and again in November 2026
  ([secondary](https://sigmalawgroup.com/blog/2026-11-11-google-serpapi-dmca-1201-dismissal/)), but that did not declare scraping lawful in general,
  and the case may continue. The connector can be removed without touching the rest.
- **Duffel is built for sellers.** With zero orders there is no free search allowance under its published formula, so each
  live search costs $0.005. Its test mode returns made-up fares, which this project discards.
- **Travelpayouts prices are up to 48 hours old** and are only ever labelled as cached.
- **Search windows:** Ignav calendars reach 329 days ahead, searches 365.
- **Prices move.** Only the seller's checkout page is final.
