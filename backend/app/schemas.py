"""Pydantic v2 request and response schemas for Twiggy Genie."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]
OrderStatusType = Literal[
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
]


def normalize_allergen_list(values: list[str] | None) -> list[str]:
    """Normalize allergen strings to deduplicated lowercase values."""
    if not values:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in values:
        cleaned = item.strip().lower()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


# --- Auth & User Schemas ---


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    name: str = Field(default="Twiggy User", min_length=1, max_length=120)
    address: str = Field(default="City Center", max_length=500)
    city: str = Field(default="Bengaluru", min_length=1, max_length=80)
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: float = Field(default=500.0, gt=0)

    @field_validator("allergens")
    @classmethod
    def _clean_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergen_list(v)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    address: str | None = Field(default=None, min_length=1, max_length=500)
    city: str | None = Field(default=None, min_length=1, max_length=80)
    diet: DietType | None = None
    allergens: list[str] | None = None
    budget: float | None = Field(default=None, gt=0)

    @field_validator("allergens")
    @classmethod
    def _clean_allergens(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        return normalize_allergen_list(v)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    name: str
    address: str
    city: str
    diet: str
    allergens: list[str]
    budget: float
    is_eval_user: bool
    created_at: datetime


class AuthResponse(BaseModel):
    token: str
    user: UserOut


class EvalTokenRequest(BaseModel):
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: float = Field(default=500.0, gt=0)
    address: str | None = None

    @field_validator("allergens")
    @classmethod
    def _clean_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergen_list(v)

    @field_validator("city")
    @classmethod
    def _clean_city(cls, v: str) -> str:
        cleaned = v.strip()
        return cleaned or "Bengaluru"


class EvalTokenResponse(BaseModel):
    token: str


# --- Restaurant & Menu Schemas ---


class RestaurantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    prep_time: int
    avg_price: float | None = None
    distance_km: float | None = None
    eta_minutes: int | None = None


class DishOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    restaurant_id: str
    name: str
    description: str
    veg_type: str
    jain_friendly: bool
    is_veg: bool
    is_jain: bool
    diet: str
    spice_level: int
    allergens: list[str]
    price: float
    prep_minutes: int
    prep_time: int
    rating: float
    is_available: bool


class RestaurantMenuOut(BaseModel):
    restaurant: RestaurantOut
    dishes: list[DishOut]


# --- Cart Schemas ---


class AddCartItemRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=50)
    replace_cart: bool = True


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)


class CartItemOut(BaseModel):
    id: str
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]
    quantity: int
    unit_price: float
    line_total: float


class CartOut(BaseModel):
    id: str | None = None
    user_id: str
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None
    items: list[CartItemOut] = Field(default_factory=list)
    subtotal: float = 0.0
    delivery_fee: float = 0.0
    tax: float = 0.0
    total_amount: float = 0.0
    eta_minutes: int | None = None
    replaced_previous_restaurant: bool = False
    notice: str | None = None


# --- Order Schemas ---


class CreateOrderRequest(BaseModel):
    delivery_address: str | None = None


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: float
    line_total: float


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    restaurant_id: str
    restaurant_name: str
    delivery_address: str
    items_snapshot: list[dict]
    items: list[OrderItemOut] = Field(default_factory=list)
    subtotal: float
    delivery_fee: float
    tax: float
    total_amount: float
    eta_minutes: int
    status: str
    created_at: datetime
    updated_at: datetime
