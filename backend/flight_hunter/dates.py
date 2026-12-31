"""Which dates to look at. Pure functions."""

from __future__ import annotations

from datetime import date, timedelta

from .models import DatePrice, SearchRequest


def departure_window(req: SearchRequest, today: date) -> tuple[date, date]:
    first = max(req.departure_date - timedelta(days=req.departure_days_before), today + timedelta(days=1))
    last = req.departure_date + timedelta(days=req.departure_days_after)
    return first, last


def stay_lengths(req: SearchRequest) -> list[int | None]:
    """Trip lengths to scan, closest to the requested one first. [None] for one-way."""
    base = req.stay_days
    if base is None:
        return [None]
    options = [base + sign * n for n in range(req.stay_tolerance + 1) for sign in ((1, -1) if n else (1,))]
    return [s for s in options if s >= min(base, 1)]


def allowed(req: SearchRequest, departure: date, return_date: date | None) -> bool:
    before, after = timedelta(days=req.departure_days_before), timedelta(days=req.departure_days_after)
    if not req.departure_date - before <= departure <= req.departure_date + after:
        return False
    if req.return_date is None:
        return return_date is None
    if return_date is None:
        return False
    before, after = timedelta(days=req.return_days_before), timedelta(days=req.return_days_after)
    return req.return_date - before <= return_date <= req.return_date + after


def best_dates(prices: list[DatePrice], req: SearchRequest, limit: int) -> list[DatePrice]:
    """Cheapest date pairs with different departure days, leaving out the requested dates."""
    picked: dict[date, DatePrice] = {}
    for p in sorted(prices, key=lambda p: (p.price, abs((p.departure_date - req.departure_date).days))):
        if (p.departure_date, p.return_date) != (req.departure_date, req.return_date):
            picked.setdefault(p.departure_date, p)
    return list(picked.values())[:limit]
