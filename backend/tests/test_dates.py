from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from flight_hunter.dates import (
    allowed,
    best_dates,
    cheapest_anytime,
    departure_window,
    sample_stays,
    stay_lengths,
    year_windows,
)
from flight_hunter.models import DatePrice, SearchRequest


def req(**kw):
    base = dict(origin="bsb", destination="HKG", departure_date="2027-03-10", return_date="2027-03-24")
    return SearchRequest(**{**base, **kw})


def price(dep, ret, amount):
    return DatePrice(
        departure_date=dep,
        return_date=ret,
        price=amount,
        currency="USD",
        source="x",
        freshness="live",
        checked_at=datetime.now(timezone.utc),
    )


def test_window_never_starts_in_the_past():
    assert departure_window(req(), date(2027, 3, 5)) == (date(2027, 3, 6), date(2027, 3, 24))
    assert departure_window(req(departure_days_before=3, departure_days_after=7), date(2027, 1, 1)) == (
        date(2027, 3, 7),
        date(2027, 3, 17),
    )


def test_stay_lengths_start_with_the_requested_one():
    assert stay_lengths(req(stay_tolerance=2)) == [14, 15, 13, 16, 12]
    assert stay_lengths(req(return_date="2027-03-12", stay_tolerance=3)) == [2, 3, 1, 4, 5]
    assert stay_lengths(req(return_date="2027-03-10", stay_tolerance=1)) == [0, 1]
    assert stay_lengths(req(return_date=None)) == [None]


def test_return_flexibility_is_independent():
    r = req(return_days_before=0, return_days_after=2)
    assert allowed(r, date(2027, 3, 1), date(2027, 3, 24))
    assert allowed(r, date(2027, 3, 24), date(2027, 3, 26))
    assert not allowed(r, date(2027, 3, 10), date(2027, 3, 23))
    assert not allowed(r, date(2027, 3, 25), date(2027, 3, 26))


def test_best_dates_skips_requested_pair_and_repeated_departures():
    prices = [
        price("2027-03-10", "2027-03-24", 1),
        price("2027-03-08", "2027-03-22", 500),
        price("2027-03-08", "2027-03-23", 510),
        price("2027-03-15", "2027-03-29", 600),
    ]
    assert [p.price for p in best_dates(prices, req(), 5)] == [500, 600]


def test_sampled_stays_cover_the_range_middle_first():
    assert sample_stays(7, 30) == [19, 7, 13, 24, 30]
    assert sample_stays(5, 6) == [6, 5]
    assert sample_stays(10, 10) == [10]


def test_year_windows_are_contiguous_and_leave_room_for_the_return():
    windows = year_windows(date(2027, 1, 1), 30, 31)
    assert windows[0] == (date(2027, 1, 2), date(2027, 2, 1)) and len(windows) == 11
    assert all((b[0] - a[1]).days == 1 for a, b in zip(windows, windows[1:], strict=False))
    assert windows[-1][1] == date(2027, 11, 26)
    assert (year_windows(date(2027, 1, 1), 60, 31)[-1][1] - date(2027, 1, 1)).days == 300


def test_cheapest_anytime_spreads_over_months():
    prices = [price(f"2027-04-{d:02d}", "2027-05-20", 100 + d) for d in range(1, 9)]
    prices.append(price("2027-09-01", "2027-09-20", 300))
    assert [p.price for p in cheapest_anytime(prices, 5)] == [101, 102, 300]


@pytest.mark.parametrize(
    "bad",
    [
        {"destination": "BSB"},
        {"return_date": "2027-03-01"},
        {"origin": "BRASILIA"},
        {"infants_on_lap": 2},
        {"any_dates": True, "stay_min": 20, "stay_max": 10},
        {"adults": 9, "children": 1},
    ],
)
def test_invalid_requests_are_refused(bad):
    with pytest.raises(ValidationError):
        req(**bad)
