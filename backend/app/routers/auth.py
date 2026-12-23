"""Authentication, profile, and eval token endpoints."""

from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import create_access_token, get_current_user, hash_password, verify_password
from app.database import get_db
from app.models import User
from app.schemas import (
    AuthResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    SignupRequest,
    UserOut,
    UserProfileUpdate,
)

router = APIRouter(tags=["auth"])


@router.post("/api/auth/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> AuthResponse:
    """Register a new customer account and return a JWT Bearer token."""
    email_norm = payload.email.strip().lower()
    existing = db.query(User).filter(func.lower(User.email) == email_norm).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=email_norm,
        password_hash=hash_password(payload.password),
        name=payload.name.strip(),
        address=payload.address.strip() or f"City Center, {payload.city.strip()}",
        city=payload.city.strip(),
        diet=payload.diet,
        allergens=payload.allergens,
        budget=payload.budget,
        is_eval_user=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, user.email, is_eval_user=False)
    return AuthResponse(token=token, user=UserOut.model_validate(user))


@router.post("/api/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    """Authenticate an existing account and return a JWT Bearer token."""
    email_norm = payload.email.strip().lower()
    user = db.query(User).filter(func.lower(User.email) == email_norm).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(user.id, user.email, is_eval_user=user.is_eval_user)
    return AuthResponse(token=token, user=UserOut.model_validate(user))


@router.get("/api/auth/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    """Return the authenticated user's profile."""
    return UserOut.model_validate(current_user)


@router.put("/api/auth/me", response_model=UserOut)
def update_me(
    payload: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    """Update the authenticated user's profile and dietary preferences."""
    if payload.name is not None:
        current_user.name = payload.name.strip()
    if payload.address is not None:
        current_user.address = payload.address.strip()
    if payload.city is not None:
        current_user.city = payload.city.strip()
    if payload.diet is not None:
        current_user.diet = payload.diet
    if payload.allergens is not None:
        current_user.allergens = payload.allergens
    if payload.budget is not None:
        current_user.budget = payload.budget

    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    return UserOut.model_validate(current_user)


@router.post("/api/eval/token", response_model=EvalTokenResponse)
def create_eval_token(payload: EvalTokenRequest, db: Session = Depends(get_db)) -> EvalTokenResponse:
    """Create a fresh isolated eval user with the exact requested profile and return a JWT."""
    unique_id = str(uuid.uuid4())
    city = payload.city.strip() or "Bengaluru"
    address = (payload.address or "").strip() or f"City Center, {city}"

    eval_user = User(
        id=unique_id,
        email=f"eval-{unique_id}@eval.twiggy.local",
        password_hash=hash_password(secrets.token_urlsafe(24)),
        name=f"Eval User ({payload.diet})",
        address=address,
        city=city,
        diet=payload.diet,
        allergens=payload.allergens,
        budget=float(payload.budget),
        is_eval_user=True,
    )
    db.add(eval_user)
    db.commit()
    db.refresh(eval_user)

    token = create_access_token(eval_user.id, eval_user.email, is_eval_user=True)
    return EvalTokenResponse(token=token)
