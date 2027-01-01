"""The hunt: baseline, date matrix, nearby airports, separate tickets, ranking. See docs/architecture.md."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable
from datetime import date, datetime, timedelta, timezone

from .airports import (
    Airport,
    airports,
    deal_destinations,
    distance_km,
    ground_cost_usd,
    hub_pairs,
    nearby,
    pick_hubs,
    possible_hubs,
)
from .config import Settings
from .dates import (
    allowed,
    best_dates,
    cheapest_anytime,
    departure_window,
    likely_deals,
    pair_one_ways,
    sample_stays,
    stay_lengths,
    year_windows,
)
from .fetch import Budget, BudgetExceeded, ProviderError
from .fx import Fx
from .models import Baseline, DatePrice, Offer, SearchReport, Trip
from .planner import Ideas, Planner, PlannerError
from .providers.base import Provider
from .ranking import highlights, merge, value_score
from .split import joins, one_ways, warnings_for
from .storage import Storage

log = logging.getLogger(__name__)

WORTH_IT = 0.95  # an alternative must look at least 5% cheaper before we spend requests verifying it
MIXED_LIMIT = 1.15  # a nearby airport may be this much dearer and still be tried for one direction only
SHORT_HOP_KM = 3500
MAX_OFFERS = 80
DEALS_CHECKED = 8  # destinations whose cheapest date gets a real search
CHEAP_WINDOWS = 4  # how many of the cheapest departure windows get other trip lengths


class Hunt:
    def __init__(
        self,
        report: SearchReport,
        providers: list[Provider],
        fx: Fx,
        storage: Storage,
        settings: Settings,
        today: date | None = None,
        planner: Planner | None = None,
    ):
        self.report, self.req = report, report.request
        self.providers = [p for p in providers if p.configured]
        self.fx, self.storage, self.settings = fx, storage, settings
        self.budget = Budget(settings, storage)
        self.today = today or datetime.now(timezone.utc).date()
        self.offers: list[Offer] = []
        self.usd_rate = 1.0
        self.planner, self.ideas = planner, Ideas()
        self._hub_fares: dict[str, tuple[float, float]] = {}  # lowest home<->hub and hub<->destination fares

    # --- running -------------------------------------------------------------------------------------

    async def run(self) -> SearchReport:
        try:
            await self._run()
            self.report.status = "done"
            self.report.stage = "Done"
        except Exception as e:
            log.exception("hunt failed")
            self.report.status = "failed"
            self.report.stage = str(e) if isinstance(e, ProviderError) else "Something went wrong. See the backend log."
        self.report.requests_used = dict(self.budget.used)
        return self.report

    async def _run(self) -> None:
        if not self.providers:
            raise ProviderError("No flight source is configured. Add an API key to backend/.env")
        self.usd_rate = await self.fx.rate("USD", self.req.currency)
        if self.req.deals:
            await self._deals()
            self._finish()
            return
        if self.req.any_dates:
            await self._anytime()
            self._finish()
            return
        exact = self.req.on(self.req.departure_date, self.req.return_date)

        self._stage("Checking your exact dates")
        self._add(await self._search_all(exact))
        if exact.max_stops is None:
            # Sources return incomplete lists: a stop limit surfaces cheaper fares the open search left out.
            self._add(await self._search_one(self.req.on(exact.departure_date, exact.return_date, max_stops=2)))
        if exact.open_jaw:
            self._add(await self._two_one_ways(exact))
        await self._set_baseline()
        self._publish()

        self._stage("Comparing dates")
        await self._together(self._scan_dates(), self._ask_planner())
        self._publish()

        self._stage("Checking the cheapest dates")
        await self._together(
            *(self._verify(p) for p in best_dates(self.report.dates, self.req, limit=4, past=self._past()))
        )
        self._publish()

        # Another city to fly home from already is a route of its own: no more airports or hubs on top.
        if self.req.nearby_airports and not exact.open_jaw:
            self._stage("Trying nearby airports")
            await self._nearby()
            self._publish()

        if self.req.separate_tickets and not exact.open_jaw:
            self._stage("Trying separate tickets")
            await self._separate_tickets()

        self._finish()

    def _finish(self) -> None:
        self._publish()
        self._record_history()
        if not self.report.offers and not self.report.dates and self.report.provider_errors:
            raise ProviderError("No source could answer. " + " | ".join(self.report.provider_errors.values()))

    def _stage(self, text: str) -> None:
        self.report.stage = text

    async def _together(self, *jobs: Awaitable) -> None:
        await asyncio.gather(*jobs)

    async def _try(self, provider: Provider, job: Awaitable) -> list:
        """One source failing, or running out of budget, never stops the hunt."""
        try:
            return await job
        except BudgetExceeded as e:
            notice = f"{e}. Some alternatives were not checked."
            if notice not in self.report.notices:
                self.report.notices.append(notice)
        except ProviderError as e:
            self.report.provider_errors[provider.name] = str(e)
        except Exception as e:
            log.exception("%s: could not read the response", provider.name)
            self.report.provider_errors[provider.name] = f"{provider.name}: unexpected response ({type(e).__name__})"
        return []

    # --- asking sources ------------------------------------------------------------------------------

    async def _search_all(self, trip: Trip) -> list[Offer]:
        sources = [p for p in self.providers if p.sells(trip)]
        found = await asyncio.gather(*(self._try(p, p.search(trip, self.budget)) for p in sources))
        return [await self._localise(o) for offers in found for o in offers]

    async def _search_one(self, trip: Trip) -> list[Offer]:
        """The first source with an answer. Keeps side quests cheap."""
        for p in (p for p in self.providers if p.sells(trip)):
            if offers := await self._try(p, p.search(trip, self.budget)):
                return [await self._localise(o) for o in offers]
        return []

    async def _two_one_ways(self, trip: Trip) -> list[Offer]:
        (o, d, day), (home_from, home_to, back) = trip.routes
        alone = {"return_from": None, "return_to": None}
        return one_ways(
            *await asyncio.gather(
                self._search_one(trip.on(day, None, **alone)),
                self._search_one(trip.on(back, None, origin=home_from, destination=home_to, **alone)),
            )
        )

    async def _calendar(self, trip: Trip, start: date, end: date) -> list[DatePrice]:
        for p in (p for p in self.providers if p.has_calendar):
            if prices := await self._try(p, p.calendar(trip, start, end, self.budget)):
                for price in prices:
                    price.price = await self.fx.convert(price.price, price.currency, self.req.currency)
                    price.currency = self.req.currency
                return prices
        return []

    async def _localise(self, offer: Offer) -> Offer:
        if offer.currency != self.req.currency:
            rate = await self.fx.rate(offer.currency, self.req.currency)
            offer.price = round(offer.price * rate, 2)
            offer.usual_low, offer.usual_high = (
                round(usual * rate, 2) if usual else None for usual in (offer.usual_low, offer.usual_high)
            )
            for ticket in offer.tickets:
                ticket.price = round(ticket.price * rate, 2)
            offer.currency = self.req.currency
        return offer

    # --- strategies ----------------------------------------------------------------------------------

    async def _set_baseline(self) -> None:
        if self.req.reference_price:
            price = await self.fx.convert(
                self.req.reference_price, self.req.reference_currency or self.req.currency, self.req.currency
            )
            self.report.baseline = Baseline(
                price=price, currency=self.req.currency, origin="google_flights_page", source="Google Flights"
            )
        elif self.offers:
            best = min(self.offers, key=lambda o: o.price)
            self.report.baseline = Baseline(
                price=best.price, currency=best.currency, origin="search", source=best.source
            )

    async def _ask_planner(self) -> None:
        r = self.req
        if not (self.planner and self.planner.enabled and (r.nearby_airports or r.separate_tickets)) or r.return_from:
            return
        try:
            self.ideas = await self.planner.suggest(r.origin, r.destination)
        except PlannerError as e:
            self.report.notices.append(f"{e}. The search went on without it.")
            return
        if codes := [*self.ideas.hubs, *self.ideas.near_origin, *self.ideas.near_destination]:
            self.report.notices.append(f"The AI planner suggested looking at {', '.join(dict.fromkeys(codes))}.")

    async def _scan_dates(self) -> None:
        start, end = departure_window(self.req, self.today)
        if start > end:
            self.report.notices.append("The departure date is in the past.")
            return
        if self.req.return_from:
            await self._open_jaw_dates()
            return

        async def scan(stay: int | None) -> None:
            back = start + timedelta(days=stay) if stay is not None else None
            prices = await self._calendar(self.req.on(start, back), start, end)
            self.report.dates += [p for p in prices if allowed(self.req, p.departure_date, p.return_date)]

        first, *rest = stay_lengths(self.req)
        await scan(first)
        # Without an answer for the requested length, more requests are unlikely to help.
        if self.report.dates:
            await self._together(*(scan(s) for s in rest))
        elif rest or not self.report.notices:
            self.report.notices.append("No source had prices for other dates.")

    async def _deals(self) -> None:
        """Airlines do not publish their unsold seats, but a sale shows in the fare: compare it with the usual one."""
        r = self.req
        places = deal_destinations(r.origin, r.deals)
        if not places:
            raise ProviderError(
                "Deals need a larger departure airport, or another distance. This one is not in our list."
            )
        start = self.today + timedelta(days=1 + 31 * r.deals_month)
        end = start + timedelta(days=30)
        back = start + timedelta(days=sample_stays(r.stay_min, r.stay_max)[0]) if r.return_date else None
        found: dict[str, tuple[float, list[DatePrice]]] = {}

        async def scan(place: Airport) -> None:
            prices = await self._calendar(r.on(start, back, destination=place.code), start, end)
            found[place.code] = (distance_km(airports()[r.origin], place), prices)

        self._stage(f"Checking {len(places)} destinations")
        await self._together(*(scan(p) for p in places))

        async def check(code: str, price: DatePrice) -> None:
            offers = await self._search_one(r.on(price.departure_date, price.return_date, destination=code))
            if offers:
                self._add([min(offers, key=lambda o: (o.price, o.duration_minutes))])
                self._publish()

        self._stage("Comparing the cheapest ones with the usual price")
        await self._together(*(check(code, price) for code, price in likely_deals(found, DEALS_CHECKED)))
        if self.offers and not any(o.below_usual for o in self.offers):
            self.report.notices.append("Nothing is below its usual price right now. These are the cheapest found.")

    def _calendar_span(self) -> int:
        return next((p.calendar_span for p in self.providers if p.has_calendar), 31)

    async def _open_jaw_dates(self) -> None:
        """No source has a calendar for open-jaw trips, so add up the one-way fares of each direction."""
        r = self.req
        if r.any_dates:
            there = back = year_windows(self.today, 0, self._calendar_span())
        else:
            there = [departure_window(r, self.today)]
            early, late = timedelta(days=r.return_days_before), timedelta(days=r.return_days_after)
            back = [(max(r.return_date - early, there[0][0]), r.return_date + late)]
        stays = range(r.stay_min, r.stay_max + 1) if r.any_dates else stay_lengths(r)

        async def fares(windows: list[tuple[date, date]], **ends) -> list[DatePrice]:
            trips = ((self.req.on(start, None, return_from=None, **ends), start, end) for start, end in windows)
            found = await asyncio.gather(*(self._calendar(*t) for t in trips))
            return [p for prices in found for p in prices]

        out, home = await asyncio.gather(fares(there), fares(back, origin=r.return_from, destination=r.origin))
        pairs = pair_one_ways(
            out, home, lambda a, b: (b - a).days in stays and (r.any_dates or allowed(self.req, a, b))
        )
        if r.any_dates:
            # Thousands of pairs: keep the cheapest return for each departure day.
            best: dict[date, DatePrice] = {}
            for p in sorted(pairs, key=lambda p: p.price):
                best.setdefault(p.departure_date, p)
            pairs = list(best.values())
        self.report.dates += pairs
        self.report.notices.append(
            "Prices by date add up two one-way fares. One ticket for both flights can cost more or less."
            if pairs
            else "No source had prices for these dates."
        )

    async def _anytime(self) -> None:
        """No dates given: price the year ahead for one trip length, then try other lengths where it is cheapest."""
        if self.req.return_from:
            self._stage("Looking for the cheapest months")
            await self._open_jaw_dates()
            self._publish()
            self._stage("Finding real flights for the cheapest dates")
            await self._together(*(self._verify(p) for p in cheapest_anytime(self.report.dates, 4)))
            return
        first, *others = sample_stays(self.req.stay_min, self.req.stay_max) if self.req.return_date else [None]
        windows = year_windows(self.today, self.req.stay_max if first else 0, self._calendar_span())
        lowest: dict[tuple[date, date], float] = {}

        async def scan(window: tuple[date, date], stay: int | None) -> None:
            start, end = window
            back = start + timedelta(days=stay) if stay is not None else None
            prices = await self._calendar(self.req.on(start, back), start, end)
            self.report.dates += prices
            if prices:
                lowest[window] = min([lowest.get(window, float("inf")), *(p.price for p in prices)])

        self._stage("Looking for the cheapest months")
        await self._together(*(scan(w, first) for w in windows))
        self._publish()
        if not self.report.dates:
            self.report.notices.append("No source had prices for this route.")
            return

        if others:
            self._stage("Trying shorter and longer trips in the cheapest months")
            cheapest = sorted(lowest, key=lambda w: lowest[w])[:CHEAP_WINDOWS]
            await self._together(*(scan(w, s) for w in cheapest for s in others))
            self._publish()

        self._stage("Finding real flights for the cheapest dates")
        await self._together(*(self._verify(p) for p in cheapest_anytime(self.report.dates, 6, past=self._past())))

    def _past(self) -> dict:
        r = self.req
        if r.return_from:
            return {}
        return self.storage.past_lows(r.origin, r.destination, r.cabin, r.travellers, r.currency)

    async def quick_prices(self) -> list[DatePrice]:
        """Calendar prices for one trip length only. Used by automatic checks, which must stay cheap."""
        if self.req.return_from:
            await self._open_jaw_dates()
            return self.report.dates
        stay = self.req.stay_days
        windows = [departure_window(self.req, self.today)]
        if self.req.any_dates:
            stay = sample_stays(self.req.stay_min, self.req.stay_max)[0] if self.req.return_date else None
            windows = year_windows(self.today, self.req.stay_max if stay else 0, self._calendar_span())

        async def scan(start: date, end: date) -> None:
            back = start + timedelta(days=stay) if stay is not None else None
            prices = await self._calendar(self.req.on(start, back), start, end)
            self.report.dates += [
                p for p in prices if self.req.any_dates or allowed(self.req, p.departure_date, p.return_date)
            ]

        await self._together(*(scan(*w) for w in windows if w[0] <= w[1]))
        self._record_history()
        return self.report.dates

    async def confirm_cheapest(self, prices: list[DatePrice]) -> DatePrice | None:
        """The cheapest real flight on the three cheapest dates, as a date price."""
        await self._together(*(self._verify(p) for p in cheapest_anytime(prices, 3, per_month=3)))
        if not self.offers:
            return None
        best = min(self.offers, key=lambda o: o.price)
        return DatePrice(
            departure_date=best.legs[0].segments[0].departs_at.date(),
            return_date=best.legs[1].segments[0].departs_at.date() if len(best.legs) == 2 else None,
            price=best.price,
            currency=best.currency,
            source=best.source,
            freshness=best.freshness,
            checked_at=best.checked_at,
        )

    async def _verify(self, price: DatePrice, **changes) -> None:
        trip = self.req.on(price.departure_date, price.return_date, **changes)
        self._add(await self._search_one(trip))
        if trip.open_jaw:
            self._add(await self._two_one_ways(trip))

    def _best(self) -> float | None:
        costs = [o.total_cost for o in self.offers] + ([self.report.baseline.price] if self.report.baseline else [])
        return min(costs, default=None)

    def _ground(self, *legs: tuple[str, str]) -> tuple[float, str | None]:
        """Cost of reaching other airports than the requested ones, for the whole party."""
        r, table, usd, notes = self.req, airports(), 0.0, []
        wanted = [(r.origin, r.destination), (r.return_from or r.destination, r.origin)]
        for asked, used in (pair for w, leg in zip(wanted, legs, strict=False) for pair in zip(w, leg, strict=True)):
            if asked != used and asked in table and used in table:
                a, b = table[asked], table[used]
                usd += ground_cost_usd(a, b)
                border = " and cross a border" if a.country != b.country else ""
                notes.append(f"Uses {used} instead of {asked}: travel about {distance_km(a, b):.0f} km{border}.")
        return round(usd * r.travellers * self.usd_rate, 2), " ".join(dict.fromkeys(notes)) or None

    async def _nearby(self) -> None:
        start, end = departure_window(self.req, self.today)
        if start > end:
            return
        r, ideas = self.req, self.ideas

        def around(code: str, suggested: list[str]) -> list[str]:
            return list(dict.fromkeys([*suggested, *(a.code for a in nearby(code))]))[:3]

        pairs = [(code, r.destination) for code in around(r.origin, ideas.near_origin)]
        pairs += [(r.origin, code) for code in around(r.destination, ideas.near_destination)]
        stay = self.req.stay_days
        back = start + timedelta(days=stay) if stay is not None else None
        found: list[tuple[float, DatePrice, str, str]] = []

        def ground(o: str, d: str) -> float:
            return self._ground(*[(o, d), (d, o)][: 2 if back else 1])[0]

        async def scan(o: str, d: str) -> None:
            prices = await self._calendar(self.req.on(start, back, origin=o, destination=d), start, end)
            prices = [p for p in prices if allowed(self.req, p.departure_date, p.return_date)]
            if prices:
                best = min(prices, key=lambda p: p.price)
                found.append((best.price + ground(o, d), best, o, d))

        await self._together(*(scan(o, d) for o, d in pairs))
        limit = self._best()
        worth = [f for f in sorted(found, key=lambda f: f[0]) if limit is None or f[0] < limit * WORTH_IT]
        await self._together(*(self._verify(p, origin=o, destination=d) for _, p, o, d in worth[:2]))
        if back:
            await self._mixed_airports(found)

    async def _mixed_airports(self, found: list[tuple[float, DatePrice, str, str]]) -> None:
        """Use the nearby airport in one direction only, on the best dates so far. No calendar can estimate this,
        so at most one airport on each side is tried, and only if its own round trip is not much dearer."""
        best = min((o for o in self.offers if len(o.legs) == 2), key=lambda o: o.total_cost, default=None)
        if not best:
            return
        day, back = (leg.segments[0].departs_at.date() for leg in best.legs)
        close = [f for f in sorted(found, key=lambda f: f[0]) if f[0] < best.total_cost * MIXED_LIMIT]
        home_from = next((d for _, _, _, d in close if d != self.req.destination), None)
        home_to = next((o for _, _, o, _ in close if o != self.req.origin), None)
        trips = [self.req.on(day, back, return_from=home_from)] if home_from else []
        trips += [self.req.on(day, back, return_to=home_to)] if home_to else []
        for offers in await asyncio.gather(*(self._search_one(t) for t in trips)):
            self._add(offers)

    async def _separate_tickets(self) -> None:
        start, end = departure_window(self.req, self.today)
        if start > end:
            return
        seen = [stop.airport for o in self.offers for leg in o.legs for stop in leg.layovers]
        plans: list[tuple[float, date, Airport, int, int]] = []

        async def scan(hub: Airport) -> None:
            plans.extend(await self._estimate_split(hub, start, end))

        hubs = pick_hubs(self.req.origin, self.req.destination, self.ideas.hubs + seen)
        await self._together(*(scan(h) for h in hubs))
        # The best date per hub, then the best hubs.
        per_hub: dict[str, tuple[float, date, Airport, int, int]] = {}
        for plan in sorted(plans, key=lambda p: p[0]):
            per_hub.setdefault(plan[2].code, plan)
        limit = self._best()
        for cost, day, hub, out_gap, back_gap in list(per_hub.values())[:2]:
            if limit is None or cost < limit * WORTH_IT:
                await self._verify_split(day, hub, out_gap, back_gap)
        await self._three_tickets(hubs, start, end)

    def _gaps(self, hub: Airport) -> tuple[int, int]:
        """Days between the two departures on the way out, and between the two on the way back."""
        table = airports()
        near_start = distance_km(table[self.req.origin], hub) < SHORT_HOP_KM
        near_end = distance_km(hub, table[self.req.destination]) < SHORT_HOP_KM
        return (0 if near_start else 1), (0 if near_end else 1)

    async def _estimate_split(self, hub: Airport, start: date, end: date):
        """Cheapest sums of home<->hub and hub<->destination calendar prices."""
        out_gap, back_gap = self._gaps(hub)
        stay = self.req.stay_days
        if stay is not None and stay - out_gap < 1:
            return []
        out = timedelta(days=out_gap)
        outer = self.req.on(
            start, start + timedelta(days=stay + back_gap) if stay is not None else None, destination=hub.code
        )
        inner = self.req.on(start + out, start + timedelta(days=stay) if stay is not None else None, origin=hub.code)
        first = await self._calendar(outer, start, end)
        if not first:
            return []
        second = await self._calendar(inner, start + out, end + out)
        if second:
            self._hub_fares[hub.code] = (min(p.price for p in first), min(p.price for p in second))
        inner_price = {p.departure_date: p.price for p in second}
        return [
            (p.price + inner_price[p.departure_date + out], p.departure_date, hub, out_gap, back_gap)
            for p in first
            if p.departure_date + out in inner_price
        ]

    async def _verify_split(self, day: date, hub: Airport, out_gap: int, back_gap: int) -> None:
        """Look for real flights that connect. If none do, allow one more night at the hub and try once more."""
        stay = self.req.stay_days
        back = day + timedelta(days=stay) if stay is not None else None
        for extra in (0, 1):
            home = back + timedelta(days=back_gap + extra) if back else None
            away = day + timedelta(days=out_gap + extra)
            if back and away >= back:
                return
            outers, inners = await asyncio.gather(
                self._search_one(self.req.on(day, home, destination=hub.code)),
                self._search_one(self.req.on(away, back, origin=hub.code)),
            )
            if not outers or not inners:
                return
            if joined := joins(outers, inners, *self._connection_limits()):
                self._add(joined[:1])
                return

    def _connection_limits(self) -> tuple[int, int]:
        return self.settings.min_self_transfer_minutes, self.settings.max_self_transfer_minutes

    async def _three_tickets(self, hubs: list[Airport], start: date, end: date) -> None:
        """home <-> hub, hub <-> hub, hub <-> destination. Calendars already fetched for the two-ticket
        estimates come from the cache."""
        stay = self.req.stay_days
        if stay is not None and stay < 2:
            return
        fares = self._hub_fares
        origin, destination = self.req.origin, self.req.destination
        detours = possible_hubs(origin, destination)

        def close_to(end: int) -> list[Airport]:
            """Hubs already priced, or else the one least out of the way."""
            return [h for h in hubs if h.code in fares and self._gaps(h)[end] == 0] or [
                h for h in detours if self._gaps(h)[end] == 0
            ][:1]

        pairs = hub_pairs(origin, destination, close_to(0), close_to(1)) if detours else []
        pairs.sort(key=lambda p: fares.get(p[0].code, (0, 0))[0] + fares.get(p[1].code, (0, 0))[1])

        def tickets(day: date, a: Airport, b: Airport) -> list[Trip]:
            """The long flight leaves on the same day and lands on the next, in both directions."""
            back = day + timedelta(days=stay) if stay is not None else None
            return [
                self.req.on(day, back + timedelta(days=1) if back else None, destination=a.code),
                self.req.on(day, back, origin=a.code, destination=b.code),
                self.req.on(day + timedelta(days=1), back, origin=b.code),
            ]

        plans: list[tuple[float, date, Airport, Airport]] = []
        for a, b in pairs[:2]:
            shifts = [timedelta(days=(t.departure_date - start).days) for t in tickets(start, a, b)]
            calendars = [
                {p.departure_date - shift: p.price for p in await self._calendar(trip, start + shift, end + shift)}
                for trip, shift in zip(tickets(start, a, b), shifts, strict=True)
            ]
            days = set.intersection(*(set(c) for c in calendars))
            plans += [(sum(c[day] for c in calendars), day, a, b) for day in days]
        if not plans:
            return
        cost, day, a, b = min(plans, key=lambda p: (p[0], p[1]))
        limit = self._best()
        if limit is not None and cost >= limit * WORTH_IT:
            return
        *long_way, inner = tickets(day, a, b)
        first, middle, last = await asyncio.gather(*(self._search_one(t) for t in (*long_way, inner)))
        limits = self._connection_limits()
        joined = joins(joins(first, middle, *limits), last, *limits)
        if not joined and first and middle and (inner.stay_days is None or inner.stay_days > 2):
            # Allow a night at the second hub on the way out and another on the way back.
            night = timedelta(days=1)
            inner = inner.on(inner.departure_date + night, inner.return_date - night if inner.return_date else None)
            joined = joins(joins(first, middle, *limits), await self._search_one(inner), *limits)
        self._add(joined[:1])

    # --- results -------------------------------------------------------------------------------------

    def _add(self, offers: list[Offer]) -> None:
        for offer in offers:
            ends = [(leg.segments[0].origin, leg.segments[-1].destination) for leg in offer.legs]
            offer.ground_cost, offer.ground_note = self._ground(*ends)
            offer.warnings = warnings_for(
                offer, self.req.origin, ends[0][1] if self.req.deals else self.req.destination
            )
            if self.req.return_from and len(ends) == 2:
                offer.warnings.insert(
                    0, f"Lands at {ends[0][1]} and flies home from {ends[1][0]}. Travel between them is not included."
                )
            offer.value_score = value_score(offer, self.usd_rate, self.req)
        self.offers = merge(self.offers + offers)

    def _publish(self) -> None:
        base = self.report.baseline
        for offer in self.offers:
            offer.savings = round(base.price - offer.total_cost, 2) if base else None
        picks = highlights(self.offers)
        chosen = {picks.cheapest, picks.best_value, picks.fastest}
        ranked = sorted(self.offers, key=lambda o: o.total_cost)
        self.report.offers = ranked[:MAX_OFFERS] + [o for o in ranked[MAX_OFFERS:] if o.id in chosen]
        self.report.highlights = picks
        self.report.dates.sort(key=lambda p: (p.departure_date, p.return_date or p.departure_date))
        self.report.requests_used = dict(self.budget.used)

    def _record_history(self) -> None:
        r = self.req
        if r.return_from:
            return  # the history is kept per round trip or one-way route
        self.storage.record_prices(
            [
                (
                    r.origin,
                    r.destination,
                    p.departure_date.isoformat(),
                    p.return_date.isoformat() if p.return_date else None,
                    r.cabin,
                    r.travellers,
                    p.price,
                    p.currency,
                    p.source,
                    p.checked_at.isoformat(),
                )
                for p in self.report.dates
                if p.freshness == "live"
            ]
        )
