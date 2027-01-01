from datetime import date, timedelta

import pytest
from conftest import TODAY, FakeIgnav
from test_hunt import hunt

from flight_hunter.airports import airports, deal_destinations
from flight_hunter.models import SearchRequest


def test_destinations_by_distance():
    table = airports()
    home = deal_destinations("BSB", "country")
    assert "GRU" in [a.code for a in home] and {a.country for a in home} == {"BR"}
    assert len({a.metro for a in home}) == len(home), "one airport per city"
    assert "GIG" in [a.code for a in deal_destinations("CGH", "country")]
    assert not {"GRU", "VCP"} & {a.code for a in deal_destinations("CGH", "country")}
    assert {"EZE", "SCL"} <= {a.code for a in deal_destinations("BSB", "near")}
    far = deal_destinations("BSB", "far")
    assert len({a.country for a in far}) == len(far) <= 27 and table["LIS"] in far
    assert deal_destinations("XXX", "far") == []


async def test_a_sale_is_found_and_measured_against_the_usual_price(make_fetcher, storage, settings):
    sale = TODAY + timedelta(days=9)
    fake = FakeIgnav(lambda o, d, dep, ret: 100 if (d, dep) == ("REC", sale) else 400)
    fake.usual = lambda d: 250 if d == "REC" else 390
    report = await hunt(
        make_fetcher, storage, settings, fake, deals="country", stay_min=5, stay_max=5, currency="BRL", market="BR"
    )
    assert report.status == "done" and report.request.destination == "ZZZ"
    best = report.offers[0]
    assert best.legs[0].segments[-1].destination == "REC" and best.price == 500 and best.below_usual == 60
    assert best.usual_low == 1250 and best.legs[1].segments[0].departs_at.date() == sale + timedelta(days=5)
    assert all(o.below_usual is None for o in report.offers[1:]) and len(report.offers) == 8
    assert len(fake.calls) <= 35 and not report.notices


async def test_no_sale_is_said_and_the_month_moves(make_fetcher, storage, settings):
    fake = FakeIgnav(lambda *a: 400)
    fake.usual = lambda d: 390
    report = await hunt(
        make_fetcher, storage, settings, fake, deals="near", deals_month=2, return_date=None, destination=""
    )
    assert "Nothing is below its usual price" in report.notices[0]
    assert all(len(o.legs) == 1 for o in report.offers)
    first = min(o.legs[0].segments[0].departs_at.date() for o in report.offers)
    assert first >= date(2027, 3, 5)


async def test_unknown_departure_airport_is_explained(make_fetcher, storage, settings):
    fake = FakeIgnav(lambda *a: 400)
    report = await hunt(make_fetcher, storage, settings, fake, deals="far", origin="QQQ")
    assert report.status == "failed" and "departure airport" in report.stage and not fake.calls


def test_anywhere_is_only_for_deals():
    with pytest.raises(ValueError, match="destination"):
        SearchRequest(origin="BSB", destination="ZZZ", departure_date="2027-03-10")
