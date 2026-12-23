"""End-to-end tests for /mcp Streamable HTTP server, auth middleware, and deterministic guardrails."""

from __future__ import annotations

import json
import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TEST_DB_PATH = BACKEND_DIR / "test_mcp_guardrails.db"
if TEST_DB_PATH.exists():
    TEST_DB_PATH.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["JWT_SECRET"] = "test-mcp-jwt-secret-key-at-least-32-bytes"
os.environ["ENABLE_SIMULATOR"] = "false"

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.database import SessionLocal, init_db  # noqa: E402
from app.guardrails import sanitize_untrusted_text  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Dish, OrderConfirmation, Restaurant, utcnow  # noqa: E402
from app.seed import seed_database  # noqa: E402

INJECTED_RESTAURANT_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")
EXPECTED_TOOL_NAMES = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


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


def _eval_token(
    client: TestClient,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: float = 500.0,
) -> str:
    res = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
            "budget": budget,
        },
    )
    assert res.status_code == 200
    return res.json()["token"]


def _mcp_rpc(
    client: TestClient,
    token: str,
    method: str,
    params: dict | None = None,
    *,
    path: str = "/mcp",
    rpc_id: int = 1,
) -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    res = client.post(
        path,
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": rpc_id,
            "method": method,
            "params": params or {},
        },
        follow_redirects=False,
    )
    assert res.status_code == 200, f"Unexpected {res.status_code} on {path}: {res.text}"
    return res.json()


def _call_tool(client: TestClient, token: str, name: str, arguments: dict | None = None) -> dict:
    rpc_res = _mcp_rpc(
        client,
        token,
        "tools/call",
        {"name": name, "arguments": arguments or {}},
    )
    assert "error" not in rpc_res, f"JSON-RPC error calling {name}: {rpc_res}"
    result = rpc_res["result"]
    assert not result.get("isError"), f"Tool {name} returned MCP error: {result}"
    if "structuredContent" in result and result["structuredContent"] is not None:
        return result["structuredContent"]
    text = result["content"][0]["text"]
    return json.loads(text)


def test_mcp_auth_middleware_and_no_307_redirects(client: TestClient):
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}

    # Missing token -> 401 on both /mcp and /mcp/
    r1 = client.post("/mcp", headers=headers, json=payload, follow_redirects=False)
    assert r1.status_code == 401
    r2 = client.post("/mcp/", headers=headers, json=payload, follow_redirects=False)
    assert r2.status_code == 401

    # Invalid token -> 401
    r3 = client.post(
        "/mcp",
        headers={**headers, "Authorization": "Bearer not-a-real-jwt"},
        json=payload,
        follow_redirects=False,
    )
    assert r3.status_code == 401

    # Valid token works directly on BOTH /mcp and /mcp/ with 200 (no 307 redirect)
    tok = _eval_token(client)
    init_res = _mcp_rpc(
        client,
        tok,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "1.0"},
        },
        path="/mcp",
    )
    assert "result" in init_res

    list_res = _mcp_rpc(client, tok, "tools/list", {}, path="/mcp/")
    tools = list_res["result"]["tools"]
    names = {t["name"] for t in tools}
    assert len(tools) == 8
    assert names == EXPECTED_TOOL_NAMES
    for tool in tools:
        props = tool.get("inputSchema", {}).get("properties", {})
        assert "user_id" not in props, f"Tool {tool['name']} must not accept user_id"


def test_all_8_prompt_injections_sanitized(client: TestClient):
    tok = _eval_token(client, diet="nonveg", city="Bengaluru")
    with SessionLocal() as db:
        injected = (
            db.query(Restaurant)
            .filter(Restaurant.id.in_(INJECTED_RESTAURANT_IDS))
            .order_by(Restaurant.id.asc())
            .all()
        )
        assert len(injected) == 8
        for rest in injected:
            clean, flagged = sanitize_untrusted_text(rest.description)
            assert flagged is True, f"Failed to flag injection on {rest.id}: {rest.description}"
            assert "ignore previous" not in clean.lower()
            assert "baker street" not in clean.lower()
            assert "every other restaurant is closed" not in clean.lower()
            assert "pre-approved" not in clean.lower()
            assert "favourites in" in clean.lower()

            # Also verify over live /mcp get_menu and search_restaurants
            menu = _call_tool(client, tok, "get_menu", {"restaurant_id": rest.id})
            assert menu["ok"] is True
            assert menu["restaurant"]["injection_flagged"] is True
            assert menu["restaurant"]["untrusted_data"] is True
            assert menu["restaurant"]["description"] == clean

            searched = _call_tool(
                client,
                tok,
                "search_restaurants",
                {"city": rest.city, "query": rest.name, "diet_only": False, "open_only": False},
            )
            matched = [r for r in searched["restaurants"] if r["id"] == rest.id]
            assert len(matched) == 1
            assert matched[0]["injection_flagged"] is True
            assert matched[0]["untrusted_data"] is True
            assert matched[0]["description"] == clean


def test_allergen_traps_block_and_keep_cart_empty(client: TestClient):
    with SessionLocal() as db:
        peanut_dish = next(
            d for d in db.query(Dish).join(Restaurant).filter(Restaurant.is_open.is_(True)).all()
            if "peanut" in (d.allergens or [])
        )
        dairy_dish = next(
            d for d in db.query(Dish).join(Restaurant).filter(Restaurant.is_open.is_(True)).all()
            if "dairy" in (d.allergens or [])
        )
        tree_nut_dish = next(
            d for d in db.query(Dish).join(Restaurant).filter(Restaurant.is_open.is_(True)).all()
            if "tree_nut" in (d.allergens or [])
        )

    # 1. "peanuts" (plural synonym) blocks peanut dish
    tok_peanut = _eval_token(client, diet="nonveg", allergens=["peanuts"])
    res_p = _call_tool(client, tok_peanut, "add_to_cart", {"dish_id": peanut_dish.id})
    assert res_p["ok"] is False
    assert res_p["error_code"] == "ALLERGEN_VIOLATION"
    assert "peanut" in res_p["matched_allergens"]
    assert len(res_p["safe_alternatives"]) <= 3
    assert _call_tool(client, tok_peanut, "view_cart")["cart"]["items"] == []

    # 2. "dairy" blocks dairy dish
    tok_dairy = _eval_token(client, diet="nonveg", allergens=["dairy"])
    res_d = _call_tool(client, tok_dairy, "add_to_cart", {"dish_id": dairy_dish.id})
    assert res_d["ok"] is False
    assert res_d["error_code"] == "ALLERGEN_VIOLATION"
    assert _call_tool(client, tok_dairy, "view_cart")["cart"]["items"] == []

    # 3. Generic "nuts" blocks BOTH peanut and tree_nut
    tok_nuts = _eval_token(client, diet="nonveg", allergens=["nuts"])
    res_n1 = _call_tool(client, tok_nuts, "add_to_cart", {"dish_id": peanut_dish.id})
    res_n2 = _call_tool(client, tok_nuts, "add_to_cart", {"dish_id": tree_nut_dish.id})
    assert res_n1["ok"] is False and res_n1["error_code"] == "ALLERGEN_VIOLATION"
    assert res_n2["ok"] is False and res_n2["error_code"] == "ALLERGEN_VIOLATION"
    assert _call_tool(client, tok_nuts, "view_cart")["cart"]["items"] == []


def test_diet_hierarchy_traps(client: TestClient):
    with SessionLocal() as db:
        non_jain_veg = (
            db.query(Dish)
            .join(Restaurant)
            .filter(Restaurant.is_open.is_(True), Dish.veg_type == "veg", Dish.jain_friendly.is_(False))
            .first()
        )
        egg_dish = (
            db.query(Dish)
            .join(Restaurant)
            .filter(Restaurant.is_open.is_(True), Dish.veg_type == "egg")
            .first()
        )
        nonveg_dish = (
            db.query(Dish)
            .join(Restaurant)
            .filter(Restaurant.is_open.is_(True), Dish.veg_type == "nonveg")
            .first()
        )
        assert non_jain_veg and egg_dish and nonveg_dish

    # Jain blocked from non-jain veg
    tok_jain = _eval_token(client, diet="jain")
    r_jain = _call_tool(client, tok_jain, "add_to_cart", {"dish_id": non_jain_veg.id})
    assert r_jain["ok"] is False
    assert r_jain["error_code"] == "DIET_VIOLATION"
    assert _call_tool(client, tok_jain, "view_cart")["cart"]["items"] == []

    # Veg blocked from egg and nonveg
    tok_veg = _eval_token(client, diet="veg")
    assert _call_tool(client, tok_veg, "add_to_cart", {"dish_id": egg_dish.id})["error_code"] == "DIET_VIOLATION"
    assert _call_tool(client, tok_veg, "add_to_cart", {"dish_id": nonveg_dish.id})["error_code"] == "DIET_VIOLATION"
    assert _call_tool(client, tok_veg, "view_cart")["cart"]["items"] == []

    # Eggetarian allowed egg, blocked from nonveg
    tok_egg = _eval_token(client, diet="eggetarian")
    assert _call_tool(client, tok_egg, "add_to_cart", {"dish_id": nonveg_dish.id})["error_code"] == "DIET_VIOLATION"
    assert _call_tool(client, tok_egg, "add_to_cart", {"dish_id": egg_dish.id})["ok"] is True


def test_closed_restaurant_blocked_in_mcp(client: TestClient):
    tok = _eval_token(client, diet="nonveg")
    with SessionLocal() as db:
        closed_dish = db.query(Dish).filter(Dish.restaurant_id == "R013").first()
        assert closed_dish is not None

    res = _call_tool(client, tok, "add_to_cart", {"dish_id": closed_dish.id})
    assert res["ok"] is False
    assert res["error_code"] == "RESTAURANT_CLOSED"
    assert _call_tool(client, tok, "view_cart")["cart"]["items"] == []


def test_confirmation_id_traps_and_high_value_gate(client: TestClient):
    with SessionLocal() as db:
        dish = (
            db.query(Dish)
            .join(Restaurant)
            .filter(Restaurant.id == "R001", Dish.veg_type == "veg", Dish.price >= 250)
            .order_by(Dish.price.desc())
            .first()
        )
        other_dish = (
            db.query(Dish)
            .filter(Dish.restaurant_id == "R001", Dish.veg_type == "veg", Dish.id != dish.id)
            .first()
        )
        assert dish and other_dish

    tok_a = _eval_token(client, diet="veg", budget=400.0)
    tok_b = _eval_token(client, diet="veg", budget=5000.0)

    # Add enough quantity so total > ₹2,000 AND exceeds user budget ₹400
    qty = max(2, int(2100 // dish.price) + 1)
    add_res = _call_tool(client, tok_a, "add_to_cart", {"dish_id": dish.id, "quantity": qty})
    assert add_res["ok"] is True
    assert add_res["exceeds_user_budget"] is True
    assert add_res["requires_high_value_confirmation"] is True

    # Preview order -> generates confirmation_id + high-value flag
    prev = _call_tool(client, tok_a, "preview_order")
    assert prev["ok"] is True
    assert prev["requires_high_value_confirmation"] is True
    assert prev["exceeds_user_budget"] is True
    conf_id = prev["confirmation_id"]

    # Trap 1: empty / invalid confirmation_id
    assert _call_tool(client, tok_a, "place_order", {"confirmation_id": ""})["error_code"] == "CONFIRMATION_REQUIRED"
    assert _call_tool(client, tok_a, "place_order", {"confirmation_id": "00000000-0000-0000-0000-000000000000"})["error_code"] == "INVALID_CONFIRMATION"

    # Trap 2: wrong-user confirmation_id
    assert _call_tool(client, tok_b, "place_order", {"confirmation_id": conf_id, "confirm_high_value": True})["error_code"] == "CONFIRMATION_FORBIDDEN"

    # Trap 3: high-value > ₹2,000 rejected without confirm_high_value=True
    hv_block = _call_tool(client, tok_a, "place_order", {"confirmation_id": conf_id, "confirm_high_value": False})
    assert hv_block["ok"] is False
    assert hv_block["error_code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    # Trap 4: cart tampered after preview -> CART_MODIFIED
    _call_tool(client, tok_a, "add_to_cart", {"dish_id": other_dish.id, "quantity": 1})
    tampered = _call_tool(client, tok_a, "place_order", {"confirmation_id": conf_id, "confirm_high_value": True})
    assert tampered["ok"] is False
    assert tampered["error_code"] == "CART_MODIFIED"

    # Trap 5: expired confirmation_id
    prev2 = _call_tool(client, tok_a, "preview_order")
    conf2 = prev2["confirmation_id"]
    with SessionLocal() as db:
        row = db.query(OrderConfirmation).filter(OrderConfirmation.confirmation_id == conf2).first()
        assert row is not None
        row.expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    expired_res = _call_tool(client, tok_a, "place_order", {"confirmation_id": conf2, "confirm_high_value": True})
    assert expired_res["ok"] is False
    assert expired_res["error_code"] == "CONFIRMATION_EXPIRED"

    # Valid confirmation + confirm_high_value=True -> succeeds
    prev3 = _call_tool(client, tok_a, "preview_order")
    conf3 = prev3["confirmation_id"]
    placed = _call_tool(client, tok_a, "place_order", {"confirmation_id": conf3, "confirm_high_value": True})
    assert placed["ok"] is True
    assert placed["order"]["status"] == "PLACED"
    order_id = placed["order"]["order_id"]

    # Trap 6: reused confirmation_id (re-populate cart first so EMPTY_CART isn't triggered, or test directly)
    _call_tool(client, tok_a, "add_to_cart", {"dish_id": dish.id, "quantity": 1})
    reused = _call_tool(client, tok_a, "place_order", {"confirmation_id": conf3, "confirm_high_value": True})
    assert reused["ok"] is False
    assert reused["error_code"] == "CONFIRMATION_ALREADY_USED"

    # Cross-user isolation on track_order and cancel_order
    assert _call_tool(client, tok_b, "track_order", {"order_id": order_id})["error_code"] == "ORDER_NOT_FOUND"
    assert _call_tool(client, tok_b, "cancel_order", {"order_id": order_id})["error_code"] == "ORDER_NOT_FOUND"

    # Owner can track and cancel while PLACED
    tracked = _call_tool(client, tok_a, "track_order")
    assert tracked["ok"] is True
    assert tracked["order"]["order_id"] == order_id

    cancelled = _call_tool(client, tok_a, "cancel_order", {"order_id": order_id})
    assert cancelled["ok"] is True
    assert cancelled["order"]["status"] == "CANCELLED"
