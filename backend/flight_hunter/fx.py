"""Currency conversion with European Central Bank daily rates (frankfurter.dev, no key needed)."""

from __future__ import annotations

from .fetch import Fetcher, ProviderError


class Fx:
    def __init__(self, fetcher: Fetcher):
        self.fetcher = fetcher
        self.url = f"{fetcher.settings.fx_base_url}/latest"

    async def rate(self, source: str, target: str) -> float:
        if source == target:
            return 1.0
        got = await self.fetcher.json("fx", "GET", self.url, params={"base": source, "symbols": target}, ttl=12 * 3600)
        try:
            return float(got.data["rates"][target])
        except (KeyError, TypeError, ValueError):
            raise ProviderError(f"No exchange rate from {source} to {target}") from None

    async def convert(self, amount: float, source: str, target: str) -> float:
        return round(amount * await self.rate(source, target), 2)
