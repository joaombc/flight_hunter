import time

import httpx
import pytest
from conftest import FakeIgnav
from fastapi.testclient import TestClient

from flight_hunter.api import create_app

EXTENSION = "chrome-extension://" + "a" * 32
SEARCH = {
    "origin": "BSB",
    "destination": "HKG",
    "departure_date": "2027-03-10",
    "return_date": "2027-03-24",
    "nearby_airports": False,
    "separate_tickets": False,
}


@pytest.fixture
def client(settings):
    transport = httpx.MockTransport(FakeIgnav(lambda *a: 1000))
    with TestClient(create_app(settings, httpx.AsyncClient(transport=transport)), base_url="http://localhost") as c:
        yield c


def test_search_and_booking_flow(client):
    started = client.post("/api/searches", json=SEARCH, headers={"origin": EXTENSION})
    assert started.status_code == 202
    assert started.headers["access-control-allow-origin"] == EXTENSION
    url = f"/api/searches/{started.json()['id']}"
    for _ in range(100):
        report = client.get(url).json()
        if report["status"] != "running":
            break
        time.sleep(0.02)
    assert report["status"] == "done"
    offer = report["offers"][0]
    assert "booking_ref" not in str(report)
    links = client.post(f"{url}/offers/{offer['id']}/booking").json()
    assert links["problems"], "the failed lookup is reported"
    assert links["links"][0]["kind"] == "airline_home" and "Search for these flights" in links["links"][0]["note"]


def test_web_pages_cannot_spend_the_budget(client):
    assert client.post("/api/searches", json=SEARCH, headers={"origin": "https://evil.test"}).status_code == 403
    assert client.get("/api/providers", headers={"host": "evil.test"}).status_code == 400


def test_provider_status_shows_missing_keys_but_not_keys(client):
    body = client.get("/api/providers").json()
    assert {p["name"]: p["configured"] for p in body} == {
        "ignav": True,
        "serpapi": False,
        "duffel": False,
        "travelpayouts": False,
    }
    assert "api_key" not in str(body[0].keys())


def test_unknown_ids(client):
    assert client.get("/api/searches/nope").status_code == 404
    assert client.post("/api/searches", json={**SEARCH, "origin": "X"}).status_code == 422
