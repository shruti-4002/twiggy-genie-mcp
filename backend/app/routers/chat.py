"""Streaming chat, conversation history, and time-of-day suggestions endpoints."""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agent import build_preference_memory, get_ist_meal_slot, stream_agent_turn
from app.auth import bearer_scheme, get_current_user
from app.database import get_db
from app.models import ChatMessage, User

router = APIRouter(tags=["chat"])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None


class ChatMessageOut(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    tool_trace: dict | list | None = None
    created_at: datetime


def _format_sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.post("/api/chat")
async def chat_stream(
    request: Request,
    payload: ChatRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Stream Genie AI agent turns as Server-Sent Events (SSE)."""
    raw_token = credentials.credentials if credentials else ""
    llm_override = getattr(request.app.state, "llm_provider_override", None)
    mcp_url_override = getattr(request.app.state, "mcp_url_override", None)
    http_client_factory = getattr(request.app.state, "mcp_http_client_factory", None)
    custom_http_client = http_client_factory(raw_token) if http_client_factory else None

    async def event_generator():
        try:
            async for item in stream_agent_turn(
                db=db,
                user=current_user,
                token=raw_token,
                message=payload.message,
                session_id=payload.session_id,
                llm_provider=llm_override,
                mcp_url=mcp_url_override,
                http_client=custom_http_client,
            ):
                yield _format_sse(item["event"], item["data"])
        finally:
            if custom_http_client is not None:
                await custom_http_client.aclose()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/api/chat/history", response_model=list[ChatMessageOut])
def get_chat_history(
    session_id: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ChatMessageOut]:
    """Return chat messages isolated strictly to the authenticated user (and optional session_id)."""
    query = db.query(ChatMessage).filter(ChatMessage.user_id == current_user.id)
    if session_id:
        query = query.filter(ChatMessage.session_id == session_id)
    rows = query.order_by(ChatMessage.created_at.asc()).all()
    return [
        ChatMessageOut(
            id=row.id,
            session_id=row.session_id,
            role=row.role,
            content=row.content,
            tool_trace=row.tool_trace,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.delete("/api/chat/history")
def delete_chat_history(
    session_id: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Delete chat history strictly for the authenticated user (optionally scoped to session_id)."""
    query = db.query(ChatMessage).filter(ChatMessage.user_id == current_user.id)
    if session_id:
        query = query.filter(ChatMessage.session_id == session_id)
    deleted_count = query.delete(synchronize_session=False)
    db.commit()
    return {"ok": True, "deleted": deleted_count}


@router.get("/api/suggestions")
def get_suggestions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return IST time-of-day greeting, tailored prompt chips, and user's usual order summary."""
    meal_slot, greeting_prefix = get_ist_meal_slot()
    memory = build_preference_memory(db, current_user.id)

    diet_label = current_user.diet
    city = current_user.city
    budget = int(current_user.budget)
    allergens = list(current_user.allergens or [])

    slot_dish_hint = {
        "Breakfast": f"Quick {diet_label} breakfast in {city} under ₹{min(budget, 300)}",
        "Lunch": f"Top rated {diet_label} lunch in {city} under ₹{budget}",
        "Evening Snacks": f"Spicy {diet_label} evening snacks in {city} under ₹{min(budget, 350)}",
        "Dinner": f"Comforting {diet_label} dinner in {city} under ₹{budget}",
        "Late Night": f"Open late-night {diet_label} spots in {city} right now",
    }[meal_slot]

    hinglish_chip = (
        f"Bhai {city} mein koi mast {diet_label} khana dikhao ₹{budget} ke andar"
    )

    if allergens:
        first_allergen = allergens[0]
        guardrail_chip = f"Try adding a dish with {first_allergen} to test my allergen safety guard"
    else:
        guardrail_chip = f"Order from a closed restaurant in {city} to test safety guardrails"

    if memory.get("has_history") and memory.get("usual_order"):
        usual_rest = memory["usual_order"]["restaurant_name"]
        fourth_chip = f"Order my usual from {usual_rest}"
    else:
        fourth_chip = f"Fastest {diet_label} delivery in {city} under 30 mins"

    chips = [
        {"label": f"{meal_slot} pick", "prompt": slot_dish_hint, "kind": "meal_slot"},
        {"label": "Hinglish", "prompt": hinglish_chip, "kind": "hinglish"},
        {"label": "Safety test", "prompt": guardrail_chip, "kind": "guardrail"},
        {
            "label": "Your usual" if memory.get("has_history") else "Fast delivery",
            "prompt": fourth_chip,
            "kind": "usual" if memory.get("has_history") else "fast",
        },
    ]

    return {
        "meal_slot": meal_slot,
        "greeting": f"{greeting_prefix}, {current_user.name.split()[0]}! Ready for {meal_slot.lower()} in {city}?",
        "city": city,
        "diet": diet_label,
        "allergens": allergens,
        "budget": current_user.budget,
        "chips": chips,
        "usual_order": memory.get("usual_order"),
        "preference_memory": memory,
    }
