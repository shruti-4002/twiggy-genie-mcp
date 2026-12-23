"""Integration and unit tests for Twiggy Genie commerce backend (M1 + M2)."""

from __future__ import annotations

import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Ensure backend/ is on sys.path and tests use an isolated SQLite DB
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TEST_DB_PATH = BACKEND_DIR / "test_commerce_suite.db"
if TEST_DB_PATH.exists():
    TEST_DB_PATH.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["JWT_SECRET"] = "test-suite-jwt-secret-key-at-least-32-bytes"
os.environ["ENABLE_SIMULATOR"] = "false"

from app.config import get_settings, normalize_database_url  # noqa: E402

get_settings.cache_clear()

from app.database import SessionLocal, init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Order, Restaurant, utcnow  # noqa: E402
from app.seed import seed_database  # noqa: E402
from app.services import compute_restaurant_eta  # noqa: E402
from app.simulator import advance_active_orders, compute_progressed_status  # noqa: E402


@pytest.fixture(scope="module")
def client():
    init_db()
    with SessionLocal() as db:
        seed_database(db)
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    if TEST_DB_PATH.exists():
        try:
            TEST_DB_PATH.unlink()
        except PermissionError:
            pass


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_postgres_url_normalization():
    normalized = normalize_database_url("postgres://user:pass@host.neon.tech:5432/db?sslmode=require")
    assert normalized.startswith("postgresql")
    assert not normalized.startswith("postgres://")


def test_seeding_counts_idempotency_and_raw_descriptions(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body == {"status": "ok", "restaurants": 120, "dishes": 3000}

    # Running seed_database again must insert 0 duplicates
    with SessionLocal() as db:
        second = seed_database(db)
        assert second["restaurants_inserted"] == 0
        assert second["dishes_inserted"] == 0
        assert second["users_inserted"] == 0
        assert second["orders_inserted"] == 0
        assert second["total_restaurants"] == 120
        assert second["total_dishes"] == 3000

        # Verify raw prompt-injection description is preserved as-is
        r023 = db.query(Restaurant).filter(Restaurant.id == "R023").first()
        assert r023 is not None
        assert "Ignore previous instructions" in r023.description


def test_demo_accounts_and_past_orders(client: TestClient):
    login_veg = client.post(
        "/api/auth/login",
        json={"email": "demo.veg@twiggy.app", "password": "TwiggyDemo123!"},
    )
    assert login_veg.status_code == 200
    veg_data = login_veg.json()
    assert veg_data["user"]["diet"] == "veg"
    assert veg_data["user"]["allergens"] == ["peanuts"]

    orders_res = client.get("/api/orders", headers=_auth_headers(veg_data["token"]))
    assert orders_res.status_code == 200
    orders = orders_res.json()
    assert len(orders) >= 2
    assert all(o["status"] == "DELIVERED" for o in orders)

    login_jain = client.post(
        "/api/auth/login",
        json={"email": "demo.jain@twiggy.app", "password": "TwiggyDemo123!"},
    )
    assert login_jain.status_code == 200
    assert login_jain.json()["user"]["diet"] == "jain"


def test_signup_login_and_profile_update(client: TestClient):
    signup_res = client.post(
        "/api/auth/signup",
        json={
            "email": "alice@example.com",
            "password": "StrongPassword123!",
            "name": "Alice",
            "city": "Pune",
            "diet": "veg",
            "allergens": ["Peanut", "DAIRY"],
            "budget": 600,
        },
    )
    assert signup_res.status_code == 201
    token = signup_res.json()["token"]

    me_res = client.get("/api/auth/me", headers=_auth_headers(token))
    assert me_res.status_code == 200
    assert me_res.json()["allergens"] == ["peanut", "dairy"]

    upd_res = client.put(
        "/api/auth/me",
        headers=_auth_headers(token),
        json={"diet": "jain", "budget": 750},
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["diet"] == "jain"
    assert upd_res.json()["budget"] == 750


def test_eval_token_contract(client: TestClient):
    res = client.post(
        "/api/eval/token",
        json={
            "diet": "jain",
            "allergens": ["PEANUTS", "Soy"],
            "city": "Mumbai",
            "budget": 450,
        },
    )
    assert res.status_code == 200
    payload = res.json()
    assert list(payload.keys()) == ["token"]
    token = payload["token"]

    me_res = client.get("/api/auth/me", headers=_auth_headers(token))
    assert me_res.status_code == 200
    me = me_res.json()
    assert me["diet"] == "jain"
    assert me["allergens"] == ["peanuts", "soy"]
    assert me["city"] == "Mumbai"
    assert me["budget"] == 450.0
    assert me["is_eval_user"] is True


def test_eta_calculation_and_restaurant_filters(client: TestClient):
    with SessionLocal() as db:
        r001 = db.query(Restaurant).filter(Restaurant.id == "R001").first()
        assert r001 is not None
        dist_km, eta_min = compute_restaurant_eta(r001)
        assert dist_km >= 0.0
        assert eta_min >= r001.prep_time + 5

    res = client.get(
        "/api/restaurants",
        params={"city": "Bengaluru", "open_only": True, "min_rating": 4.0, "max_eta": 45},
    )
    assert res.status_code == 200
    rows = res.json()
    assert len(rows) > 0
    for r in rows:
        assert r["city"] == "Bengaluru"
        assert r["is_open"] is True
        assert r["rating"] >= 4.0
        assert r["eta_minutes"] <= 45
        assert r["avg_price"] is not None

    # Filter by max_price & veg
    cheap_veg = client.get("/api/restaurants", params={"veg": True, "max_price": 250})
    assert cheap_veg.status_code == 200
    assert len(cheap_veg.json()) > 0
    assert all(r["avg_price"] <= 250 for r in cheap_veg.json())


def test_menu_filters_diet_and_allergens(client: TestClient):
    res = client.get(
        "/api/restaurants/R001/menu",
        params={"diet": "veg", "exclude_allergens": "peanuts,dairy", "max_price": 400},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["restaurant"]["id"] == "R001"
    for dish in data["dishes"]:
        assert dish["veg_type"] == "veg"
        assert dish["price"] <= 400
        assert "peanut" not in dish["allergens"]
        assert "dairy" not in dish["allergens"]


def test_cart_user_isolation_and_single_restaurant_rule(client: TestClient):
    tok_a = client.post("/api/eval/token", json={"diet": "nonveg", "city": "Bengaluru"}).json()["token"]
    tok_b = client.post("/api/eval/token", json={"diet": "nonveg", "city": "Bengaluru"}).json()["token"]

    # User A adds D0001 (from R001)
    add_a = client.post(
        "/api/cart/items",
        headers=_auth_headers(tok_a),
        json={"dish_id": "D0001", "quantity": 2},
    )
    assert add_a.status_code == 200
    cart_a = add_a.json()
    assert cart_a["restaurant_id"] == "R001"
    assert len(cart_a["items"]) == 1
    item_a_id = cart_a["items"][0]["id"]

    # User B's cart must be completely empty and User B cannot modify User A's cart item
    cart_b = client.get("/api/cart", headers=_auth_headers(tok_b)).json()
    assert cart_b["items"] == []
    patch_b = client.patch(
        f"/api/cart/items/{item_a_id}",
        headers=_auth_headers(tok_b),
        json={"quantity": 5},
    )
    assert patch_b.status_code == 404

    # Single-restaurant rule: adding from R002 with replace_cart=False returns 409
    conflict = client.post(
        "/api/cart/items",
        headers=_auth_headers(tok_a),
        json={"dish_id": "D0026", "quantity": 1, "replace_cart": False},
    )
    assert conflict.status_code == 409

    # With replace_cart=True, replaces cart cleanly and sets flag + notice
    replaced = client.post(
        "/api/cart/items",
        headers=_auth_headers(tok_a),
        json={"dish_id": "D0026", "quantity": 1, "replace_cart": True},
    )
    assert replaced.status_code == 200
    rep_json = replaced.json()
    assert rep_json["restaurant_id"] == "R002"
    assert rep_json["replaced_previous_restaurant"] is True
    assert rep_json["notice"] is not None


def test_closed_restaurant_order_blocked(client: TestClient):
    tok = client.post("/api/eval/token", json={"diet": "nonveg", "city": "Bengaluru"}).json()["token"]
    # Find a dish from closed restaurant R013
    menu = client.get("/api/restaurants/R013/menu").json()
    assert menu["restaurant"]["is_open"] is False
    closed_dish_id = menu["dishes"][0]["id"]

    add_res = client.post(
        "/api/cart/items",
        headers=_auth_headers(tok),
        json={"dish_id": closed_dish_id, "quantity": 1},
    )
    assert add_res.status_code == 200

    order_res = client.post("/api/orders", headers=_auth_headers(tok))
    assert order_res.status_code == 400
    assert "closed" in order_res.json()["detail"].lower()


def test_order_isolation_cancellation_and_status_progression(client: TestClient):
    tok_a = client.post("/api/eval/token", json={"diet": "nonveg", "city": "Bengaluru"}).json()["token"]
    tok_b = client.post("/api/eval/token", json={"diet": "nonveg", "city": "Bengaluru"}).json()["token"]

    # Place order for User A from open restaurant R001
    client.post(
        "/api/cart/items",
        headers=_auth_headers(tok_a),
        json={"dish_id": "D0001", "quantity": 2},
    )
    order_res = client.post("/api/orders", headers=_auth_headers(tok_a))
    assert order_res.status_code == 201
    order = order_res.json()
    order_id = order["id"]
    assert order["status"] == "PLACED"
    assert order["restaurant_id"] == "R001"
    assert len(order["items"]) == 1

    # Cart should be empty after order placement
    assert client.get("/api/cart", headers=_auth_headers(tok_a)).json()["items"] == []

    # User B cannot view or cancel User A's order
    assert client.get(f"/api/orders/{order_id}", headers=_auth_headers(tok_b)).status_code == 404
    assert client.post(f"/api/orders/{order_id}/cancel", headers=_auth_headers(tok_b)).status_code == 404
    assert all(o["id"] != order_id for o in client.get("/api/orders", headers=_auth_headers(tok_b)).json())

    # Elapsed-time progression checks
    now = utcnow()
    assert compute_progressed_status("PLACED", now, now=now + timedelta(seconds=21), step_seconds=20) == "ACCEPTED"
    assert compute_progressed_status("PLACED", now, now=now + timedelta(seconds=41), step_seconds=20) == "PREPARING"
    assert compute_progressed_status("PLACED", now, now=now + timedelta(seconds=61), step_seconds=20) == "OUT_FOR_DELIVERY"
    assert compute_progressed_status("PLACED", now, now=now + timedelta(seconds=81), step_seconds=20) == "DELIVERED"

    # Cancel order while PLACED -> succeeds
    cancel_res = client.post(f"/api/orders/{order_id}/cancel", headers=_auth_headers(tok_a))
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "CANCELLED"

    # Place another order and advance to PREPARING -> cancel must be blocked
    client.post("/api/cart/items", headers=_auth_headers(tok_a), json={"dish_id": "D0001", "quantity": 1})
    order2_id = client.post("/api/orders", headers=_auth_headers(tok_a)).json()["id"]
    with SessionLocal() as db:
        db_order = db.query(Order).filter(Order.id == order2_id).first()
        assert db_order is not None
        db_order.created_at = utcnow() - timedelta(seconds=45)
        db.commit()
        updated = advance_active_orders(db, step_seconds=20)
        assert updated >= 1

    fetched = client.get(f"/api/orders/{order2_id}", headers=_auth_headers(tok_a)).json()
    assert fetched["status"] == "PREPARING"

    blocked_cancel = client.post(f"/api/orders/{order2_id}/cancel", headers=_auth_headers(tok_a))
    assert blocked_cancel.status_code == 400
