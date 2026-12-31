from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from flight_hunter.dates import allowed, best_dates, departure_window, stay_lengths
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


@pytest.mark.parametrize(
    "bad",
    [
        {"destination": "BSB"},
        {"return_date": "2027-03-01"},
        {"origin": "BRASILIA"},
        {"infants_on_lap": 2},
        {"adults": 9, "children": 1},
    ],
)
def test_invalid_requests_are_refused(bad):
    with pytest.raises(ValidationError):
        req(**bad)
