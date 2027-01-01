"""A stand-in for the providers, answering in their documented formats. Used by tests only."""

import json
from datetime import date, datetime, timedelta

import httpx
import pytest

from flight_hunter.config import Settings
from flight_hunter.fetch import Fetcher
from flight_hunter.storage import Storage

TODAY = date(2027, 1, 1)


def ignav_segment(origin, destination, departs, minutes, carrier="QR", number="1"):
    departs = datetime.fromisoformat(departs) if isinstance(departs, str) else departs
    arrives = departs + timedelta(minutes=minutes)
    return {
        "marketing_carrier_code": carrier,
        "marketing_carrier_name": carrier,
        "flight_number": number,
        "operating_carrier_code": carrier,
        "operating_carrier_name": carrier,
        "departure_airport": origin,
        "departure_time_local": departs.isoformat(),
        "arrival_airport": destination,
        "arrival_time_local": arrives.isoformat(),
        "duration_minutes": minutes,
    }


def ignav_itinerary(price, legs, ref="ref", currency="USD", status="verified"):
    names = ["outbound", "inbound"]
    return {
        "price": {"amount": price, "currency": currency, "status": status},
        "cabin_class": "economy",
        "has_mixed_carriers": False,
        "ignav_id": ref,
        **{
            name: {"segments": segments, "duration_minutes": sum(s["duration_minutes"] for s in segments)}
            for name, segments in zip(names, legs, strict=False)
        },
    }


class FakeIgnav:
    """Prices a route by a function of (origin, destination, departure, return). None means no fare."""

    def __init__(self, price):
        self.price = price
        self.calls: list[tuple[str, dict]] = []
        self.departure_hour = {}
        self.usual = None  # low end of the usual price range, by destination
        self.open_jaw = lambda legs: None  # price of one ticket for [(origin, destination, day), ...]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.frankfurter.dev":
            return httpx.Response(200, json={"rates": {request.url.params["symbols"]: 5.0}})
        body = json.loads(request.content)
        self.calls.append((request.url.path, body))
        o, d = body.get("origin"), body.get("destination")
        if request.url.path.endswith("cheapest-dates"):
            day = date.fromisoformat(body["departure_date_range"]["start"])
            end = date.fromisoformat(body["departure_date_range"]["end"])
            dates = []
            while day <= end:
                back = day + timedelta(days=body["stay_days"]) if "stay_days" in body else None
                price = self.price(o, d, day, back)
                dates.append(
                    {
                        "departure_date": day.isoformat(),
                        **({"return_date": back.isoformat()} if back else {}),
                        "status": "priced" if price else "no_price",
                        "price": {"amount": price, "currency": "USD", "status": "verified"} if price else None,
                    }
                )
                day += timedelta(days=1)
            return httpx.Response(200, json={"origin": o, "destination": d, "observed_at": None, "dates": dates})
        if request.url.path.endswith("booking-links"):
            return httpx.Response(404, json={"error": {"type": "x", "code": "x", "message": "none"}})
        if request.url.path.endswith("/fares/search"):
            legs = [(x["origin"], x["destination"], x["departure_date"]) for x in body["legs"]]
            price = self.open_jaw(legs)
            segments = [[ignav_segment(o, d, f"{day}T08:00:00", 600)] for o, d, day in legs]
            item = ignav_itinerary(price, [], "jaw") | {
                "legs": [{"segments": s, "duration_minutes": 600} for s in segments]
            }
            return httpx.Response(200, json={"observed_at": None, "itineraries": [item] if price else []})
        day = date.fromisoformat(body["departure_date"])
        back = date.fromisoformat(body["return_date"]) if "return_date" in body else None
        price = self.price(o, d, day, back)
        hours = self.departure_hour
        legs = [[ignav_segment(o, d, f"{day}T{hours.get((o, d), 8):02d}:00:00", 600)]]
        if back:
            legs.append([ignav_segment(d, o, f"{back}T{hours.get((d, o), 8):02d}:00:00", 600)])
        items = [ignav_itinerary(price, legs, f"{o}{d}{day}")] if price else []
        if self.usual:
            for item in items:
                item["price_context"] = {"level": "low", "typical_low": self.usual(d), "typical_high": 9999}
        return httpx.Response(200, json={"observed_at": None, "itineraries": items})

    def count(self, suffix):
        return sum(path.endswith(suffix) for path, _ in self.calls)


@pytest.fixture
def settings():
    return Settings(_env_file=None, ignav_api_key="k", database_path=":memory:")


@pytest.fixture
def storage():
    s = Storage()
    yield s
    s.close()


@pytest.fixture
def make_fetcher(settings, storage):
    def make(handler, **overrides):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        return Fetcher(client, storage, settings.model_copy(update=overrides), backoff=0)

    return make
