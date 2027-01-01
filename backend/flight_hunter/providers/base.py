"""What a flight data source has to offer. Add one by subclassing Provider and listing it in __init__."""

from __future__ import annotations

from datetime import date

from ..fetch import Budget, Fetcher
from ..models import BookingLink, DatePrice, Offer, Trip


class Provider:
    name: str
    label: str
    signup_url: str
    env_var: str
    has_offers = False
    has_calendar = False
    has_open_jaw = False  # can price one ticket that returns from, or to, another airport
    calendar_span = 31  # departure days one calendar request covers

    def __init__(self, fetcher: Fetcher):
        self.fetcher = fetcher
        self.settings = fetcher.settings

    @property
    def key(self) -> str:
        return getattr(self.settings, self.env_var.lower())

    @property
    def configured(self) -> bool:
        return bool(self.key)

    def sells(self, trip: Trip) -> bool:
        return self.has_offers and (self.has_open_jaw or not trip.open_jaw)

    async def search(self, trip: Trip, budget: Budget) -> list[Offer]:
        """Complete itineraries, priced in the source's currency."""
        raise NotImplementedError

    async def calendar(self, trip: Trip, start: date, end: date, budget: Budget) -> list[DatePrice]:
        """Lowest price per departure date in [start, end], keeping the trip length of `trip`."""
        raise NotImplementedError

    async def booking_links(self, ref: dict, budget: Budget) -> list[BookingLink]:
        return []


def safe_url(url: object) -> str | None:
    """Only plain https links reach the user."""
    ok = isinstance(url, str) and url.startswith("https://") and not any(c in url for c in " \n\r\t\"'<>")
    return url if ok else None
