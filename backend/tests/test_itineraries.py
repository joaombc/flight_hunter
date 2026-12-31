from datetime import datetime, timezone

import pytest

from flight_hunter.airports import airports, ground_cost_usd, nearby, pick_hubs
from flight_hunter.models import Leg, Offer, SearchRequest, Segment, Ticket
from flight_hunter.ranking import highlights, merge, value_score
from flight_hunter.split import join, warnings_for


def seg(o, d, dep, arr, number="1"):
    return Segment(origin=o, destination=d, departs_at=dep, arrives_at=arr, carrier_code="XX", flight_number=number)


def offer(price, legs, *, source="ignav", verified=True, ticketing="single", ground=0, travellers=1):
    return Offer(
        legs=legs,
        price=price,
        currency="USD",
        original_price=price,
        original_currency="USD",
        source=source,
        travellers=travellers,
        checked_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
        freshness="live",
        verified=verified,
        ticketing=ticketing,
        ground_cost=ground,
        tickets=[Ticket(source=source, route="A-B", price=price)],
    )


def direct(minutes=600, number="1"):
    return [Leg(segments=[seg("BSB", "HKG", "2027-03-10T08:00", "2027-03-10T18:00", number)], duration_minutes=minutes)]


def test_total_cost_includes_ground_and_price_per_traveller_does_not():
    o = offer(900, direct(), ground=60, travellers=3)
    assert o.total_cost == 960
    assert o.price_per_traveller == 300


WEIGHTS = SearchRequest(origin="BSB", destination="HKG", departure_date="2027-03-10")


def test_value_score_uses_the_users_weights():
    o = offer(1000, direct())
    assert value_score(o, 1, WEIGHTS.model_copy(update={"value_of_hour": 50})) == 1000 + 50 * 10


def test_value_score_formula():
    o = offer(1000, direct(minutes=600))
    assert value_score(o, 1, WEIGHTS) == 1000 + 12 * 10
    assert value_score(o, 5, WEIGHTS) == 1000 + 12 * 10 * 5


def test_merge_keeps_cheapest_and_remembers_other_sources():
    merged = merge(
        [offer(900, direct()), offer(850, direct(), source="serpapi"), offer(870, direct(), source="duffel")]
    )
    assert [o.price for o in merged] == [850]
    assert [s["source"] for s in merged[0].also_seen] == ["duffel", "ignav"]
    again = merge(merged + [offer(900, direct())])
    assert len(again[0].also_seen) == 2


def test_cheapest_prefers_verified_fares():
    unverified = offer(700, direct(number="1"), verified=False)
    verified = offer(800, direct(number="2"))
    fast = offer(2000, direct(minutes=300, number="3"))
    for o in (unverified, verified, fast):
        o.value_score = value_score(o, 1, WEIGHTS)
    picks = highlights([unverified, verified, fast])
    assert picks.cheapest == verified.id
    assert picks.best_value == unverified.id
    assert picks.fastest == fast.id


def round_trip(o, d, out, back, price):
    legs = [
        Leg(segments=[seg(o, d, *out)], duration_minutes=600),
        Leg(segments=[seg(d, o, *back)], duration_minutes=600),
    ]
    return offer(price, legs)


def test_join_builds_a_separate_ticket_itinerary():
    outer = round_trip(
        "BSB", "GRU", ("2027-03-10T08:00", "2027-03-10T10:00"), ("2027-03-25T12:00", "2027-03-25T14:00"), 100
    )
    inner = round_trip(
        "GRU", "HKG", ("2027-03-10T15:00", "2027-03-11T20:00"), ("2027-03-24T10:00", "2027-03-24T22:00"), 700
    )
    joined = join(outer, inner, 240, 2160)
    assert joined.price == 800
    assert joined.ticketing == "separate"
    assert [s.destination for s in joined.legs[0].segments] == ["GRU", "HKG"]
    assert joined.legs[0].layovers[0].minutes == 300 and joined.legs[0].layovers[0].self_transfer
    assert joined.legs[0].duration_minutes == 600 + 300 + 600
    assert joined.legs[1].layovers[0].minutes == 14 * 60
    notes = " ".join(warnings_for(joined, "BSB", "HKG"))
    assert "owes you nothing" in notes and "bags" in notes and "visa" in notes and "12 hours" in notes
    assert join(outer, inner, 301, 2160) is None, "connection under the minimum must be dropped"
    assert join(outer, inner, 240, 13 * 60) is None, "wait over the maximum must be dropped"


def test_join_is_only_verified_when_both_tickets_are():
    out, back = ("2027-03-10T08:00", "2027-03-10T10:00"), ("2027-03-25T12:00", "2027-03-25T14:00")
    outer = round_trip("BSB", "GRU", out, back, 100)
    inner = round_trip(
        "GRU", "HKG", ("2027-03-10T15:00", "2027-03-11T20:00"), ("2027-03-24T10:00", "2027-03-24T22:00"), 700
    )
    inner.verified = False
    assert join(outer, inner, 240, 2160).verified is False


def test_us_transit_warning_applies_to_normal_tickets_too():
    legs = [
        Leg(
            segments=[
                seg("BSB", "MIA", "2027-03-10T08:00", "2027-03-10T16:00"),
                seg("MIA", "HKG", "2027-03-10T18:00", "2027-03-11T23:00"),
            ],
            duration_minutes=1500,
        )
    ]
    assert any("United States" in n for n in warnings_for(offer(1, legs), "BSB", "HKG"))
    assert not any("United States" in n for n in warnings_for(offer(1, legs), "JFK", "HKG"))


def test_airport_neighbours_and_hubs():
    assert {a.code for a in nearby("HKG")} <= {"SZX", "MFM", "ZUH", "CAN"}
    assert "GYN" in [a.code for a in nearby("BSB")]
    assert nearby("XXX") == []
    hubs = [h.code for h in pick_hubs("BSB", "HKG", seen=["DOH", "BSB", "???"])]
    assert hubs[0] == "DOH" and len(hubs) == 4 and len(set(hubs)) == 4
    assert pick_hubs("BSB", "GRU", seen=[]) == [], "short trips are not split"


def test_border_crossing_costs_more():
    a = airports()
    assert ground_cost_usd(a["HKG"], a["SZX"]) == pytest.approx(8 + 15 + 0.18 * 38, abs=1.5)
