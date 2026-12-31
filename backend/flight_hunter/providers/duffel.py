"""Duffel: bookable airline offers. Docs: https://duffel.com/docs/api/v2/offer-requests"""

from __future__ import annotations

import re

from ..fetch import Budget, Fetched, ProviderError
from ..models import Baggage, Leg, Offer, Segment, Ticket, Trip
from .base import Provider, safe_url


class Duffel(Provider):
    name = "duffel"
    label = "Duffel"
    signup_url = "https://app.duffel.com/join"
    env_var = "DUFFEL_ACCESS_TOKEN"
    has_offers = True

    async def search(self, trip: Trip, budget: Budget) -> list[Offer]:
        if self.key.startswith("duffel_test_"):
            raise ProviderError("duffel: this is a test token, and test fares are made up. Use a live token.")
        if trip.travellers != trip.adults:
            raise ProviderError("duffel: skipped, searches with children need each child's age")
        slices = [(trip.origin, trip.destination, trip.departure_date)]
        if trip.return_date:
            slices.append((trip.destination, trip.origin, trip.return_date))
        data = {
            "slices": [{"origin": o, "destination": d, "departure_date": day.isoformat()} for o, d, day in slices],
            "passengers": [{"type": "adult"}] * trip.adults,
            "cabin_class": trip.cabin,
        }
        if trip.max_stops is not None:
            data["max_connections"] = trip.max_stops
        got = await self.fetcher.json(
            self.name,
            "POST",
            f"{self.settings.duffel_base_url}/air/offer_requests",
            budget,
            params={"return_offers": "true", "supplier_timeout": 20000},
            body={"data": data},
            headers={
                "Authorization": f"Bearer {self.key}",
                "Duffel-Version": "v2",
                "Accept": "application/json",
            },
            ttl=600,
        )
        result = got.data.get("data") or {}
        if result.get("live_mode") is not True:
            raise ProviderError("duffel: returned test data, which is not real. Use a live token.")
        offers = sorted(result.get("offers") or [], key=lambda o: float(o["total_amount"]))[:40]
        return [self._offer(o, trip, got) for o in offers]

    def _offer(self, raw: dict, trip: Trip, got: Fetched) -> Offer:
        price, currency = float(raw["total_amount"]), raw["total_currency"]
        return Offer(
            legs=[_leg(s) for s in raw["slices"]],
            price=price,
            currency=currency,
            original_price=price,
            original_currency=currency,
            travellers=trip.travellers,
            source=self.name,
            checked_at=got.at,
            freshness="cached" if got.from_cache else "live",
            verified=True,
            ticketing="unknown",
            baggage=_bags(raw["slices"]),
            expires_at=raw.get("expires_at"),
            tickets=[Ticket(source=self.name, route=f"{trip.origin}-{trip.destination}", price=price)],
        )


def iso_minutes(text: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:\d+S)?)?", text or "")
    if not m or not any(m.groups()):
        raise ValueError(f"not a duration: {text}")
    days, hours, minutes = (int(x or 0) for x in m.groups())
    return days * 1440 + hours * 60 + minutes


def _bags(slices: list[dict]) -> Baggage:
    """The allowance that holds on every flight, so the lowest one."""
    counts = {"carry_on": [], "checked": []}
    for segment in (seg for s in slices for seg in s["segments"]):
        for passenger in segment.get("passengers") or []:
            if "baggages" not in passenger:
                return Baggage()
            for kind, seen in counts.items():
                seen.append(sum(b["quantity"] for b in passenger["baggages"] if b["type"] == kind))
    return Baggage(**{kind: min(seen) if seen else None for kind, seen in counts.items()})


def _leg(raw: dict) -> Leg:
    segments = [
        Segment(
            origin=s["origin"]["iata_code"],
            destination=s["destination"]["iata_code"],
            departs_at=s["departing_at"],
            arrives_at=s["arriving_at"],
            duration_minutes=iso_minutes(s["duration"]) if s.get("duration") else None,
            carrier_code=s["marketing_carrier"]["iata_code"],
            carrier_name=s["marketing_carrier"]["name"],
            flight_number=s["marketing_carrier_flight_number"],
            operated_by=s["operating_carrier"]["name"],
            logo_url=safe_url(s["marketing_carrier"].get("logo_symbol_url")),
        )
        for s in raw["segments"]
    ]
    return Leg(segments=segments, duration_minutes=iso_minutes(raw["duration"]))
