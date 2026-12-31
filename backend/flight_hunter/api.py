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

from .airports import airports
from .booking import find_links
from .config import Settings
from .engine import Hunt
from .fetch import Budget, Fetcher
from .fx import Fx
from .models import SearchReport, SearchRequest
from .providers import build
from .storage import Storage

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
        allow_methods=["GET", "POST"],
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

    @app.get("/api/airports")
    async def list_airports() -> list[dict]:
        return [{"code": a.code, "city": a.city, "country": a.country} for a in airports().values()]

    @app.post("/api/searches", status_code=202)
    async def start(request: SearchRequest) -> SearchReport:
        report = SearchReport(id=uuid.uuid4().hex, request=request)
        reports = app.state.reports
        reports[report.id] = report
        while len(reports) > KEEP_REPORTS:
            reports.popitem(last=False)
        hunt = Hunt(report, app.state.providers, Fx(app.state.fetcher), app.state.storage, settings)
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

    @app.post("/api/searches/{search_id}/offers/{offer_id}/booking")
    async def booking(search_id: str, offer_id: str) -> dict:
        offer = next((o for o in _report(search_id).offers if o.id == offer_id), None)
        if not offer:
            raise HTTPException(404, "Offer not found")
        links, problems = await find_links(offer, app.state.providers, Budget(settings, app.state.storage))
        return {"links": links, "problems": problems}

    return app


app = create_app()
