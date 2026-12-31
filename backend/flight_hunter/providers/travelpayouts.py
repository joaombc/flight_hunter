"""Travelpayouts: fares other travellers found recently. Date hints only, never bookable results.

Docs: https://travelpayouts.github.io/slate/ (GET /v2/prices/latest)
"""

from __future__ import annotations

from datetime import date, datetime

from ..airports import metro_code
from ..fetch import Budget, ProviderError
from ..models import DatePrice, Trip
from .base import Provider


class Travelpayouts(Provider):
    name = "travelpayouts"
    label = "Travelpayouts (cached)"
    signup_url = "https://www.travelpayouts.com"
    env_var = "TRAVELPAYOUTS_TOKEN"
    has_calendar = True

    async def calendar(self, trip: Trip, start: date, end: date, budget: Budget) -> list[DatePrice]:
        if trip.travellers != 1 or trip.cabin != "economy":
            raise ProviderError("travelpayouts: only has fares for one adult in economy")
        found: list[DatePrice] = []
        for month in sorted({start.replace(day=1), end.replace(day=1)}):
            got = await self.fetcher.json(
                self.name,
                "GET",
                f"{self.settings.travelpayouts_base_url}/v2/prices/latest",
                budget,
                params={
                    "origin": metro_code(trip.origin),
                    "destination": metro_code(trip.destination),
                    "currency": trip.currency.lower(),
                    "period_type": "month",
                    "beginning_of_period": month.isoformat(),
                    "one_way": "false" if trip.return_date else "true",
                    "limit": 1000,
                    "show_to_affiliates": "false",
                },
                headers={"X-Access-Token": self.key},
            )
            for row in got.data.get("data") or []:
                price = DatePrice(
                    departure_date=row["depart_date"],
                    return_date=row.get("return_date") or None,
                    price=row["value"],
                    currency=trip.currency,
                    source=self.name,
                    freshness="cached",
                    checked_at=datetime.fromisoformat(row["found_at"].replace("Z", "+00:00")),
                )
                stay = (price.return_date - price.departure_date).days if price.return_date else None
                too_many_stops = trip.max_stops is not None and row.get("number_of_changes", 0) > trip.max_stops
                if start <= price.departure_date <= end and stay == trip.stay_days and not too_many_stops:
                    found.append(price)
        return found
