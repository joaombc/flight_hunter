"""Outgoing HTTP with cache, retries, concurrency limits and a request budget."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

from .config import Settings
from .storage import Storage

RETRY_STATUS = {408, 424, 429, 500, 502, 503, 504}
ATTEMPTS = 3


class ProviderError(Exception):
    """Safe to show to the user: never contains URLs, which may carry a key."""


class BudgetExceeded(ProviderError):
    pass


@dataclass
class Fetched:
    data: dict
    at: datetime
    from_cache: bool


class Budget:
    """Counts requests for one search against the per-search and monthly caps."""

    def __init__(self, settings: Settings, storage: Storage):
        self.settings, self.storage = settings, storage
        self.used: Counter[str] = Counter()
        self._pending: Counter[str] = Counter()

    def reserve(self, provider: str) -> None:
        taken = self.used[provider] + self._pending[provider]
        if taken >= self.settings.search_cap(provider):
            raise BudgetExceeded(f"{provider}: request limit for one search reached")
        if self.storage.usage(provider) + self._pending[provider] >= self.settings.month_cap(provider):
            raise BudgetExceeded(f"{provider}: monthly request limit reached")
        self._pending[provider] += 1

    def settle(self, provider: str, billed: bool) -> None:
        self._pending[provider] -= 1
        if billed:
            self.used[provider] += 1
            self.storage.add_usage(provider)


class Fetcher:
    def __init__(self, client: httpx.AsyncClient, storage: Storage, settings: Settings, backoff: float = 0.8):
        self.client, self.storage, self.settings, self.backoff = client, storage, settings, backoff
        self._gates: dict[str, asyncio.Semaphore] = {}

    async def json(
        self,
        provider: str,
        method: str,
        url: str,
        budget: Budget | None = None,
        *,
        params: dict | None = None,
        secret_params: dict | None = None,
        body: dict | None = None,
        headers: dict | None = None,
        timeout: float = 45,
        ttl: float | None = None,
    ) -> Fetched:
        ttl = self.settings.cache_ttl_seconds if ttl is None else ttl
        raw = json.dumps([method, url, params, body], sort_keys=True, default=str)
        key = hashlib.sha256(raw.encode()).hexdigest()
        if ttl and (hit := self.storage.cache_get(key, ttl)):
            return Fetched(hit[0], datetime.fromtimestamp(hit[1], timezone.utc), True)

        if budget:
            budget.reserve(provider)
        billed = False
        try:
            async with self._gates.setdefault(provider, asyncio.Semaphore(6)):
                data = await self._send(
                    provider, method, url, {**(params or {}), **(secret_params or {})}, body, headers, timeout
                )
            billed = True
        finally:
            if budget:
                budget.settle(provider, billed)
        if ttl:
            self.storage.cache_put(key, data)
        return Fetched(data, datetime.now(timezone.utc), False)

    async def _send(self, provider, method, url, params, body, headers, timeout) -> dict:
        problem = "no response"
        for attempt in range(ATTEMPTS):
            wait = self.backoff * 2**attempt
            try:
                r = await self.client.request(method, url, params=params, json=body, headers=headers, timeout=timeout)
            except httpx.HTTPError as e:
                problem = f"network error ({type(e).__name__})"
            else:
                if r.is_success:
                    try:
                        data = r.json()
                    except ValueError:
                        raise ProviderError(f"{provider}: response was not JSON") from None
                    if not isinstance(data, dict):
                        raise ProviderError(f"{provider}: unexpected response format")
                    return data
                problem = f"HTTP {r.status_code}{_detail(r)}"
                if r.status_code in (401, 403):
                    raise ProviderError(f"{provider}: key rejected ({problem})")
                if r.status_code not in RETRY_STATUS:
                    raise ProviderError(f"{provider}: {problem}")
                if (after := r.headers.get("retry-after", "")).isdigit():
                    wait = min(int(after), 10)
            if attempt < ATTEMPTS - 1:
                await asyncio.sleep(wait)
        raise ProviderError(f"{provider}: {problem}")


def _detail(r: httpx.Response) -> str:
    try:
        data = r.json()
        error = data.get("error") or (data.get("errors") or [None])[0]
        text = error.get("message") if isinstance(error, dict) else error
    except (ValueError, AttributeError, IndexError, KeyError, TypeError):
        return ""
    return f": {str(text)[:160]}" if text else ""
