"""Order status progression simulator (background loop + elapsed-time sync)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import SessionLocal
from app.models import Order, ensure_utc, utcnow

logger = logging.getLogger(__name__)

ORDER_PROGRESSION: tuple[str, ...] = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
)
CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PLACED", "ACCEPTED"})
TERMINAL_STATUSES: frozenset[str] = frozenset({"DELIVERED", "CANCELLED"})


def compute_progressed_status(
    current_status: str,
    created_at: datetime,
    now: datetime | None = None,
    step_seconds: int | None = None,
) -> str:
    """Calculate the order status based on elapsed time since creation."""
    if current_status in TERMINAL_STATUSES:
        return current_status
    if current_status not in ORDER_PROGRESSION:
        return current_status

    resolved_step = step_seconds if step_seconds is not None else get_settings().order_step_seconds
    resolved_step = max(1, resolved_step)
    current_time = ensure_utc(now or utcnow())
    created_time = ensure_utc(created_at)

    elapsed_seconds = max(0.0, (current_time - created_time).total_seconds())
    step_index = min(int(elapsed_seconds // resolved_step), len(ORDER_PROGRESSION) - 1)
    current_index = ORDER_PROGRESSION.index(current_status)
    return ORDER_PROGRESSION[max(current_index, step_index)]


def sync_order_status(
    order: Order,
    now: datetime | None = None,
    step_seconds: int | None = None,
) -> bool:
    """Update an in-memory Order status if elapsed time warrants progression."""
    current_time = ensure_utc(now or utcnow())
    next_status = compute_progressed_status(
        order.status,
        order.created_at,
        now=current_time,
        step_seconds=step_seconds,
    )
    if next_status != order.status:
        order.status = next_status
        order.updated_at = current_time
        return True
    return False


def advance_active_orders(
    db: Session,
    now: datetime | None = None,
    step_seconds: int | None = None,
) -> int:
    """Advance all non-terminal orders in the database according to elapsed time."""
    active_orders = (
        db.query(Order).filter(~Order.status.in_(TERMINAL_STATUSES)).all()
    )
    updated_count = 0
    for order in active_orders:
        if sync_order_status(order, now=now, step_seconds=step_seconds):
            updated_count += 1
    if updated_count > 0:
        db.commit()
    return updated_count


async def run_order_simulator(stop_event: asyncio.Event, poll_seconds: float = 5.0) -> None:
    """Lightweight background asyncio task advancing active orders every ~20s."""
    logger.info("Order status simulator started (poll=%.1fs, step=%ds).", poll_seconds, get_settings().order_step_seconds)
    while not stop_event.is_set():
        try:
            with SessionLocal() as db:
                updated = advance_active_orders(db)
                if updated:
                    logger.debug("Order simulator advanced %d order(s).", updated)
        except Exception:
            logger.exception("Order simulator tick failed.")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
        except asyncio.TimeoutError:
            continue
    logger.info("Order status simulator stopped.")
