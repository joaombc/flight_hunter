"""The one data structure every provider is mapped to."""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, computed_field, model_validator

Iata = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{3}$")]
Currency = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{3}$")]
Cabin = Literal["economy", "premium_economy", "business", "first"]
Freshness = Literal["live", "cached"]
DealScope = Literal["country", "near", "far"]
ANYWHERE = "ZZZ"  # not an airport: the destination of a search for deals
Ticketing = Literal["single", "separate", "unknown"]


class Trip(BaseModel):
    """One route on exact dates: what a provider is asked for."""

    origin: Iata
    destination: Iata
    departure_date: date
    return_date: date | None = None
    return_from: Iata | None = None  # open jaw: fly home from another airport than `destination`
    return_to: Iata | None = None  # and to another airport than `origin`
    adults: int = Field(1, ge=1, le=9)
    children: int = Field(0, ge=0, le=8)
    infants_in_seat: int = Field(0, ge=0, le=8)
    infants_on_lap: int = Field(0, ge=0, le=8)
    cabin: Cabin = "economy"
    max_stops: int | None = Field(None, ge=0, le=2)
    currency: Currency = "USD"
    market: Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Za-z]{2}$")] = "US"

    @property
    def travellers(self) -> int:
        return self.adults + self.children + self.infants_in_seat + self.infants_on_lap

    @property
    def stay_days(self) -> int | None:
        return (self.return_date - self.departure_date).days if self.return_date else None

    @property
    def open_jaw(self) -> bool:
        return self.return_date is not None and bool(self.return_from or self.return_to)

    @property
    def routes(self) -> list[tuple[str, str, date]]:
        """Origin, destination and day of each leg."""
        legs = [(self.origin, self.destination, self.departure_date)]
        if self.return_date:
            legs.append((self.return_from or self.destination, self.return_to or self.origin, self.return_date))
        return legs

    @property
    def route_name(self) -> str:
        """What one purchase covers, for people."""
        return ", ".join(f"{o}-{d}" for o, d, _ in (self.routes if self.open_jaw else self.routes[:1]))

    def on(self, departure: date, return_date: date | None, **changes) -> Trip:
        fields = {name: getattr(self, name) for name in Trip.model_fields}
        return Trip(**{**fields, "departure_date": departure, "return_date": return_date, **changes})


class SearchRequest(Trip):
    """A hunt: the trip the user wants plus how far we may stray from it."""

    departure_days_before: int = Field(14, ge=0, le=14)
    departure_days_after: int = Field(14, ge=0, le=14)
    return_days_before: int = Field(14, ge=0, le=14)
    return_days_after: int = Field(14, ge=0, le=14)
    stay_tolerance: int = Field(3, ge=0, le=7, description="How many days longer or shorter the trip may be")
    any_dates: bool = Field(False, description="Ignore the dates and look for the cheapest ones in the year ahead")
    stay_min: int = Field(7, ge=1, le=60, description="Shortest trip in days, with any_dates")
    stay_max: int = Field(30, ge=1, le=60, description="Longest trip in days, with any_dates")
    deals: DealScope | None = Field(None, description="Look for fares below the usual price to many destinations")
    deals_month: int = Field(0, ge=0, le=9, description="0 leaves in the next 30 days, 1 in the 30 after that")
    nearby_airports: bool = True
    separate_tickets: bool = True
    # What "Best value" charges for inconvenience, per traveller, in US dollars
    value_of_hour: float = Field(12, ge=0, le=1000)
    cost_per_stop: float = Field(25, ge=0, le=1000)
    self_transfer_risk: float = Field(120, ge=0, le=5000)
    reference_price: float | None = Field(None, gt=0, description="Price seen on Google Flights")
    reference_currency: Currency | None = None

    @model_validator(mode="before")
    @classmethod
    def anywhere(cls, data):
        return {**data, "destination": ANYWHERE} if isinstance(data, dict) and data.get("deals") else data

    @model_validator(mode="after")
    def check(self):
        if self.destination == ANYWHERE and not self.deals:
            raise ValueError("Choose a destination")
        if self.deals:
            self.any_dates, self.return_from = True, None  # the dates in the form do not count
        if self.origin == self.destination:
            raise ValueError("Origin and destination must differ")
        self.return_to = None  # only the hunt itself tries this
        if self.return_from == self.destination or not self.return_date:
            self.return_from = None
        if self.return_from == self.origin:
            raise ValueError("The airport you fly home from must differ from the origin")
        if self.any_dates and self.stay_min > self.stay_max:
            raise ValueError("The shortest trip is longer than the longest one")
        if not self.any_dates and self.return_date and self.return_date < self.departure_date:
            raise ValueError("Return date is before departure date")
        if self.infants_on_lap > self.adults:
            raise ValueError("Each lap infant needs an adult")
        if self.travellers > 9:
            raise ValueError("At most 9 travellers")
        return self


class Segment(BaseModel):
    origin: str
    destination: str
    departs_at: datetime  # local time at the airport, without offset
    arrives_at: datetime
    duration_minutes: int | None = None
    carrier_code: str | None = None
    carrier_name: str | None = None
    flight_number: str | None = None
    operated_by: str | None = None
    logo_url: str | None = None


class Layover(BaseModel):
    airport: str
    minutes: int
    self_transfer: bool = False
    changes_airport: bool = False


class Leg(BaseModel):
    segments: list[Segment] = Field(min_length=1)
    duration_minutes: int
    self_transfer_after: list[int] = Field(default_factory=list, description="Segment indexes ending a ticket")

    @computed_field
    @property
    def stops(self) -> int:
        return len(self.segments) - 1

    @computed_field
    @property
    def layovers(self) -> list[Layover]:
        # Both times are local to the same city, so subtracting them is safe.
        return [
            Layover(
                airport=a.destination,
                minutes=int((b.departs_at - a.arrives_at).total_seconds() // 60),
                self_transfer=i in self.self_transfer_after,
                changes_airport=a.destination != b.origin,
            )
            for i, (a, b) in enumerate(zip(self.segments, self.segments[1:], strict=False))
        ]


class Baggage(BaseModel):
    """Pieces as reported by the source. None means it did not say."""

    carry_on: int | None = None
    checked: int | None = None


class Ticket(BaseModel):
    """One purchase. Separate-ticket itineraries have more than one."""

    source: str
    route: str
    price: float
    booking_ref: dict = Field(default_factory=dict, exclude=True)


class Offer(BaseModel):
    legs: list[Leg] = Field(min_length=1, max_length=2)
    price: float  # whole party, in `currency`
    currency: str
    travellers: int
    original_price: float
    original_currency: str
    source: str
    checked_at: datetime
    freshness: Freshness
    verified: bool
    ticketing: Ticketing
    baggage: Baggage = Field(default_factory=Baggage)
    expires_at: datetime | None = None
    tickets: list[Ticket] = Field(default_factory=list)
    ground_cost: float = 0
    ground_note: str | None = None
    warnings: list[str] = Field(default_factory=list)
    also_seen: list[dict] = Field(default_factory=list)
    usual_low: float | None = None  # the source's own estimate of the normal price range on this route
    usual_high: float | None = None
    savings: float | None = None
    value_score: float | None = None

    @computed_field
    @property
    def id(self) -> str:
        raw = f"{self.source}|{self.flight_key}|{self.price}|{self.ticketing}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    @property
    def flight_key(self) -> str:
        return "/".join(
            ",".join(
                f"{s.carrier_code or s.carrier_name}{s.flight_number}@{s.origin}{s.departs_at:%Y%m%d%H%M}"
                for s in leg.segments
            )
            for leg in self.legs
        )

    @computed_field
    @property
    def converted(self) -> bool:
        return self.currency != self.original_currency

    @computed_field
    @property
    def price_per_traveller(self) -> float:
        return round(self.price / self.travellers, 2)

    @computed_field
    @property
    def total_cost(self) -> float:
        """Fare plus our ground transport estimate: the number offers are compared on."""
        return round(self.price + self.ground_cost, 2)

    @computed_field
    @property
    def duration_minutes(self) -> int:
        return sum(leg.duration_minutes for leg in self.legs)

    @computed_field
    @property
    def stops(self) -> int:
        return sum(leg.stops for leg in self.legs)

    @computed_field
    @property
    def below_usual(self) -> int | None:
        """How many percent cheaper than the low end of the normal range. None if it is not, or not known."""
        if not self.usual_low or self.price >= self.usual_low:
            return None
        return round((1 - self.price / self.usual_low) * 100) or None

    @property
    def carriers(self) -> list[str]:
        return list(dict.fromkeys(s.carrier_code for leg in self.legs for s in leg.segments if s.carrier_code))


class DatePrice(BaseModel):
    departure_date: date
    return_date: date | None = None
    price: float
    currency: str
    source: str
    freshness: Freshness
    checked_at: datetime


class BookingLink(BaseModel):
    seller: str
    kind: Literal["airline", "agency", "search_page", "airline_home"]
    url: str
    price: float | None = None
    currency: str | None = None
    covers: str = "whole trip"
    exact_flight: bool = False
    note: str | None = None


class MarketPrice(BaseModel):
    """What the same flights cost when bought in one country. No price means they were not offered there."""

    market: str
    price: float | None = None
    currency: str | None = None
    original_price: float | None = None
    original_currency: str | None = None
    offer_id: str | None = None


class SavedInput(BaseModel):
    request: SearchRequest
    target_price: float | None = Field(None, gt=0)
    watch: bool = False


class SavedChange(BaseModel):
    target_price: float | None = Field(None, gt=0)
    watch: bool


class SavedSearch(SavedInput):
    id: int
    price: float | None = None
    currency: str | None = None
    departure_date: date | None = None
    return_date: date | None = None
    confirmed: bool = False
    place: str | None = None  # city of the best deal, for searches without a destination
    checked_at: datetime | None = None
    problem: str | None = None


class Alert(BaseModel):
    id: int
    saved_id: int
    kind: Literal["target", "drop", "date", "deal"]
    message: str
    price: float
    created_at: datetime
    url: str | None = None


class Highlights(BaseModel):
    cheapest: str | None = None
    best_value: str | None = None
    fastest: str | None = None


class Baseline(BaseModel):
    price: float
    currency: str
    origin: Literal["google_flights_page", "search"]
    source: str


class SearchReport(BaseModel):
    id: str
    request: SearchRequest
    status: Literal["running", "done", "failed"] = "running"
    stage: str = "Starting"
    baseline: Baseline | None = None
    offers: list[Offer] = Field(default_factory=list)
    dates: list[DatePrice] = Field(default_factory=list)
    highlights: Highlights = Field(default_factory=Highlights)
    notices: list[str] = Field(default_factory=list)
    provider_errors: dict[str, str] = Field(default_factory=dict)
    requests_used: dict[str, int] = Field(default_factory=dict)
