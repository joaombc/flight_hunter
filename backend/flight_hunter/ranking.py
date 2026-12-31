"""Plain arithmetic for comparing offers. No model calls."""

from __future__ import annotations

from .models import Highlights, Offer

# "Best value" turns inconvenience into money. Amounts are US dollars and are converted by the caller.
VALUE_OF_HOUR = 12  # per traveller, per hour of travel
COST_PER_STOP = 25  # per traveller, per stop
SELF_TRANSFER_RISK = 120  # per traveller, per unprotected connection


def value_score(offer: Offer, usd_rate: float) -> float:
    """Lower is better."""
    transfers = sum(len(leg.self_transfer_after) for leg in offer.legs)
    hassle = VALUE_OF_HOUR * offer.duration_minutes / 60 + COST_PER_STOP * offer.stops + SELF_TRANSFER_RISK * transfers
    return round(offer.total_cost + hassle * offer.travellers * usd_rate, 2)


def merge(offers: list[Offer]) -> list[Offer]:
    """Keep the cheapest copy of each set of flights and note what other sources asked for it."""
    best: dict[str, Offer] = {}
    for offer in sorted(offers, key=lambda o: (o.total_cost, not o.verified)):
        kept = best.setdefault(offer.flight_key, offer)
        if kept is not offer and offer.source not in {kept.source, *(s["source"] for s in kept.also_seen)}:
            kept.also_seen.append({"source": offer.source, "price": offer.price, "currency": offer.currency})
    return list(best.values())


def highlights(offers: list[Offer]) -> Highlights:
    if not offers:
        return Highlights()
    verified = [o for o in offers if o.verified] or offers
    return Highlights(
        cheapest=min(verified, key=lambda o: (o.total_cost, o.duration_minutes)).id,
        best_value=min(offers, key=lambda o: o.value_score or o.total_cost).id,
        fastest=min(offers, key=lambda o: (o.duration_minutes, o.total_cost)).id,
    )
