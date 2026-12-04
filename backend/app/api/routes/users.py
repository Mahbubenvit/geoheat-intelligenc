"""User administration (admin only)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query
from sqlalchemy import func, or_, select

from app.api.deps import AdminUser, DbSession, Pagination
from app.core.errors import AppError, not_found
from app.models import User
from app.schemas.auth import UserAdminUpdate, UserOut
from app.schemas.common import Page
from app.services.places import like_prefix

router = APIRouter(prefix="/users", tags=["users (admin)"])


@router.get("", response_model=Page[UserOut])
def list_users(
    _: AdminUser, db: DbSession, page: Pagination,
    role: Literal["viewer", "analyst", "admin"] | None = None,
    q: Annotated[str | None, Query(max_length=100, description="Match name or e-mail")] = None,
):
    stmt = select(User)
    if role:
        stmt = stmt.where(User.role == role)
    if q:
        like = "%" + like_prefix(q.lower())
        stmt = stmt.where(or_(func.lower(User.email).like(like, escape="\\"),
                              func.lower(User.name).like(like, escape="\\")))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(User.id).limit(page.limit).offset(page.offset)).all()
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserAdminUpdate, admin: AdminUser, db: DbSession) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise not_found("User", user_id)
    if user.id == admin.id and (body.role not in (None, "admin") or body.is_active is False):
        raise AppError(409, "self_lockout", "Admins cannot demote or deactivate themselves")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return user
