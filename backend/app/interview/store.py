"""Хранилище сессий интервью в БД (D-016; раньше — файлы storage/demo_sessions, D-008/D-009).

Состояние диалога — pickle InterviewRunner без провайдера модели (его подставляет API при
загрузке). Сохраняется после каждого хода, поэтому прерванное интервью продолжается с того же
места (ФТ-03, НФТ-02). Вместе с состоянием сохраняются новые записи трассировки (НФТ-04).

Токен из ссылки в БД не хранится — только его SHA-256.
"""

from __future__ import annotations

import logging
import pickle
import re
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from app.core.security import hash_token, new_token
from app.db import Database
from app.interview.runner import InterviewRunner
from app.models import InterviewSession, LLMTrace

log = logging.getLogger("app.store")

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
DEMO_TTL = timedelta(hours=6)


def utcnow() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite возвращает время без пояса


@dataclass
class SessionEntry:
    id: int
    runner: InterviewRunner
    application_id: int | None
    demo: bool
    model_id: str
    expires_at: datetime
    closed: bool
    token: str = ""  # известен только при создании (дальше — только хэш)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def expired(self) -> bool:
        """Ссылка истекла (ФТ-02): завершённое интервью остаётся доступным для просмотра."""
        return not self.runner.finished and utcnow() > _aware(self.expires_at)


class SessionStore:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._locks: dict[int, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, session_id: int) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(session_id, threading.Lock())

    def create(
        self,
        runner: InterviewRunner,
        *,
        ttl: timedelta,
        demo: bool = False,
        application_id: int | None = None,
        scenario_version_id: int | None = None,
        model_id: str = "local",
    ) -> SessionEntry:
        token, digest = new_token()
        now = utcnow()
        with self.db.session() as s:
            row = InterviewSession(
                token_hash=digest,
                application_id=application_id,
                demo=demo,
                model_id=model_id,
                scenario_version_id=scenario_version_id,
                invited_at=now,
                expires_at=now + ttl,
                runner_blob=pickle.dumps(runner),
            )
            s.add(row)
            s.flush()
            runner.trace_context = {
                **runner.trace_context,
                "session_id": row.id,
                "application_id": application_id,
            }
            row.runner_blob = pickle.dumps(runner)
            entry = self._entry(row, runner)
        entry.token = token
        return entry

    def get(self, token: str) -> SessionEntry | None:
        if not TOKEN_RE.match(token or ""):
            return None
        with self.db.session() as s:
            row = s.query(InterviewSession).filter_by(token_hash=hash_token(token)).one_or_none()
            if row is None:
                return None
            entry = self._entry(row, pickle.loads(row.runner_blob))
        entry.token = token
        return entry

    def get_by_id(self, session_id: int) -> SessionEntry | None:
        with self.db.session() as s:
            row = s.get(InterviewSession, session_id)
            return self._entry(row, pickle.loads(row.runner_blob)) if row else None

    def save(self, entry: SessionEntry) -> None:
        """Состояние и новые записи трассировки — в одной транзакции."""
        r = entry.runner
        saved = getattr(r, "traces_saved", 0)
        new_calls = r.llm_log[saved:]
        r.traces_saved = len(r.llm_log)
        with self.db.session() as s:
            row = s.get(InterviewSession, entry.id)
            row.runner_blob = pickle.dumps(r)
            row.closed = entry.closed
            if entry.demo:  # демо живёт 6 часов с последней активности
                row.expires_at = utcnow() + DEMO_TTL
            for c in new_calls:
                if s.get(LLMTrace, c.trace_id):
                    continue
                s.add(
                    LLMTrace(
                        trace_id=c.trace_id,
                        session_id=entry.id,
                        application_id=entry.application_id,
                        purpose=c.purpose,
                        model=c.model,
                        prompt_version=c.prompt_version,
                        scenario_version=getattr(r, "scenario_version", ""),
                        started_at=c.started_at,
                        latency_ms=c.latency_ms,
                        ok=c.valid_json,
                        attempts=c.attempts,
                        error=c.error,
                    )
                )

    def lock(self, entry: SessionEntry) -> threading.Lock:
        """Один ход за раз: второй запрос, пока модель думает над первым, получит 409."""
        return self._lock(entry.id)

    def _entry(self, row: InterviewSession, runner: InterviewRunner) -> SessionEntry:
        return SessionEntry(
            id=row.id,
            runner=runner,
            application_id=row.application_id,
            demo=row.demo,
            model_id=row.model_id,
            expires_at=row.expires_at,
            closed=row.closed,
            lock=self._lock(row.id),
        )
