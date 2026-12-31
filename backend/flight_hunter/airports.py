"""A small hand-written airport list, used for nearby airports, hubs and ground transport estimates.

Searches work for airports missing here; they just skip the nearby-airport and hub strategies.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import cache
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

GROUND_RADIUS_KM = 220
MAX_DETOUR = 1.35  # a hub may make the trip at most 35% longer than flying direct


@dataclass(frozen=True)
class Airport:
    code: str
    metro: str
    city: str
    country: str
    lat: float
    lon: float
    hub: bool


@cache
def airports() -> dict[str, Airport]:
    with open(Path(__file__).with_name("airports.csv"), encoding="utf-8") as f:
        return {
            r["code"]: Airport(
                r["code"],
                r["metro"],
                r["city"],
                r["country"],
                float(r["lat"]),
                float(r["lon"]),
                r["hub"] == "1",
            )
            for r in csv.DictReader(f)
        }


def metro_code(code: str) -> str:
    airport = airports().get(code)
    return airport.metro if airport else code


def distance_km(a: Airport, b: Airport) -> float:
    dlat, dlon = radians(b.lat - a.lat), radians(b.lon - a.lon)
    h = sin(dlat / 2) ** 2 + cos(radians(a.lat)) * cos(radians(b.lat)) * sin(dlon / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def nearby(code: str, limit: int = 3) -> list[Airport]:
    home = airports().get(code)
    if not home:
        return []
    others = [a for a in airports().values() if a.code != code and distance_km(home, a) <= GROUND_RADIUS_KM]
    return sorted(others, key=lambda a: distance_km(home, a))[:limit]


def ground_cost_usd(a: Airport, b: Airport) -> float:
    """Rough one-way cost per person by bus, train or shared car. An estimate, and shown as one."""
    border = 15 if a.country != b.country else 0
    return round(8 + 0.18 * distance_km(a, b) + border, 2)


def pick_hubs(origin: str, destination: str, seen: list[str], limit: int = 4) -> list[Airport]:
    """Hubs worth splitting the trip at.

    Airports that real results already connect through come first. The rest are taken in turn from near the
    origin, near the destination and the middle, so that all kinds of split get a chance.
    """
    table = airports()
    o, d = table.get(origin), table.get(destination)
    if not o or not d:
        return []
    direct = distance_km(o, d)
    if direct < 1500:
        return []
    zones: dict[str, list[tuple[float, Airport]]] = {"start": [], "end": [], "middle": []}
    for hub in table.values():
        first, second = distance_km(o, hub), distance_km(hub, d)
        if not hub.hub or hub.metro in (o.metro, d.metro) or min(first, second) < 300:
            continue
        if first + second > MAX_DETOUR * direct:
            continue
        share = first / (first + second)
        zone = "start" if share < 0.3 else "end" if share > 0.7 else "middle"
        zones[zone].append((first + second, hub))
    allowed = {h.code: h for hubs in zones.values() for _, h in hubs}
    picked = [allowed[c] for c in dict.fromkeys(seen) if c in allowed][: limit // 2]
    queues = [[h for _, h in sorted(hubs, key=lambda x: x[0]) if h not in picked] for hubs in zones.values()]
    while len(picked) < limit and any(queues):
        for queue in queues:
            if queue and len(picked) < limit:
                picked.append(queue.pop(0))
    return picked
