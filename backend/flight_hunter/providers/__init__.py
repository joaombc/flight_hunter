from ..fetch import Fetcher
from .base import Provider
from .duffel import Duffel
from .ignav import Ignav
from .serpapi import SerpApi
from .travelpayouts import Travelpayouts

# Order matters: calendars are asked of the first configured provider that has one.
PROVIDERS: list[type[Provider]] = [Ignav, SerpApi, Duffel, Travelpayouts]


def build(fetcher: Fetcher) -> list[Provider]:
    return [cls(fetcher) for cls in PROVIDERS]
