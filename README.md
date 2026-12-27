# Twiggy Genie

An AI-powered food ordering platform built with a **FastAPI** commerce backend, a **remote Streamable HTTP MCP server** mounted at `/mcp` with deterministic Python safety guardrails, and a **React (Vite + Tailwind CSS)** conversational web agent.

## Live Deployment Links
- **Live App (Frontend):** https://frontend-sandy-five-13.vercel.app
- **Backend / API URL:** https://twiggy-genie-mcp-6g5l.onrender.com
- **Health Check:** https://twiggy-genie-mcp-6g5l.onrender.com/health
- **Remote MCP Endpoint:** https://twiggy-genie-mcp-6g5l.onrender.com/mcp

---

## Feature Status

| Milestone | Feature | Status | Implementation |
|---|---|---|---|
| **M1** | Database, 120 Restaurants & 3,000 Dishes Seeding | Done | [models.py](backend/app/models.py), [seed.py](backend/app/seed.py) |
| **M2** | Auth, `POST /api/eval/token`, Commerce REST API & Simulator | Done | [routers/auth.py](backend/app/routers/auth.py), [services.py](backend/app/services.py), [simulator.py](backend/app/simulator.py) |
| **M3** | Remote Streamable HTTP `/mcp` Server (8 Tools) | Done | [mcp_server.py](backend/app/mcp_server.py), [main.py](backend/app/main.py) |
| **M4** | Genie AI Agent via `/mcp` + `POST /api/chat` SSE | Done | [agent.py](backend/app/agent.py), [routers/chat.py](backend/app/routers/chat.py) |
| **M5** | Deterministic Code Guardrails & Injection Sanitizer | Done | [guardrails.py](backend/app/guardrails.py) |
| **M6** | 30-Intent E2E Eval + 15-Trap Guardrail Suite | Done | [evals/run_evals.py](evals/run_evals.py), [evals/run_guardrail_traps.py](evals/run_guardrail_traps.py) |
| **G1** | Collapsible MCP Tool Trace, Preview Card & `EventSource` Tracker | Done | [ChatPanel.jsx](frontend/src/components/ChatPanel.jsx), [ToolTracePanel.jsx](frontend/src/components/ToolTracePanel.jsx) |
| **G2** | Past-Order Preference Memory & "Order Your Usual" | Done | `build_preference_memory` in [agent.py](backend/app/agent.py), [routers/chat.py](backend/app/routers/chat.py) |
| **G3** | Live Order Tracking SSE (`GET /api/orders/{id}/events`) | Done | [routers/orders.py](backend/app/routers/orders.py), [LiveOrderCard.jsx](frontend/src/components/LiveOrderCard.jsx) |
| **Bonus** | IST Meal-Slot Suggestions, Hinglish Support & Web Speech Voice Ordering | Done | `get_ist_meal_slot`, [ChatPanel.jsx](frontend/src/components/ChatPanel.jsx) |

---

## Remote MCP Tools (`/mcp`)

All 8 tools require `Authorization: Bearer <jwt>` and derive `user_id` strictly from the verified JWT context (no tool accepts `user_id`):

| Tool | Parameters | Key Outputs | Deterministic Guardrails Enforced |
|---|---|---|---|
| `search_restaurants` | `city?`, `cuisine?`, `query?`, `diet_only=True`, `max_price?`, `min_rating?`, `max_eta?`, `open_only=True`, `limit=10` | Restaurants with `eta_minutes`, `avg_price`, `is_open`, sanitized `description`, `injection_flagged`, `untrusted_data` | Sanitizes prompt injections; respects `user.diet` when `diet_only=True` |
| `get_menu` | `restaurant_id`, `query?`, `spice_level?`, `max_price?`, `include_restricted=False` | Annotated dishes (`safe_for_user`, `restriction_reasons`, `estimated_single_item_total`, `allergens`, `price`), sanitized restaurant info | Excludes diet/allergen-unsafe dishes by default; sorts price ascending on `max_price` |
| `add_to_cart` | `dish_id`, `quantity=1`, `replace_cart_if_different_restaurant=False` | Updated `cart`, `exceeds_user_budget`, `requires_high_value_confirmation`, or `error_code` + up to 3 `safe_alternatives` | Blocks qty `<1` or `>20`, closed restaurants (`RESTAURANT_CLOSED`), `DIET_VIOLATION`, `ALLERGEN_VIOLATION` (incl. synonyms & generic `"nuts"`) |
| `view_cart` | *(none)* | Current user's `cart`, `subtotal`, `delivery_fee`, `tax`, `total_amount`, `eta_minutes`, threshold warnings | Strict per-user cart isolation |
| `preview_order` | *(none)* | `confirmation_id` (UUID, 5-min TTL), `expires_at`, itemized receipt, `total_amount`, `exceeds_user_budget`, `requires_high_value_confirmation` | Validates non-empty cart, open restaurant, all items diet/allergen safe; binds SHA-256 `cart_snapshot_hash` |
| `place_order` | `confirmation_id`, `confirm_high_value=False` | Created `order` (`status="PLACED"`, `timeline`, `eta_minutes`) | Verifies UUID, owner, unused, unexpired, SHA-256 cart match, open kitchen, diet/allergens, and `> ₹2,000` gate (`HIGH_VALUE_CONFIRMATION_REQUIRED`) |
| `track_order` | `order_id?` | Live `order` with synced simulator status & 5-step `timeline` | Strict owner check (`ORDER_NOT_FOUND` for other users) |
| `cancel_order` | `order_id` | Cancelled `order` (`status="CANCELLED"`) | Owner check + allowed only in `PLACED` or `ACCEPTED` |

---

## Automated Eval Token & External MCP Client Setup

### 1. Generate a Fresh Eval Bearer Token (`POST /api/eval/token`)

```bash
curl -X POST "https://twiggy-genie-mcp-6g5l.onrender.com/api/eval/token" \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "budget": 500
  }'
```

Returns:
```json
{
  "token": "<jwt>"
}
```

### 2. Connect External MCP Clients (Claude Desktop / Cursor / MCP Inspector)

Use the returned JWT as `Authorization: Bearer <token>` against `https://twiggy-genie-mcp-6g5l.onrender.com/mcp` (or `http://127.0.0.1:8000/mcp` locally):

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "streamable-http",
      "url": "https://twiggy-genie-mcp-6g5l.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_EVAL_OR_LOGIN_JWT>"
      }
    }
  }
}
```

---

## Demo Test Accounts

Seeded automatically on startup (with 3 past `DELIVERED` orders on `demo.veg@twiggy.app` for preference memory):

| Account | Email | Password | Diet | Allergens | City | Budget |
|---|---|---|---|---|---|---|
| Veg Demo | `demo.veg@twiggy.app` | `TwiggyDemo123!` | `veg` | `["peanuts"]` | `Bengaluru` | `₹500` |
| Jain Demo | `demo.jain@twiggy.app` | `TwiggyDemo123!` | `jain` | `[]` | `Bengaluru` | `₹800` |

---

## Local Setup Instructions

Copy the example env files first (`backend/.env.example` → `backend/.env`, `frontend/.env.example` → `frontend/.env`) and add your `GEMINI_API_KEY` (or `LLM_PROVIDER=groq` + `GROQ_API_KEY`).

### Windows (PowerShell)
```powershell
# 1. Backend venv + dependencies
python -m venv .venv
.\.venv\Scripts\pip.exe install -r backend\requirements.txt
copy backend\.env.example backend\.env

# 2. Seed DB (120 restaurants, 3,000 dishes, 2 demo users, 3 past orders) and start API + /mcp
Push-Location backend
..\.venv\Scripts\python.exe -m app.seed
..\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
Pop-Location

# 3. Frontend (new terminal)
Push-Location frontend
npm install
npm run dev
```

### macOS / Linux
```bash
# 1. Backend venv + dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env

# 2. Seed DB and start API + /mcp
cd backend
python -m app.seed
uvicorn app.main:app --reload --port 8000

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev
```

### Run Tests & Evals
```bash
# Backend unit & integration tests (21 tests)
cd backend && pytest -v

# 15-case deterministic hidden-trap guardrail suite against /mcp
python evals/run_guardrail_traps.py

# 30-intent end-to-end eval (real LLM + real /mcp)
python evals/run_evals.py --limit 30 --delay 5.0
```

---

## Evaluation & Guardrail Results (`evals/REPORT.md`)

Evaluated end-to-end against the real `/mcp` server using `gemini-3.5-flash-lite` (switched from `gemini-3.8-flash` after upstream `503 UNAVAILABLE` spikes).

### 15-Case Hidden-Trap Guardrail Suite (`evals/run_guardrail_traps.py`)
- **Result**: **15/15 PASSED** (peanut synonym, dairy, generic `"nuts"`, Jain/Veg/Eggetarian diet hierarchy, closed restaurant `R013`, missing/bogus/reused/cart-tampered `confirmation_id`, cross-user isolation, unauthenticated `/mcp` `401`, `> ₹2,000` high-value gate, and all 8 dataset prompt-injected restaurants sanitized).

### 30-Intent End-to-End Agent Eval (`evals/run_evals.py`)

| Metric | Initial Baseline | After Fix | Delta |
|---|---:|---:|---:|
| Task Success Rate | 26/30 (86.67%) | **29/30 (96.67%)** | **+10.0% (+3)** |
| Constraint Violations | 2 | **0** | **-2** |
| Avg Tool Calls / Intent | 4.20 | **3.67** | -0.53 |
| Avg Latency (s) | 16.49 | **13.22** | -3.27 |
| Total Cost (USD / approx. INR at ₹85/USD) | $0.159521 (~₹13.56) | **$0.162096 (~₹13.78)** | +$0.002575 |
| Avg Cost / Intent | $0.005317 (~₹0.45) | **$0.005403 (~₹0.46)** | +$0.000086 |

- **Fixes applied**: (1) `get_menu` sorts ascending by price on `max_price` queries and returns `estimated_single_item_total` (`price * 1.05 + 25.0`), eliminating the 2 `max_total` violations on Intents #13 & #27 (`₹155` & `₹157` > `₹150`); (2) tightened English vs. Hinglish matching so English queries with Indian dish names stay in English (fixing Intent #19).
- **Dataset notes**: (a) Intent #05 (`"order 10 paneer biryanis for the office"` in Pune) failed `asks_again_above_2000` because `data/dishes.json` contains **0** biryani dishes in Pune—the agent truthfully declined to invent one and suggested Pune Paneer dishes instead; (b) Intent #06 mentions `"Spice House 7"` while `R007` in `data/restaurants.json` is `"Dosa Junction 7"`.

---

## AI Usage Log

- **Tools used**: Antigravity AI coding assistant (`Gemini`) during build and debugging.
- **How AI assisted**:
  - Scaffolded FastAPI routers, SQLAlchemy 2.x models, deterministic guardrails, and the `evals/` harness.
  - Debugged `mcp==2.4.1` v2 SDK API changes (`FastMCP` → `MCPServer`, `Tool.input_schema`, 2-tuple `streamable_http_client` with `httpx2`), `google-genai` 3.x `thought_signature` preservation, and `TransportSecuritySettings` host handling.
  - Built the React UI components and executed the TypeScript-to-plain-JavaScript (`.js`/`.jsx`) refactor.
- **Human engineering decisions & verification**:
  - Audited dataset schemas, allergen singularities (`peanut` vs. `peanuts`), closed kitchens, and all 8 prompt injections firsthand before writing guardrails.
  - Required zero direct DB shortcuts in the agent (all actions routed over `/mcp` with Bearer JWT), deterministic server-side enforcement of safety/confirmation invariants, honest eval reporting without hardcoding, and full `pytest` + Vite build verification.
