"""Authentication routes: registration, login, current user."""

import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.security import create_access_token, get_password_hash, verify_password
from app.models.user import Organization, User
from app.schemas.auth import Token, UserCreate, UserResponse

router = APIRouter(prefix="/auth", tags=["authentication"])

# Used to keep login timing similar for unknown users.
_DUMMY_HASH = get_password_hash("timing-equaliser-not-a-password")


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "org"


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, db: Session = Depends(get_db)):
    """Create a user with a personal organization. The first user is not made superuser."""
    existing = db.scalar(
        select(User).where(or_(User.email == payload.email.lower(), User.username == payload.username))
    )
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email or username already registered")

    base_slug = _slugify(payload.username)
    slug = base_slug
    counter = 1
    while db.scalar(select(Organization).where(Organization.slug == slug)):
        counter += 1
        slug = f"{base_slug}-{counter}"

    org = Organization(name=f"{payload.username}'s workspace", slug=slug)
    db.add(org)
    db.flush()

    user = User(
        email=payload.email.lower(),
        username=payload.username,
        hashed_password=get_password_hash(payload.password),
        full_name=payload.full_name,
        role="qa_engineer",
        is_active=True,
        is_superuser=False,
        organization_id=org.id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """Log in with username or email in the `username` field."""
    identifier = form_data.username.strip().lower()
    user = db.scalar(
        select(User).where(or_(User.email == identifier, User.username == form_data.username.strip()))
    )
    if user is None:
        verify_password(form_data.password, _DUMMY_HASH)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account is disabled")

    token = create_access_token(
        data={"sub": user.username, "user_id": user.id},
        expires_delta=timedelta(minutes=settings.access_token_minutes),
    )
    return {"access_token": token, "token_type": "bearer"}


@router.post("/logout")
def logout():
    """Tokens are stateless JWTs; the client discards its token. Expiry bounds reuse."""
    return {"message": "Logged out"}


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    return current_user
