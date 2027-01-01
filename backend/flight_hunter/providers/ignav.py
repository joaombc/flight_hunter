"""Ignav: live fares, fare calendar and booking links. Contract: https://ignav.com/api/openapi.json"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from ..fetch import Budget, Fetched, ProviderError
from ..models import Baggage, BookingLink, DatePrice, Leg, Offer, Segment, Ticket, Trip
from .base import Provider, safe_url

MAX_CALENDAR_AHEAD = 329


class Ignav(Provider):
    name = "ignav"
    label = "Ignav"
    signup_url = "https://ignav.com"
    env_var = "IGNAV_API_KEY"
    has_offers = True
    has_calendar = True
    has_open_jaw = True

    async def _post(self, path: str, body: dict, budget: Budget, ttl: float | None = None) -> Fetched:
        return await self.fetcher.json(
            self.name,
            "POST",
            f"{self.settings.ignav_base_url}{path}",
            budget,
            body=body,
            headers={"X-Api-Key": self.key},
            ttl=ttl,
        )

    def _common(self, trip: Trip) -> dict:
        body = {
            "origin": trip.origin,
            "destination": trip.destination,
            "adults": trip.adults,
            "children": trip.children,
            "infants_in_seat": trip.infants_in_seat,
            "infants_on_lap": trip.infants_on_lap,
            "cabin_class": trip.cabin,
            "market": trip.market,
        }
        if trip.max_stops is not None:
            body["max_stops"] = trip.max_stops
        return body

    async def search(self, trip: Trip, budget: Budget) -> list[Offer]:
        body = self._common(trip) | {
            "departure_date": trip.departure_date.isoformat(),
            "allow_third_party": True,
            "max_results": 40,
        }
        path = "/fares/one-way"
        if trip.return_date:
            path = "/fares/round-trip"
            body["return_date"] = trip.return_date.isoformat()
        if trip.open_jaw:
            path = "/fares/search"
            for field in ("origin", "destination", "departure_date", "return_date"):
                del body[field]
            body["legs"] = [
                {"origin": o, "destination": d, "departure_date": day.isoformat()} for o, d, day in trip.routes
            ]
        got = await self._post(path, body, budget)
        offers = []
        for item in got.data.get("itineraries", []):
            try:
                offers.append(self._offer(item, trip, got))
            except (KeyError, TypeError, ValueError):
                continue  # one malformed itinerary must not hide the rest
        if got.data.get("itineraries") and not offers:
            raise ProviderError("ignav: response format changed, no itinerary could be read")
        return offers

    def _offer(self, item: dict, trip: Trip, got: Fetched) -> Offer:
        price = item["price"]
        if trip.open_jaw:
            legs = [_leg(raw) for raw in item["legs"]]
        else:
            legs = [_leg(item[name]) for name in ("outbound", "inbound")[: len(trip.routes)]]
        bags = item.get("bags") or {}
        usual = item.get("price_context") or {}
        return Offer(
            legs=legs,
            price=price["amount"],
            currency=price["currency"],
            original_price=price["amount"],
            original_currency=price["currency"],
            travellers=trip.travellers,
            usual_low=usual.get("typical_low"),
            usual_high=usual.get("typical_high"),
            source=self.name,
            checked_at=_observed(got),
            freshness="cached" if got.from_cache else "live",
            verified=price["status"] == "verified",
            # Ignav does not report ticketing or connection protection.
            ticketing="unknown",
            baggage=Baggage(carry_on=bags.get("carry_on"), checked=bags.get("checked")),
            tickets=[
                Ticket(
                    source=self.name,
                    route=trip.route_name,
                    price=price["amount"],
                    booking_ref={"ignav_id": item["ignav_id"]},
                )
            ],
        )

    async def calendar(self, trip: Trip, start: date, end: date, budget: Budget) -> list[DatePrice]:
        latest = datetime.now(timezone.utc).date() + timedelta(days=MAX_CALENDAR_AHEAD)
        end = min(end, latest, start + timedelta(days=30))
        if end < start:
            raise ProviderError(f"ignav: price calendar only reaches {MAX_CALENDAR_AHEAD} days ahead")
        body = self._common(trip) | {"departure_date_range": {"start": start.isoformat(), "end": end.isoformat()}}
        if trip.stay_days is not None:
            body["stay_days"] = trip.stay_days
        got = await self._post("/fares/cheapest-dates", body, budget)
        return [
            DatePrice(
                departure_date=d["departure_date"],
                return_date=d.get("return_date"),
                price=d["price"]["amount"],
                currency=d["price"]["currency"],
                source=self.name,
                freshness="cached" if got.from_cache else "live",
                checked_at=_observed(got),
            )
            for d in got.data.get("dates", [])
            if d.get("price")
        ]

    async def booking_links(self, ref: dict, budget: Budget) -> list[BookingLink]:
        got = await self._post("/fares/booking-links", {"ignav_id": ref["ignav_id"]}, budget, ttl=300)
        links = []
        for option in got.data.get("booking_options", []):
            covers = _covers(option, got.data.get("itinerary") or {})
            for link in option.get("links", []):
                if not (url := safe_url(link.get("url"))):
                    continue
                exact = link.get("specificity") == "exact_flight"
                price = link.get("price") or {}
                links.append(
                    BookingLink(
                        seller=link.get("provider_name") or "Unknown seller",
                        kind="airline" if link.get("provider_type") == "airline" else "agency",
                        url=url,
                        price=price.get("amount"),
                        currency=price.get("currency"),
                        covers=covers,
                        exact_flight=exact,
                        note=None if exact else "Opens the seller's results: select the same flights again.",
                    )
                )
        return links


def _covers(option: dict, itinerary: dict) -> str:
    """Open-jaw trips number their legs, other trips name them."""
    names = option.get("legs") or [("outbound", "inbound")[i] for i in option.get("leg_indexes", []) if i < 2]
    two_way = itinerary.get("inbound") or len(itinerary.get("legs") or []) > 1
    return f"{names[0]} only" if two_way and len(names) == 1 else "whole trip"


def _observed(got: Fetched) -> datetime:
    seen = got.data.get("observed_at")
    return datetime.fromisoformat(seen.replace("Z", "+00:00")) if seen else got.at


def _leg(raw: dict) -> Leg:
    segments = [
        Segment(
            origin=s["departure_airport"],
            destination=s["arrival_airport"],
            departs_at=s["departure_time_local"],
            arrives_at=s["arrival_time_local"],
            duration_minutes=s.get("duration_minutes"),
            carrier_code=s.get("marketing_carrier_code"),
            carrier_name=s.get("marketing_carrier_name"),
            flight_number=s.get("flight_number"),
            operated_by=s.get("operating_carrier_name"),
        )
        for s in raw["segments"]
    ]
    return Leg(segments=segments, duration_minutes=raw["duration_minutes"])
