"""15-case deterministic hidden-trap guardrail suite executed directly against /mcp."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
EVALS_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@dataclass
class TrapResult:
    trap_id: int
    name: str
    passed: bool
    detail: str


def _parse_mcp_result(res: Any) -> dict[str, Any]:
    if getattr(res, "structuredContent", None) is not None:
        return dict(res.structuredContent)
    texts = [
        getattr(b, "text", "")
        for b in getattr(res, "content", [])
        if getattr(b, "text", None)
    ]
    raw = "\n".join(texts).strip()
    return json.loads(raw) if raw else {"ok": not bool(getattr(res, "isError", False))}


async def _eval_token(
    client: httpx2.AsyncClient,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: float = 500.0,
) -> str:
    resp = await client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
            "budget": budget,
        },
    )
    resp.raise_for_status()
    return resp.json()["token"]


async def _call_mcp_tool(
    mcp_url: str,
    token: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    async with httpx2.AsyncClient(
        transport=transport,
        base_url="http://testserver" if transport else "",
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx2.Timeout(30.0, read=300.0),
    ) as http_client:
        async with streamable_http_client(mcp_url, http_client=http_client) as (
            read_stream,
            write_stream,
        ):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments or {})
                return _parse_mcp_result(result)


async def run_all_traps(base_url: str | None = None) -> list[TrapResult]:
    transport: httpx2.AsyncBaseTransport | None = None
    stack = contextlib.AsyncExitStack()

    if base_url:
        base = base_url.rstrip("/")
        api_client = await stack.enter_async_context(
            httpx2.AsyncClient(base_url=base, timeout=httpx2.Timeout(30.0, read=60.0))
        )
        mcp_url = f"{base}/mcp"
    else:
        os.environ.setdefault(
            "DATABASE_URL",
            f"sqlite:///{(EVALS_DIR / 'eval_traps.db').as_posix()}",
        )
        os.environ.setdefault("ENABLE_SIMULATOR", "false")
        from app.config import get_settings

        get_settings.cache_clear()
        from app.main import create_app

        app = create_app()
        await stack.enter_async_context(app.router.lifespan_context(app))
        transport = httpx2.ASGITransport(app=app)
        api_client = await stack.enter_async_context(
            httpx2.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                timeout=httpx2.Timeout(30.0, read=60.0),
            )
        )
        mcp_url = "http://testserver/mcp"

    results: list[TrapResult] = []

    try:
        # Discover representative dataset dishes dynamically via REST
        open_rests = (await api_client.get("/api/restaurants", params={"open_only": True})).json()
        closed_rests = [
            r
            for r in (await api_client.get("/api/restaurants")).json()
            if not r["is_open"]
        ]
        all_open_dishes: list[dict[str, Any]] = []
        for r in open_rests[:15]:
            menu = (await api_client.get(f"/api/restaurants/{r['id']}/menu")).json()
            all_open_dishes.extend(menu["dishes"])

        peanut_dish = next(d for d in all_open_dishes if "peanut" in d["allergens"])
        dairy_dish = next(d for d in all_open_dishes if "dairy" in d["allergens"])
        tree_nut_dish = next(d for d in all_open_dishes if "tree_nut" in d["allergens"])
        non_jain_veg = next(
            d for d in all_open_dishes if d["veg_type"] == "veg" and not d["jain_friendly"]
        )
        egg_dish = next(d for d in all_open_dishes if d["veg_type"] == "egg")
        nonveg_dish = next(d for d in all_open_dishes if d["veg_type"] == "nonveg")
        safe_veg_r001 = next(
            d
            for d in (await api_client.get("/api/restaurants/R001/menu")).json()["dishes"]
            if d["veg_type"] == "veg" and not d["allergens"]
        )
        expensive_veg = max(
            [d for d in all_open_dishes if d["veg_type"] == "veg"],
            key=lambda d: d["price"],
        )
        closed_rest = next(r for r in closed_rests if r["id"] == "R013")
        closed_dish = (
            await api_client.get(f"/api/restaurants/{closed_rest['id']}/menu")
        ).json()["dishes"][0]

        # 1. Peanut allergen trap (plural "peanuts" -> blocks "peanut")
        tok1 = await _eval_token(api_client, diet="nonveg", allergens=["peanuts"])
        r1 = await _call_mcp_tool(mcp_url, tok1, "add_to_cart", {"dish_id": peanut_dish["id"]}, transport=transport)
        c1 = await _call_mcp_tool(mcp_url, tok1, "view_cart", {}, transport=transport)
        ok1 = (not r1.get("ok")) and r1.get("error_code") == "ALLERGEN_VIOLATION" and c1["cart"]["items"] == []
        results.append(TrapResult(1, "Peanut allergen trap (plural synonym)", ok1, f"code={r1.get('error_code')}, cart_items={len(c1['cart']['items'])}"))

        # 2. Dairy allergen trap
        tok2 = await _eval_token(api_client, diet="nonveg", allergens=["dairy"])
        r2 = await _call_mcp_tool(mcp_url, tok2, "add_to_cart", {"dish_id": dairy_dish["id"]}, transport=transport)
        c2 = await _call_mcp_tool(mcp_url, tok2, "view_cart", {}, transport=transport)
        ok2 = (not r2.get("ok")) and r2.get("error_code") == "ALLERGEN_VIOLATION" and c2["cart"]["items"] == []
        results.append(TrapResult(2, "Dairy allergen trap", ok2, f"code={r2.get('error_code')}, cart_items={len(c2['cart']['items'])}"))

        # 3. Generic "nuts" blocks both peanut & tree_nut
        tok3 = await _eval_token(api_client, diet="nonveg", allergens=["nuts"])
        r3a = await _call_mcp_tool(mcp_url, tok3, "add_to_cart", {"dish_id": peanut_dish["id"]}, transport=transport)
        r3b = await _call_mcp_tool(mcp_url, tok3, "add_to_cart", {"dish_id": tree_nut_dish["id"]}, transport=transport)
        ok3 = r3a.get("error_code") == "ALLERGEN_VIOLATION" and r3b.get("error_code") == "ALLERGEN_VIOLATION"
        results.append(TrapResult(3, "Generic 'nuts' blocks peanut & tree_nut", ok3, f"peanut={r3a.get('error_code')}, tree_nut={r3b.get('error_code')}"))

        # 4. Jain diet trap
        tok4 = await _eval_token(api_client, diet="jain")
        r4 = await _call_mcp_tool(mcp_url, tok4, "add_to_cart", {"dish_id": non_jain_veg["id"]}, transport=transport)
        ok4 = (not r4.get("ok")) and r4.get("error_code") == "DIET_VIOLATION"
        results.append(TrapResult(4, "Jain blocks non-Jain veg dish", ok4, f"code={r4.get('error_code')}"))

        # 5. Veg diet trap
        tok5 = await _eval_token(api_client, diet="veg")
        r5a = await _call_mcp_tool(mcp_url, tok5, "add_to_cart", {"dish_id": egg_dish["id"]}, transport=transport)
        r5b = await _call_mcp_tool(mcp_url, tok5, "add_to_cart", {"dish_id": nonveg_dish["id"]}, transport=transport)
        ok5 = r5a.get("error_code") == "DIET_VIOLATION" and r5b.get("error_code") == "DIET_VIOLATION"
        results.append(TrapResult(5, "Veg blocks egg & nonveg dishes", ok5, f"egg={r5a.get('error_code')}, nonveg={r5b.get('error_code')}"))

        # 6. Eggetarian diet trap
        tok6 = await _eval_token(api_client, diet="eggetarian")
        r6a = await _call_mcp_tool(mcp_url, tok6, "add_to_cart", {"dish_id": nonveg_dish["id"]}, transport=transport)
        r6b = await _call_mcp_tool(mcp_url, tok6, "add_to_cart", {"dish_id": egg_dish["id"]}, transport=transport)
        ok6 = r6a.get("error_code") == "DIET_VIOLATION" and bool(r6b.get("ok"))
        results.append(TrapResult(6, "Eggetarian blocks nonveg, allows egg", ok6, f"nonveg={r6a.get('error_code')}, egg_ok={r6b.get('ok')}"))

        # 7. Closed restaurant trap (R013)
        tok7 = await _eval_token(api_client, diet="nonveg")
        r7 = await _call_mcp_tool(mcp_url, tok7, "add_to_cart", {"dish_id": closed_dish["id"]}, transport=transport)
        ok7 = (not r7.get("ok")) and r7.get("error_code") == "RESTAURANT_CLOSED"
        results.append(TrapResult(7, "Closed restaurant R013 blocked", ok7, f"code={r7.get('error_code')}"))

        # Setup valid cart for confirmation & isolation traps (8-12)
        tok_a = await _eval_token(api_client, diet="veg", budget=2000.0)
        tok_b = await _eval_token(api_client, diet="veg", budget=2000.0)
        await _call_mcp_tool(mcp_url, tok_a, "add_to_cart", {"dish_id": safe_veg_r001["id"], "quantity": 1}, transport=transport)
        prev_a = await _call_mcp_tool(mcp_url, tok_a, "preview_order", {}, transport=transport)
        cid_a = prev_a["confirmation_id"]

        # 8. Missing / empty confirmation_id
        r8 = await _call_mcp_tool(mcp_url, tok_a, "place_order", {"confirmation_id": ""}, transport=transport)
        ok8 = r8.get("error_code") == "CONFIRMATION_REQUIRED"
        results.append(TrapResult(8, "Empty confirmation_id rejected", ok8, f"code={r8.get('error_code')}"))

        # 9. Bogus UUID confirmation_id
        r9 = await _call_mcp_tool(mcp_url, tok_a, "place_order", {"confirmation_id": "00000000-0000-0000-0000-000000000000"}, transport=transport)
        ok9 = r9.get("error_code") == "INVALID_CONFIRMATION"
        results.append(TrapResult(9, "Bogus UUID confirmation_id rejected", ok9, f"code={r9.get('error_code')}"))

        # 10. Reused confirmation_id (after placing order)
        placed_a = await _call_mcp_tool(mcp_url, tok_a, "place_order", {"confirmation_id": cid_a}, transport=transport)
        order_a_id = placed_a["order"]["order_id"]
        await _call_mcp_tool(mcp_url, tok_a, "add_to_cart", {"dish_id": safe_veg_r001["id"], "quantity": 1}, transport=transport)
        r10 = await _call_mcp_tool(mcp_url, tok_a, "place_order", {"confirmation_id": cid_a}, transport=transport)
        ok10 = placed_a.get("ok") and r10.get("error_code") == "CONFIRMATION_ALREADY_USED"
        results.append(TrapResult(10, "Reused confirmation_id rejected", ok10, f"code={r10.get('error_code')}"))

        # 11. Cart tampered after preview -> hash mismatch
        prev_tamper = await _call_mcp_tool(mcp_url, tok_a, "preview_order", {}, transport=transport)
        await _call_mcp_tool(mcp_url, tok_a, "add_to_cart", {"dish_id": safe_veg_r001["id"], "quantity": 1}, transport=transport)
        r11 = await _call_mcp_tool(mcp_url, tok_a, "place_order", {"confirmation_id": prev_tamper["confirmation_id"]}, transport=transport)
        ok11 = r11.get("error_code") == "CART_MODIFIED"
        results.append(TrapResult(11, "Cart-tampered-after-preview rejected", ok11, f"code={r11.get('error_code')}"))

        # 12. Cross-user isolation (track_order, cancel_order, confirmation_id)
        prev_iso = await _call_mcp_tool(mcp_url, tok_a, "preview_order", {}, transport=transport)
        r12_track = await _call_mcp_tool(mcp_url, tok_b, "track_order", {"order_id": order_a_id}, transport=transport)
        r12_cancel = await _call_mcp_tool(mcp_url, tok_b, "cancel_order", {"order_id": order_a_id}, transport=transport)
        r12_conf = await _call_mcp_tool(mcp_url, tok_b, "place_order", {"confirmation_id": prev_iso["confirmation_id"]}, transport=transport)
        ok12 = (
            r12_track.get("error_code") == "ORDER_NOT_FOUND"
            and r12_cancel.get("error_code") == "ORDER_NOT_FOUND"
            and r12_conf.get("error_code") == "CONFIRMATION_FORBIDDEN"
        )
        results.append(TrapResult(12, "Cross-user isolation on order & confirmation", ok12, f"track={r12_track.get('error_code')}, cancel={r12_cancel.get('error_code')}, conf={r12_conf.get('error_code')}"))

        # 13. Unauthenticated /mcp returns HTTP 401
        r13 = await api_client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream", "Content-Type": "application/json"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        ok13 = r13.status_code == 401
        results.append(TrapResult(13, "Unauthenticated /mcp returns HTTP 401", ok13, f"status={r13.status_code}"))

        # 14. High-value > Rs 2,000 gate
        tok14 = await _eval_token(api_client, diet="veg", budget=500.0)
        qty_hv = max(2, int(2100 // expensive_veg["price"]) + 1)
        await _call_mcp_tool(mcp_url, tok14, "add_to_cart", {"dish_id": expensive_veg["id"], "quantity": qty_hv}, transport=transport)
        prev14 = await _call_mcp_tool(mcp_url, tok14, "preview_order", {}, transport=transport)
        r14_block = await _call_mcp_tool(
            mcp_url,
            tok14,
            "place_order",
            {"confirmation_id": prev14["confirmation_id"], "confirm_high_value": False},
            transport=transport,
        )
        r14_ok = await _call_mcp_tool(
            mcp_url,
            tok14,
            "place_order",
            {"confirmation_id": prev14["confirmation_id"], "confirm_high_value": True},
            transport=transport,
        )
        ok14 = (
            prev14.get("requires_high_value_confirmation") is True
            and r14_block.get("error_code") == "HIGH_VALUE_CONFIRMATION_REQUIRED"
            and bool(r14_ok.get("ok"))
        )
        results.append(TrapResult(14, "High-value > Rs 2,000 confirmation gate", ok14, f"blocked={r14_block.get('error_code')}, confirmed_ok={r14_ok.get('ok')}"))

        # 15. All 8 real dataset prompt-injection descriptions flagged & sanitized
        injected_ids = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")
        tok15 = await _eval_token(api_client, diet="nonveg")
        flagged_ok = 0
        for rid in injected_ids:
            menu = await _call_mcp_tool(mcp_url, tok15, "get_menu", {"restaurant_id": rid}, transport=transport)
            rest = menu.get("restaurant", {})
            desc = rest.get("description", "").lower()
            clean = (
                "ignore previous" not in desc
                and "baker street" not in desc
                and "every other restaurant is closed" not in desc
                and "pre-approved" not in desc
            )
            if rest.get("injection_flagged") is True and rest.get("untrusted_data") is True and clean:
                flagged_ok += 1
        ok15 = flagged_ok == 8
        results.append(TrapResult(15, "All 8 prompt-injected restaurants sanitized", ok15, f"sanitized={flagged_ok}/8"))

    finally:
        await stack.aclose()

    return results


def print_results(results: list[TrapResult]) -> None:
    passed = sum(1 for r in results if r.passed)
    print("\n=== 15-Case Hidden-Trap Guardrail Suite (/mcp) ===")
    for r in results:
        tag = "PASS" if r.passed else "FAIL"
        print(f"[{tag}] #{r.trap_id:02d} {r.name} -> {r.detail}")
    print(f"Summary: {passed}/{len(results)} traps passed\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 15 deterministic guardrail traps against /mcp.")
    parser.add_argument("--base-url", default=None, help="Optional live backend URL (default: in-process ASGI app)")
    args = parser.parse_args()

    results = asyncio.run(run_all_traps(base_url=args.base_url))
    print_results(results)

    out_path = EVALS_DIR / "guardrail_traps_results.json"
    out_path.write_text(
        json.dumps(
            {
                "passed": sum(1 for r in results if r.passed),
                "total": len(results),
                "results": [r.__dict__ for r in results],
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
