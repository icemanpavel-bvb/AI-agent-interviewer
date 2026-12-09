"""Общие зависимости эндпоинтов: БД, хранилище сессий, реестр моделей, Core, текущий рекрутер."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from app.core.config import settings
from app.core.security import hash_token
from app.core_client import CoreClient
from app.db import Database
from app.interview.store import SessionStore
from app.llm.registry import ModelRegistry
from app.models import AuthToken, User


def get_registry(request: Request) -> ModelRegistry:
    return request.app.state.registry


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_store(request: Request) -> SessionStore:
    return request.app.state.store


def get_core(request: Request) -> CoreClient:
    return request.app.state.core


def require_demo() -> None:
    if not settings.demo_mode:
        raise HTTPException(404, "Демо-режим выключен (DEMO_MODE=false)")


def current_user(
    db: Annotated[Database, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    """НФТ-01: кабинет — только по токену входа рекрутера (Authorization: Bearer …)."""
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(401, "Войдите в кабинет рекрутера")
    with db.session() as s:
        row = s.get(AuthToken, hash_token(token))
        expires = (
            row.expires_at.replace(tzinfo=UTC)
            if row and not row.expires_at.tzinfo
            else (row.expires_at if row else None)
        )
        if row is None or expires < datetime.now(UTC):
            raise HTTPException(401, "Сеанс истёк — войдите снова")
        user = s.get(User, row.user_id)
        s.expunge(user)
        return user


RegistryDep = Annotated[ModelRegistry, Depends(get_registry)]
DbDep = Annotated[Database, Depends(get_db)]
StoreDep = Annotated[SessionStore, Depends(get_store)]
CoreDep = Annotated[CoreClient, Depends(get_core)]
UserDep = Annotated[User, Depends(current_user)]
