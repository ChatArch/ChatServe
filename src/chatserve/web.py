"""ChatLogin-protected Web console. All state-changing endpoints are same-origin."""
from __future__ import annotations

from html import escape
from pathlib import Path
from string import Template
from urllib.parse import urlsplit

import bcrypt
from chatlogin import CallbackBackend, Principal, Role, SQLiteSessionStore, SessionManager
from chatlogin.fastapi import CookieSettings, FastAPIAuth
from chatlogin.ui import LoginUI
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.routing import Host, Router

from .fleet import Fleet, Refused
from .registration import discover, loads_unique, register

ASSETS = Path(__file__).parent / "static"


def create_app(*, home: Path, origins: list[str], username: str, password_hash: str,
               fleet: Fleet | None = None):
    """Create one isolated ChatLogin session namespace per trusted origin."""
    if not username or not password_hash or not origins:
        raise ValueError("Missing account or origin")
    fleet = fleet or Fleet.load(home)
    verifier = password_hash.encode()
    if not verifier.startswith((b"$2b$", b"$2a$", b"$2y$")) or len(verifier) != 60:
        raise ValueError("Expected a bcrypt password hash")

    def authenticate(user, password):
        value = password.encode()
        if len(value) <= 72 and bcrypt.checkpw(value, verifier) and user == username:
            return Principal(username, username, Role.ADMIN)
        return None

    backend = CallbackBackend(authenticate)
    sessions = SQLiteSessionStore(home / "tokens/ChatServe/sessions.sqlite3", max_sessions=256)
    routes = []
    for i, origin in enumerate(origins):
        parsed = urlsplit(origin)
        if parsed.scheme != "https" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("HTTPS is required beyond loopback")
        auth = FastAPIAuth(
            backend, SessionManager(sessions, instance=f"chatserve-{i}", ttl=43200),
            origin=origin, ui=LoginUI(title="ChatServe", subtitle="登录以管理服务和查看服务器状态。"),
            cookie=CookieSettings(name="chatserve_session", max_age=43200,
                                  secure=parsed.scheme == "https", same_site="strict"))
        routes.append(Host(parsed.netloc, _site(auth, fleet, home)))
    return Router(routes=routes, redirect_slashes=False)


def _site(auth: FastAPIAuth, fleet: Fleet, home: Path, *, operator: str | None = None,
          management: str = "", sidebar_html: str = ""):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    mounted = operator is not None
    if not mounted:
        app.include_router(auth.router)
    elif not operator or not fleet.read_only:
        raise ValueError("The mounted console requires a read-only fleet and a named operator.")

    async def reader(request: Request):
        principal = await auth.current_user(request)
        if mounted and (principal.user_id != operator or principal.role is not Role.ADMIN):
            raise HTTPException(403, "仅限已配置的 ChatServe 管理员访问")
        return principal

    notice = ""
    if mounted:
        link = (f'<a href="{escape(management)}" target="_blank" rel="noopener noreferrer">打开 ChatServe ↗</a>'
                if management else "")
        notice = f'<div class="management" hidden>在此查看状态与日志。启停和切换部署请前往独立管理站。{link}</div>'
    html = Template((ASSETS.parent / "index.html").read_text(encoding="utf-8")).substitute(
        base="/server" if mounted else "", theme="workbench" if mounted else "",
        brand_class="glance-back" if mounted else "brand", brand_icon="next" if mounted else "node",
        brand="返回 Glance" if mounted else "ChatServe", tasks="/server/tasks" if mounted else "/",
        servers="/server/" if mounted else "/servers", management=notice, sidebar=sidebar_html,
    )
    app.mount("/static", StaticFiles(directory=ASSETS), name="static")

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.exception_handler(Refused)
    async def refused(_, exc):
        return JSONResponse({"error": str(exc)}, status_code=409)

    @app.get("/healthz")
    def health():
        return {"ok": True}

    @app.get("/")
    @app.get("/tasks" if mounted else "/servers")
    async def page(request: Request):
        try:
            await reader(request)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            return RedirectResponse("/auth/?next=" + request.url.path, status_code=303)
        return HTMLResponse(html)

    @app.get("/api/servers")
    async def servers(request: Request):
        await reader(request)
        from .snapshot import load_servers
        try:
            return await run_in_threadpool(load_servers, home / "glance/data/server-status.json")
        except (OSError, ValueError, TypeError, KeyError):
            return JSONResponse({"error": "服务器快照暂不可用"}, status_code=503)

    def live():
        nonlocal fleet
        fleet = fleet.refreshed()
        return fleet

    @app.get("/api/services")
    async def services(request: Request):
        await reader(request)
        return await run_in_threadpool(live().statuses)

    @app.get("/api/services/{key}/logs")
    async def logs(request: Request, key: str):
        principal = await reader(request)
        return await run_in_threadpool(live().invoke, key, "logs", actor=principal.user_id)

    if mounted:
        return app

    @app.get("/api/registration")
    async def candidates(request: Request):
        await reader(request)
        return await run_in_threadpool(discover, live())

    @app.get("/api/services/{key}/preflight")
    async def preflight(request: Request, key: str):
        await reader(request)
        return await run_in_threadpool(live().preflight, key)

    async def body_json(request, limit):
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415)
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > limit:
                raise HTTPException(413)
            raw.extend(part)
        try:
            return loads_unique(bytes(raw))
        except ValueError:
            raise HTTPException(400) from None

    @app.post("/api/registration")
    async def registration(request: Request):
        principal = await auth.csrf_user(request)
        if principal.role is not Role.ADMIN:
            raise HTTPException(403)
        body = await body_json(request, 65536)
        if body.keys() != {"spec", "apply"} or type(body["apply"]) is not bool:
            raise HTTPException(400)
        return await run_in_threadpool(register, live(), body["spec"], apply=body["apply"],
                                       actor=principal.user_id)

    @app.post("/api/services/{key}/{action}")
    async def operate(request: Request, key: str, action: str):
        principal = await auth.csrf_user(request)
        if principal.role is not Role.ADMIN:
            raise HTTPException(403)
        if action not in ("start", "stop", "restart", "target"):
            raise HTTPException(404)
        body = await body_json(request, 1024)
        ack = body.pop("acknowledge_interruption", False)
        if type(ack) is not bool or (ack and action not in ("stop", "restart")):
            raise HTTPException(400)
        fields = {"request_id", "expected_host"}
        if action == "target":
            fields.add("host")
        if (body.keys() != fields or
                any(not isinstance(v, str) or not 1 <= len(v) <= 96 for v in body.values())):
            raise HTTPException(400)
        return await run_in_threadpool(live().invoke, key, action, actor=principal.user_id,
                                       acknowledge_interruption=ack, **body)

    return app
