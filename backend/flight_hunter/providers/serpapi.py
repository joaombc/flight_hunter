"""Google Flights results through SerpApi. Docs: https://serpapi.com/google-flights-api

A round trip takes two requests: the first lists outbound flights, the second (with a departure_token)
lists the matching return flights and the final price. Only complete round trips are returned.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from ..fetch import Budget, Fetched, ProviderError
from ..models import BookingLink, DatePrice, Leg, Offer, Segment, Ticket, Trip
from .base import Provider, safe_url

CABINS = {"economy": 1, "premium_economy": 2, "business": 3, "first": 4}
PARTS = {"together": "whole trip", "departing": "outbound only", "returning": "inbound only"}


class SerpApi(Provider):
    name = "serpapi"
    label = "Google Flights (SerpApi)"
    signup_url = "https://serpapi.com/users/sign_up"
    env_var = "SERPAPI_API_KEY"
    has_offers = True
    has_calendar = True
    calendar_span = 200

    async def _get(self, params: dict, budget: Budget) -> Fetched:
        got = await self.fetcher.json(
            self.name,
            "GET",
            f"{self.settings.serpapi_base_url}/search.json",
            budget,
            params=params,
            secret_params={"api_key": self.key},
            timeout=60,
        )
        error = got.data.get("error")
        if error and "hasn't returned any results" not in str(error):
            raise ProviderError(f"serpapi: {str(error)[:160]}")
        return got

    def _common(self, trip: Trip) -> dict:
        params = {
            "departure_id": trip.origin,
            "arrival_id": trip.destination,
            "type": 1 if trip.return_date else 2,
            "travel_class": CABINS[trip.cabin],
            "adults": trip.adults,
            "children": trip.children,
            "infants_in_seat": trip.infants_in_seat,
            "infants_on_lap": trip.infants_on_lap,
            "currency": trip.currency,
            "gl": trip.market.lower(),
            "hl": "en",
        }
        if trip.max_stops is not None:
            params["stops"] = trip.max_stops + 1
        return params

    async def search(self, trip: Trip, budget: Budget) -> list[Offer]:
        params = self._common(trip) | {
            "engine": "google_flights",
            "outbound_date": trip.departure_date.isoformat(),
            "sort_by": 2,
        }
        if trip.return_date:
            params["return_date"] = trip.return_date.isoformat()
        got = await self._get(params, budget)
        outbound = _itineraries(got.data)
        if not trip.return_date:
            return _readable([self._offer([o], o, trip, params, got) for o in outbound])

        outbound = [o for o in outbound if o.get("departure_token") and o.get("price")]
        if not outbound:
            return []
        first = min(outbound, key=lambda o: o["price"])
        back = await self._get(params | {"departure_token": first["departure_token"]}, budget)
        return _readable([self._offer([first, r], r, trip, params, back) for r in _itineraries(back.data)])

    def _offer(self, parts: list[dict], priced: dict, trip: Trip, params: dict, got: Fetched) -> Offer | None:
        try:
            return Offer(
                legs=[_leg(p) for p in parts],
                price=priced["price"],
                currency=trip.currency,
                original_price=priced["price"],
                original_currency=trip.currency,
                travellers=trip.travellers,
                source=self.name,
                checked_at=_processed(got),
                freshness="cached" if got.from_cache else "live",
                verified=False,
                ticketing="unknown",
                tickets=[
                    Ticket(
                        source=self.name,
                        route=f"{trip.origin}-{trip.destination}",
                        price=priced["price"],
                        booking_ref={"params": params, "booking_token": priced["booking_token"]}
                        if priced.get("booking_token")
                        else {},
                    )
                ],
            )
        except (KeyError, TypeError, ValueError):
            return None

    async def calendar(self, trip: Trip, start: date, end: date, budget: Budget) -> list[DatePrice]:
        params = self._common(trip) | {
            "engine": "google_flights_calendar",
            "date_range_start": start.isoformat(),
            "date_range_end": end.isoformat(),
        }
        if trip.stay_days is not None:
            params["round_trip_days"] = trip.stay_days
        got = await self._get(params, budget)
        return [
            DatePrice(
                departure_date=p["outbound_date"],
                return_date=p.get("return_date"),
                price=p["price"],
                currency=trip.currency,
                source=self.name,
                freshness="cached" if got.from_cache else "live",
                checked_at=got.at,
            )
            for p in got.data.get("prices", [])
            if p.get("price")
        ]

    async def booking_links(self, ref: dict, budget: Budget) -> list[BookingLink]:
        if not ref.get("booking_token"):
            return []
        params = ref["params"]
        got = await self._get(params | {"booking_token": ref["booking_token"]}, budget)
        page = safe_url((got.data.get("search_metadata") or {}).get("google_flights_url"))
        if not page:
            return []
        # Google's own seller links are form posts tied to its page, so we link to the page and name the seller.
        links = []
        for option in got.data.get("booking_options", []):
            for part, covers in (
                ("together", "whole trip"),
                ("departing", "outbound only"),
                ("returning", "inbound only"),
            ):
                seller = option.get(part)
                if not seller or not seller.get("price"):
                    continue
                kind = "airline" if seller.get("airline") else "agency"
                links.append(
                    BookingLink(
                        seller=seller.get("book_with") or "Unknown seller",
                        kind="search_page",
                        url=page,
                        price=seller["price"],
                        currency=params["currency"],
                        covers=covers,
                        note=f"Opens Google Flights. Choose this {kind} under booking options.",
                    )
                )
        return links


def _itineraries(data: dict) -> list[dict]:
    return (data.get("best_flights") or []) + (data.get("other_flights") or [])


def _readable(offers: list[Offer | None]) -> list[Offer]:
    good = [o for o in offers if o]
    if offers and not good:
        raise ProviderError("serpapi: response format changed, no itinerary could be read")
    return good


def _processed(got: Fetched) -> datetime:
    raw = (got.data.get("search_metadata") or {}).get("processed_at")
    try:
        return datetime.strptime(raw, "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return got.at


def _leg(raw: dict) -> Leg:
    segments = []
    for f in raw["flights"]:
        code, _, number = (f.get("flight_number") or "").partition(" ")
        segments.append(
            Segment(
                origin=f["departure_airport"]["id"],
                destination=f["arrival_airport"]["id"],
                departs_at=f["departure_airport"]["time"],
                arrives_at=f["arrival_airport"]["time"],
                duration_minutes=f.get("duration"),
                carrier_code=code or None,
                carrier_name=f.get("airline"),
                flight_number=number or None,
                logo_url=safe_url(f.get("airline_logo")),
            )
        )
    return Leg(segments=segments, duration_minutes=raw["total_duration"])
