import json

import anthropic
import httpx2
import pytest
from conftest import FakeIgnav
from test_hunt import TODAY

from flight_hunter.engine import Hunt
from flight_hunter.fx import Fx
from flight_hunter.models import SearchReport, SearchRequest
from flight_hunter.planner import Planner, PlannerError
from flight_hunter.providers import build


@pytest.fixture
def claude(monkeypatch):
    """The real SDK, with the network replaced by a fixed answer."""
    calls = []

    def answer(request):
        calls.append(json.loads(request.content))
        if claude.status != 200:
            return httpx2.Response(
                claude.status, json={"type": "error", "error": {"type": "x", "message": "sk-secret"}}
            )
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-6",
                "content": [{"type": "text", "text": json.dumps(claude.ideas)}] if claude.ideas else [],
                "stop_reason": claude.stop,
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    def claude():
        return calls

    claude.status, claude.stop = 200, "end_turn"
    claude.ideas = {"hubs": ["DEL", "XXX", "GYN", "DEL"], "near_origin": ["HKG"], "near_destination": ["SZX"]}
    real = anthropic.AsyncAnthropic
    monkeypatch.setattr(
        anthropic,
        "AsyncAnthropic",
        lambda **kw: real(
            **{**kw, "max_retries": 0}, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
        ),
    )
    return claude


@pytest.fixture
def planner(settings, storage):
    return Planner(settings.model_copy(update={"llm_planner": True, "anthropic_api_key": "k"}), storage)


async def test_only_known_and_sensible_airports_are_kept_and_the_answer_is_reused(planner, claude, storage):
    ideas = await planner.suggest("BSB", "HKG")
    assert (ideas.hubs, ideas.near_origin, ideas.near_destination) == (["DEL"], [], ["SZX"])
    assert await planner.suggest("BSB", "HKG") == ideas
    [sent] = claude()
    assert sent["model"] == "claude-opus-5-6" and sent["output_config"]["effort"] == "low"
    assert storage.usage("planner") == 1


@pytest.mark.parametrize(("status", "stop"), [(401, ""), (500, ""), (200, "refusal")])
async def test_failures_are_explained_without_secrets(planner, claude, status, stop):
    claude.status, claude.stop = status, stop
    claude.ideas = None
    with pytest.raises(PlannerError) as e:
        await planner.suggest("BSB", "HKG")
    assert "secret" not in str(e.value)


async def _hunt(make_fetcher, storage, planner):
    request = SearchRequest(origin="BSB", destination="HKG", departure_date="2027-03-10", return_date="2027-03-24")
    fake = FakeIgnav(lambda *a: 1000)
    fetcher = make_fetcher(fake, cache_ttl_seconds=0)
    report = SearchReport(id="1", request=request)
    await Hunt(report, build(fetcher), Fx(fetcher), storage, fetcher.settings, TODAY, planner).run()
    return report, {(b["origin"], b["destination"]) for path, b in fake.calls if path.endswith("cheapest-dates")}


async def test_suggestions_steer_the_hunt_and_it_survives_without_them(
    make_fetcher, storage, settings, planner, claude
):
    claude.ideas = {"hubs": ["JNB"], "near_origin": [], "near_destination": []}
    off, without = await _hunt(make_fetcher, storage, Planner(settings, storage))
    assert not claude() and not off.notices and ("JNB", "HKG") not in without
    on, routes = await _hunt(make_fetcher, storage, planner)
    assert ("JNB", "HKG") in routes and "JNB" in on.notices[0] and len(claude()) == 1
    claude.status = 401
    storage._db.execute("DELETE FROM cache")
    failed, _ = await _hunt(make_fetcher, storage, planner)
    assert failed.status == "done" and failed.offers and "went on without it" in failed.notices[0]
