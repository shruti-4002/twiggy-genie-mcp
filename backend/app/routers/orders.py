"""Per-user order placement, tracking, and cancellation endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import User
from app.schemas import CreateOrderRequest, OrderOut
from app.services import cancel_user_order, get_user_order, list_user_orders, place_order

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
