"""The hunt: baseline, date matrix, nearby airports, separate tickets, ranking. See docs/architecture.md."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable
from datetime import date, datetime, timedelta, timezone

from .airports import Airport, airports, distance_km, ground_cost_usd, nearby, pick_hubs
from .config import Settings
from .dates import (
    allowed,
    best_dates,
    cheapest_anytime,
    departure_window,
    sample_stays,
    stay_lengths,
    year_windows,
)
from .fetch import Budget, BudgetExceeded, ProviderError
from .fx import Fx
from .models import Baseline, DatePrice, Offer, SearchReport, Trip
from .providers.base import Provider
from .ranking import highlights, merge, value_score
from .split import best_join, warnings_for
from .storage import Storage

log = logging.getLogger(__name__)

WORTH_IT = 0.95  # an alternative must look at least 5% cheaper before we spend requests verifying it
SHORT_HOP_KM = 3500
MAX_OFFERS = 80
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
    ):
        self.report, self.req = report, report.request
        self.providers = [p for p in providers if p.configured]
        self.fx, self.storage, self.settings = fx, storage, settings
        self.budget = Budget(settings, storage)
        self.today = today or datetime.now(timezone.utc).date()
        self.offers: list[Offer] = []
        self.usd_rate = 1.0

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
        await self._set_baseline()
        self._publish()

        self._stage("Comparing dates")
        await self._scan_dates()
        self._publish()

        self._stage("Checking the cheapest dates")
        await self._together(
            *(self._verify(p) for p in best_dates(self.report.dates, self.req, limit=4, past=self._past()))
        )
        self._publish()

        if self.req.nearby_airports:
            self._stage("Trying nearby airports")
            await self._nearby()
            self._publish()

        if self.req.separate_tickets:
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
        sources = [p for p in self.providers if p.has_offers]
        found = await asyncio.gather(*(self._try(p, p.search(trip, self.budget)) for p in sources))
        return [await self._localise(o) for offers in found for o in offers]

    async def _search_one(self, trip: Trip) -> list[Offer]:
        """The first source with an answer. Keeps side quests cheap."""
        for p in (p for p in self.providers if p.has_offers):
            if offers := await self._try(p, p.search(trip, self.budget)):
                return [await self._localise(o) for o in offers]
        return []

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

    async def _scan_dates(self) -> None:
        start, end = departure_window(self.req, self.today)
        if start > end:
            self.report.notices.append("The departure date is in the past.")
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

    async def _anytime(self) -> None:
        """No dates given: price the year ahead for one trip length, then try other lengths where it is cheapest."""
        first, *others = sample_stays(self.req.stay_min, self.req.stay_max) if self.req.return_date else [None]
        span = next((p.calendar_span for p in self.providers if p.has_calendar), 31)
        windows = year_windows(self.today, self.req.stay_max if first else 0, span)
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
        return self.storage.past_lows(r.origin, r.destination, r.cabin, r.travellers, r.currency)

    async def quick_prices(self) -> list[DatePrice]:
        """Calendar prices for one trip length only. Used by automatic checks, which must stay cheap."""
        stay = self.req.stay_days
        windows = [departure_window(self.req, self.today)]
        if self.req.any_dates:
            stay = sample_stays(self.req.stay_min, self.req.stay_max)[0] if self.req.return_date else None
            span = next((p.calendar_span for p in self.providers if p.has_calendar), 31)
            windows = year_windows(self.today, self.req.stay_max if stay else 0, span)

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
        self._add(await self._search_one(self.req.on(price.departure_date, price.return_date, **changes)))

    def _best(self) -> float | None:
        costs = [o.total_cost for o in self.offers] + ([self.report.baseline.price] if self.report.baseline else [])
        return min(costs, default=None)

    def _ground(self, origin: str, destination: str) -> tuple[float, str | None]:
        """Cost of reaching other airports than the requested ones, for the whole party."""
        table, usd, notes = airports(), 0.0, []
        for wanted, used in ((self.req.origin, origin), (self.req.destination, destination)):
            if wanted != used and wanted in table and used in table:
                a, b = table[wanted], table[used]
                usd += ground_cost_usd(a, b) * (2 if self.req.return_date else 1)
                border = " and cross a border" if a.country != b.country else ""
                notes.append(f"Uses {used} instead of {wanted}: travel about {distance_km(a, b):.0f} km{border}.")
        return round(usd * self.req.travellers * self.usd_rate, 2), " ".join(notes) or None

    async def _nearby(self) -> None:
        start, end = departure_window(self.req, self.today)
        if start > end:
            return
        pairs = [(a.code, self.req.destination) for a in nearby(self.req.origin)]
        pairs += [(self.req.origin, a.code) for a in nearby(self.req.destination)]
        stay = self.req.stay_days
        back = start + timedelta(days=stay) if stay is not None else None
        found: list[tuple[float, DatePrice, str, str]] = []

        async def scan(o: str, d: str) -> None:
            prices = await self._calendar(self.req.on(start, back, origin=o, destination=d), start, end)
            prices = [p for p in prices if allowed(self.req, p.departure_date, p.return_date)]
            if prices:
                best = min(prices, key=lambda p: p.price)
                found.append((best.price + self._ground(o, d)[0], best, o, d))

        await self._together(*(scan(o, d) for o, d in pairs))
        limit = self._best()
        worth = [f for f in sorted(found, key=lambda f: f[0]) if limit is None or f[0] < limit * WORTH_IT]
        await self._together(*(self._verify(p, origin=o, destination=d) for _, p, o, d in worth[:2]))

    async def _separate_tickets(self) -> None:
        start, end = departure_window(self.req, self.today)
        if start > end:
            return
        seen = [stop.airport for o in self.offers for leg in o.legs for stop in leg.layovers]
        plans: list[tuple[float, date, Airport, int, int]] = []

        async def scan(hub: Airport) -> None:
            plans.extend(await self._estimate_split(hub, start, end))

        await self._together(*(scan(h) for h in pick_hubs(self.req.origin, self.req.destination, seen)))
        # The best date per hub, then the best hubs.
        per_hub: dict[str, tuple[float, date, Airport, int, int]] = {}
        for plan in sorted(plans, key=lambda p: p[0]):
            per_hub.setdefault(plan[2].code, plan)
        limit = self._best()
        for cost, day, hub, out_gap, back_gap in list(per_hub.values())[:2]:
            if limit is None or cost < limit * WORTH_IT:
                await self._verify_split(day, hub, out_gap, back_gap)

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
            offer = best_join(
                outers,
                inners,
                self.settings.min_self_transfer_minutes,
                self.settings.max_self_transfer_minutes,
            )
            if offer:
                self._add([offer])
                return

    # --- results -------------------------------------------------------------------------------------

    def _add(self, offers: list[Offer]) -> None:
        for offer in offers:
            origin = offer.legs[0].segments[0].origin
            destination = offer.legs[0].segments[-1].destination
            offer.ground_cost, offer.ground_note = self._ground(origin, destination)
            offer.warnings = warnings_for(offer, self.req.origin, self.req.destination)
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
