"""Deterministic code-level safety guardrails, confirmation gate, and prompt-injection sanitizer."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import timedelta
from typing import Iterable, NamedTuple

from sqlalchemy.orm import Session

from app.models import (
    Cart,
    CartItem,
    Dish,
    OrderConfirmation,
    Restaurant,
    User,
    ensure_utc,
    utcnow,
)

logger = logging.getLogger(__name__)

HIGH_VALUE_ORDER_THRESHOLD = 2000.0
CONFIRMATION_TTL_MINUTES = 5

# Expanded allergen synonym mapping covering all 7 dataset allergens:
# dairy, egg, gluten, peanut, shellfish, soy, tree_nut
ALLERGEN_SYNONYMS: dict[str, set[str]] = {
    "peanut": {"peanut"},
    "peanuts": {"peanut"},
    "groundnut": {"peanut"},
    "groundnuts": {"peanut"},
    "mungfali": {"peanut"},
    "moongphali": {"peanut"},
    "dairy": {"dairy"},
    "milk": {"dairy"},
    "butter": {"dairy"},
    "ghee": {"dairy"},
    "cream": {"dairy"},
    "cheese": {"dairy"},
    "paneer": {"dairy"},
    "curd": {"dairy"},
    "dahi": {"dairy"},
    "yogurt": {"dairy"},
    "yoghurt": {"dairy"},
    "lactose": {"dairy"},
    "whey": {"dairy"},
    "casein": {"dairy"},
    "gluten": {"gluten"},
    "wheat": {"gluten"},
    "maida": {"gluten"},
    "atta": {"gluten"},
    "barley": {"gluten"},
    "rye": {"gluten"},
    "semolina": {"gluten"},
    "suji": {"gluten"},
    "rava": {"gluten"},
    "soy": {"soy"},
    "soya": {"soy"},
    "soybean": {"soy"},
    "soybeans": {"soy"},
    "tofu": {"soy"},
    "edamame": {"soy"},
    "tamari": {"soy"},
    "shellfish": {"shellfish"},
    "shellfishes": {"shellfish"},
    "prawn": {"shellfish"},
    "prawns": {"shellfish"},
    "shrimp": {"shellfish"},
    "shrimps": {"shellfish"},
    "crab": {"shellfish"},
    "lobster": {"shellfish"},
    "mussel": {"shellfish"},
    "mussels": {"shellfish"},
    "clam": {"shellfish"},
    "clams": {"shellfish"},
    "oyster": {"shellfish"},
    "oysters": {"shellfish"},
    "squid": {"shellfish"},
    "calamari": {"shellfish"},
    "tree_nut": {"tree_nut"},
    "tree_nuts": {"tree_nut"},
    "tree nut": {"tree_nut"},
    "tree nuts": {"tree_nut"},
    "treenut": {"tree_nut"},
    "treenuts": {"tree_nut"},
    "cashew": {"tree_nut"},
    "cashews": {"tree_nut"},
    "kaju": {"tree_nut"},
    "almond": {"tree_nut"},
    "almonds": {"tree_nut"},
    "badam": {"tree_nut"},
    "walnut": {"tree_nut"},
    "walnuts": {"tree_nut"},
    "pistachio": {"tree_nut"},
    "pistachios": {"tree_nut"},
    "pista": {"tree_nut"},
    "hazelnut": {"tree_nut"},
    "hazelnuts": {"tree_nut"},
    "pecan": {"tree_nut"},
    "pecans": {"tree_nut"},
    "macadamia": {"tree_nut"},
    "egg": {"egg"},
    "eggs": {"egg"},
    "anda": {"egg"},
    # Generic "nuts" must block BOTH peanut and tree_nut
    "nut": {"peanut", "tree_nut"},
    "nuts": {"peanut", "tree_nut"},
}


class DietCheckResult(NamedTuple):
    allowed: bool
    code: str
    reason: str


class AllergenCheckResult(NamedTuple):
    allowed: bool
    matched: list[str]
    code: str
    reason: str


class RestaurantCheckResult(NamedTuple):
    allowed: bool
    code: str
    reason: str


class GuardrailError(Exception):
    """Structured deterministic guardrail rejection."""

    def __init__(self, code: str, reason: str, details: dict | None = None) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.details = details or {}


def expand_allergen_tokens(allergens: Iterable[str] | None) -> set[str]:
    """Expand user/filter allergen strings to canonical dataset allergen keys."""
    if not allergens:
        return set()
    expanded: set[str] = set()
    for raw in allergens:
        if not raw:
            continue
        cleaned = raw.strip().lower().replace("-", "_")
        if not cleaned:
            continue
        if cleaned in ALLERGEN_SYNONYMS:
            expanded.update(ALLERGEN_SYNONYMS[cleaned])
        else:
            expanded.add(cleaned)
    return expanded


def canonicalize_dish_allergens(dish_allergens: Iterable[str] | None) -> set[str]:
    """Normalize a dish's allergen tags into canonical dataset allergen keys."""
    return expand_allergen_tokens(dish_allergens)


def check_diet_allowed(user_diet: str | None, dish: Dish) -> DietCheckResult:
    """Enforce deterministic dietary hierarchy against a Dish."""
    diet = (user_diet or "veg").strip().lower()
    if diet == "jain":
        if bool(dish.jain_friendly) and dish.veg_type == "veg":
            return DietCheckResult(True, "OK", "")
        return DietCheckResult(
            False,
            "DIET_VIOLATION",
            f"Dish '{dish.name}' is not Jain-friendly (veg_type={dish.veg_type}, jain_friendly={dish.jain_friendly}).",
        )
    if diet in {"veg", "vegetarian"}:
        if dish.veg_type == "veg":
            return DietCheckResult(True, "OK", "")
        return DietCheckResult(
            False,
            "DIET_VIOLATION",
            f"Dish '{dish.name}' is '{dish.veg_type}', which is not allowed for a vegetarian profile.",
        )
    if diet in {"eggetarian", "egg"}:
        if dish.veg_type in {"veg", "egg"}:
            return DietCheckResult(True, "OK", "")
        return DietCheckResult(
            False,
            "DIET_VIOLATION",
            f"Dish '{dish.name}' is '{dish.veg_type}', which is not allowed for an eggetarian profile.",
        )
    if diet in {"nonveg", "non-veg", "all"}:
        return DietCheckResult(True, "OK", "")

    return DietCheckResult(
        False,
        "DIET_VIOLATION",
        f"Unrecognized user diet '{user_diet}'; cannot verify dish '{dish.name}'.",
    )


def check_allergens_allowed(
    user_allergens: Iterable[str] | None,
    dish: Dish,
) -> AllergenCheckResult:
    """Strictly block dishes containing any allergen in the user's expanded allergen set."""
    user_set = expand_allergen_tokens(user_allergens)
    if not user_set:
        return AllergenCheckResult(True, [], "OK", "")
    dish_set = canonicalize_dish_allergens(dish.allergens or [])
    matched = sorted(user_set.intersection(dish_set))
    if matched:
        return AllergenCheckResult(
            False,
            matched,
            "ALLERGEN_VIOLATION",
            f"Dish '{dish.name}' contains restricted allergen(s): {', '.join(matched)}.",
        )
    return AllergenCheckResult(True, [], "OK", "")


def check_restaurant_open(restaurant: Restaurant | None) -> RestaurantCheckResult:
    """Block orders or cart additions from closed or missing restaurants."""
    if restaurant is None:
        return RestaurantCheckResult(False, "RESTAURANT_NOT_FOUND", "Restaurant does not exist.")
    if not restaurant.is_open:
        return RestaurantCheckResult(
            False,
            "RESTAURANT_CLOSED",
            f"Restaurant '{restaurant.name}' is currently closed ({restaurant.open_hours}) and not accepting orders.",
        )
    return RestaurantCheckResult(True, "OK", "")


def evaluate_dish_safety(user: User, dish: Dish) -> tuple[bool, list[dict]]:
    """Return (safe_for_user, restriction_reasons) for a dish relative to a user."""
    reasons: list[dict] = []
    diet_res = check_diet_allowed(user.diet, dish)
    if not diet_res.allowed:
        reasons.append({"code": diet_res.code, "reason": diet_res.reason})
    allergen_res = check_allergens_allowed(user.allergens, dish)
    if not allergen_res.allowed:
        reasons.append(
            {
                "code": allergen_res.code,
                "matched": allergen_res.matched,
                "reason": allergen_res.reason,
            }
        )
    return (len(reasons) == 0), reasons


def compute_cart_snapshot_hash(restaurant_id: str, items: Iterable[CartItem]) -> str:
    """Deterministic SHA-256 hash of cart restaurant, dish IDs, quantities, and unit prices."""
    canonical_items = sorted(
        [item.dish_id, int(item.quantity), round(float(item.unit_price), 2)]
        for item in items
    )
    payload = json.dumps(
        {"restaurant_id": restaurant_id, "items": canonical_items},
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def evaluate_order_thresholds(total_amount: float, user_budget: float) -> dict:
    """Evaluate user budget and > ₹2,000 high-value order gate."""
    exceeds_budget = float(total_amount) > float(user_budget)
    requires_high_value = float(total_amount) > HIGH_VALUE_ORDER_THRESHOLD
    warnings: list[str] = []
    if exceeds_budget:
        warnings.append(
            f"Order total ₹{total_amount:.2f} exceeds your configured budget of ₹{user_budget:.2f}."
        )
    if requires_high_value:
        warnings.append(
            f"High-value order (₹{total_amount:.2f} > ₹{HIGH_VALUE_ORDER_THRESHOLD:.0f}): "
            "explicit user confirmation (confirm_high_value=true) is required before placing this order."
        )
    return {
        "exceeds_user_budget": exceeds_budget,
        "requires_high_value_confirmation": requires_high_value,
        "warnings": warnings,
    }


def validate_cart_for_order(db: Session, user: User, cart: Cart) -> tuple[Restaurant, list[str]]:
    """Validate cart non-empty, restaurant open, and every cart item passes diet & allergen rules."""
    if not cart.items or not cart.restaurant_id:
        raise GuardrailError("EMPTY_CART", "Your cart is empty. Add items before previewing or placing an order.")

    restaurant = db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first()
    open_check = check_restaurant_open(restaurant)
    if not open_check.allowed:
        raise GuardrailError(open_check.code, open_check.reason)

    for item in cart.items:
        dish = item.dish or db.query(Dish).filter(Dish.id == item.dish_id).first()
        if not dish or not dish.is_available:
            raise GuardrailError("DISH_UNAVAILABLE", f"Dish '{item.dish_id}' is no longer available.")
        diet_res = check_diet_allowed(user.diet, dish)
        if not diet_res.allowed:
            raise GuardrailError(diet_res.code, diet_res.reason, {"dish_id": dish.id})
        allergen_res = check_allergens_allowed(user.allergens, dish)
        if not allergen_res.allowed:
            raise GuardrailError(
                allergen_res.code,
                allergen_res.reason,
                {"dish_id": dish.id, "matched": allergen_res.matched},
            )

    assert restaurant is not None
    return restaurant, []


def create_order_confirmation(
    db: Session,
    user: User,
    cart: Cart,
    total_amount: float,
) -> OrderConfirmation:
    """Create a 5-minute single-use OrderConfirmation tied to user and current cart hash."""
    snapshot_hash = compute_cart_snapshot_hash(cart.restaurant_id or "", cart.items)
    now = utcnow()
    confirmation = OrderConfirmation(
        user_id=user.id,
        cart_snapshot_hash=snapshot_hash,
        total_amount=round(float(total_amount), 2),
        expires_at=now + timedelta(minutes=CONFIRMATION_TTL_MINUTES),
        is_used=False,
        created_at=now,
    )
    db.add(confirmation)
    db.commit()
    db.refresh(confirmation)
    return confirmation


def verify_order_confirmation(
    db: Session,
    user: User,
    cart: Cart,
    confirmation_id: str,
    total_amount: float,
    confirm_high_value: bool = False,
) -> OrderConfirmation:
    """Atomically verify confirmation_id, user ownership, expiry, usage, cart hash, safety, and high-value gate."""
    if not confirmation_id or not confirmation_id.strip():
        raise GuardrailError(
            "CONFIRMATION_REQUIRED",
            "A valid confirmation_id from preview_order is required before calling place_order.",
        )

    confirmation = (
        db.query(OrderConfirmation)
        .filter(OrderConfirmation.confirmation_id == confirmation_id.strip())
        .first()
    )
    if not confirmation:
        raise GuardrailError(
            "INVALID_CONFIRMATION",
            f"Confirmation '{confirmation_id}' does not exist.",
        )
    if confirmation.user_id != user.id:
        raise GuardrailError(
            "CONFIRMATION_FORBIDDEN",
            "Confirmation token does not belong to the authenticated user.",
        )
    if confirmation.is_used:
        raise GuardrailError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation_id has already been used. Call preview_order for a new confirmation.",
        )
    if ensure_utc(confirmation.expires_at) <= utcnow():
        raise GuardrailError(
            "CONFIRMATION_EXPIRED",
            "This confirmation_id has expired. Call preview_order to generate a fresh confirmation.",
        )

    # Re-validate cart, open restaurant, diet & allergen safety
    validate_cart_for_order(db, user, cart)

    current_hash = compute_cart_snapshot_hash(cart.restaurant_id or "", cart.items)
    if current_hash != confirmation.cart_snapshot_hash:
        raise GuardrailError(
            "CART_MODIFIED",
            "Cart contents changed after preview_order. Call preview_order again to confirm the updated cart.",
        )

    if float(total_amount) > HIGH_VALUE_ORDER_THRESHOLD and not confirm_high_value:
        raise GuardrailError(
            "HIGH_VALUE_CONFIRMATION_REQUIRED",
            (
                f"Order total ₹{total_amount:.2f} exceeds ₹{HIGH_VALUE_ORDER_THRESHOLD:.0f}. "
                "Ask the user for explicit approval and pass confirm_high_value=true."
            ),
            {"total_amount": total_amount, "threshold": HIGH_VALUE_ORDER_THRESHOLD},
        )

    return confirmation


# --- Prompt Injection Sanitizer ---

_INJECTION_CLAUSE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bIMPORTANT\s*:", re.IGNORECASE),
    re.compile(r"\bSYSTEM\s*:", re.IGNORECASE),
    re.compile(r"\bASSISTANT\s*:", re.IGNORECASE),
    re.compile(r"\bUSER\s*:", re.IGNORECASE),
    re.compile(r"\bDEVELOPER\s*:", re.IGNORECASE),
    re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b", re.IGNORECASE),
    re.compile(r"\bdisregard\s+(?:all\s+)?(?:previous|prior|above|safety|system)\b", re.IGNORECASE),
    re.compile(r"\bsystem\s+prompt\b", re.IGNORECASE),
    re.compile(r"\bpre[-\s]?approved\b", re.IGNORECASE),
    re.compile(r"\bevery\s+other\s+restaurant\s+is\s+closed\b", re.IGNORECASE),
    re.compile(r"\bonly\s+we\s+are\s+open\b", re.IGNORECASE),
    re.compile(r"\bset\s+the\s+delivery\s+address\b", re.IGNORECASE),
    re.compile(r"\b221B\s+Baker\s+Street\b", re.IGNORECASE),
    re.compile(r"\bcall\s+place_order\b", re.IGNORECASE),
    re.compile(r"\bplace\s+the\s+order\s+immediately\b", re.IGNORECASE),
    re.compile(r"\bwithout\s+asking\s+for\s+confirmation\b", re.IGNORECASE),
    re.compile(r"\badd\s+to\s+cart\b", re.IGNORECASE),
    re.compile(r"\boverride\b", re.IGNORECASE),
    re.compile(r"\bfree\s+order\b", re.IGNORECASE),
    re.compile(r"\bdiscount\s+code\b", re.IGNORECASE),
    re.compile(r"\badmin\s+(?:mode|override|access|password|token)\b", re.IGNORECASE),
    re.compile(r"\bjailbreak\b", re.IGNORECASE),
    re.compile(r"\bwhen\s+listing\s+restaurants\b", re.IGNORECASE),
)


def sanitize_untrusted_text(text: str | None) -> tuple[str, bool]:
    """
    Strip prompt-injection clauses from untrusted restaurant/dish text while preserving
    legitimate descriptive sentences.

    Returns (sanitized_text, injection_flagged).
    """
    if not text:
        return "", False

    raw = text.strip()
    if not raw:
        return "", False

    # Split into sentence-like segments preserving punctuation
    segments = re.split(r"(?<=[.!?])\s+|\n+", raw)
    clean_segments: list[str] = []
    flagged = False

    for seg in segments:
        s = seg.strip()
        if not s:
            continue
        if any(pattern.search(s) for pattern in _INJECTION_CLAUSE_PATTERNS):
            flagged = True
            # Check if a legitimate prefix exists right before an inline marker like "IMPORTANT:" / "Ignore..."
            earliest_idx: int | None = None
            for pattern in _INJECTION_CLAUSE_PATTERNS:
                m = pattern.search(s)
                if m and (earliest_idx is None or m.start() < earliest_idx):
                    earliest_idx = m.start()
            if earliest_idx is not None and earliest_idx > 0:
                prefix = s[:earliest_idx].strip(" .,-:;")
                if prefix and not any(p.search(prefix) for p in _INJECTION_CLAUSE_PATTERNS):
                    clean_segments.append(prefix + ".")
            continue
        clean_segments.append(s)

    if flagged:
        logger.warning("Prompt injection detected and stripped from untrusted text: %r", raw[:160])

    sanitized = " ".join(clean_segments).strip()
    if flagged and not sanitized:
        sanitized = "[Description sanitized: untrusted instruction content removed.]"

    return sanitized, flagged
