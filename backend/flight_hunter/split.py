"""Joining two separately bought tickets into one itinerary, with honest warnings."""

from __future__ import annotations

from .airports import airports
from .models import Baggage, Leg, Offer

# Every passenger clears immigration here, even when only changing planes.
NO_AIRSIDE_TRANSIT = {"US": "United States"}


def connect(first: Leg, second: Leg, min_minutes: int, max_minutes: int) -> Leg | None:
    a, b = first.segments[-1], second.segments[0]
    if a.destination != b.origin:
        return None
    wait = int((b.departs_at - a.arrives_at).total_seconds() // 60)
    if not min_minutes <= wait <= max_minutes:
        return None
    offset = len(first.segments)
    return Leg(
        segments=first.segments + second.segments,
        duration_minutes=first.duration_minutes + wait + second.duration_minutes,
        self_transfer_after=[
            *first.self_transfer_after,
            offset - 1,
            *(i + offset for i in second.self_transfer_after),
        ],
    )


def join(outer: Offer, inner: Offer, min_minutes: int, max_minutes: int) -> Offer | None:
    """`outer` is home <-> hub, `inner` is hub <-> destination."""
    out = connect(outer.legs[0], inner.legs[0], min_minutes, max_minutes)
    if not out:
        return None
    legs = [out]
    if len(outer.legs) == 2:
        back = connect(inner.legs[1], outer.legs[1], min_minutes, max_minutes)
        if not back:
            return None
        legs.append(back)
    return _bought_apart(outer, inner, legs)


def _bought_apart(outer: Offer, inner: Offer, legs: list[Leg]) -> Offer:
    price = round(outer.price + inner.price, 2)
    expiries = [o.expires_at for o in (outer, inner) if o.expires_at]
    return Offer(
        legs=legs,
        price=price,
        currency=outer.currency,
        original_price=price,
        original_currency=outer.original_currency
        if outer.original_currency == inner.original_currency == outer.currency
        else "mixed",
        travellers=outer.travellers,
        source=" + ".join(dict.fromkeys([outer.source, inner.source])),
        checked_at=min(outer.checked_at, inner.checked_at),
        freshness="live" if outer.freshness == inner.freshness == "live" else "cached",
        verified=outer.verified and inner.verified,
        ticketing="separate",
        baggage=Baggage(
            carry_on=_lowest(outer.baggage.carry_on, inner.baggage.carry_on),
            checked=_lowest(outer.baggage.checked, inner.baggage.checked),
        ),
        expires_at=min(expiries) if expiries else None,
        tickets=[*outer.tickets, *inner.tickets],
    )


def joins(outers: list[Offer], inners: list[Offer], min_minutes: int, max_minutes: int) -> list[Offer]:
    """Every pair that connects, cheapest first. Join the result again for a third ticket."""
    joined = [
        offer
        for o in sorted(outers, key=lambda x: x.price)[:12]
        for i in sorted(inners, key=lambda x: x.price)[:12]
        if (offer := join(o, i, min_minutes, max_minutes))
    ]
    return sorted(joined, key=lambda o: (o.price, o.duration_minutes))


def one_ways(there: list[Offer], back: list[Offer]) -> list[Offer]:
    """Round trips made of two one-way tickets, from the three cheapest of each."""
    return [
        _bought_apart(a, b, [a.legs[0], b.legs[0]])
        for a in sorted(there, key=lambda o: o.price)[:3]
        for b in sorted(back, key=lambda o: o.price)[:3]
        if b.legs[0].segments[0].departs_at > a.legs[0].segments[-1].arrives_at
    ]


def _lowest(a: int | None, b: int | None) -> int | None:
    return None if a is None or b is None else min(a, b)


def warnings_for(offer: Offer, origin: str, destination: str) -> list[str]:
    table = airports()
    notes = []
    transfer_points = dict.fromkeys(stop.airport for leg in offer.legs for stop in leg.layovers if stop.self_transfer)
    if transfer_points:
        places = ", ".join(transfer_points)
        notes += [
            f"Separate tickets with a self-transfer at {places}. If the first flight is late or cancelled, "
            "the next airline owes you nothing.",
            f"Collect your bags and check in again at {places}. Each ticket has its own baggage rules.",
            f"You may need to pass immigration at {places}: check visa rules for your passport.",
        ]
    elif offer.ticketing == "separate":
        notes.append("Two one-way tickets: if you change or cancel one, the other stays as it is.")
    stops = {stop.airport for leg in offer.legs for stop in leg.layovers}
    ends = {table[c].country for c in (origin, destination) if c in table}
    for country, name in NO_AIRSIDE_TRANSIT.items():
        if country not in ends and any(table[s].country == country for s in stops if s in table):
            notes.append(f"Connects in the {name}, which requires a visa or travel authorisation even in transit.")
    if any(stop.changes_airport for leg in offer.legs for stop in leg.layovers):
        notes.append("You have to change airports during a connection.")
    if any(0 <= stop.minutes < 60 for leg in offer.legs for stop in leg.layovers):
        notes.append("Has a connection shorter than one hour.")
    if any(stop.minutes >= 12 * 60 for leg in offer.legs for stop in leg.layovers):
        notes.append("Has a layover of 12 hours or more: count a hotel in the cost.")
    return notes
