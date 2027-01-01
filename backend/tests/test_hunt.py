from datetime import date

from conftest import TODAY, FakeIgnav

from flight_hunter.airports import airports, ground_cost_usd
from flight_hunter.engine import Hunt
from flight_hunter.fx import Fx
from flight_hunter.models import SearchReport, SearchRequest
from flight_hunter.providers import build


async def hunt(make_fetcher, storage, settings, handler, overrides=None, **request):
    req = SearchRequest(
        **{
            "origin": "BSB",
            "destination": "HKG",
            "departure_date": "2027-03-10",
            "return_date": "2027-03-24",
            "nearby_airports": False,
            "separate_tickets": False,
            **request,
        }
    )
    fetcher = make_fetcher(handler, **(overrides or {}))
    report = SearchReport(id="1", request=req)
    return await Hunt(report, build(fetcher), Fx(fetcher), storage, fetcher.settings, today=TODAY).run()


async def test_finds_cheaper_dates_with_few_requests(make_fetcher, storage, settings):
    cheap = (date(2027, 3, 3), date(2027, 3, 18))
    fake = FakeIgnav(lambda o, d, dep, ret: 600 if (dep, ret) == cheap else 1200)
    report = await hunt(make_fetcher, storage, settings, fake)
    assert report.status == "done"
    assert report.baseline.price == 1200
    best = report.offers[0]
    assert best.price == 600 and best.savings == 600 and best.id == report.highlights.cheapest
    assert best.legs[0].segments[0].departs_at.date() == cheap[0]
    assert fake.count("cheapest-dates") == 7, "one request per trip length covers the whole window"
    assert len(report.dates) > 150
    assert report.requests_used["ignav"] == len(fake.calls) <= 13


async def test_exact_dates_are_also_searched_with_a_stop_limit(make_fetcher, storage, settings):
    """Seen live on BSB-HKG: the open search missed a cheaper fare that a two-stop limit returned."""
    fake = FakeIgnav(lambda *a: 9226 if "max_stops" not in fake.calls[-1][1] else 8900)
    report = await hunt(make_fetcher, storage, settings, fake)
    assert report.baseline.price == 8900 and report.offers[0].savings == 0


async def test_page_price_is_the_baseline_and_is_converted(make_fetcher, storage, settings):
    fake = FakeIgnav(lambda *a: 1000)
    report = await hunt(
        make_fetcher, storage, settings, fake, currency="BRL", reference_price=1100, reference_currency="USD"
    )
    assert report.baseline.origin == "google_flights_page" and report.baseline.price == 5500
    offer = report.offers[0]
    assert offer.price == 5000 and offer.converted and offer.original_price == 1000 and offer.savings == 500
    assert offer.tickets[0].price == 5000


async def test_nearby_airport_counts_ground_transport(make_fetcher, storage, settings):
    fake = FakeIgnav(lambda o, d, dep, ret: 500 if d == "SZX" else 1000)
    report = await hunt(make_fetcher, storage, settings, fake, nearby_airports=True)
    best = report.offers[0]
    assert best.legs[0].segments[-1].destination == "SZX"
    assert best.ground_cost > 0 and best.total_cost == best.price + best.ground_cost
    assert "cross a border" in best.ground_note


async def test_nearby_airport_with_small_saving_is_not_verified(make_fetcher, storage, settings):
    fake = FakeIgnav(lambda o, d, dep, ret: 960 if d == "SZX" else 1000)
    await hunt(make_fetcher, storage, settings, fake, nearby_airports=True)
    assert not [b for path, b in fake.calls if path.endswith("round-trip") and b["destination"] == "SZX"]


async def test_separate_tickets_are_found_and_flagged(make_fetcher, storage, settings):
    def price(o, d, dep, ret):
        return {("BSB", "HKG"): 2000, ("BSB", "GRU"): 100, ("GRU", "HKG"): 700}.get((o, d), 3000)

    fake = FakeIgnav(price)
    # 08:00 BSB-GRU lands 18:00, so the onward flight leaves at 23:00. Back: HKG 01:00 lands 11:00, GRU at 20:00.
    fake.departure_hour = {("GRU", "HKG"): 23, ("HKG", "GRU"): 1, ("GRU", "BSB"): 20}
    report = await hunt(make_fetcher, storage, settings, fake, separate_tickets=True)
    best = report.offers[0]
    assert best.price == 800 and best.ticketing == "separate" and len(best.tickets) == 2
    assert best.legs[0].self_transfer_after == [0] and len(best.warnings) >= 3
    assert best.value_score > best.total_cost + 240, "self-transfer risk must weigh on Best value"


async def test_split_without_a_safe_connection_is_dropped(make_fetcher, storage, settings):
    def price(o, d, dep, ret):
        return {("BSB", "HKG"): 2000, ("BSB", "GRU"): 100, ("GRU", "HKG"): 700}.get((o, d), 3000)

    report = await hunt(
        make_fetcher, storage, settings, FakeIgnav(price), {"min_self_transfer_minutes": 2000}, separate_tickets=True
    )
    assert all(o.ticketing != "separate" for o in report.offers)


async def test_one_way_hunt(make_fetcher, storage, settings):
    fake = FakeIgnav(lambda o, d, dep, ret: 300 if dep == date(2027, 3, 5) else 500)
    report = await hunt(
        make_fetcher, storage, settings, fake, return_date=None, nearby_airports=True, separate_tickets=True
    )
    assert report.status == "done" and report.offers[0].price == 300
    assert all(p.return_date is None for p in report.dates)


async def test_spending_cap_is_respected_and_reported(make_fetcher, storage, settings):
    fake = FakeIgnav(lambda *a: 1000)
    report = await hunt(make_fetcher, storage, settings, fake, {"max_requests_per_search": 3}, separate_tickets=True)
    assert len(fake.calls) == 3 and report.status == "done"
    assert any("limit" in n for n in report.notices)


async def test_no_key_and_bad_key_are_explained(make_fetcher, storage, settings):
    import httpx

    report = await hunt(make_fetcher, storage, settings, FakeIgnav(lambda *a: 1), {"ignav_api_key": ""})
    assert report.status == "failed" and "API key" in report.stage

    def rejected(r):
        if r.url.host == "api.frankfurter.dev":
            return httpx.Response(200, json={"rates": {}})
        return httpx.Response(401, json={"error": {"message": "API key is invalid."}})

    report = await hunt(make_fetcher, storage, settings, rejected)
    assert report.status == "failed" and "key rejected" in report.stage and not report.offers


async def test_any_dates_finds_the_cheapest_pair_of_the_year(make_fetcher, storage, settings):
    def price(o, d, dep, ret):
        if dep == date(2027, 8, 17):
            return 500 if (ret - dep).days == 24 else 700
        return 1200

    fake = FakeIgnav(price)
    # The dates in the request, even impossible ones, must not matter.
    report = await hunt(make_fetcher, storage, settings, fake, any_dates=True, return_date="2027-01-05")
    assert report.status == "done" and report.baseline is None
    best = report.offers[0]
    assert best.price == 500 and best.savings is None and best.id == report.highlights.cheapest
    assert best.legs[0].segments[0].departs_at.date() == date(2027, 8, 17)
    assert best.legs[1].segments[0].departs_at.date() == date(2027, 9, 10)
    assert fake.count("cheapest-dates") == 11 + 4 * 4 and len(fake.calls) <= 33


async def test_any_dates_one_way(make_fetcher, storage, settings):
    fake = FakeIgnav(lambda o, d, dep, ret: 90 if dep == date(2027, 10, 2) else 400)
    report = await hunt(make_fetcher, storage, settings, fake, any_dates=True, return_date=None)
    assert report.offers[0].price == 90 and len(report.offers[0].legs) == 1
    assert fake.count("cheapest-dates") == 11


async def test_flying_home_from_another_city(make_fetcher, storage, settings):
    def price(o, d, dep, ret):
        assert ret is None, "only one-way fares can be added up"
        cheap = {("BSB", "HKG"): date(2027, 3, 8), ("BKK", "BSB"): date(2027, 3, 23)}[(o, d)]
        return 400 if dep == cheap else 600

    fake = FakeIgnav(price)
    fake.open_jaw = lambda legs: 700 if legs[0][2] == "2027-03-08" else 1100
    report = await hunt(make_fetcher, storage, settings, fake, return_from="BKK", nearby_airports=True)
    best = report.offers[0]
    assert report.status == "done" and best.price == 700 and best.ticketing == "unknown"
    assert [s.origin for leg in best.legs for s in leg.segments] == ["BSB", "BKK"]
    assert best.tickets[0].route == "BSB-HKG, BKK-BSB" and best.ground_cost == 0
    assert "Lands at HKG and flies home from BKK" in best.warnings[0]
    apart = next(o for o in report.offers if o.ticketing == "separate")
    assert apart.price == 1000 and len(apart.tickets) == 2 and not apart.legs[0].self_transfer_after
    assert min(p.price for p in report.dates) == 800 and fake.count("cheapest-dates") == 2
    assert report.baseline.price == 1100 and len(fake.calls) <= 18
    assert not storage.past_lows("BSB", "HKG", "economy", 1, "USD"), "must not mix with round-trip history"


async def test_flying_home_from_another_city_on_any_dates(make_fetcher, storage, settings):
    days = {("BSB", "HKG"): date(2027, 9, 5), ("BKK", "BSB"): date(2027, 9, 20)}
    fake = FakeIgnav(lambda o, d, dep, ret: 200 if dep == days[(o, d)] else 600)
    report = await hunt(make_fetcher, storage, settings, fake, any_dates=True, return_from="BKK")
    assert report.offers[0].price == 400 and report.offers[0].ticketing == "separate"
    assert len(fake.calls) <= 40 and not any("limit" in n for n in report.notices)


async def test_nearby_airport_in_one_direction(make_fetcher, storage, settings):
    fake = FakeIgnav(lambda o, d, dep, ret: {"HKG": 1000, "SZX": 1050}.get(d, 3000))
    fake.open_jaw = lambda legs: 700 if legs[1][0] == "SZX" else None
    report = await hunt(make_fetcher, storage, settings, fake, nearby_airports=True)
    best = report.offers[0]
    assert best.price == 700 and best.legs[1].segments[0].origin == "SZX"
    table = airports()
    assert best.ground_cost == ground_cost_usd(table["HKG"], table["SZX"]), "only needed in one direction"


async def test_three_tickets(make_fetcher, storage, settings):
    fares = {("BSB", "GRU"): 100, ("GRU", "BKK"): 500, ("BKK", "HKG"): 100}
    fake = FakeIgnav(lambda o, d, dep, ret: fares.get((o, d), 3000))
    # Every flight takes ten hours on the clock. Out: 08-18, 23-09 next day, 15-01. Back: 01-11, 16-02, 08-18.
    fake.departure_hour = {("GRU", "BKK"): 23, ("BKK", "HKG"): 15, ("HKG", "BKK"): 1, ("BKK", "GRU"): 16}
    report = await hunt(make_fetcher, storage, settings, fake, separate_tickets=True)
    best = report.offers[0]
    assert best.price == 700 and [t.route for t in best.tickets] == ["BSB-GRU", "GRU-BKK", "BKK-HKG"]
    assert best.legs[0].self_transfer_after == [0, 1] and best.legs[1].self_transfer_after == [0, 1]
    assert "GRU, BKK" in best.warnings[0]
    assert all(40 * 60 > stop.minutes >= 240 for leg in best.legs for stop in leg.layovers)
