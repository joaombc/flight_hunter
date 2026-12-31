"""Booking links for one offer: airline first, then agencies, then the airline's home page."""

from __future__ import annotations

from .airlines import HOME_PAGES
from .fetch import Budget, ProviderError
from .models import BookingLink, Offer
from .providers.base import Provider

ORDER = {"airline": 0, "agency": 1, "search_page": 2, "airline_home": 3}


async def find_links(offer: Offer, providers: list[Provider], budget: Budget) -> tuple[list[BookingLink], list[str]]:
    by_name = {p.name: p for p in providers}
    links: list[BookingLink] = []
    problems: list[str] = []
    for ticket in offer.tickets:
        provider = by_name.get(ticket.source)
        if not provider or not ticket.booking_ref:
            continue
        try:
            found = await provider.booking_links(ticket.booking_ref, budget)
        except ProviderError as e:
            problems.append(str(e))
            continue
        if offer.ticketing == "separate":
            for link in found:
                link.covers = f"{ticket.route}, {link.covers}"
        links += found
    if not any(link.kind == "airline" for link in links):
        for code in offer.carriers:
            if code in HOME_PAGES:
                name, url = HOME_PAGES[code]
                links.append(
                    BookingLink(
                        seller=name,
                        kind="airline_home",
                        url=url,
                        covers="search manually",
                        note="No direct link was found. Search for these flights and dates on the airline's site.",
                    )
                )
    links.sort(key=lambda x: (ORDER[x.kind], x.price if x.price is not None else float("inf")))
    return links, problems
