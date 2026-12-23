"""Restaurant discovery and menu filtering endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import RestaurantMenuOut, RestaurantOut
from app.services import get_restaurant_menu, list_restaurants

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


@router.get("", response_model=list[RestaurantOut])
def search_restaurants(
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    diet: str | None = Query(default=None),
    veg: bool | None = Query(default=None),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_price: float | None = Query(default=None, gt=0.0),
    max_eta: int | None = Query(default=None, gt=0),
    open_only: bool = Query(default=False),
    q: str | None = Query(default=None),
    limit: int = Query(default=120, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[RestaurantOut]:
    """List and filter restaurants with computed average dish price and delivery ETA."""
    return list_restaurants(
        db,
        city=city,
        cuisine=cuisine,
        diet=diet,
        veg=veg,
        min_rating=min_rating,
        max_price=max_price,
        max_eta=max_eta,
        open_only=open_only,
        q=q,
        limit=limit,
    )


@router.get("/{restaurant_id}/menu", response_model=RestaurantMenuOut)
def get_menu(
    restaurant_id: str,
    diet: str | None = Query(default=None),
    max_price: float | None = Query(default=None, gt=0.0),
    spice_level: int | None = Query(default=None, ge=0, le=5),
    exclude_allergens: list[str] | None = Query(default=None),
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> RestaurantMenuOut:
    """Get a restaurant's menu filtered by diet, max price, spice level, allergens, and search query."""
    parsed_allergens: list[str] = []
    if exclude_allergens:
        for entry in exclude_allergens:
            for part in entry.split(","):
                cleaned = part.strip()
                if cleaned:
                    parsed_allergens.append(cleaned)

    return get_restaurant_menu(
        db,
        restaurant_id,
        diet=diet,
        max_price=max_price,
        spice_level=spice_level,
        exclude_allergens=parsed_allergens or None,
        q=q,
    )
