"""Which dates to look at. Pure functions."""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median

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


def likely_deals(found: dict[str, tuple[float, list[DatePrice]]], limit: int) -> list[tuple[str, DatePrice]]:
    """The best date for each destination, for the destinations most likely to be on sale.

    `found` has the distance in km and the prices by date. Two signs count, in turn: a day far cheaper than the others
    on the same route, and a low price for the distance. The usual price of a route is only known after a real search.
    """
    best = {code: min(prices, key=lambda p: p.price) for code, (_, prices) in found.items() if prices}
    by_drop = sorted(best, key=lambda c: best[c].price / median(p.price for p in found[c][1]))
    by_distance = sorted(best, key=lambda c: best[c].price / (found[c][0] + 500))
    order = dict.fromkeys(code for both in zip(by_drop, by_distance, strict=True) for code in both)
    return [(code, best[code]) for code in order][:limit]


def pair_one_ways(there: list[DatePrice], back: list[DatePrice], fits) -> list[DatePrice]:
    """Date pairs priced as two one-way fares, for trips that no calendar covers."""
    return [
        DatePrice(
            departure_date=a.departure_date,
            return_date=b.departure_date,
            price=round(a.price + b.price, 2),
            currency=a.currency,
            source=a.source,
            freshness="live" if a.freshness == b.freshness == "live" else "cached",
            checked_at=min(a.checked_at, b.checked_at),
        )
        for a in there
        for b in back
        if fits(a.departure_date, b.departure_date)
    ]


Past = dict[tuple[date, date | None], float]  # lowest price ever seen per date pair


def _past(past: Past | None, p: DatePrice) -> float:
    """Orders equal prices: dates that have been cheap before come first."""
    return (past or {}).get((p.departure_date, p.return_date), float("inf"))


def best_dates(prices: list[DatePrice], req: SearchRequest, limit: int, past: Past | None = None) -> list[DatePrice]:
    """Cheapest date pairs with different departure days, leaving out the requested dates."""
    picked: dict[date, DatePrice] = {}
    for p in sorted(prices, key=lambda p: (p.price, _past(past, p), abs((p.departure_date - req.departure_date).days))):
        if (p.departure_date, p.return_date) != (req.departure_date, req.return_date):
            picked.setdefault(p.departure_date, p)
    return list(picked.values())[:limit]


def sample_stays(shortest: int, longest: int, count: int = 5) -> list[int]:
    """Trip lengths spread over the range, the middle one first."""
    steps = min(count, longest - shortest + 1)
    lengths = [shortest + round(i * (longest - shortest) / max(steps - 1, 1)) for i in range(steps)]
    middle = lengths.pop(len(lengths) // 2)
    return [middle, *lengths]


def year_windows(today: date, longest_stay: int, span: int) -> list[tuple[date, date]]:
    """Consecutive departure windows as far ahead as fares are sold, leaving room for the return."""
    start, last = today + timedelta(days=1), today + timedelta(days=min(329, 360 - longest_stay))
    windows = []
    while start <= last:
        end = min(start + timedelta(days=span - 1), last)
        windows.append((start, end))
        start = end + timedelta(days=1)
    return windows


def cheapest_anytime(
    prices: list[DatePrice], limit: int, per_month: int = 2, past: Past | None = None
) -> list[DatePrice]:
    """Cheapest date pairs, with a few per month so that one cheap week does not fill the list."""
    picked: dict[date, DatePrice] = {}
    months: dict[str, int] = {}
    for p in sorted(prices, key=lambda p: (p.price, _past(past, p), p.departure_date)):
        month = f"{p.departure_date:%Y-%m}"
        if p.departure_date not in picked and months.get(month, 0) < per_month:
            picked[p.departure_date] = p
            months[month] = months.get(month, 0) + 1
    return list(picked.values())[:limit]
