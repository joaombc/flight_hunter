import json
from datetime import date

import httpx
import pytest
from conftest import ignav_itinerary, ignav_segment

from flight_hunter.fetch import Budget, ProviderError
from flight_hunter.models import Trip
from flight_hunter.providers.duffel import Duffel, iso_minutes
from flight_hunter.providers.ignav import Ignav
from flight_hunter.providers.serpapi import SerpApi
from flight_hunter.providers.travelpayouts import Travelpayouts

TRIP = Trip(origin="BSB", destination="HKG", departure_date="2027-03-10", return_date="2027-03-24", max_stops=2)


@pytest.fixture
def budget(settings, storage):
    return Budget(settings, storage)


async def test_ignav_round_trip(make_fetcher, budget):
    seen = {}

    def handler(r):
        seen.update(path=r.url.path, key=r.headers["x-api-key"], body=json.loads(r.content))
        good = ignav_itinerary(
            900,
            [
                [ignav_segment("BSB", "HKG", "2027-03-10T08:00:00", 1500)],
                [ignav_segment("HKG", "BSB", "2027-03-24T08:00:00", 1600)],
            ],
            status="unverified",
        ) | {"bags": {"carry_on": 1}}
        return httpx.Response(
            200, json={"observed_at": "2026-12-31T09:00:00Z", "itineraries": [good, {"broken": True}]}
        )

    [offer] = await Ignav(make_fetcher(handler)).search(TRIP, budget)
    assert seen["path"] == "/api/fares/round-trip" and seen["key"] == "k"
    assert seen["body"]["max_stops"] == 2 and seen["body"]["return_date"] == "2027-03-24"
    assert (offer.price, offer.verified, offer.ticketing) == (900, False, "unknown")
    assert (offer.baggage.carry_on, offer.baggage.checked) == (1, None)
    assert offer.checked_at.isoformat() == "2026-12-31T09:00:00+00:00"
    assert offer.duration_minutes == 3100


async def test_ignav_open_jaw(make_fetcher, budget):
    def handler(r):
        body = json.loads(r.content)
        if r.url.path.endswith("booking-links"):
            link = {"provider_name": "X", "url": "https://x.test"}
            options = [{"leg_indexes": i, "links": [link]} for i in ([0, 1], [1])]
            return httpx.Response(200, json={"itinerary": {"legs": [{}, {}]}, "booking_options": options})
        assert r.url.path == "/api/fares/search" and not {"origin", "destination", "return_date"} & set(body)
        assert body["legs"] == [
            {"origin": "BSB", "destination": "HKG", "departure_date": "2027-03-10"},
            {"origin": "BKK", "destination": "BSB", "departure_date": "2027-03-24"},
        ]
        legs = [
            {
                "segments": [ignav_segment(x["origin"], x["destination"], "2027-03-10T08:00:00", 9)],
                "duration_minutes": 9,
            }
            for x in body["legs"]
        ]
        return httpx.Response(200, json={"itineraries": [ignav_itinerary(900, []) | {"legs": legs}]})

    ignav = Ignav(make_fetcher(handler))
    [offer] = await ignav.search(TRIP.model_copy(update={"return_from": "BKK"}), budget)
    assert offer.legs[1].segments[0].origin == "BKK" and offer.tickets[0].route == "BSB-HKG, BKK-BSB"
    links = await ignav.booking_links(offer.tickets[0].booking_ref, budget)
    assert [link.covers for link in links] == ["whole trip", "inbound only"]


async def test_ignav_reports_a_changed_format(make_fetcher, budget):
    f = make_fetcher(lambda r: httpx.Response(200, json={"itineraries": [{"new": "shape"}]}))
    with pytest.raises(ProviderError, match="format changed"):
        await Ignav(f).search(TRIP, budget)


async def test_ignav_booking_links_only_pass_https(make_fetcher, budget):
    links = [
        {
            "provider_name": "Qatar",
            "provider_type": "airline",
            "specificity": "exact_flight",
            "url": "https://q.test/x",
            "price": {"amount": 900, "currency": "USD", "status": "verified"},
        },
        {
            "provider_name": "Agency",
            "provider_type": "third_party",
            "specificity": "search_results",
            "url": "https://a.test",
        },
        {"provider_name": "Bad", "url": "javascript:alert(1)"},
        {"provider_name": "Plain", "url": "http://insecure.test"},
    ]
    body = {"itinerary": {"inbound": {}}, "booking_options": [{"legs": ["outbound", "inbound"], "links": links}]}
    found = await Ignav(make_fetcher(lambda r: httpx.Response(200, json=body))).booking_links({"ignav_id": "1"}, budget)
    assert [(x.seller, x.kind, x.exact_flight) for x in found] == [
        ("Qatar", "airline", True),
        ("Agency", "agency", False),
    ]
    assert "select the same flights" in found[1].note


def google(price, o, d, **extra):
    return {
        "flights": [
            {
                "departure_airport": {"id": o, "time": "2027-03-10 15:10"},
                "arrival_airport": {"id": d, "time": "2027-03-11 19:35"},
                "duration": 1500,
                "airline": "ANA",
                "flight_number": "NH 962",
                "airline_logo": "https://www.gstatic.com/flights/airline_logos/70px/NH.png",
            }
        ],
        "total_duration": 1500,
        "price": price,
        **extra,
    }


async def test_serpapi_completes_the_round_trip_with_a_second_request(make_fetcher, budget):
    calls = []

    def handler(r):
        calls.append(dict(r.url.params))
        if "departure_token" in r.url.params:
            return httpx.Response(200, json={"other_flights": [google(950, "HKG", "BSB", booking_token="B")]})
        out = [google(990, "BSB", "HKG", departure_token="dear"), google(940, "BSB", "HKG", departure_token="cheap")]
        return httpx.Response(200, json={"best_flights": out})

    [offer] = await SerpApi(make_fetcher(handler, serpapi_api_key="s")).search(TRIP, budget)
    assert calls[1]["departure_token"] == "cheap" and calls[0]["stops"] == "3" and calls[0]["type"] == "1"
    assert offer.price == 950 and len(offer.legs) == 2 and offer.verified is False
    assert offer.legs[0].segments[0].carrier_code == "NH" and offer.legs[0].segments[0].flight_number == "962"
    assert offer.tickets[0].booking_ref["booking_token"] == "B"


async def test_serpapi_calendar_and_empty_result(make_fetcher, budget):
    def handler(r):
        assert r.url.params["round_trip_days"] == "14"
        return httpx.Response(
            200, json={"prices": [{"outbound_date": "2027-03-09", "return_date": "2027-03-23", "price": 800}]}
        )

    p = SerpApi(make_fetcher(handler, serpapi_api_key="s"))
    [day] = await p.calendar(TRIP, date(2027, 3, 1), date(2027, 3, 20), budget)
    assert day.price == 800
    none = {"error": "Google Flights hasn't returned any results for this query."}
    empty = SerpApi(make_fetcher(lambda r: httpx.Response(200, json=none), serpapi_api_key="s"))
    assert await empty.search(TRIP.on(date(2027, 3, 11), None), budget) == []


def duffel_offer():
    def slice_(o, d):
        return {
            "duration": "P1DT2H26M",
            "segments": [
                {
                    "origin": {"iata_code": o},
                    "destination": {"iata_code": d},
                    "departing_at": "2027-03-10T16:38:02",
                    "arriving_at": "2027-03-11T18:38:02",
                    "duration": "PT26H26M",
                    "marketing_carrier": {"iata_code": "BA", "name": "British Airways"},
                    "operating_carrier": {"name": "British Airways"},
                    "marketing_carrier_flight_number": "1234",
                    "passengers": [{"baggages": [{"type": "checked", "quantity": 1 if o == "BSB" else 2}]}],
                }
            ],
        }

    return {
        "total_amount": "845.00",
        "total_currency": "GBP",
        "expires_at": "2027-01-17T10:42:14.545Z",
        "slices": [slice_("BSB", "HKG"), slice_("HKG", "BSB")],
    }


async def test_duffel_maps_live_offers(make_fetcher, budget):
    f = make_fetcher(
        lambda r: httpx.Response(200, json={"data": {"live_mode": True, "offers": [duffel_offer()]}}),
        duffel_access_token="duffel_live_x",
    )
    [offer] = await Duffel(f).search(TRIP, budget)
    assert offer.price == 845 and offer.currency == "GBP" and offer.verified
    assert offer.baggage.checked == 1, "the lowest allowance on the trip is the one that counts"
    assert offer.legs[0].duration_minutes == 1586


async def test_duffel_never_returns_test_fares(make_fetcher, budget):
    f = make_fetcher(
        lambda r: httpx.Response(200, json={"data": {"live_mode": False, "offers": [duffel_offer()]}}),
        duffel_access_token="something",
    )
    with pytest.raises(ProviderError, match="not real"):
        await Duffel(f).search(TRIP, budget)


def test_iso_minutes():
    assert iso_minutes("PT02H26M") == 146
    with pytest.raises(ValueError):
        iso_minutes("PT")


async def test_travelpayouts_filters_and_marks_cached(make_fetcher, budget):
    def row(dep, ret, value, changes=1):
        return {
            "depart_date": dep,
            "return_date": ret,
            "value": value,
            "found_at": "2026-12-30T06:33:32+04:00",
            "number_of_changes": changes,
        }

    rows = [
        row("2027-03-09", "2027-03-23", 700),
        row("2027-03-09", "2027-03-12", 300),
        row("2027-03-30", "2027-04-13", 200),
        row("2027-03-11", "2027-03-25", 100, changes=3),
    ]
    f = make_fetcher(lambda r: httpx.Response(200, json={"success": True, "data": rows}), travelpayouts_token="t")
    found = await Travelpayouts(f).calendar(TRIP, date(2027, 3, 1), date(2027, 3, 20), budget)
    assert [(p.price, p.freshness) for p in found] == [(700, "cached")]
