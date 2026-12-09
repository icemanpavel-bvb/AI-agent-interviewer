"""Ответы об ошибках (НФТ-03): категория и понятное сообщение, без внутренних подробностей.

Категории: model, core, storage, pdf, notification, access, validation, conflict, expired.
В ответ никогда не попадают токены, ключи, трассировки стека и сырые ответы сервисов.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.core_client import CoreUnavailable
from app.llm.base import LLMUnavailable
from app.services.applications import Conflict, NotFound

log = logging.getLogger("app.errors")

CATEGORY_BY_STATUS = {
    401: "access",
    403: "access",
    404: "access",
    409: "conflict",
    410: "expired",
    422: "validation",
    503: "model",
}


def error(status: int, category: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status, content={"detail": message, "category": category, "ok": False}
    )


def install(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def _http(_: Request, e: HTTPException):
        detail = e.detail if isinstance(e.detail, str) else "Ошибка запроса"
        category = (e.headers or {}).get("X-Error-Category") or CATEGORY_BY_STATUS.get(
            e.status_code, "request"
        )
        return error(e.status_code, category, detail)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, e: RequestValidationError):
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", [])[1:])
        return error(
            422, "validation", f"Некорректные данные: {where} — {first.get('msg', '')}".strip()
        )

    @app.exception_handler(NotFound)
    async def _not_found(_: Request, e: NotFound):
        return error(404, "access", str(e))

    @app.exception_handler(Conflict)
    async def _conflict(_: Request, e: Conflict):
        return error(409, "conflict", str(e))

    @app.exception_handler(LLMUnavailable)
    async def _model(_: Request, e: LLMUnavailable):
        log.warning("модель недоступна: %s", e)
        return error(503, "model", "Модель недоступна, операция не выполнена — повторите позже.")

    @app.exception_handler(CoreUnavailable)
    async def _core(_: Request, e: CoreUnavailable):
        log.warning("Core недоступен: %s", e)
        return error(
            502, "core", "Платформа HireOS недоступна, операция не выполнена — повторите позже."
        )

    @app.exception_handler(SQLAlchemyError)
    async def _storage(_: Request, e: SQLAlchemyError):
        log.exception("ошибка хранилища")
        return error(500, "storage", "Ошибка хранилища данных, операция не выполнена.")
