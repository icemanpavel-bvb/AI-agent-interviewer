"""Вход в кабинет рекрутера: токен в заголовке Authorization (НФТ-01)."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import DbDep, UserDep
from app.core.config import settings
from app.core.security import new_token, verify_password
from app.models import AuthToken, User
from app.schemas.recruiter import LoginIn, LoginOut, UserOut

router = APIRouter()


def user_out(u: User) -> UserOut:
    return UserOut(id=u.id, email=u.email, name=u.name, can_edit_scenarios=u.can_edit_scenarios)


@router.post("/login", response_model=LoginOut)
def login(body: LoginIn, db: DbDep) -> LoginOut:
    with db.session() as s:
        user = s.scalar(select(User).where(User.email == body.email.strip().lower()))
        if user is None or not verify_password(body.password, user.password_hash):
            raise HTTPException(401, "Неверная почта или пароль")
        token, digest = new_token()
        s.add(
            AuthToken(
                token_hash=digest,
                user_id=user.id,
                expires_at=datetime.now(UTC) + timedelta(hours=settings.auth_ttl_hours),
            )
        )
        return LoginOut(token=token, user=user_out(user))


@router.get("/me", response_model=UserOut)
def me(user: UserDep) -> UserOut:
    return user_out(user)
