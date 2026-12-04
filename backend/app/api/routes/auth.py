"""Authentication: registration, login (OAuth2 password flow → JWT), current user."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import (
    DUMMY_HASH,
    create_access_token,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.models import User
from app.schemas.auth import RegisterRequest, TokenResponse, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: DbSession) -> User:
    """Create an account with the **viewer** role. An administrator can promote it
    (`PATCH /api/users/{id}`). Disable with `GEOHEAT_ALLOW_REGISTRATION=false`."""
    if not get_settings().allow_registration:
        raise AppError(403, "registration_disabled", "Self-registration is disabled")
    email = body.email.lower()
    if db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise AppError(409, "email_taken", "An account with this e-mail already exists")
    user = User(name=body.name, email=email, password_hash=hash_password(body.password), role="viewer")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession) -> TokenResponse:
    """OAuth2 password flow: send `username` (your e-mail) and `password` as form
    fields. Use the **Authorize** button in Swagger UI to log in interactively."""
    user = db.scalar(select(User).where(func.lower(User.email) == form.username.strip().lower()))
    # Always run one hash verification so response time doesn't reveal valid e-mails.
    ok = verify_password(form.password, user.password_hash if user else DUMMY_HASH)
    if not user or not ok or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect e-mail or password",
                            headers={"WWW-Authenticate": "Bearer"})
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(form.password)
        db.commit()
    token, expires_in = create_access_token(user.id, user.role)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> User:
    return user
