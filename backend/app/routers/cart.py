"""Per-user shopping cart endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import User
from app.schemas import AddCartItemRequest, CartOut, UpdateCartItemRequest
from app.services import (
    add_item_to_cart,
    clear_user_cart,
    get_user_cart,
    remove_cart_item,
    update_cart_item,
)

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartOut)
def get_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Retrieve the authenticated user's cart."""
    return get_user_cart(db, current_user)


@router.post("/items", response_model=CartOut)
def add_cart_item(
    payload: AddCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Add a dish to the authenticated user's cart."""
    return add_item_to_cart(
        db,
        current_user,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        replace_cart=payload.replace_cart,
    )


@router.patch("/items/{item_id}", response_model=CartOut)
def patch_cart_item(
    item_id: str,
    payload: UpdateCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Update quantity of an item in the authenticated user's cart."""
    return update_cart_item(db, current_user, item_id=item_id, quantity=payload.quantity)


@router.delete("/items/{item_id}", response_model=CartOut)
def delete_cart_item(
    item_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Remove an item from the authenticated user's cart."""
    return remove_cart_item(db, current_user, item_id=item_id)


@router.delete("", response_model=CartOut)
def clear_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Clear all items from the authenticated user's cart."""
    return clear_user_cart(db, current_user)
