"""The same flights priced as if bought in other countries."""

from __future__ import annotations

import asyncio

from .airports import airports
from .fetch import Budget, ProviderError
from .fx import Fx
from .models import MarketPrice, Offer, SearchRequest
from .providers.base import Provider


def markets_to_try(offer: Offer, request: SearchRequest) -> list[str]:
    """Where the trip starts, where it goes, and the United States: at most three requests."""
    table = airports()
    ends = (offer.legs[0].segments[0].origin, offer.legs[0].segments[-1].destination)
    return list(dict.fromkeys([request.market, *(table[e].country for e in ends if e in table), "US"]))[:3]


async def compare(
    offer: Offer, request: SearchRequest, providers: list[Provider], fx: Fx, budget: Budget
) -> tuple[list[MarketPrice], list[Offer], list[str]]:
    source = next((p for p in providers if p.name == offer.source and p.has_offers), None)
    if offer.ticketing == "separate" or not source:
        return [], [], ["Prices by country are only compared for single purchases."]
    first, last = offer.legs[0].segments, offer.legs[-1].segments
    trip = request.on(
        first[0].departs_at.date(),
        last[0].departs_at.date() if len(offer.legs) == 2 else None,
        origin=first[0].origin,
        destination=first[-1].destination,
        return_from=last[0].origin if last[0].origin != first[-1].destination else None,
        return_to=last[-1].destination if last[-1].destination != first[0].origin else None,
    )
    problems: list[str] = []

    async def price_in(market: str) -> tuple[MarketPrice, Offer | None]:
        try:
            found = await source.search(trip.model_copy(update={"market": market}), budget)
        except ProviderError as e:
            problems.append(str(e))
            return MarketPrice(market=market), None
        same = min((o for o in found if o.flight_key == offer.flight_key), key=lambda o: o.price, default=None)
        if not same:
            return MarketPrice(market=market), None
        rate = await fx.rate(same.currency, request.currency)
        same.usual_low = same.usual_high = None
        same.price, same.currency = round(same.price * rate, 2), request.currency
        for ticket in same.tickets:
            ticket.price = same.price
        return MarketPrice(
            market=market,
            price=same.price,
            currency=same.currency,
            original_price=same.original_price,
            original_currency=same.original_currency,
            offer_id=same.id,
        ), same

    results = await asyncio.gather(*(price_in(m) for m in markets_to_try(offer, request)))
    return [m for m, _ in results], [o for _, o in results if o], list(dict.fromkeys(problems))
