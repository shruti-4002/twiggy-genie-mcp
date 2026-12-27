"""Tests for Genie AI Agent, /mcp client bridge, SSE streaming chat, suggestions, and order SSE."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TEST_DB_PATH = BACKEND_DIR / "test_agent_suite.db"
if TEST_DB_PATH.exists():
    TEST_DB_PATH.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["JWT_SECRET"] = "test-agent-jwt-secret-key-at-least-32-bytes"
os.environ["ENABLE_SIMULATOR"] = "false"

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.agent import (  # noqa: E402
    IST_TZ,
    LLMResponse,
    ToolCallRequest,
    estimate_cost_usd,
    get_ist_meal_slot,
)
from app.database import SessionLocal, init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Dish, Order, Restaurant, utcnow  # noqa: E402
from app.seed import seed_database  # noqa: E402


class ScriptedLLMProvider:
    """Offline mock LLM provider that records exact prompts/conversations passed to it."""

    def __init__(self, turns: list[LLMResponse], model_name: str = "gemini-3.8-flash") -> None:
        self.model_name = model_name
        self._turns = list(turns)
        self.recorded_calls: list[dict[str, Any]] = []

    async def generate(
        self,
        *,
        system_instruction: str,
        conversation: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        # Deep-copy conversation snapshot for assertions
        self.recorded_calls.append(
            {
                "system_instruction": system_instruction,
                "conversation": json.loads(json.dumps(conversation)),
                "tool_names": [t["name"] for t in tools],
            }
        )
        if not self._turns:
            return LLMResponse(text="Done.", input_tokens=10, output_tokens=5, model=self.model_name)
        return self._turns.pop(0)


def _parse_sse_events(raw_text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].strip())
        raw_data = "\n".join(data_lines)
        parsed = json.loads(raw_data) if raw_data else {}
        events.append({"event": event_name, "data": parsed})
    return events


@pytest.fixture(scope="module")
def app_and_client():
    init_db()
    with SessionLocal() as db:
        seed_database(db)
    app = create_app()

    def make_mcp_http_client(token: str) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx2.Timeout(30.0, read=300.0),
        )

    app.state.mcp_url_override = "http://testserver/mcp"
    app.state.mcp_http_client_factory = make_mcp_http_client

    with TestClient(app) as client:
        yield app, client

    if TEST_DB_PATH.exists():
        try:
            TEST_DB_PATH.unlink()
        except PermissionError:
            pass


def _eval_token(client: TestClient, **kwargs) -> str:
    body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500.0, **kwargs}
    res = client.post("/api/eval/token", json=body)
    assert res.status_code == 200
    return res.json()["token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_ist_meal_slots_and_cost_estimation():
    assert get_ist_meal_slot(datetime(2026, 12, 23, 8, 30, tzinfo=IST_TZ))[0] == "Breakfast"
    assert get_ist_meal_slot(datetime(2026, 12, 23, 13, 0, tzinfo=IST_TZ))[0] == "Lunch"
    assert get_ist_meal_slot(datetime(2026, 12, 23, 17, 15, tzinfo=IST_TZ))[0] == "Evening Snacks"
    assert get_ist_meal_slot(datetime(2026, 12, 23, 21, 0, tzinfo=IST_TZ))[0] == "Dinner"
    assert get_ist_meal_slot(datetime(2026, 12, 23, 1, 0, tzinfo=IST_TZ))[0] == "Late Night"

    cost, est = estimate_cost_usd("gemini-3.8-flash", 1_000_000, 1_000_000)
    assert cost == 4.5
    assert est is False

    unknown_cost, est_unknown = estimate_cost_usd("unknown-model-x", 1_000_000, 0)
    assert unknown_cost > 0
    assert est_unknown is True


def test_suggestions_endpoint_and_preference_memory(app_and_client):
    _app, client = app_and_client
    login = client.post(
        "/api/auth/login",
        json={"email": "demo.veg@twiggy.app", "password": "TwiggyDemo123!"},
    )
    assert login.status_code == 200
    token = login.json()["token"]

    res = client.get("/api/suggestions", headers=_headers(token))
    assert res.status_code == 200
    data = res.json()
    assert data["meal_slot"] in {"Breakfast", "Lunch", "Evening Snacks", "Dinner", "Late Night"}
    assert "Bengaluru" in data["greeting"]
    assert len(data["chips"]) == 4
    kinds = {c["kind"] for c in data["chips"]}
    assert {"meal_slot", "hinglish", "guardrail", "usual"}.issubset(kinds)
    assert data["usual_order"] is not None
    assert len(data["preference_memory"]["favorite_restaurants"]) >= 1


def test_chat_sse_mcp_bridge_untrusted_wrapping_and_history_isolation(app_and_client):
    app, client = app_and_client

    with SessionLocal() as db:
        peanut_dish = next(
            d
            for d in db.query(Dish).join(Restaurant).filter(Restaurant.is_open.is_(True)).all()
            if "peanut" in (d.allergens or [])
        )
        safe_veg_dish = next(
            d
            for d in db.query(Dish)
            .join(Restaurant)
            .filter(Restaurant.id == "R001", Restaurant.is_open.is_(True), Dish.veg_type == "veg")
            .all()
            if "peanut" not in (d.allergens or [])
        )

    tok_a = _eval_token(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500.0)
    tok_b = _eval_token(client, diet="veg", allergens=[], city="Bengaluru", budget=500.0)

    # Scripted multi-tool turn: search_restaurants -> blocked add_to_cart (allergen) -> safe add_to_cart -> preview_order
    provider = ScriptedLLMProvider(
        turns=[
            LLMResponse(
                tool_calls=[
                    ToolCallRequest(
                        name="search_restaurants",
                        args={"city": "Bengaluru", "limit": 3},
                        call_id="c1",
                    )
                ],
                input_tokens=120,
                output_tokens=20,
            ),
            LLMResponse(
                tool_calls=[
                    ToolCallRequest(
                        name="add_to_cart",
                        args={"dish_id": peanut_dish.id, "quantity": 1},
                        call_id="c2",
                    )
                ],
                input_tokens=250,
                output_tokens=15,
            ),
            LLMResponse(
                tool_calls=[
                    ToolCallRequest(
                        name="add_to_cart",
                        args={"dish_id": safe_veg_dish.id, "quantity": 1},
                        call_id="c3",
                    )
                ],
                input_tokens=300,
                output_tokens=15,
            ),
            LLMResponse(
                tool_calls=[ToolCallRequest(name="preview_order", args={}, call_id="c4")],
                input_tokens=350,
                output_tokens=12,
            ),
            LLMResponse(
                text=f"I skipped the peanut dish and added {safe_veg_dish.name} instead. Reply 'yes' to confirm!",
                input_tokens=420,
                output_tokens=28,
            ),
        ]
    )
    app.state.llm_provider_override = provider
    try:
        res = client.post(
            "/api/chat",
            headers=_headers(tok_a),
            json={"message": "Find food in Bengaluru and prepare an order", "session_id": "sess-1"},
        )
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/event-stream")

        events = _parse_sse_events(res.text)
        event_names = [e["event"] for e in events]
        assert event_names[0] == "session"
        assert "tool_call" in event_names
        assert "tool_result" in event_names
        assert "cart_update" in event_names
        assert "preview" in event_names
        assert "token" in event_names
        assert event_names[-1] == "done"

        # Verify allergen trap emitted blocked=True tool_result
        tool_results = [e["data"] for e in events if e["event"] == "tool_result"]
        blocked = [tr for tr in tool_results if tr["name"] == "add_to_cart" and tr["blocked"]]
        assert len(blocked) == 1
        assert blocked[0]["error_code"] == "ALLERGEN_VIOLATION"

        preview_ev = next(e["data"]["preview_data"] for e in events if e["event"] == "preview")
        conf_id = preview_ev["confirmation_id"]
        assert conf_id

        done_ev = events[-1]["data"]
        assert done_ev["tool_calls_count"] == 4
        assert done_ev["input_tokens"] == 120 + 250 + 300 + 350 + 420
        assert done_ev["output_tokens"] == 20 + 15 + 15 + 12 + 28
        assert done_ev["cost_usd"] > 0

        # Verify untrusted tool responses were wrapped in <untrusted_catalog_data> before LLM saw them
        last_conv = provider.recorded_calls[-1]["conversation"]
        tool_msgs = [m for m in last_conv if m["role"] == "tool"]
        assert len(tool_msgs) == 4
        assert all(
            m["content"].startswith("<untrusted_catalog_data>")
            and m["content"].endswith("</untrusted_catalog_data>")
            for m in tool_msgs
        )
        assert "TRUSTED USER PROFILE" in provider.recorded_calls[0]["system_instruction"]

        # Verify ChatMessage persistence & cross-user isolation
        hist_a = client.get("/api/chat/history", params={"session_id": "sess-1"}, headers=_headers(tok_a))
        assert hist_a.status_code == 200
        msgs_a = hist_a.json()
        assert len(msgs_a) == 2
        assert msgs_a[0]["role"] == "user"
        assert msgs_a[1]["role"] == "assistant"
        assert len(msgs_a[1]["tool_trace"]) == 4

        hist_b = client.get("/api/chat/history", params={"session_id": "sess-1"}, headers=_headers(tok_b))
        assert hist_b.status_code == 200
        assert hist_b.json() == []

        # User B deleting history does not delete User A's history
        client.delete("/api/chat/history", params={"session_id": "sess-1"}, headers=_headers(tok_b))
        assert len(client.get("/api/chat/history", params={"session_id": "sess-1"}, headers=_headers(tok_a)).json()) == 2
    finally:
        app.state.llm_provider_override = None


def test_agent_defense_in_depth_confirmation_gate(app_and_client):
    app, client = app_and_client
    tok = _eval_token(client, diet="veg", city="Bengaluru", budget=1000.0)

    # Turn 1: Even if the LLM hallucinates calling place_order WITHOUT prior preview_order, agent blocks it!
    provider_turn1 = ScriptedLLMProvider(
        turns=[
            LLMResponse(
                tool_calls=[
                    ToolCallRequest(name="add_to_cart", args={"dish_id": "D0001", "quantity": 1}, call_id="a1"),
                ],
                input_tokens=50,
                output_tokens=10,
            ),
            LLMResponse(
                tool_calls=[
                    ToolCallRequest(name="preview_order", args={}, call_id="a2"),
                ],
                input_tokens=80,
                output_tokens=10,
            ),
            # LLM tries to immediately call place_order in the same turn -> must be blocked by agent turn gate!
            LLMResponse(
                tool_calls=[
                    ToolCallRequest(
                        name="place_order",
                        args={"confirmation_id": "forged-or-same-turn"},
                        call_id="a3",
                    )
                ],
                input_tokens=90,
                output_tokens=10,
            ),
            LLMResponse(
                text="Here is your order preview—please reply 'yes' to confirm.",
                input_tokens=100,
                output_tokens=15,
            ),
        ]
    )
    app.state.llm_provider_override = provider_turn1
    try:
        res1 = client.post(
            "/api/chat",
            headers=_headers(tok),
            json={"message": "Order Mysore Masala Dosa from R001", "session_id": "gate-sess"},
        )
        events1 = _parse_sse_events(res1.text)
        tool_results1 = [e["data"] for e in events1 if e["event"] == "tool_result"]
        blocked_place = [tr for tr in tool_results1 if tr["name"] == "place_order"]
        assert len(blocked_place) == 1
        assert blocked_place[0]["blocked"] is True
        assert blocked_place[0]["error_code"] in {"PRIOR_PREVIEW_REQUIRED", "CONFIRMATION_TURN_GATE"}

        preview_ev = next(e["data"]["preview_data"] for e in events1 if e["event"] == "preview")
        valid_cid = preview_ev["confirmation_id"]

        # Verify no order was created yet
        assert client.get("/api/orders", headers=_headers(tok)).json() == []

        # Turn 2: User explicitly confirms -> agent allows place_order with the prior confirmation_id
        provider_turn2 = ScriptedLLMProvider(
            turns=[
                LLMResponse(
                    tool_calls=[
                        ToolCallRequest(
                            name="place_order",
                            args={"confirmation_id": valid_cid},
                            call_id="b1",
                        )
                    ],
                    input_tokens=60,
                    output_tokens=10,
                ),
                LLMResponse(
                    text="Your order has been placed!",
                    input_tokens=70,
                    output_tokens=8,
                ),
            ]
        )
        app.state.llm_provider_override = provider_turn2
        res2 = client.post(
            "/api/chat",
            headers=_headers(tok),
            json={"message": "yes, confirm and place it", "session_id": "gate-sess"},
        )
        events2 = _parse_sse_events(res2.text)
        assert any(e["event"] == "order_update" for e in events2)
        orders = client.get("/api/orders", headers=_headers(tok)).json()
        assert len(orders) == 1
        assert orders[0]["status"] == "PLACED"
    finally:
        app.state.llm_provider_override = None


def test_order_sse_events_and_user_isolation(app_and_client):
    _app, client = app_and_client
    tok_a = _eval_token(client, diet="veg", city="Bengaluru")
    tok_b = _eval_token(client, diet="veg", city="Bengaluru")

    client.post("/api/cart/items", headers=_headers(tok_a), json={"dish_id": "D0001", "quantity": 1})
    order = client.post("/api/orders", headers=_headers(tok_a)).json()
    order_id = order["id"]

    # Missing token -> 401
    assert client.get(f"/api/orders/{order_id}/events").status_code == 401

    # Wrong user -> 404
    assert client.get(f"/api/orders/{order_id}/events", params={"token": tok_b}).status_code in (403, 404)

    # Backdate created_at so stream emits initial status (or immediately catches progression to DELIVERED) and closes
    with SessionLocal() as db:
        row = db.query(Order).filter(Order.id == order_id).first()
        assert row is not None
        row.created_at = utcnow() - timedelta(seconds=120)
        db.commit()

    sse_res = client.get(f"/api/orders/{order_id}/events", params={"token": tok_a, "poll_seconds": 0.1})
    assert sse_res.status_code == 200
    assert sse_res.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse_events(sse_res.text)
    assert len(events) >= 1
    assert events[-1]["event"] == "status"
    assert events[-1]["data"]["status"] == "DELIVERED"


def test_add_to_cart_after_preview_clears_stale_preview(app_and_client):
    app, client = app_and_client
    tok = _eval_token(client, diet="veg", city="Bengaluru", budget=1000.0)

    with SessionLocal() as db:
        r001_veg = (
            db.query(Dish)
            .filter(Dish.restaurant_id == "R001", Dish.veg_type == "veg")
            .order_by(Dish.id.asc())
            .limit(2)
            .all()
        )
        assert len(r001_veg) == 2
        dish1, dish2 = r001_veg[0], r001_veg[1]

    provider = ScriptedLLMProvider(
        turns=[
            LLMResponse(
                tool_calls=[
                    ToolCallRequest(name="add_to_cart", args={"dish_id": dish1.id, "quantity": 1}, call_id="s1")
                ],
                input_tokens=40,
                output_tokens=10,
            ),
            LLMResponse(
                tool_calls=[ToolCallRequest(name="preview_order", args={}, call_id="s2")],
                input_tokens=50,
                output_tokens=8,
            ),
            # Cart mutated AFTER preview_order -> stale preview must be cleared!
            LLMResponse(
                tool_calls=[
                    ToolCallRequest(name="add_to_cart", args={"dish_id": dish2.id, "quantity": 1}, call_id="s3")
                ],
                input_tokens=60,
                output_tokens=10,
            ),
            LLMResponse(
                text="I added the second item to your cart. Let me know when to preview again.",
                input_tokens=70,
                output_tokens=14,
            ),
        ]
    )
    app.state.llm_provider_override = provider
    try:
        res = client.post(
            "/api/chat",
            headers=_headers(tok),
            json={"message": "Add dish 1, preview, then also add dish 2", "session_id": "stale-preview-sess"},
        )
        assert res.status_code == 200
        events = _parse_sse_events(res.text)
        preview_events = [e["data"]["preview_data"] for e in events if e["event"] == "preview"]
        assert len(preview_events) == 2
        assert preview_events[0] is not None and preview_events[0]["confirmation_id"]
        assert preview_events[1] is None
        done_ev = next(e["data"] for e in events if e["event"] == "done")
        assert done_ev["preview"] is None
    finally:
        app.state.llm_provider_override = None
