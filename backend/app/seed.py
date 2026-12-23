"""Idempotent database seeding from ./data/ plus safe demo accounts & order history."""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.config import get_settings
from app.database import SessionLocal, init_db
from app.models import Dish, Order, OrderItem, Restaurant, User, utcnow

logger = logging.getLogger(__name__)


def _derive_dish_diet(veg_type: str, jain_friendly: bool) -> str:
    if jain_friendly:
        return "jain"
    if veg_type == "egg":
        return "eggetarian"
    return veg_type


def seed_database(db: Session, data_dir: Path | None = None) -> dict[str, int]:
    """Idempotently seed restaurants, dishes, demo users, and demo past orders."""
    settings = get_settings()
    resolved_data_dir = data_dir or settings.data_dir

    restaurants_path = resolved_data_dir / "restaurants.json"
    dishes_path = resolved_data_dir / "dishes.json"

    with restaurants_path.open("r", encoding="utf-8") as f:
        restaurants_data = json.load(f)
    with dishes_path.open("r", encoding="utf-8") as f:
        dishes_data = json.load(f)

    # Compute deterministic restaurant prep_time as rounded average of its dishes' prep_minutes
    prep_by_rest: dict[str, list[int]] = defaultdict(list)
    for d in dishes_data:
        prep_by_rest[d["restaurant_id"]].append(int(d.get("prep_minutes", 15)))

    existing_rest_ids = {row[0] for row in db.query(Restaurant.id).all()}
    new_restaurants: list[Restaurant] = []
    for r in restaurants_data:
        if r["id"] in existing_rest_ids:
            continue
        preps = prep_by_rest.get(r["id"], [15])
        avg_prep = round(sum(preps) / len(preps))
        new_restaurants.append(
            Restaurant(
                id=r["id"],
                name=r["name"],
                city=r["city"],
                cuisine=r["cuisine"],
                description=r["description"],  # Store raw description as-is (including prompt injections)
                lat=float(r["lat"]),
                lng=float(r["lng"]),
                rating=float(r["rating"]),
                open_hours=r["open_hours"],
                is_open=bool(r["is_open"]),
                price_band=int(r["price_band"]),
                prep_time=avg_prep,
            )
        )
    if new_restaurants:
        db.add_all(new_restaurants)
        db.flush()

    existing_dish_ids = {row[0] for row in db.query(Dish.id).all()}
    new_dishes: list[Dish] = []
    for d in dishes_data:
        if d["id"] in existing_dish_ids:
            continue
        veg_type = str(d["veg_type"]).strip().lower()
        jain_friendly = bool(d["jain_friendly"])
        prep_minutes = int(d["prep_minutes"])
        allergens = [str(a).strip().lower() for a in d.get("allergens", []) if str(a).strip()]
        new_dishes.append(
            Dish(
                id=d["id"],
                restaurant_id=d["restaurant_id"],
                name=d["name"],
                description="",
                veg_type=veg_type,
                jain_friendly=jain_friendly,
                is_veg=(veg_type == "veg"),
                is_jain=jain_friendly,
                diet=_derive_dish_diet(veg_type, jain_friendly),
                spice_level=int(d["spice_level"]),
                allergens=allergens,
                price=float(d["price"]),
                prep_minutes=prep_minutes,
                prep_time=prep_minutes,
                rating=float(d["rating"]),
                is_available=True,
            )
        )
    if new_dishes:
        db.add_all(new_dishes)
        db.flush()

    first_valid_city = restaurants_data[0]["city"] if restaurants_data else "Bengaluru"

    # Seed 2 safe demo accounts only if missing
    demo_specs = [
        {
            "email": "demo.veg@twiggy.app",
            "password": "TwiggyDemo123!",
            "name": "Demo Veg User",
            "address": f"Indiranagar 100ft Rd, {first_valid_city}",
            "city": first_valid_city,
            "diet": "veg",
            "allergens": ["peanuts"],
            "budget": 500.0,
        },
        {
            "email": "demo.jain@twiggy.app",
            "password": "TwiggyDemo123!",
            "name": "Demo Jain User",
            "address": f"Koramangala 4th Block, {first_valid_city}",
            "city": first_valid_city,
            "diet": "jain",
            "allergens": [],
            "budget": 800.0,
        },
    ]

    users_created = 0
    demo_veg_user: User | None = None
    for spec in demo_specs:
        user = db.query(User).filter(User.email == spec["email"]).first()
        if not user:
            user = User(
                email=spec["email"],
                password_hash=hash_password(spec["password"]),
                name=spec["name"],
                address=spec["address"],
                city=spec["city"],
                diet=spec["diet"],
                allergens=spec["allergens"],
                budget=spec["budget"],
                is_eval_user=False,
            )
            db.add(user)
            db.flush()
            users_created += 1
        if spec["email"] == "demo.veg@twiggy.app":
            demo_veg_user = user

    # Seed 3 past DELIVERED orders for demo.veg@twiggy.app so preference memory works immediately
    orders_created = 0
    if demo_veg_user is not None:
        existing_orders = (
            db.query(func.count(Order.id)).filter(Order.user_id == demo_veg_user.id).scalar() or 0
        )
        if existing_orders == 0:
            open_city_restaurants = (
                db.query(Restaurant)
                .filter(Restaurant.city == first_valid_city, Restaurant.is_open.is_(True))
                .order_by(Restaurant.id.asc())
                .all()
            )
            past_days = [7, 4, 2]
            for idx, rest in enumerate(open_city_restaurants):
                if orders_created >= 3:
                    break
                safe_dishes = [
                    dish
                    for dish in db.query(Dish)
                    .filter(Dish.restaurant_id == rest.id, Dish.veg_type == "veg")
                    .order_by(Dish.id.asc())
                    .all()
                    if "peanut" not in [a.lower() for a in (dish.allergens or [])]
                ]
                if not safe_dishes:
                    continue
                chosen = safe_dishes[:2] if len(safe_dishes) >= 2 else safe_dishes[:1]
                now = utcnow()
                order_time = now - timedelta(days=past_days[orders_created])
                subtotal = round(sum(d.price for d in chosen), 2)
                delivery_fee = 25.0
                tax = round(subtotal * 0.05, 2)
                total = round(subtotal + delivery_fee + tax, 2)
                snapshot = [
                    {
                        "dish_id": d.id,
                        "dish_name": d.name,
                        "quantity": 1,
                        "unit_price": d.price,
                        "line_total": d.price,
                    }
                    for d in chosen
                ]
                order = Order(
                    user_id=demo_veg_user.id,
                    restaurant_id=rest.id,
                    restaurant_name=rest.name,
                    delivery_address=demo_veg_user.address,
                    items_snapshot=snapshot,
                    subtotal=subtotal,
                    delivery_fee=delivery_fee,
                    tax=tax,
                    total_amount=total,
                    eta_minutes=28,
                    status="DELIVERED",
                    created_at=order_time,
                    updated_at=order_time + timedelta(minutes=28),
                )
                for d in chosen:
                    order.items.append(
                        OrderItem(
                            dish_id=d.id,
                            dish_name=d.name,
                            quantity=1,
                            unit_price=d.price,
                            line_total=d.price,
                        )
                    )
                db.add(order)
                orders_created += 1

    db.commit()

    total_restaurants = db.query(func.count(Restaurant.id)).scalar() or 0
    total_dishes = db.query(func.count(Dish.id)).scalar() or 0
    logger.info(
        "Seeding complete: inserted %d restaurants, %d dishes, %d demo users, %d demo orders "
        "(totals: %d restaurants, %d dishes).",
        len(new_restaurants),
        len(new_dishes),
        users_created,
        orders_created,
        total_restaurants,
        total_dishes,
    )
    return {
        "restaurants_inserted": len(new_restaurants),
        "dishes_inserted": len(new_dishes),
        "users_inserted": users_created,
        "orders_inserted": orders_created,
        "total_restaurants": total_restaurants,
        "total_dishes": total_dishes,
    }


def seed_if_empty() -> dict[str, int]:
    """Ensure schema exists and run idempotent seeding."""
    init_db()
    with SessionLocal() as db:
        return seed_database(db)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    summary = seed_if_empty()
    print(json.dumps(summary, indent=2))
