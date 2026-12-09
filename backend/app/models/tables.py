"""Таблицы БД. Время — UTC, строки ISO 8601 не используются: только DateTime."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator):
    """Время всегда с поясом UTC: SQLite возвращает его без пояса, и браузер принял бы его за местное."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value


def _ts(**kw):
    return mapped_column(UTCDateTime(), **kw)


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))


class User(Base):
    """Пользователь кабинета: рекрутер организации."""

    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="recruiter")
    # Право настраивать сценарии вакансий (ФТ-01).
    can_edit_scenarios: Mapped[bool] = mapped_column(Boolean, default=True)
    password_hash: Mapped[str] = mapped_column(String(300))


class AuthToken(Base):
    __tablename__ = "auth_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = _ts()


class Vacancy(Base):
    __tablename__ = "vacancies"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = _ts(default=utcnow)


class ScenarioVersion(Base):
    """Сценарий вакансии (ФТ-01). Опубликованная версия неизменна; правки — новый черновик (ПР-03)."""

    __tablename__ = "scenario_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id"))
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | published | archived
    data: Mapped[dict] = mapped_column(JSON)
    content_hash: Mapped[str] = mapped_column(String(12), default="")
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = _ts(default=utcnow)
    published_at: Mapped[datetime | None] = _ts(nullable=True)
    __table_args__ = (UniqueConstraint("vacancy_id", "number"),)


class Candidate(Base):
    __tablename__ = "candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    full_name: Mapped[str] = mapped_column(String(300))
    email: Mapped[str] = mapped_column(String(200), default="")
    resume: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = _ts(default=utcnow)


class Application(Base):
    """Отклик кандидата на вакансию — основная единица обработки (ТЗ, раздел 3)."""

    __tablename__ = "applications"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"))
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id"))
    recruiter_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="NEW")
    postponed_until: Mapped[datetime | None] = _ts(nullable=True)
    reminder_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts(default=utcnow)
    updated_at: Mapped[datetime] = _ts(default=utcnow, onupdate=utcnow)

    candidate: Mapped[Candidate] = relationship()
    vacancy: Mapped[Vacancy] = relationship()


class InterviewSession(Base):
    """Сессия интервью: по отклику (рабочий контур) или демо (application_id пуст)."""

    __tablename__ = "interview_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    # В БД хранится только хэш токена из ссылки (сама ссылка — у кандидата).
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"), nullable=True)
    scenario_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("scenario_versions.id"), nullable=True
    )
    demo: Mapped[bool] = mapped_column(Boolean, default=False)
    model_id: Mapped[str] = mapped_column(String(200), default="local")
    invited_at: Mapped[datetime] = _ts(default=utcnow)
    expires_at: Mapped[datetime] = _ts()
    closed: Mapped[bool] = mapped_column(Boolean, default=False)  # отказ, завершение, отзыв ссылки
    # Состояние диалога (InterviewRunner без провайдера модели). Только этот сервер пишет и читает.
    runner_blob: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = _ts(default=utcnow, onupdate=utcnow)


class ProcessedRequest(Base):
    """НФТ-02: повтор запроса с тем же идентификатором не создаёт дубликатов."""

    __tablename__ = "processed_requests"
    session_id: Mapped[int] = mapped_column(ForeignKey("interview_sessions.id"), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    body_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _ts(default=utcnow)


class Protocol(Base):
    """Версия протокола (ФТ-05, ФТ-06): JSON хранится, PDF строится из него же."""

    __tablename__ = "protocols"
    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("interview_sessions.id"))
    version: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON)
    content_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _ts(default=utcnow)
    __table_args__ = (UniqueConstraint("application_id", "version"),)


class Correction(Base):
    """ФТ-06: исправление балла и обоснования рекрутером. Ответы кандидата не меняются."""

    __tablename__ = "corrections"
    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"))
    criterion_id: Mapped[str] = mapped_column(String(50))
    old_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    old_justification: Mapped[str] = mapped_column(Text, default="")
    new_justification: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts(default=utcnow)
    author: Mapped[User] = relationship()


class Decision(Base):
    """ФТ-07, ПР-02: приглашение или отказ уходят только после явного подтверждения текста."""

    __tablename__ = "decisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"))
    action: Mapped[str] = mapped_column(String(20))  # invite | reject | postpone
    message: Mapped[str] = mapped_column(Text, default="")
    # Хэш текста, который подтвердил рекрутер. Текст изменился — нужно подтвердить заново.
    confirmed_hash: Mapped[str] = mapped_column(String(64), default="")
    confirmed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    confirmed_at: Mapped[datetime | None] = _ts(nullable=True)
    sent_at: Mapped[datetime | None] = _ts(nullable=True)
    postpone_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts(default=utcnow)


class Notification(Base):
    """ФТ-08, ФТ-09: уведомления рекрутеру (доставляет Core; в заглушке — список в кабинете)."""

    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"), nullable=True)
    kind: Mapped[str] = mapped_column(
        String(30)
    )  # protocol_ready | postponed_due | protocol_failed
    text: Mapped[str] = mapped_column(Text)
    link: Mapped[str] = mapped_column(String(300), default="")
    dedupe_key: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = _ts(default=utcnow)
    read_at: Mapped[datetime | None] = _ts(nullable=True)


class CoreMessage(Base):
    """Сообщения кандидату через Core (приглашение, решение). В заглушке — журнал «отправленного»."""

    __tablename__ = "core_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"))
    kind: Mapped[str] = mapped_column(String(20))  # invitation | decision
    recipient: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = _ts(default=utcnow)


class LLMTrace(Base):
    """НФТ-04: каждая попытка ИИ-анализа с уникальным идентификатором и связью с откликом."""

    __tablename__ = "llm_traces"
    trace_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("interview_sessions.id"))
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"), nullable=True)
    purpose: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(200))
    prompt_version: Mapped[str] = mapped_column(String(60))
    scenario_version: Mapped[str] = mapped_column(String(12), default="")
    question_id: Mapped[str] = mapped_column(String(20), default="")
    started_at: Mapped[str] = mapped_column(String(40))
    latency_ms: Mapped[int] = mapped_column(Integer)
    ok: Mapped[bool] = mapped_column(Boolean)
    attempts: Mapped[int] = mapped_column(Integer)
    error: Mapped[str] = mapped_column(Text, default="")
