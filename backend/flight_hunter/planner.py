"""Optional: Claude suggests hubs and nearby airports. It never sees or calculates a price.

One call per search at most, off unless LLM_PLANNER is set. The answer only reorders what the deterministic planner
may try: codes have to be in our airport list and pass the same distance rules.
"""

from __future__ import annotations

import anthropic
from pydantic import BaseModel, ValidationError

from .airports import Airport, airports, distance_km, possible_hubs
from .config import Settings
from .storage import Storage

USAGE = "planner"
REACH_KM = 450  # further than the deterministic limit: the model may know of a fast train or a cheap bus
DAY = 86400

SYSTEM = """You help a flight search engine decide where to look for cheaper trips.
Pick airports only from the lists you are given, best first.
Leave a list empty when nothing in it is likely to help.
- hubs: up to 3 where two separately bought tickets are often cheaper than one, because low-cost or rival airlines
  compete on one of the two parts.
- near_origin, near_destination: up to 2 each that are practical to reach by land and often have
  cheaper long-haul fares."""


class PlannerError(Exception):
    """Safe to show to the user."""


class Ideas(BaseModel):
    hubs: list[str] = []
    near_origin: list[str] = []
    near_destination: list[str] = []


def _reachable(code: str) -> list[Airport]:
    home = airports().get(code)
    others = [a for a in airports().values() if home and a.code != code and distance_km(home, a) <= REACH_KM]
    return sorted(others, key=lambda a: distance_km(home, a))


class Planner:
    def __init__(self, settings: Settings, storage: Storage):
        self.settings, self.storage = settings, storage

    @property
    def enabled(self) -> bool:
        return self.settings.llm_planner

    async def suggest(self, origin: str, destination: str) -> Ideas:
        choices = {
            "hubs": possible_hubs(origin, destination),
            "near_origin": _reachable(origin),
            "near_destination": _reachable(destination),
        }
        if not any(choices.values()):
            return Ideas()
        key = f"planner|{self.settings.llm_model}|{origin}|{destination}"
        if hit := self.storage.cache_get(key, DAY):
            return Ideas(**hit[0])
        if self.storage.usage(USAGE) >= self.settings.max_planner_calls_per_month:
            raise PlannerError("AI planner: monthly limit reached")
        lists = "\n".join(
            f"{name}: " + (", ".join(f"{a.code} ({a.city}, {a.country})" for a in options) or "none")
            for name, options in choices.items()
        )
        raw = await self._ask(f"Trip: {origin} to {destination}.\n{lists}")
        limits = {"hubs": 3, "near_origin": 2, "near_destination": 2}
        ideas = Ideas(
            **{
                name: [c for c in dict.fromkeys(getattr(raw, name)) if c in {a.code for a in options}][: limits[name]]
                for name, options in choices.items()
            }
        )
        self.storage.cache_put(key, ideas.model_dump())
        return ideas

    async def _ask(self, question: str) -> Ideas:
        try:
            # Without a key, the SDK uses the sign-in from `ant auth login`.
            async with anthropic.AsyncAnthropic(
                api_key=self.settings.anthropic_api_key or None, timeout=30, max_retries=1
            ) as client:
                answer = await client.beta.messages.parse(
                    model=self.settings.llm_model,
                    max_tokens=4000,
                    system=SYSTEM,
                    messages=[{"role": "user", "content": question}],
                    output_config={"effort": "low"},
                    output_format=Ideas,
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            raise PlannerError("AI planner: the key was rejected") from None
        except anthropic.RateLimitError:
            raise PlannerError("AI planner: rate limited, try again later") from None
        except anthropic.APIStatusError as e:
            raise PlannerError(f"AI planner: HTTP {e.status_code}") from None
        except anthropic.APIConnectionError:
            raise PlannerError("AI planner: no connection") from None
        except ValidationError:
            self.storage.add_usage(USAGE)
            raise PlannerError("AI planner: unreadable answer") from None
        except anthropic.AnthropicError:
            raise PlannerError("AI planner: no key. Set ANTHROPIC_API_KEY in backend/.env") from None
        self.storage.add_usage(USAGE)
        if answer.stop_reason != "end_turn" or answer.parsed_output is None:
            raise PlannerError("AI planner: no usable answer")
        return answer.parsed_output
