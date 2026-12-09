"""Интерфейс к HireOS Core и его локальная заглушка (ТЗ v3, раздел 3; D-017).

Core в рабочем контуре: контекст кандидата, вакансии и отклика; доставка приглашений, сообщений
и уведомлений; хранение статусов. Платформы у команды нет, поэтому LocalCore выполняет те же
операции над своей БД: «отправленные» сообщения кандидату пишутся в журнал core_messages,
уведомления рекрутеру — в notifications (видны в кабинете). Агент работает только через этот
интерфейс, поэтому замена заглушки на настоящий Core не меняет агентскую часть.

Идемпотентность (НФТ-02): у каждой операции отправки есть ключ; повтор с тем же ключом
не создаёт второе сообщение. Ошибка Core — CoreUnavailable: операция не подтверждается.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Application, CoreMessage, Notification


class CoreUnavailable(RuntimeError):
    """Core не ответил: операцию нужно повторить, успех не подтверждается."""


@dataclass
class ApplicationContext:
    application_id: int
    candidate_name: str
    candidate_email: str
    resume: str
    vacancy_title: str
    vacancy_description: str


class CoreClient(Protocol):
    def context(self, s: Session, application_id: int) -> ApplicationContext: ...

    def send_to_candidate(
        self, s: Session, application_id: int, kind: str, body: str, key: str
    ) -> CoreMessage: ...

    def notify_recruiter(
        self, s: Session, application_id: int, kind: str, text: str, link: str, key: str
    ) -> Notification: ...


class LocalCore:
    """Заглушка Core поверх той же БД. fail=True — имитация отказа (для проверок Т-03)."""

    def __init__(self) -> None:
        self.fail = False

    def _check(self) -> None:
        if self.fail:
            raise CoreUnavailable("HireOS Core недоступен")

    def context(self, s: Session, application_id: int) -> ApplicationContext:
        self._check()
        app = s.get(Application, application_id)
        if app is None:
            raise KeyError(application_id)
        return ApplicationContext(
            application_id=app.id,
            candidate_name=app.candidate.full_name,
            candidate_email=app.candidate.email,
            resume=app.candidate.resume,
            vacancy_title=app.vacancy.title,
            vacancy_description=app.vacancy.description,
        )

    def send_to_candidate(self, s, application_id, kind, body, key) -> CoreMessage:
        self._check()
        existing = s.scalar(select(CoreMessage).where(CoreMessage.idempotency_key == key))
        if existing:
            return existing
        app = s.get(Application, application_id)
        msg = CoreMessage(
            application_id=application_id,
            kind=kind,
            recipient=app.candidate.email or app.candidate.full_name,
            body=body,
            idempotency_key=key,
        )
        s.add(msg)
        s.flush()
        return msg

    def notify_recruiter(self, s, application_id, kind, text, link, key) -> Notification:
        self._check()
        existing = s.scalar(select(Notification).where(Notification.dedupe_key == key))
        if existing:
            return existing
        app = s.get(Application, application_id)
        note = Notification(
            org_id=app.org_id,
            user_id=app.recruiter_id,
            application_id=app.id,
            kind=kind,
            text=text,
            link=link,
            dedupe_key=key,
        )
        s.add(note)
        s.flush()
        return note
