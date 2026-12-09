"""Точка входа FastAPI.

Запуск для разработки (из папки backend):
    DEMO_MODE=true uvicorn app.main:app --reload

При DEMO_MODE модель прогревается в фоне при старте, чтобы первый ответ в чате не ждал ~30 с.
"""

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import errors
from app.api.v1 import router as api_v1
from app.core.config import ROOT, settings
from app.core_client import LocalCore
from app.db import Database
from app.interview.store import SessionStore
from app.jobs.scheduler import Sweeper
from app.llm.base import LLMError
from app.llm.ollama import OllamaProvider
from app.llm.registry import ModelRegistry
from app.services.applications import sweep
from app.services.seed import seed

log = logging.getLogger("app")


def make_provider() -> OllamaProvider:
    return OllamaProvider(
        settings.llm_model,
        settings.ollama_url,
        temperature=settings.llm_temperature,
        num_ctx=settings.llm_num_ctx,
        num_predict=settings.llm_num_predict,
    )


def _warmup(provider: OllamaProvider) -> None:
    try:
        provider.warmup()
        log.info("модель %s прогрета", provider.model)
    except LLMError as e:
        log.warning("прогрев модели не удался: %s", e)


def setup(app: FastAPI, db: Database) -> None:
    """Состояние приложения: БД, хранилище сессий, заглушка Core, реестр моделей."""
    db.create_all()
    if settings.seed_demo_data:
        seed(db)
    app.state.db = db
    app.state.store = SessionStore(db)
    app.state.core = LocalCore()
    if not hasattr(app.state, "registry"):
        app.state.registry = ModelRegistry(
            make_provider(), ROOT / settings.llm_keys_file, max_tokens=settings.llm_cloud_max_tokens
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup(app, Database(settings.database_url))
    if settings.llm_warmup_on_start and settings.demo_mode:
        threading.Thread(target=_warmup, args=(app.state.registry.local,), daemon=True).start()
    st = app.state
    sweeper = Sweeper(
        settings.sweep_interval_seconds, lambda: sweep(st.db, st.store, st.registry, st.core)
    )
    sweeper.start()
    yield
    sweeper.stop()


app = FastAPI(title="HireOS AI Interviewer", version="0.3.0", lifespan=lifespan)
errors.install(app)
app.include_router(api_v1, prefix="/api/v1")
