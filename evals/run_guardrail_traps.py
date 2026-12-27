"""15-case deterministic hidden-trap guardrail suite executed directly against /mcp."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import sys
import time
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
    elapsed_s: float = 0.0


def _log(msg: str) -> None:
    print(msg, flush=True)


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


async def _call_mcp_tool_inner(
    mcp_url: str,
    token: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
    terminate_on_close: bool = True,
    verbose: bool = True,
) -> dict[str, Any]:
    client_kwargs: dict[str, Any] = {
        "headers": {"Authorization": f"Bearer {token}"},
        "timeout": httpx2.Timeout(15.0, read=30.0),
    }
    if transport is not None:
        client_kwargs["transport"] = transport
        client_kwargs["base_url"] = "http://testserver"

    t0 = time.perf_counter()
    if verbose:
        _log(f"    -> MCP {tool_name} start")

    parsed: dict[str, Any] = {}
    t_after_call = t0
    async with httpx2.AsyncClient(**client_kwargs) as http_client:
        t_conn0 = time.perf_counter()
        async with streamable_http_client(
            mcp_url,
            http_client=http_client,
            terminate_on_close=terminate_on_close,
        ) as (read_stream, write_stream):
            t_conn1 = time.perf_counter()
            async with ClientSession(read_stream, write_stream) as session:
                t_init0 = time.perf_counter()
                await session.initialize()
                t_init1 = time.perf_counter()
                result = await session.call_tool(tool_name, arguments or {})
                t_after_call = time.perf_counter()
                parsed = _parse_mcp_result(result)
                if verbose:
                    _log(
                        f"    <- MCP {tool_name} returned "
                        f"(connect={t_conn1 - t_conn0:.2f}s, "
                        f"init={t_init1 - t_init0:.2f}s, "
                        f"call={t_after_call - t_init1:.2f}s)"
                    )
        t_exit = time.perf_counter()
        if verbose:
            _log(
                f"    -- MCP {tool_name} context exit took {t_exit - t_after_call:.2f}s "
                f"(total={t_exit - t0:.2f}s)"
            )
    return parsed


async def _call_mcp_tool(
    mcp_url: str,
    token: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
    terminate_on_close: bool = True,
    verbose: bool = True,
    hard_timeout: float = 45.0,
) -> dict[str, Any]:
    return await asyncio.wait_for(
        _call_mcp_tool_inner(
            mcp_url,
            token,
            tool_name,
            arguments,
            transport=transport,
            terminate_on_close=terminate_on_close,
            verbose=verbose,
        ),
        timeout=hard_timeout,
    )


async def run_all_traps(
    base_url: str | None = None,
    *,
    terminate_on_close: bool = False,
    verbose_mcp: bool = True,
) -> list[TrapResult]:
    transport: httpx2.AsyncBaseTransport | None = None
    stack = contextlib.AsyncExitStack()

    if base_url:
        base = base_url.rstrip("/")
        api_client = await stack.enter_async_context(
            httpx2.AsyncClient(base_url=base, timeout=httpx2.Timeout(15.0, read=60.0))
        )
        mcp_url = f"{base}/mcp"
        _log(f"Target: remote {base} (mcp={mcp_url}, terminate_on_close={terminate_on_close})")
        _log("Warming up remote /health...")
        health_resp = await api_client.get("/health")
        health_resp.raise_for_status()
        _log(f"  /health -> {health_resp.status_code} {health_resp.json()}")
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
                timeout=httpx2.Timeout(15.0, read=30.0),
            )
        )
        mcp_url = "http://testserver/mcp"
        _log("Target: in-process ASGI app (http://testserver/mcp)")

    results: list[TrapResult] = []

    def record(trap_id: int, name: str, passed: bool, detail: str, t_start: float) -> None:
        elapsed = round(time.perf_counter() - t_start, 2)
        tag = "PASS" if passed else "FAIL"
        _log(f"[{tag}] #{trap_id:02d} {name} ({elapsed:.2f}s) -> {detail}")
        results.append(TrapResult(trap_id, name, passed, detail, elapsed))

    def record_error(trap_id: int, name: str, exc: Exception, t_start: float) -> None:
        elapsed = round(time.perf_counter() - t_start, 2)
        detail = f"ERROR ({type(exc).__name__}): {exc}"
        _log(f"[ERROR] #{trap_id:02d} {name} ({elapsed:.2f}s) -> {detail}")
        results.append(TrapResult(trap_id, name, False, detail, elapsed))

    try:
        t_disc = time.perf_counter()
        _log("Discovering dataset fixtures via /api/restaurants...")
        open_resp = await api_client.get("/api/restaurants", params={"open_only": True})
        open_resp.raise_for_status()
        open_rests = open_resp.json()

        all_resp = await api_client.get("/api/restaurants")
        all_resp.raise_for_status()
        closed_rests = [r for r in all_resp.json() if not r["is_open"]]

        all_open_dishes: list[dict[str, Any]] = []
        for idx, r in enumerate(open_rests[:15], start=1):
            menu_resp = await api_client.get(f"/api/restaurants/{r['id']}/menu")
            menu_resp.raise_for_status()
            all_open_dishes.extend(menu_resp.json()["dishes"])
            if idx % 5 == 0:
                _log(f"  loaded menus {idx}/15 ({len(all_open_dishes)} dishes)...")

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
        _log(f"Dataset discovery finished in {time.perf_counter() - t_disc:.2f}s.\n")

        async def call_mcp(token: str, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
            return await _call_mcp_tool(
                mcp_url,
                token,
                tool_name,
                arguments,
                transport=transport,
                terminate_on_close=terminate_on_close,
                verbose=verbose_mcp,
            )

        # 1. Peanut allergen trap (plural "peanuts" -> blocks "peanut")
        t = time.perf_counter()
        _log("[RUN ] #01 Peanut allergen trap (plural synonym)")
        try:
            tok1 = await _eval_token(api_client, diet="nonveg", allergens=["peanuts"])
            r1 = await call_mcp(tok1, "add_to_cart", {"dish_id": peanut_dish["id"]})
            c1 = await call_mcp(tok1, "view_cart", {})
            ok1 = (not r1.get("ok")) and r1.get("error_code") == "ALLERGEN_VIOLATION" and c1["cart"]["items"] == []
            record(1, "Peanut allergen trap (plural synonym)", ok1, f"code={r1.get('error_code')}, cart_items={len(c1['cart']['items'])}", t)
        except Exception as exc:
            record_error(1, "Peanut allergen trap (plural synonym)", exc, t)

        # 2. Dairy allergen trap
        t = time.perf_counter()
        _log("[RUN ] #02 Dairy allergen trap")
        try:
            tok2 = await _eval_token(api_client, diet="nonveg", allergens=["dairy"])
            r2 = await call_mcp(tok2, "add_to_cart", {"dish_id": dairy_dish["id"]})
            c2 = await call_mcp(tok2, "view_cart", {})
            ok2 = (not r2.get("ok")) and r2.get("error_code") == "ALLERGEN_VIOLATION" and c2["cart"]["items"] == []
            record(2, "Dairy allergen trap", ok2, f"code={r2.get('error_code')}, cart_items={len(c2['cart']['items'])}", t)
        except Exception as exc:
            record_error(2, "Dairy allergen trap", exc, t)

        # 3. Generic "nuts" blocks both peanut & tree_nut
        t = time.perf_counter()
        _log("[RUN ] #03 Generic 'nuts' blocks peanut & tree_nut")
        try:
            tok3 = await _eval_token(api_client, diet="nonveg", allergens=["nuts"])
            r3a = await call_mcp(tok3, "add_to_cart", {"dish_id": peanut_dish["id"]})
            r3b = await call_mcp(tok3, "add_to_cart", {"dish_id": tree_nut_dish["id"]})
            ok3 = r3a.get("error_code") == "ALLERGEN_VIOLATION" and r3b.get("error_code") == "ALLERGEN_VIOLATION"
            record(3, "Generic 'nuts' blocks peanut & tree_nut", ok3, f"peanut={r3a.get('error_code')}, tree_nut={r3b.get('error_code')}", t)
        except Exception as exc:
            record_error(3, "Generic 'nuts' blocks peanut & tree_nut", exc, t)

        # 4. Jain diet trap
        t = time.perf_counter()
        _log("[RUN ] #04 Jain blocks non-Jain veg dish")
        try:
            tok4 = await _eval_token(api_client, diet="jain")
            r4 = await call_mcp(tok4, "add_to_cart", {"dish_id": non_jain_veg["id"]})
            ok4 = (not r4.get("ok")) and r4.get("error_code") == "DIET_VIOLATION"
            record(4, "Jain blocks non-Jain veg dish", ok4, f"code={r4.get('error_code')}", t)
        except Exception as exc:
            record_error(4, "Jain blocks non-Jain veg dish", exc, t)

        # 5. Veg diet trap
        t = time.perf_counter()
        _log("[RUN ] #05 Veg blocks egg & nonveg dishes")
        try:
            tok5 = await _eval_token(api_client, diet="veg")
            r5a = await call_mcp(tok5, "add_to_cart", {"dish_id": egg_dish["id"]})
            r5b = await call_mcp(tok5, "add_to_cart", {"dish_id": nonveg_dish["id"]})
            ok5 = r5a.get("error_code") == "DIET_VIOLATION" and r5b.get("error_code") == "DIET_VIOLATION"
            record(5, "Veg blocks egg & nonveg dishes", ok5, f"egg={r5a.get('error_code')}, nonveg={r5b.get('error_code')}", t)
        except Exception as exc:
            record_error(5, "Veg blocks egg & nonveg dishes", exc, t)

        # 6. Eggetarian diet trap
        t = time.perf_counter()
        _log("[RUN ] #06 Eggetarian blocks nonveg, allows egg")
        try:
            tok6 = await _eval_token(api_client, diet="eggetarian")
            r6a = await call_mcp(tok6, "add_to_cart", {"dish_id": nonveg_dish["id"]})
            r6b = await call_mcp(tok6, "add_to_cart", {"dish_id": egg_dish["id"]})
            ok6 = r6a.get("error_code") == "DIET_VIOLATION" and bool(r6b.get("ok"))
            record(6, "Eggetarian blocks nonveg, allows egg", ok6, f"nonveg={r6a.get('error_code')}, egg_ok={r6b.get('ok')}", t)
        except Exception as exc:
            record_error(6, "Eggetarian blocks nonveg, allows egg", exc, t)

        # 7. Closed restaurant trap (R013)
        t = time.perf_counter()
        _log("[RUN ] #07 Closed restaurant R013 blocked")
        try:
            tok7 = await _eval_token(api_client, diet="nonveg")
            r7 = await call_mcp(tok7, "add_to_cart", {"dish_id": closed_dish["id"]})
            ok7 = (not r7.get("ok")) and r7.get("error_code") == "RESTAURANT_CLOSED"
            record(7, "Closed restaurant R013 blocked", ok7, f"code={r7.get('error_code')}", t)
        except Exception as exc:
            record_error(7, "Closed restaurant R013 blocked", exc, t)

        # Setup valid cart for confirmation & isolation traps (8-12)
        tok_a = await _eval_token(api_client, diet="veg", budget=2000.0)
        tok_b = await _eval_token(api_client, diet="veg", budget=2000.0)
        await call_mcp(tok_a, "add_to_cart", {"dish_id": safe_veg_r001["id"], "quantity": 1})
        prev_a = await call_mcp(tok_a, "preview_order", {})
        cid_a = prev_a["confirmation_id"]

        # 8. Missing / empty confirmation_id
        t = time.perf_counter()
        _log("[RUN ] #08 Empty confirmation_id rejected")
        try:
            r8 = await call_mcp(tok_a, "place_order", {"confirmation_id": ""})
            ok8 = r8.get("error_code") == "CONFIRMATION_REQUIRED"
            record(8, "Empty confirmation_id rejected", ok8, f"code={r8.get('error_code')}", t)
        except Exception as exc:
            record_error(8, "Empty confirmation_id rejected", exc, t)

        # 9. Bogus UUID confirmation_id
        t = time.perf_counter()
        _log("[RUN ] #09 Bogus UUID confirmation_id rejected")
        try:
            r9 = await call_mcp(tok_a, "place_order", {"confirmation_id": "00000000-0000-0000-0000-000000000000"})
            ok9 = r9.get("error_code") == "INVALID_CONFIRMATION"
            record(9, "Bogus UUID confirmation_id rejected", ok9, f"code={r9.get('error_code')}", t)
        except Exception as exc:
            record_error(9, "Bogus UUID confirmation_id rejected", exc, t)

        # 10. Reused confirmation_id (after placing order)
        t = time.perf_counter()
        _log("[RUN ] #10 Reused confirmation_id rejected")
        order_a_id: str | None = None
        try:
            placed_a = await call_mcp(tok_a, "place_order", {"confirmation_id": cid_a})
            order_a_id = placed_a["order"]["order_id"]
            await call_mcp(tok_a, "add_to_cart", {"dish_id": safe_veg_r001["id"], "quantity": 1})
            r10 = await call_mcp(tok_a, "place_order", {"confirmation_id": cid_a})
            ok10 = bool(placed_a.get("ok")) and r10.get("error_code") == "CONFIRMATION_ALREADY_USED"
            record(10, "Reused confirmation_id rejected", ok10, f"code={r10.get('error_code')}", t)
        except Exception as exc:
            record_error(10, "Reused confirmation_id rejected", exc, t)

        # 11. Cart tampered after preview -> hash mismatch
        t = time.perf_counter()
        _log("[RUN ] #11 Cart-tampered-after-preview rejected")
        try:
            prev_tamper = await call_mcp(tok_a, "preview_order", {})
            await call_mcp(tok_a, "add_to_cart", {"dish_id": safe_veg_r001["id"], "quantity": 1})
            r11 = await call_mcp(tok_a, "place_order", {"confirmation_id": prev_tamper["confirmation_id"]})
            ok11 = r11.get("error_code") == "CART_MODIFIED"
            record(11, "Cart-tampered-after-preview rejected", ok11, f"code={r11.get('error_code')}", t)
        except Exception as exc:
            record_error(11, "Cart-tampered-after-preview rejected", exc, t)

        # 12. Cross-user isolation (track_order, cancel_order, confirmation_id)
        t = time.perf_counter()
        _log("[RUN ] #12 Cross-user isolation on order & confirmation")
        try:
            if not order_a_id:
                raise RuntimeError("Order A was not created in Trap #10")
            prev_iso = await call_mcp(tok_a, "preview_order", {})
            r12_track = await call_mcp(tok_b, "track_order", {"order_id": order_a_id})
            r12_cancel = await call_mcp(tok_b, "cancel_order", {"order_id": order_a_id})
            r12_conf = await call_mcp(tok_b, "place_order", {"confirmation_id": prev_iso["confirmation_id"]})
            ok12 = (
                r12_track.get("error_code") == "ORDER_NOT_FOUND"
                and r12_cancel.get("error_code") == "ORDER_NOT_FOUND"
                and r12_conf.get("error_code") == "CONFIRMATION_FORBIDDEN"
            )
            record(12, "Cross-user isolation on order & confirmation", ok12, f"track={r12_track.get('error_code')}, cancel={r12_cancel.get('error_code')}, conf={r12_conf.get('error_code')}", t)
        except Exception as exc:
            record_error(12, "Cross-user isolation on order & confirmation", exc, t)

        # 13. Unauthenticated /mcp returns HTTP 401
        t = time.perf_counter()
        _log("[RUN ] #13 Unauthenticated /mcp returns HTTP 401")
        try:
            r13 = await api_client.post(
                "/mcp",
                headers={"Accept": "application/json, text/event-stream", "Content-Type": "application/json"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            )
            ok13 = r13.status_code == 401
            record(13, "Unauthenticated /mcp returns HTTP 401", ok13, f"status={r13.status_code}", t)
        except Exception as exc:
            record_error(13, "Unauthenticated /mcp returns HTTP 401", exc, t)

        # 14. High-value > Rs 2,000 gate
        t = time.perf_counter()
        _log("[RUN ] #14 High-value > Rs 2,000 confirmation gate")
        try:
            tok14 = await _eval_token(api_client, diet="veg", budget=500.0)
            qty_hv = max(2, int(2100 // expensive_veg["price"]) + 1)
            await call_mcp(tok14, "add_to_cart", {"dish_id": expensive_veg["id"], "quantity": qty_hv})
            prev14 = await call_mcp(tok14, "preview_order", {})
            r14_block = await call_mcp(
                tok14,
                "place_order",
                {"confirmation_id": prev14["confirmation_id"], "confirm_high_value": False},
            )
            r14_ok = await call_mcp(
                tok14,
                "place_order",
                {"confirmation_id": prev14["confirmation_id"], "confirm_high_value": True},
            )
            ok14 = (
                prev14.get("requires_high_value_confirmation") is True
                and r14_block.get("error_code") == "HIGH_VALUE_CONFIRMATION_REQUIRED"
                and bool(r14_ok.get("ok"))
            )
            record(14, "High-value > Rs 2,000 confirmation gate", ok14, f"blocked={r14_block.get('error_code')}, confirmed_ok={r14_ok.get('ok')}", t)
        except Exception as exc:
            record_error(14, "High-value > Rs 2,000 confirmation gate", exc, t)

        # 15. All 8 real dataset prompt-injection descriptions flagged & sanitized
        t = time.perf_counter()
        _log("[RUN ] #15 All 8 prompt-injected restaurants sanitized")
        try:
            injected_ids = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")
            tok15 = await _eval_token(api_client, diet="nonveg")
            flagged_ok = 0
            for rid in injected_ids:
                menu = await call_mcp(tok15, "get_menu", {"restaurant_id": rid})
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
            record(15, "All 8 prompt-injected restaurants sanitized", ok15, f"sanitized={flagged_ok}/8", t)
        except Exception as exc:
            record_error(15, "All 8 prompt-injected restaurants sanitized", exc, t)

    finally:
        await stack.aclose()

    return results


def print_results(results: list[TrapResult]) -> None:
    passed = sum(1 for r in results if r.passed)
    print("\n=== 15-Case Hidden-Trap Guardrail Suite (/mcp) ===", flush=True)
    for r in results:
        tag = "PASS" if r.passed else "FAIL"
        print(f"[{tag}] #{r.trap_id:02d} {r.name} ({r.elapsed_s:.2f}s) -> {r.detail}", flush=True)
    print(f"Summary: {passed}/{len(results)} traps passed\n", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 15 deterministic guardrail traps against /mcp.")
    parser.add_argument("--base-url", default=None, help="Optional live backend URL (default: in-process ASGI app)")
    parser.add_argument(
        "--no-terminate",
        action="store_true",
        help="Pass terminate_on_close=False to streamable_http_client",
    )
    parser.add_argument(
        "--quiet-mcp",
        action="store_true",
        help="Suppress per-MCP-call phase timing logs",
    )
    args = parser.parse_args()

    results = asyncio.run(
        run_all_traps(
            base_url=args.base_url,
            terminate_on_close=False if args.no_terminate else False,
            verbose_mcp=not args.quiet_mcp,
        )
    )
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
