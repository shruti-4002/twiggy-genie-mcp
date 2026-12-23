"""Per-user order placement, tracking, SSE live events, and cancellation endpoints."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.auth import bearer_scheme, get_current_user, get_user_from_token
from app.database import SessionLocal, get_db
from app.models import User, utcnow
from app.schemas import CreateOrderRequest, OrderOut
from app.services import cancel_user_order, get_user_order, list_user_orders, place_order
from app.simulator import TERMINAL_STATUSES, sync_order_status

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(
    payload: CreateOrderRequest | None = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    """Place an order from the authenticated user's cart."""
    address = payload.delivery_address if payload else None
    order = place_order(db, current_user, delivery_address=address)
    return OrderOut.model_validate(order)


@router.get("", response_model=list[OrderOut])
def get_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrderOut]:
    """List orders belonging to the authenticated user."""
    orders = list_user_orders(db, current_user)
    return [OrderOut.model_validate(order) for order in orders]


@router.get("/{order_id}", response_model=OrderOut)
def get_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    """Get details and live status for a single order owned by the user."""
    order = get_user_order(db, current_user, order_id)
    return OrderOut.model_validate(order)


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    """Cancel an order if owned by the user and still in PLACED or ACCEPTED status."""
    order = cancel_user_order(db, current_user, order_id)
    return OrderOut.model_validate(order)


@router.get("/{order_id}/events")
async def stream_order_events(
    order_id: str,
    request: Request,
    token: str | None = Query(default=None),
    poll_seconds: float = Query(default=1.5, ge=0.1, le=10.0),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """
    Stream live order status updates via SSE for the authenticated owner.
    Accepts Authorization: Bearer <jwt> OR ?token=<jwt> for browser EventSource.
    """
    raw_token = (
        credentials.credentials
        if credentials and credentials.scheme.lower() == "bearer"
        else (token or "").strip()
    )
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = get_user_from_token(raw_token, db)
    initial_order = get_user_order(db, user, order_id)
    initial_payload = OrderOut.model_validate(initial_order).model_dump(mode="json")

    async def event_stream():
        last_status = initial_payload["status"]
        yield f"event: status\ndata: {json.dumps(initial_payload)}\n\n"

        if last_status in TERMINAL_STATUSES:
            return

        while True:
            if await request.is_disconnected():
                break
            await asyncio.sleep(poll_seconds)
            with SessionLocal() as poll_db:
                poll_user = poll_db.query(User).filter(User.id == user.id).first()
                if not poll_user:
                    break
                current = get_user_order(poll_db, poll_user, order_id)
                sync_order_status(current, now=utcnow())
                poll_db.commit()
                payload = OrderOut.model_validate(current).model_dump(mode="json")
                if payload["status"] != last_status:
                    last_status = payload["status"]
                    yield f"event: status\ndata: {json.dumps(payload)}\n\n"
                if last_status in TERMINAL_STATUSES:
                    break

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
