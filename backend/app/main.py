"""FastAPI entrypoint for Twiggy Genie commerce backend."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import SessionLocal, get_db, init_db
from app.models import Dish, Restaurant
from app.routers import auth, cart, orders, restaurants
from app.seed import seed_database
from app.simulator import run_order_simulator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize DB tables, run idempotent seed if empty, and manage simulator task."""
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
        yield
    finally:
        if simulator_task is not None:
            stop_event.set()
            simulator_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await simulator_task


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title="Twiggy Genie Commerce API",
        version="0.1.0",
        lifespan=lifespan,
    )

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

    return application


app = create_app()
