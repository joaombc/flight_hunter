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


def _finished(client, search):
    url = f"/api/searches/{client.post('/api/searches', json=search).json()['id']}"
    for _ in range(100):
        if (report := client.get(url).json())["status"] != "running":
            return url, report
        time.sleep(0.02)
    raise AssertionError("search did not finish")


def test_prices_by_country_can_be_booked(client):
    url, report = _finished(client, {**SEARCH, "market": "BR"})
    offer = report["offers"][0]
    found = client.post(f"{url}/offers/{offer['id']}/markets").json()
    assert [m["market"] for m in found["markets"]] == ["BR", "HK", "US"] and not found["problems"]
    assert all(m["price"] == 1000 for m in found["markets"])
    assert client.post(f"{url}/offers/{found['markets'][1]['offer_id']}/booking").status_code == 200


def test_history_has_one_point_per_day(client):
    _finished(client, SEARCH)
    route = {"origin": "BSB", "destination": "HKG", "currency": "USD"}
    [point] = client.get("/api/history", params=route).json()
    assert point["price"] == 1000
    assert client.get("/api/history", params={**route, "one_way": True}).json() == []


def test_saved_search_flow(client):
    body = {"request": {**SEARCH, "reference_price": 5, "reference_currency": "USD"}, "target_price": 1100}
    saved = client.post("/api/saved", json=body).json()
    assert saved["request"]["reference_price"] is None and not saved["watch"]
    url = f"/api/saved/{saved['id']}"
    checked = client.post(f"{url}/check").json()
    assert checked["price"] == 1000 and checked["confirmed"]
    [alert] = client.get("/api/alerts", params={"only_new": True}).json()
    assert client.post(f"/api/alerts/{alert['id']}/notified").status_code == 204
    assert client.get("/api/alerts", params={"only_new": True}).json() == []
    changed = client.patch(url, json={"target_price": None, "watch": True}, headers={"origin": EXTENSION})
    assert changed.json()["watch"] and changed.json()["target_price"] is None
    assert client.delete(url).status_code == 204 and client.get("/api/saved").json() == []
    assert client.delete(url).status_code == 404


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


def test_optional_features_are_off_by_default(client):
    assert client.get("/api/features").json() == {"email": False, "planner": False}
    refused = client.post("/api/email/test")
    assert refused.status_code == 409 and "SMTP_HOST" in refused.json()["detail"]
