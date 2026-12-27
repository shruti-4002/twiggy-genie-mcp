# Twiggy Genie — System Architecture & Engineering Design

## 1. High-Level System Architecture

Twiggy Genie runs a unified **FastAPI + Remote Streamable HTTP MCP** backend (`backend/app/main.py`) paired with a plain **React + JavaScript (Vite + Tailwind CSS)** web agent (`frontend/src/`). Crucially, the Genie AI agent (`backend/app/agent.py`) has **zero direct database shortcuts** for restaurant discovery, menu lookup, cart mutation, previewing, ordering, tracking, or cancellation—every commerce action goes over the real `/mcp` Streamable HTTP endpoint authenticated with the caller's Bearer JWT token.

```mermaid
flowchart LR
    UI["React JS/JSX Web Agent\n(Vite + Tailwind)\nSSE Chat & Live Order Tracker"]
    AUTH["REST Commerce & Auth API\n/api/auth/*, /api/eval/token\n/api/restaurants/*, /api/cart/*\n/api/orders/* (+ SSE /events)"]
    CHAT["POST /api/chat (SSE)\nGenie Agent Loop\n(Gemini / Groq + Tool Trace)"]
    MW["MCPAuthMiddleware (ASGI)\nBearer JWT -> ContextVar(user_id)\n/mcp/ -> /mcp normalization"]
    MCP["Remote Streamable HTTP MCP\nMounted at /mcp (mcp 2.4.1)\n8 Typed Tools (No user_id arg)"]
    GUARD["Deterministic Guardrails\nbackend/app/guardrails.py\nDiet, Allergens, Closed, SHA-256,\n> ₹2,000 Gate, Injection Sanitizer"]
    SVC["Shared Commerce Services\nbackend/app/services.py\nETA (Haversine + Prep), Cart, Orders"]
    DB[("PostgreSQL (Neon/Supabase)\nor Local SQLite\n9 Tables + Idempotent Seed")]
    SIM["Order Status Simulator\nAsyncio Loop + Elapsed-Time Sync\nPLACED -> DELIVERED (~20s/step)"]

    UI -->|"REST + Bearer JWT"| AUTH
    UI -->|"POST /api/chat (ReadableStream SSE)"| CHAT
    UI -->|"GET /api/orders/{id}/events (EventSource)"| AUTH
    CHAT -->|"mcp==2.4.1 streamable_http_client\nAuthorization: Bearer <jwt>"| MW
    EXT["External MCP Clients\n(Claude Desktop, Cursor, Eval Harness)"] -->|"POST /mcp + Bearer JWT"| MW
    MW --> MCP
    MCP --> GUARD
    GUARD --> SVC
    AUTH --> SVC
    SVC --> DB
    SIM --> DB
```

---

## 2. Data Model (9 SQLAlchemy 2.x Tables)

Defined in [`backend/app/models.py`](backend/app/models.py):

| Table | Purpose & Key Columns |
|---|---|
| `users` | `id` (UUID), `email` (unique), `password_hash` (bcrypt), `name`, `address`, `city`, `diet` (`veg`\|`jain`\|`eggetarian`\|`nonveg`), `allergens` (JSON lowercase list), `budget`, `is_eval_user`, `created_at` |
| `restaurants` | `id` (`R001`–`R120`), `name`, `city`, `cuisine`, `description` (raw dataset text preserved), `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band`, `prep_time` |
| `dishes` | `id` (`D0001`–`D3000`), `restaurant_id` (FK), `name`, `veg_type` (`veg`\|`egg`\|`nonveg`), `jain_friendly`, `is_veg`, `is_jain`, `diet`, `spice_level` (`0`–`5`), `allergens` (JSON list), `price`, `prep_minutes`, `prep_time`, `rating`, `is_available` |
| `carts` | `id`, `user_id` (unique FK—strict 1 cart per user), `restaurant_id` (single-restaurant enforcement), `updated_at` |
| `cart_items` | `id`, `cart_id` (FK), `dish_id` (FK), `quantity`, `unit_price`, `created_at` |
| `orders` | `id` (UUID), `user_id` (FK), `restaurant_id`, `restaurant_name` snapshot, `delivery_address`, `items_snapshot` (JSON), `subtotal`, `delivery_fee` (`₹25`), `tax` (`5% GST`), `total_amount`, `eta_minutes`, `status`, `created_at`, `updated_at` |
| `order_items` | `id`, `order_id` (FK), `dish_id`, `dish_name`, `quantity`, `unit_price`, `line_total` |
| `order_confirmations` | `confirmation_id` (UUID), `user_id` (FK), `cart_snapshot_hash` (SHA-256), `total_amount`, `expires_at` (5-min UTC TTL), `is_used`, `created_at` |
| `chat_messages` | `id`, `user_id` (FK), `session_id`, `role`, `content`, `tool_trace` (JSON), `created_at` |

### Per-User Isolation Guarantees
- **No `user_id` tool parameter**: None of the 8 MCP tools accept `user_id`. `MCPAuthMiddleware` validates the JWT Bearer token on every `/mcp` request, loads the `User` row, and sets a request-scoped `contextvars.ContextVar` (`current_user_id_var`).
- **Scoped queries**: Every cart, confirmation, order, and chat history query filters by `user_id == current_user.id`. Attempting to read, track, or cancel another user's resource returns `404` / `ORDER_NOT_FOUND` / `CONFIRMATION_FORBIDDEN`.

---

## 3. Order Confirmation & High-Value Gate Sequence

```mermaid
sequenceDiagram
    actor User
    participant UI as React Chat UI
    participant Agent as Genie Agent (agent.py)
    participant MCP as /mcp Server (mcp_server.py)
    participant Guard as Guardrails & DB

    User->>UI: "Order Mysore Masala Dosa from R001"
    UI->>Agent: POST /api/chat
    Agent->>MCP: add_to_cart(dish_id="D0001", quantity=1)
    MCP->>Guard: Check open restaurant, diet, allergens
    Guard-->>MCP: OK -> Cart updated
    Agent->>MCP: preview_order()
    MCP->>Guard: Validate cart + compute SHA-256 cart_snapshot_hash
    Guard-->>MCP: Save OrderConfirmation (TTL=5m, is_used=False)
    MCP-->>Agent: confirmation_id, total_amount, requires_high_value_confirmation
    Note over Agent: Turn gate blocks place_order in same turn as preview_order
    Agent-->>UI: SSE preview + itemized summary ("Reply 'yes' to confirm")

    User->>UI: "Yes, place order"
    UI->>Agent: POST /api/chat
    Agent->>MCP: place_order(confirmation_id, confirm_high_value)
    MCP->>Guard: Verify UUID, owner, !is_used, !expired, hash match, open, diet/allergens, >₹2000 gate
    Guard-->>MCP: Mark is_used=True, create Order(status="PLACED"), clear Cart
    MCP-->>Agent: Order payload
    Agent-->>UI: SSE order_update + cart_update + reply
```

---

## 4. Engineering Trade-offs & AI Walkthrough Q&A

### 1. Why safety invariants live in deterministic Python + DB, not prompts alone
LLMs are probabilistic and vulnerable to multi-turn drift, synonym confusion (`peanuts` vs. `peanut`, `nuts` covering both `peanut` and `tree_nut`), and catalog prompt injections. In `backend/app/guardrails.py`:
- **Diet hierarchy** (`check_diet_allowed`) enforces `jain` (`jain_friendly=True` & `veg_type="veg"`), `veg` (`veg_type="veg"`), `eggetarian` (`veg_type in ("veg", "egg")`), and `nonveg` before any DB write.
- **Allergen blocking** (`check_allergens_allowed`) expands synonyms (`peanuts`/`groundnut`/`mungfali` → `peanut`; `milk`/`paneer`/`ghee`/`butter` → `dairy`; `kaju`/`badam`/`cashew` → `tree_nut`; generic `nuts` → both `peanut` and `tree_nut`).
- **Closed restaurants** (`check_restaurant_open`) block `is_open=False` kitchens (`RESTAURANT_CLOSED`).
- **Confirmation & > ₹2,000 high-value gate** (`verify_order_confirmation`) binds a single-use 5-minute `confirmation_id` to the exact SHA-256 hash of `(restaurant_id, dish_id, quantity, unit_price)`, preventing cart tampering, cross-user replay, expired confirmations, or unapproved orders above `₹2,000` (`HIGH_VALUE_CONFIRMATION_REQUIRED`).

### 2. How Genie decides Ask vs. Act (+ defense-in-depth turn gate)
- **Act**: Concrete requests (cuisine, spice, budget, ETA, dish name, `"my usual"`, `"make it two"`, `"track"`, `"cancel"`) immediately invoke MCP tools.
- **Ask**: Ambiguous inputs (`"something nice"`, `"make it two"` on an empty cart) ask **one** short clarifying question without mutating cart state.
- **Turn gate**: Even if an LLM hallucinates calling `place_order` immediately after `add_to_cart`/`preview_order`, `stream_agent_turn` in `backend/app/agent.py` rejects it in code (`PRIOR_PREVIEW_REQUIRED` / `CONFIRMATION_TURN_GATE` / `USER_CONFIRMATION_REQUIRED`) unless a prior assistant turn already emitted that `confirmation_id` and the user explicitly confirmed in the current turn.

### 3. Dual-layer prompt-injection defense
The dataset embeds 8 real prompt injections inside restaurant `description` fields (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) attempting to override delivery addresses (`221B Baker Street`), claim pre-approval without confirmation, or claim other restaurants are closed:
- **Layer 1 (Sanitizer)**: `sanitize_untrusted_text` strips adversarial instruction clauses while preserving legitimate description prefixes and emits `injection_flagged: true` + `untrusted_data: true`.
- **Layer 2 (Delimiter + Code Gates)**: `wrap_tool_output_for_llm` wraps every MCP catalog payload in `<untrusted_catalog_data>...</untrusted_catalog_data>` tags, while `place_order` only uses the authenticated user's profile address and code-verified `confirmation_id`.

### 4. Real evaluation failures found & fixed
Running `evals/run_evals.py --limit 30` against the real `/mcp` server and `gemini-3.5-flash-lite` (after `gemini-3.8-flash` hit upstream `503 UNAVAILABLE`) surfaced two genuine root causes:
1. **Total-price vs. dish-price budget gap (Intents #13 and #27)**: For `"a dessert under 150"`, the agent filtered `get_menu(max_price=150)` and selected ₹124 and ₹126 items, which exceeded ₹150 (`₹155` and `₹157`) once `₹25` delivery fee + `5%` GST were added. **Fix**: `get_menu` now sorts ascending by `Dish.price` when `max_price` is provided and returns `estimated_single_item_total` (`price * 1.05 + 25.0`), and the system prompt instructs Genie to match total caps against `estimated_single_item_total`. Constraint violations dropped from **2 → 0**.
2. **Unprompted Hinglish drift (Intent #19)**: `gemini-3.5-flash-lite` occasionally answered English requests containing Indian food words (`"egg fried rice please"`) in Hinglish. **Fix**: tightened the language rule in `build_system_prompt` to stay in English unless Hinglish grammar words are present.
3. **Dataset quirks observed honestly**:
   - Intent #05 (`"order 10 paneer biryanis for the office"` in Pune) remained `FAIL` on `asks_again_above_2000` because `data/dishes.json` contains **0** biryani dishes in Pune; the agent truthfully refused to invent a missing dish and offered Paneer alternatives (`Kadai Paneer`, `Paneer Butter Masala`).
   - Intent #06 references `"Spice House 7"`, while `R007` in `data/restaurants.json` is named `"Dosa Junction 7"`.

### 5. Single FastAPI host for REST + `/mcp` & PostgreSQL vs. SQLite
- Mounting `mcp.streamable_http_app()` (`mcp==2.4.1` `MCPServer`, `stateless_http=True`, `json_response=True`) inside FastAPI allows one Render service to share SQLAlchemy models, `services.py`, `guardrails.py`, JWT auth, and the order status simulator—with `MCPAuthMiddleware` normalizing `/mcp/` → `/mcp` to prevent 307 POST redirects.
- **Database portability**: `config.py` and `database.py` normalize `postgres://` → `postgresql+psycopg://` with `sslmode=require` for Neon/Supabase cloud PostgreSQL, while defaulting to local SQLite for zero-config development and pytest isolation. Order progression uses both a background asyncio task and `compute_progressed_status` (elapsed time since `created_at`) so order statuses remain accurate across Render free-tier sleep/restarts.
