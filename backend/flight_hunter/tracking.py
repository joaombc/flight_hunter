"""Saved searches that are checked on their own, and the alerts they raise."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from . import mailer
from .airports import airports
from .booking import find_links
from .config import Settings
from .engine import Hunt
from .fx import Fx
from .models import DatePrice, SavedSearch, SearchReport
from .providers.base import Provider
from .storage import Storage

log = logging.getLogger(__name__)

USAGE = "tracking"  # the monthly counter that keeps automatic checks apart from your own searches
DROP = 0.90  # a drop, or another date, must be at least 10% cheaper to be worth an alert
SAME_PRICE = 1.01
DEAL = 10  # percent below the usual price
DEALS_TOLD = 3  # per check, best first


class Tracker:
    def __init__(self, storage: Storage, providers: list[Provider], fx: Fx, settings: Settings):
        self.storage, self.providers, self.fx, self.settings = storage, providers, fx, settings
        self._lock = asyncio.Lock()

    async def run_forever(self) -> None:
        while True:
            try:
                await self.check_due()
                await self.email_alerts()
            except Exception:
                log.exception("price tracking failed")
            await asyncio.sleep(600)

    async def email_alerts(self) -> None:
        """Alerts that could not be sent are tried again at the next round, for a day."""
        if not mailer.configured(self.settings):
            return
        alerts = self.storage.alerts_to_email(datetime.now(timezone.utc) - timedelta(days=1))
        if not alerts:
            return
        subject = alerts[0].message if len(alerts) == 1 else f"{len(alerts)} flight price alerts"
        text = (
            "\n\n".join("\n".join(filter(None, [a.message, a.url])) for a in alerts)
            + "\n\nFares change quickly. Open Flight Hunter to check them."
        )
        try:
            await mailer.send(self.settings, subject, text)
        except mailer.MailError as e:
            log.warning("%s", e)
            return
        self.storage.mark_emailed([a.id for a in alerts])

    def _due(self, saved: SavedSearch, now: datetime) -> bool:
        # Any dates and deals cost ten to thirty times as much, so they run weekly.
        every = timedelta(days=7 if saved.request.any_dates else 1)
        return saved.watch and (saved.checked_at is None or now - saved.checked_at >= every)

    async def check_due(self, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        for saved in self.storage.saved_searches():
            if self._due(saved, now):
                await self.check(saved.id, now)

    async def check(self, saved_id: int, now: datetime | None = None) -> SavedSearch | None:
        now = now or datetime.now(timezone.utc)
        async with self._lock:
            saved = self.storage.saved_search(saved_id)
            if not saved:
                return None
            before = saved.price
            saved.checked_at, saved.problem = now, None
            if not saved.request.any_dates and saved.request.departure_date <= now.date():
                saved.watch, saved.problem = False, "The departure date has passed."
            elif self.storage.usage(USAGE) >= self.settings.max_tracking_requests_per_month:
                saved.problem = "Automatic checks reached their monthly request limit."
            else:
                await self._price(saved, before, now.date())
            # The user may have changed or deleted it while the prices were loading.
            if not (current := self.storage.saved_search(saved_id)):
                return None
            saved.target_price, saved.watch = current.target_price, current.watch and saved.watch
            self.storage.update_saved(saved)
            return saved

    async def _price(self, saved: SavedSearch, before: float | None, today: date) -> None:
        report = SearchReport(id="tracking", request=saved.request)
        hunt = Hunt(report, self.providers, self.fx, self.storage, self.settings, today)
        try:
            if saved.request.deals:
                await self._deals(saved, hunt)
                return
            prices = await hunt.quick_prices()
            if not prices:
                saved.problem = " ".join([*report.provider_errors.values(), *report.notices]) or "No prices found."
                return
            best = min(prices, key=lambda p: p.price)
            wanted = (saved.request.departure_date, saved.request.return_date)
            exact = next((p for p in prices if (p.departure_date, p.return_date) == wanted), None)
            exact = None if saved.request.any_dates else exact
            confirmed = False
            if self._reason(saved, best, before, exact):
                # Calendar prices can be stale. Only a real flight is worth interrupting someone for.
                best, confirmed = await hunt.confirm_cheapest(prices) or best, True
                if not hunt.offers:
                    saved.problem = "A lower calendar price showed up, but no flight could be found for it."
                    return
            saved.price, saved.currency = best.price, saved.request.currency
            saved.departure_date, saved.return_date, saved.confirmed = best.departure_date, best.return_date, confirmed
            if confirmed and (reason := self._reason(saved, best, before, exact)):
                kind, message = reason
                self.storage.add_alert(saved.id, kind, message, best.price)
        finally:
            for _ in range(sum(hunt.budget.used.values())):
                self.storage.add_usage(USAGE)

    async def _deals(self, saved: SavedSearch, hunt: Hunt) -> None:
        """One alert for each deal not told before, with a link, because deals do not wait for another search."""
        report = await hunt.run()
        if not report.offers:
            saved.problem = (
                report.stage if report.status == "failed" else " ".join(report.notices) or "No prices found."
            )
            return
        offers = sorted(report.offers, key=lambda o: (-(o.below_usual or 0), o.total_cost))
        days = [[leg.segments[0].departs_at.date() for leg in o.legs] for o in offers]
        places = [o.legs[0].segments[-1].destination for o in offers]
        places = [airports()[code].city if code in airports() else code for code in places]
        saved.price, saved.currency, saved.place, saved.confirmed = offers[0].price, offers[0].currency, places[0], True
        saved.departure_date, saved.return_date = days[0][0], days[0][1] if len(days[0]) == 2 else None
        told = 0
        for offer, (first, *back), place in zip(offers, days, places, strict=True):
            if (offer.below_usual or 0) < DEAL or told == DEALS_TOLD:
                break
            when = " to ".join(f"{d:%b} {d.day}" for d in (first, *back))
            route = f"{saved.request.origin} to {place} for {offer.currency}"
            message = f"{route} {offer.price:,.0f}, {when}. {offer.below_usual}% below the usual price."
            if self.storage.already_told(saved.id, f"{route} %, {when}. %", offer.price):
                continue
            links, _ = await find_links(offer, self.providers, hunt.budget)
            self.storage.add_alert(saved.id, "deal", message, offer.price, links[0].url if links else None)
            told += 1

    def _reason(
        self, saved: SavedSearch, best: DatePrice, before: float | None, exact: DatePrice | None
    ) -> tuple[str, str] | None:
        """What is worth telling, most important first. Nothing is told twice at the same price."""
        if before is not None and best.price * SAME_PRICE >= before:
            return None
        r = saved.request
        fare = f"{r.origin} to {r.destination} for {r.currency} {best.price:,.0f}"
        when = " to ".join(f"{d:%b} {d.day}" for d in (best.departure_date, best.return_date) if d)
        if saved.target_price and best.price <= saved.target_price:
            return "target", f"{fare}, {when}. Your target was {saved.target_price:,.0f}."
        if before is not None and best.price <= before * DROP:
            return "drop", f"{fare}, {when}. It was {before:,.0f} at the last check."
        other_day = exact and (best.departure_date, best.return_date) != (exact.departure_date, exact.return_date)
        if other_day and best.price <= exact.price * DROP:
            return "date", f"{fare}, {when}. Your dates cost {exact.price:,.0f}."
        return None
