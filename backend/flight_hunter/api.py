"""HTTP API used by the extension. Run with: uv run uvicorn flight_hunter.api:app"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import mailer
from .airports import airports
from .booking import find_links
from .config import Settings
from .engine import Hunt
from .fetch import Budget, Fetcher
from .fx import Fx
from .markets import compare
from .models import Alert, Cabin, Offer, SavedChange, SavedInput, SavedSearch, SearchReport, SearchRequest
from .planner import Planner
from .providers import build
from .storage import Storage
from .tracking import Tracker

KEEP_REPORTS = 50


def create_app(settings: Settings | None = None, client: httpx.AsyncClient | None = None) -> FastAPI:
    settings = settings or Settings()
    # httpx logs full URLs at INFO, and the SerpApi key travels in the URL.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.storage = Storage(settings.database_path)
        app.state.client = client or httpx.AsyncClient(headers={"User-Agent": "flight-hunter/0.1"})
        app.state.fetcher = Fetcher(app.state.client, app.state.storage, settings)
        app.state.providers = build(app.state.fetcher)
        app.state.reports = OrderedDict()
        app.state.tasks = set()
        app.state.market_offers = {}
        app.state.tracker = Tracker(app.state.storage, app.state.providers, Fx(app.state.fetcher), settings)
        app.state.tasks.add(asyncio.create_task(app.state.tracker.run_forever()))
        yield
        for task in app.state.tasks:
            task.cancel()
        await asyncio.gather(*app.state.tasks, return_exceptions=True)
        await app.state.client.aclose()
        app.state.storage.close()

    app = FastAPI(title="Flight Hunter", lifespan=lifespan)

    @app.middleware("http")
    async def only_known_origins(request: Request, call_next):
        # CORS hides responses but does not stop a web page from sending requests, and searches cost money.
        origin = request.headers.get("origin")
        if origin and not re.fullmatch(settings.allowed_origin_regex, origin):
            return JSONResponse({"detail": "Origin not allowed"}, 403)
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=settings.allowed_origin_regex,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.get("/api/providers")
    async def providers() -> list[dict]:
        return [
            {
                "name": p.name,
                "label": p.label,
                "configured": p.configured,
                "signup_url": p.signup_url,
                "env_var": p.env_var,
                "used_this_month": app.state.storage.usage(p.name),
                "monthly_limit": settings.month_cap(p.name),
            }
            for p in app.state.providers
        ]

    @app.get("/api/features")
    async def features() -> dict[str, bool]:
        return {"email": mailer.configured(settings), "planner": settings.llm_planner}

    @app.post("/api/email/test", status_code=204)
    async def test_email() -> None:
        if not mailer.configured(settings):
            raise HTTPException(409, "Email is not set up. Add SMTP_HOST and EMAIL_TO to backend/.env")
        try:
            await mailer.send(settings, "Flight Hunter test", "Price alerts will arrive at this address.")
        except mailer.MailError as e:
            raise HTTPException(502, str(e)) from None

    @app.get("/api/airports")
    async def list_airports() -> list[dict]:
        return [{"code": a.code, "city": a.city, "country": a.country} for a in airports().values()]

    @app.post("/api/searches", status_code=202)
    async def start(request: SearchRequest) -> SearchReport:
        report = SearchReport(id=uuid.uuid4().hex, request=request)
        reports = app.state.reports
        reports[report.id] = report
        while len(reports) > KEEP_REPORTS:
            old, _ = reports.popitem(last=False)
            app.state.market_offers.pop(old, None)
        hunt = Hunt(
            report,
            app.state.providers,
            Fx(app.state.fetcher),
            app.state.storage,
            settings,
            planner=Planner(settings, app.state.storage),
        )
        task = asyncio.create_task(hunt.run())
        app.state.tasks.add(task)
        task.add_done_callback(app.state.tasks.discard)
        return report

    def _report(search_id: str) -> SearchReport:
        if not (report := app.state.reports.get(search_id)):
            raise HTTPException(404, "Search not found. The backend may have restarted.")
        return report

    @app.get("/api/searches/{search_id}")
    async def progress(search_id: str) -> SearchReport:
        return _report(search_id)

    def _offer(search_id: str, offer_id: str) -> Offer:
        known = [*_report(search_id).offers, *app.state.market_offers.get(search_id, [])]
        if not (offer := next((o for o in known if o.id == offer_id), None)):
            raise HTTPException(404, "Offer not found")
        return offer

    @app.post("/api/searches/{search_id}/offers/{offer_id}/markets")
    async def markets(search_id: str, offer_id: str) -> dict:
        offer, request = _offer(search_id, offer_id), _report(search_id).request
        budget = Budget(settings, app.state.storage)
        prices, offers, problems = await compare(offer, request, app.state.providers, Fx(app.state.fetcher), budget)
        app.state.market_offers.setdefault(search_id, []).extend(offers)
        return {"markets": prices, "problems": problems}

    @app.get("/api/history")
    async def history(
        origin: str,
        destination: str,
        currency: str,
        cabin: Cabin = "economy",
        travellers: int = 1,
        one_way: bool = False,
    ) -> list[dict]:
        return app.state.storage.daily_lows(origin, destination, cabin, travellers, currency, one_way)

    @app.get("/api/saved")
    async def saved_searches() -> list[SavedSearch]:
        return app.state.storage.saved_searches()

    @app.post("/api/saved", status_code=201)
    async def save(new: SavedInput) -> SavedSearch:
        if new.request.deals:
            raise HTTPException(422, "A search for deals cannot be saved. Pick one of its destinations first.")
        # The price seen on Google Flights belongs to that moment, not to later checks.
        new.request.reference_price = new.request.reference_currency = None
        return app.state.storage.add_saved(new)

    def _saved(saved_id: int) -> SavedSearch:
        if not (saved := app.state.storage.saved_search(saved_id)):
            raise HTTPException(404, "Saved search not found")
        return saved

    @app.patch("/api/saved/{saved_id}")
    async def change_saved(saved_id: int, change: SavedChange) -> SavedSearch:
        saved = _saved(saved_id)
        if change.target_price != saved.target_price:
            saved.price = None  # so that the next check can alert even if the fare itself has not moved
        saved.target_price, saved.watch = change.target_price, change.watch
        app.state.storage.update_saved(saved)
        return saved

    @app.post("/api/saved/{saved_id}/check")
    async def check_saved(saved_id: int) -> SavedSearch:
        _saved(saved_id)
        if not (saved := await app.state.tracker.check(saved_id)):
            raise HTTPException(404, "Saved search not found")
        return saved

    @app.delete("/api/saved/{saved_id}", status_code=204)
    async def delete_saved(saved_id: int) -> None:
        if not app.state.storage.delete_saved(saved_id):
            raise HTTPException(404, "Saved search not found")

    @app.get("/api/alerts")
    async def alerts(only_new: bool = False) -> list[Alert]:
        return app.state.storage.alerts(only_new)

    @app.post("/api/alerts/{alert_id}/notified", status_code=204)
    async def notified(alert_id: int) -> None:
        app.state.storage.mark_notified(alert_id)

    @app.post("/api/searches/{search_id}/offers/{offer_id}/booking")
    async def booking(search_id: str, offer_id: str) -> dict:
        offer = _offer(search_id, offer_id)
        links, problems = await find_links(offer, app.state.providers, Budget(settings, app.state.storage))
        return {"links": links, "problems": problems}

    return app


app = create_app()
