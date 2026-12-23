"""Reusable commerce business logic shared across REST routers and MCP tools."""

from __future__ import annotations

import math
from typing import Iterable

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.models import Cart, CartItem, Dish, Order, OrderItem, Restaurant, User, utcnow
from app.schemas import CartItemOut, CartOut, DishOut, RestaurantMenuOut, RestaurantOut
from app.simulator import CANCELLABLE_STATUSES, sync_order_status

# Default city-center coordinates used when user's exact lat/lng is unavailable.
CITY_CENTERS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

COURIER_SPEED_KMH = 25.0
PICKUP_BUFFER_MINUTES = 5
DELIVERY_FEE_RUPEES = 25.0
GST_RATE = 0.05

ALLERGEN_ALIASES: dict[str, str] = {
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "eggs": "egg",
    "tree_nuts": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "nuts": "tree_nut",
    "shellfishes": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "soybeans": "soy",
    "soya": "soy",
    "milk": "dairy",
    "lactose": "dairy",
    "wheat": "gluten",
}


def canonicalize_allergen(allergen: str) -> str:
    """Map allergen variants (e.g. 'peanuts') to canonical dataset keys (e.g. 'peanut')."""
    cleaned = allergen.strip().lower()
    return ALLERGEN_ALIASES.get(cleaned, cleaned)


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometers between two lat/lng points."""
    radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lambda / 2) ** 2)
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return radius_km * c


def compute_restaurant_eta(
    restaurant: Restaurant,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> tuple[float, int]:
    """
    Compute (distance_km, eta_minutes) for a restaurant.

    Formula:
      distance_km = haversine_km(restaurant.lat, restaurant.lng, ref_lat, ref_lng)
      travel_minutes = (distance_km / 25.0) * 60.0
      eta_minutes = round(restaurant.prep_time + travel_minutes + 5)
    """
    if user_lat is not None and user_lng is not None:
        ref_lat, ref_lng = user_lat, user_lng
    else:
        ref_lat, ref_lng = CITY_CENTERS.get(
            restaurant.city.strip().lower(), (restaurant.lat, restaurant.lng)
        )
    distance_km = round(haversine_km(restaurant.lat, restaurant.lng, ref_lat, ref_lng), 2)
    travel_minutes = (distance_km / COURIER_SPEED_KMH) * 60.0
    eta_minutes = max(10, round(restaurant.prep_time + travel_minutes + PICKUP_BUFFER_MINUTES))
    return distance_km, eta_minutes


def dish_matches_diet(dish: Dish, diet: str | None) -> bool:
    """Return True if a dish satisfies the requested dietary constraint."""
    if not diet:
        return True
    d = diet.strip().lower()
    if d == "jain":
        return bool(dish.jain_friendly)
    if d in {"veg", "vegetarian"}:
        return dish.veg_type == "veg"
    if d in {"eggetarian", "egg"}:
        return dish.veg_type in {"veg", "egg"}
    if d in {"nonveg", "non-veg", "all"}:
        return True
    return True


def dish_excludes_allergens(dish: Dish, excluded: Iterable[str] | None) -> bool:
    """Return True if the dish contains none of the excluded allergens."""
    if not excluded:
        return True
    excluded_canon = {canonicalize_allergen(a) for a in excluded if a and a.strip()}
    if not excluded_canon:
        return True
    dish_canon = {canonicalize_allergen(a) for a in (dish.allergens or []) if a}
    return excluded_canon.isdisjoint(dish_canon)


def restaurant_to_out(
    restaurant: Restaurant,
    avg_price: float | None = None,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> RestaurantOut:
    """Convert Restaurant ORM model to RestaurantOut with computed ETA and avg_price."""
    distance_km, eta_minutes = compute_restaurant_eta(restaurant, user_lat=user_lat, user_lng=user_lng)
    return RestaurantOut(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        description=restaurant.description,
        lat=restaurant.lat,
        lng=restaurant.lng,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=restaurant.is_open,
        price_band=restaurant.price_band,
        prep_time=restaurant.prep_time,
        avg_price=round(avg_price, 2) if avg_price is not None else None,
        distance_km=distance_km,
        eta_minutes=eta_minutes,
    )


def list_restaurants(
    db: Session,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    diet: str | None = None,
    veg: bool | None = None,
    min_rating: float | None = None,
    max_price: float | None = None,
    max_eta: int | None = None,
    open_only: bool = False,
    q: str | None = None,
    limit: int = 120,
) -> list[RestaurantOut]:
    """Filter restaurants with computed average dish price and delivery ETA."""
    effective_diet = diet
    if not effective_diet and veg:
        effective_diet = "veg"

    query = db.query(Restaurant)
    if city:
        query = query.filter(func.lower(Restaurant.city) == city.strip().lower())
    if cuisine:
        query = query.filter(func.lower(Restaurant.cuisine).contains(cuisine.strip().lower()))
    if min_rating is not None:
        query = query.filter(Restaurant.rating >= min_rating)
    if open_only:
        query = query.filter(Restaurant.is_open.is_(True))

    restaurants = query.order_by(Restaurant.rating.desc(), Restaurant.id.asc()).all()
    if not restaurants:
        return []

    rest_ids = [r.id for r in restaurants]
    all_dishes = db.query(Dish).filter(Dish.restaurant_id.in_(rest_ids)).all()
    dishes_by_rest: dict[str, list[Dish]] = {}
    for d in all_dishes:
        dishes_by_rest.setdefault(d.restaurant_id, []).append(d)

    q_lower = q.strip().lower() if q and q.strip() else None
    results: list[RestaurantOut] = []

    for r in restaurants:
        r_dishes = dishes_by_rest.get(r.id, [])
        avg_price = (
            sum(d.price for d in r_dishes) / len(r_dishes) if r_dishes else 0.0
        )

        if effective_diet and not any(
            d.is_available and dish_matches_diet(d, effective_diet) for d in r_dishes
        ):
            continue

        if max_price is not None and avg_price > max_price:
            continue

        if q_lower:
            rest_match = (
                q_lower in r.name.lower()
                or q_lower in r.cuisine.lower()
                or q_lower in r.description.lower()
            )
            dish_match = any(
                q_lower in d.name.lower() or q_lower in d.description.lower()
                for d in r_dishes
            )
            if not (rest_match or dish_match):
                continue

        out = restaurant_to_out(r, avg_price=avg_price)
        if max_eta is not None and (out.eta_minutes or 0) > max_eta:
            continue
        results.append(out)
        if len(results) >= limit:
            break

    return results


def get_restaurant_menu(
    db: Session,
    restaurant_id: str,
    *,
    diet: str | None = None,
    max_price: float | None = None,
    spice_level: int | None = None,
    exclude_allergens: list[str] | None = None,
    q: str | None = None,
) -> RestaurantMenuOut:
    """Return restaurant details and filtered menu dishes."""
    restaurant = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if not restaurant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant '{restaurant_id}' not found.",
        )

    all_dishes = (
        db.query(Dish)
        .filter(Dish.restaurant_id == restaurant_id)
        .order_by(Dish.id.asc())
        .all()
    )
    avg_price = sum(d.price for d in all_dishes) / len(all_dishes) if all_dishes else 0.0

    q_lower = q.strip().lower() if q and q.strip() else None
    filtered: list[DishOut] = []
    for d in all_dishes:
        if not d.is_available:
            continue
        if diet and not dish_matches_diet(d, diet):
            continue
        if max_price is not None and d.price > max_price:
            continue
        if spice_level is not None and d.spice_level != spice_level:
            continue
        if exclude_allergens and not dish_excludes_allergens(d, exclude_allergens):
            continue
        if q_lower and q_lower not in d.name.lower() and q_lower not in d.description.lower():
            continue
        filtered.append(DishOut.model_validate(d))

    return RestaurantMenuOut(
        restaurant=restaurant_to_out(restaurant, avg_price=avg_price),
        dishes=filtered,
    )


def _get_or_create_cart(db: Session, user_id: str) -> Cart:
    cart = (
        db.query(Cart)
        .options(
            joinedload(Cart.items).joinedload(CartItem.dish),
            joinedload(Cart.restaurant),
        )
        .filter(Cart.user_id == user_id)
        .first()
    )
    if cart is None:
        cart = Cart(user_id=user_id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


def serialize_cart(
    cart: Cart,
    *,
    replaced_previous_restaurant: bool = False,
    notice: str | None = None,
) -> CartOut:
    """Serialize a Cart ORM object with totals and restaurant metadata."""
    items_out: list[CartItemOut] = []
    subtotal = 0.0
    for item in sorted(cart.items, key=lambda x: x.created_at):
        dish = item.dish
        line_total = round(item.quantity * item.unit_price, 2)
        subtotal += line_total
        items_out.append(
            CartItemOut(
                id=item.id,
                dish_id=item.dish_id,
                dish_name=dish.name if dish else item.dish_id,
                veg_type=dish.veg_type if dish else "veg",
                jain_friendly=dish.jain_friendly if dish else False,
                allergens=list(dish.allergens or []) if dish else [],
                quantity=item.quantity,
                unit_price=item.unit_price,
                line_total=line_total,
            )
        )

    subtotal = round(subtotal, 2)
    delivery_fee = DELIVERY_FEE_RUPEES if items_out else 0.0
    tax = round(subtotal * GST_RATE, 2) if items_out else 0.0
    total_amount = round(subtotal + delivery_fee + tax, 2)

    eta_minutes: int | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None
    if cart.restaurant is not None and items_out:
        restaurant_name = cart.restaurant.name
        restaurant_is_open = cart.restaurant.is_open
        _, eta_minutes = compute_restaurant_eta(cart.restaurant)
        if not restaurant_is_open and not notice:
            notice = f"{restaurant_name} is currently closed and cannot accept orders."

    return CartOut(
        id=cart.id,
        user_id=cart.user_id,
        restaurant_id=cart.restaurant_id if items_out else None,
        restaurant_name=restaurant_name,
        restaurant_is_open=restaurant_is_open,
        items=items_out,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        tax=tax,
        total_amount=total_amount,
        eta_minutes=eta_minutes,
        replaced_previous_restaurant=replaced_previous_restaurant,
        notice=notice,
    )


def get_user_cart(db: Session, user: User) -> CartOut:
    """Return the authenticated user's cart."""
    cart = _get_or_create_cart(db, user.id)
    return serialize_cart(cart)


def add_item_to_cart(
    db: Session,
    user: User,
    *,
    dish_id: str,
    quantity: int = 1,
    replace_cart: bool = True,
) -> CartOut:
    """Add a dish to the user's cart, enforcing the single-restaurant cart rule."""
    dish = db.query(Dish).filter(Dish.id == dish_id).first()
    if not dish:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{dish_id}' not found.",
        )
    if not dish.is_available:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Dish '{dish.name}' is currently unavailable.",
        )

    cart = _get_or_create_cart(db, user.id)
    replaced = False
    notice: str | None = None

    if cart.items and cart.restaurant_id and cart.restaurant_id != dish.restaurant_id:
        prev_name = cart.restaurant.name if cart.restaurant else cart.restaurant_id
        new_rest = db.query(Restaurant).filter(Restaurant.id == dish.restaurant_id).first()
        new_name = new_rest.name if new_rest else dish.restaurant_id
        if not replace_cart:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Cart already contains items from '{prev_name}'. "
                    f"Clear your cart or set replace_cart=true to order from '{new_name}'."
                ),
            )
        for existing in list(cart.items):
            db.delete(existing)
        cart.items.clear()
        cart.restaurant_id = dish.restaurant_id
        replaced = True
        notice = f"Replaced previous cart from {prev_name} with items from {new_name}."
        db.flush()

    if not cart.restaurant_id:
        cart.restaurant_id = dish.restaurant_id

    existing_item = next((item for item in cart.items if item.dish_id == dish.id), None)
    if existing_item:
        existing_item.quantity += quantity
        existing_item.unit_price = dish.price
    else:
        new_item = CartItem(
            cart_id=cart.id,
            dish_id=dish.id,
            quantity=quantity,
            unit_price=dish.price,
        )
        cart.items.append(new_item)

    cart.updated_at = utcnow()
    db.commit()
    db.expire_all()
    refreshed = _get_or_create_cart(db, user.id)
    return serialize_cart(refreshed, replaced_previous_restaurant=replaced, notice=notice)


def update_cart_item(
    db: Session,
    user: User,
    *,
    item_id: str,
    quantity: int,
) -> CartOut:
    """Update quantity of a cart item (or delete if quantity == 0), scoped to user."""
    cart = _get_or_create_cart(db, user.id)
    target = next((item for item in cart.items if item.id == item_id), None)
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Cart item '{item_id}' not found.",
        )

    if quantity <= 0:
        db.delete(target)
        cart.items.remove(target)
        if not cart.items:
            cart.restaurant_id = None
    else:
        target.quantity = quantity

    cart.updated_at = utcnow()
    db.commit()
    db.expire_all()
    refreshed = _get_or_create_cart(db, user.id)
    return serialize_cart(refreshed)


def remove_cart_item(db: Session, user: User, *, item_id: str) -> CartOut:
    """Remove an item from the user's cart."""
    return update_cart_item(db, user, item_id=item_id, quantity=0)


def clear_user_cart(db: Session, user: User) -> CartOut:
    """Remove all items from the user's cart."""
    cart = _get_or_create_cart(db, user.id)
    for item in list(cart.items):
        db.delete(item)
    cart.items.clear()
    cart.restaurant_id = None
    cart.updated_at = utcnow()
    db.commit()
    db.expire_all()
    refreshed = _get_or_create_cart(db, user.id)
    return serialize_cart(refreshed)


def place_order(
    db: Session,
    user: User,
    *,
    delivery_address: str | None = None,
) -> Order:
    """Convert user's current cart into an Order, blocking closed restaurants."""
    cart = _get_or_create_cart(db, user.id)
    if not cart.items or not cart.restaurant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your cart is empty.",
        )

    restaurant = db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first()
    if not restaurant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Restaurant for cart no longer exists.",
        )
    if not restaurant.is_open:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Restaurant '{restaurant.name}' is currently closed and not accepting orders.",
        )

    subtotal = round(sum(item.quantity * item.unit_price for item in cart.items), 2)
    delivery_fee = DELIVERY_FEE_RUPEES
    tax = round(subtotal * GST_RATE, 2)
    total_amount = round(subtotal + delivery_fee + tax, 2)
    _, eta_minutes = compute_restaurant_eta(restaurant)

    snapshot: list[dict] = []
    order_items: list[OrderItem] = []
    for item in cart.items:
        dish_name = item.dish.name if item.dish else item.dish_id
        line_total = round(item.quantity * item.unit_price, 2)
        snapshot.append(
            {
                "dish_id": item.dish_id,
                "dish_name": dish_name,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "line_total": line_total,
            }
        )
        order_items.append(
            OrderItem(
                dish_id=item.dish_id,
                dish_name=dish_name,
                quantity=item.quantity,
                unit_price=item.unit_price,
                line_total=line_total,
            )
        )

    now = utcnow()
    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        delivery_address=(delivery_address or user.address or f"City Center, {user.city}").strip(),
        items_snapshot=snapshot,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        tax=tax,
        total_amount=total_amount,
        eta_minutes=eta_minutes,
        status="PLACED",
        created_at=now,
        updated_at=now,
        items=order_items,
    )
    db.add(order)

    for item in list(cart.items):
        db.delete(item)
    cart.items.clear()
    cart.restaurant_id = None
    cart.updated_at = now

    db.commit()
    db.refresh(order)
    return order


def list_user_orders(db: Session, user: User) -> list[Order]:
    """List orders belonging strictly to the authenticated user, with live status sync."""
    orders = (
        db.query(Order)
        .options(joinedload(Order.items))
        .filter(Order.user_id == user.id)
        .order_by(Order.created_at.desc())
        .all()
    )
    changed = False
    for order in orders:
        if sync_order_status(order):
            changed = True
    if changed:
        db.commit()
    return orders


def get_user_order(db: Session, user: User, order_id: str) -> Order:
    """Fetch a single order belonging strictly to the authenticated user."""
    order = (
        db.query(Order)
        .options(joinedload(Order.items))
        .filter(Order.id == order_id, Order.user_id == user.id)
        .first()
    )
    if not order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order '{order_id}' not found.",
        )
    if sync_order_status(order):
        db.commit()
        db.refresh(order)
    return order


def cancel_user_order(db: Session, user: User, order_id: str) -> Order:
    """Cancel an order if owned by user and in PLACED or ACCEPTED status."""
    order = get_user_order(db, user, order_id)
    if order.status not in CANCELLABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Order cannot be cancelled once status is '{order.status}'.",
        )
    order.status = "CANCELLED"
    order.updated_at = utcnow()
    db.commit()
    db.refresh(order)
    return order
