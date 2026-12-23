"""FastAPI entrypoint for Twiggy Genie commerce backend and /mcp Streamable HTTP server."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from app.auth import get_user_from_token
from app.config import get_settings
from app.database import SessionLocal, get_db, init_db
from app.mcp_server import build_mcp_http_app, current_user_id_var, mcp
from app.models import Dish, Restaurant
from app.routers import auth, cart, chat, orders, restaurants
from app.seed import seed_database
from app.simulator import run_order_simulator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


class MCPAuthMiddleware:
    """ASGI Bearer JWT authentication guard for /mcp endpoints."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path != "/mcp" and not path.startswith("/mcp/"):
            await self.app(scope, receive, send)
            return

        # Normalize trailing slash (/mcp/ -> /mcp) to prevent 307 redirects on POST
        if path == "/mcp/":
            scope = dict(scope)
            scope["path"] = "/mcp"
            scope["raw_path"] = b"/mcp"

        if scope.get("method", "").upper() == "OPTIONS":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        auth_header = headers.get("authorization", "")
        scheme, _, token = auth_header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            resp = JSONResponse(
                {"detail": "Missing or invalid Bearer authentication credentials."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await resp(scope, receive, send)
            return

        try:
            with SessionLocal() as db:
                user = get_user_from_token(token.strip(), db)
                user_id = user.id
        except HTTPException as exc:
            resp = JSONResponse(
                {"detail": exc.detail},
                status_code=exc.status_code,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await resp(scope, receive, send)
            return

        ctx_token = current_user_id_var.set(user_id)
        try:
            await self.app(scope, receive, send)
        finally:
            current_user_id_var.reset(ctx_token)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize DB tables, run idempotent seed if empty, and manage MCP + simulator."""
    settings = get_settings()
    init_db()
    with SessionLocal() as db:
        rest_count = db.query(func.count(Restaurant.id)).scalar() or 0
        dish_count = db.query(func.count(Dish.id)).scalar() or 0
        if rest_count == 0 or dish_count == 0:
            seed_database(db)

    stop_event = asyncio.Event()
    simulator_task: asyncio.Task | None = None
    if settings.enable_simulator:
        simulator_task = asyncio.create_task(run_order_simulator(stop_event))

    try:
        async with mcp.session_manager.run():
            yield
    finally:
        if simulator_task is not None:
            stop_event.set()
            simulator_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await simulator_task


def create_app() -> FastAPI:
    """Create and configure the FastAPI + MCP Streamable HTTP application."""
    settings = get_settings()
    mcp_http_app = build_mcp_http_app()

    application = FastAPI(
        title="Twiggy Genie Commerce & MCP API",
        version="0.1.0",
        lifespan=lifespan,
    )

    # Inner middleware: /mcp Bearer auth + trailing-slash normalization
    application.add_middleware(MCPAuthMiddleware)

    # Outer middleware: CORS (handles preflight OPTIONS before MCPAuthMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(auth.router)
    application.include_router(restaurants.router)
    application.include_router(cart.router)
    application.include_router(chat.router)
    application.include_router(orders.router)

    @application.get("/health", tags=["health"])
    def health(db: Session = Depends(get_db)) -> dict:
        restaurant_count = db.query(func.count(Restaurant.id)).scalar() or 0
        dish_count = db.query(func.count(Dish.id)).scalar() or 0
        return {
            "status": "ok",
            "restaurants": restaurant_count,
            "dishes": dish_count,
        }

    # Mount MCP Streamable HTTP app LAST so /mcp works directly without 307 redirects
    application.mount("/", mcp_http_app)

    return application


app = create_app()
