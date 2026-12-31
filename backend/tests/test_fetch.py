import httpx
import pytest

from flight_hunter.fetch import Budget, BudgetExceeded, ProviderError


async def test_retries_temporary_failures_then_succeeds(make_fetcher):
    answers = [
        httpx.Response(503),
        httpx.Response(429, headers={"retry-after": "0"}),
        httpx.Response(200, json={"ok": 1}),
    ]
    f = make_fetcher(lambda r: answers.pop(0))
    assert (await f.json("ignav", "GET", "https://x.test")).data == {"ok": 1}


async def test_does_not_retry_permanent_errors_or_leak_the_url(make_fetcher):
    calls = []

    def handler(r):
        calls.append(r)
        return httpx.Response(400, json={"error": "bad date"})

    f = make_fetcher(handler)
    with pytest.raises(ProviderError) as e:
        await f.json("serpapi", "GET", "https://x.test", secret_params={"api_key": "SECRET"})
    assert len(calls) == 1
    assert "bad date" in str(e.value) and "SECRET" not in str(e.value) and "x.test" not in str(e.value)


async def test_cache_ignores_the_key_and_costs_nothing(make_fetcher, settings, storage):
    calls = []

    def handler(r):
        calls.append(r)
        return httpx.Response(200, json={"n": len(calls)})

    f, budget = make_fetcher(handler), Budget(settings, storage)
    first = await f.json("ignav", "GET", "https://x.test", budget, params={"a": 1}, secret_params={"api_key": "1"})
    second = await f.json("ignav", "GET", "https://x.test", budget, params={"a": 1}, secret_params={"api_key": "2"})
    assert (first.from_cache, second.from_cache) == (False, True)
    assert second.data == {"n": 1} and budget.used["ignav"] == 1 and storage.usage("ignav") == 1


async def test_budgets_stop_requests_and_failures_are_not_counted(make_fetcher, settings, storage):
    small = settings.model_copy(update={"max_requests_per_search": 1})
    budget = Budget(small, storage)
    with pytest.raises(ProviderError):
        await make_fetcher(lambda r: httpx.Response(400)).json("ignav", "GET", "https://x.test/1", budget)
    ok = make_fetcher(lambda r: httpx.Response(200, json={}))
    await ok.json("ignav", "GET", "https://x.test/2", budget)
    with pytest.raises(BudgetExceeded):
        await ok.json("ignav", "GET", "https://x.test/3", budget)

    monthly = Budget(settings.model_copy(update={"max_requests_per_month": 1}), storage)
    with pytest.raises(BudgetExceeded, match="monthly"):
        await ok.json("ignav", "GET", "https://x.test/4", monthly)
