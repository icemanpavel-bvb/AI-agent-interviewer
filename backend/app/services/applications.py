"""Контур рекрутера: приглашение, статусы отклика, протокол, исправления, решения, откладывание.

Здесь нет вызовов модели, кроме finalize_protocol (оценка после интервью). Кадровые действия —
только из функций send_decision и postpone, которые вызывает рекрутер (ПР-02, Human Gate).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import text_hash
from app.core_client import CoreClient
from app.db import Database
from app.interview.runner import InterviewRunner
from app.interview.store import SessionEntry, SessionStore
from app.llm.registry import ModelRegistry
from app.models import (
    Application,
    CoreMessage,
    Correction,
    Decision,
    InterviewSession,
    Protocol,
    ScenarioVersion,
    User,
)
from app.reporting.protocol import build_protocol
from app.schemas.scenario import Scenario
from app.services.workdays import add_workdays

log = logging.getLogger("app.applications")

STATUS_LABELS = {
    "NEW": "Новый отклик",
    "INVITED": "Приглашён на интервью",
    "IN_PROGRESS": "Проходит интервью",
    "CONSENT_DECLINED": "Отказался от интервью",
    "EXPIRED": "Ссылка истекла",
    "REPORT_PENDING": "Протокол формируется",
    "REPORT_READY": "Протокол готов",
    "UNDER_REVIEW": "На рассмотрении",
    "POSTPONED": "Отложен",
    "APPROVED": "Приглашён на следующий этап",
    "REJECTED": "Отклонён",
}
REVIEWABLE = {"REPORT_READY", "UNDER_REVIEW", "POSTPONED"}
INVITABLE = {"NEW", "EXPIRED", "CONSENT_DECLINED"}

DECISION_TEMPLATES = {
    "invite": (
        "Здравствуйте, {name}! Спасибо за интервью на вакансию «{vacancy}». Приглашаем вас на "
        "следующий этап — интервью с рекрутером. Мы свяжемся с вами, чтобы согласовать время."
    ),
    "reject": (
        "Здравствуйте, {name}! Спасибо за интерес к вакансии «{vacancy}» и время, уделённое "
        "интервью. К сожалению, сейчас мы не готовы пригласить вас на следующий этап."
    ),
}


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    """Действие недопустимо в текущем состоянии: сообщение для пользователя в тексте."""


def utcnow() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt and not dt.tzinfo else dt


# ---------- доступ ----------


def get_application(s: Session, user: User, application_id: int) -> Application:
    """НФТ-01: чужой отклик неотличим от несуществующего (404)."""
    app = s.get(Application, application_id)
    if app is None or app.org_id != user.org_id:
        raise NotFound("Отклик не найден")
    return app


def published_scenario(s: Session, vacancy_id: int) -> ScenarioVersion | None:
    return s.scalar(
        select(ScenarioVersion)
        .where(ScenarioVersion.vacancy_id == vacancy_id, ScenarioVersion.status == "published")
        .order_by(ScenarioVersion.number.desc())
    )


def latest_session(s: Session, application_id: int) -> InterviewSession | None:
    return s.scalar(
        select(InterviewSession)
        .where(InterviewSession.application_id == application_id)
        .order_by(InterviewSession.id.desc())
    )


def latest_protocol(s: Session, application_id: int) -> Protocol | None:
    return s.scalar(
        select(Protocol)
        .where(Protocol.application_id == application_id)
        .order_by(Protocol.version.desc())
    )


# ---------- приглашение (ФТ-02) ----------


def invite(
    db: Database,
    store: SessionStore,
    registry: ModelRegistry,
    core: CoreClient,
    user: User,
    application_id: int,
    *,
    idempotency_key: str,
    model_id: str = "local",
) -> CoreMessage:
    """Создать сессию и отправить через Core приглашение со ссылкой на 3 дня.

    Повтор с тем же ключом возвращает то же приглашение и не создаёт вторую сессию (НФТ-02).
    """
    key = f"invite:{application_id}:{idempotency_key}"
    with db.session() as s:
        app = get_application(s, user, application_id)
        existing = s.scalar(select(CoreMessage).where(CoreMessage.idempotency_key == key))
        if existing:
            return existing
        if app.status not in INVITABLE:
            raise Conflict(f"Пригласить нельзя: статус «{STATUS_LABELS[app.status]}»")
        version = published_scenario(s, app.vacancy_id)
        if version is None:
            raise Conflict("Сценарий вакансии не утверждён — опубликуйте его в разделе вакансий")
        ctx = core.context(s, app.id)
        scenario = Scenario.model_validate(version.data)
        version_id, app_id = version.id, app.id

    runner = InterviewRunner(scenario, registry.chain(model_id), model_id=model_id)
    runner.candidate_context = {"resume": ctx.resume, "vacancy": ctx.vacancy_description}
    runner.trace_context = {"application_id": app_id, "scenario_version_id": version_id}
    ttl = timedelta(days=settings.invite_ttl_days)
    entry = store.create(
        runner, ttl=ttl, application_id=app_id, scenario_version_id=version_id, model_id=model_id
    )
    link = f"{settings.public_base_url.rstrip('/')}/i/{entry.token}"
    expires = entry.expires_at.strftime("%d.%m.%Y %H:%M UTC")
    body = (
        f"Здравствуйте, {ctx.candidate_name}! Приглашаем вас пройти первичное текстовое интервью "
        f"на вакансию «{ctx.vacancy_title}» с ИИ-ассистентом. Интервью можно пройти в удобное "
        f"время по ссылке: {link}\nСсылка действует до {expires}."
    )
    try:
        with db.session() as s:
            msg = core.send_to_candidate(s, app_id, "invitation", body, key)
            app = s.get(Application, app_id)
            app.status = "INVITED"
            return msg
    except Exception:
        entry.closed = True  # приглашение не отправлено — ссылка не должна работать
        store.save(entry)
        raise


# ---------- ход интервью и протокол ----------


def sync_status(db: Database, entry: SessionEntry) -> None:
    """Статус отклика по состоянию сессии (после каждого действия кандидата)."""
    if entry.application_id is None:
        return
    r = entry.runner
    with db.session() as s:
        app = s.get(Application, entry.application_id)
        if r.declined:
            app.status = "CONSENT_DECLINED"
        elif r.finished:
            if app.status in ("INVITED", "IN_PROGRESS"):
                app.status = "REPORT_PENDING"
        elif r.consent == "accepted" and app.status == "INVITED":
            app.status = "IN_PROGRESS"


def finalize_protocol(
    db: Database, store: SessionStore, registry: ModelRegistry, core: CoreClient, session_id: int
) -> bool:
    """Оценка и первая версия протокола; уведомление рекрутеру (ФТ-04, ФТ-05, ФТ-09).

    False — модель недоступна: протокол не объявляется готовым, попытка повторится (Т-03).
    """
    entry = store.get_by_id(session_id)
    if entry is None or not entry.runner.finished or entry.runner.declined:
        return False
    with entry.lock:
        entry = store.get_by_id(session_id)  # свежая копия под блокировкой
        r = entry.runner
        r.provider = registry.chain(entry.model_id)
        ok = r.finalize()
        store.save(entry)
    if entry.application_id is None:
        return ok
    with db.session() as s:
        app = s.get(Application, entry.application_id)
        if not ok:
            core.notify_recruiter(
                s,
                app.id,
                "protocol_failed",
                f"Протокол по отклику {app.candidate.full_name} не сформирован: модель недоступна. "
                "Повтор выполняется автоматически.",
                f"/r/applications/{app.id}",
                f"protocol_failed:{session_id}",
            )
            return False
        if latest_protocol(s, app.id) is None:
            data = build_protocol(r, context=_context(app, session_id))
            s.add(
                Protocol(
                    application_id=app.id,
                    session_id=session_id,
                    version=1,
                    data=data,
                    content_hash=data["content_hash"],
                )
            )
            app.status = "REPORT_READY"
            core.notify_recruiter(
                s,
                app.id,
                "protocol_ready",
                f"Готов протокол интервью: {app.candidate.full_name}, «{app.vacancy.title}».",
                f"/r/applications/{app.id}",
                f"protocol_ready:{app.id}",
            )
    return True


def _context(app: Application, session_id: int) -> dict:
    return {
        "application_id": app.id,
        "session_id": session_id,
        "candidate": app.candidate.full_name,
        "vacancy": app.vacancy.title,
    }


def _corrections(s: Session, application_id: int) -> list[dict]:
    rows = s.scalars(
        select(Correction)
        .where(Correction.application_id == application_id)
        .order_by(Correction.id)
    )
    return [
        {
            "criterion_id": c.criterion_id,
            "old_score": c.old_score,
            "new_score": c.new_score,
            "old_justification": c.old_justification,
            "new_justification": c.new_justification,
            "reason": c.reason,
            "author": c.author.email,
            "at": _aware(c.created_at).isoformat(timespec="seconds"),
        }
        for c in rows
    ]


# ---------- исправление протокола (ФТ-06) ----------


def correct_score(
    db: Database,
    store: SessionStore,
    user: User,
    application_id: int,
    *,
    criterion_id: str,
    new_score: int | None,
    new_justification: str,
    reason: str,
) -> Protocol:
    if not reason.strip():
        raise Conflict("Укажите причину исправления")
    with db.session() as s:
        app = get_application(s, user, application_id)
        current = latest_protocol(s, app.id)
        if current is None:
            raise Conflict("Протокол ещё не готов")
        score = next((x for x in current.data["scores"] if x["id"] == criterion_id), None)
        if score is None:
            raise Conflict(f"В протоколе нет критерия {criterion_id}")
        scale = [int(v) for v in score.get("scale") or []]
        if new_score is not None and new_score not in scale:
            raise Conflict(f"Балл должен быть из шкалы {scale}")
        s.add(
            Correction(
                application_id=app.id,
                criterion_id=criterion_id,
                old_score=score["score"],
                new_score=new_score,
                old_justification=score.get("justification", ""),
                new_justification=new_justification.strip(),
                reason=reason.strip(),
                author_id=user.id,
            )
        )
        s.flush()
        entry = store.get_by_id(current.session_id)
        data = build_protocol(
            entry.runner,
            corrections=_corrections(s, app.id),
            context=_context(app, current.session_id),
            generated_at=utcnow().isoformat(timespec="seconds"),
        )
        proto = Protocol(
            application_id=app.id,
            session_id=current.session_id,
            version=data["protocol_version"],
            data=data,
            content_hash=data["content_hash"],
        )
        s.add(proto)
        if app.status == "REPORT_READY":
            app.status = "UNDER_REVIEW"
        s.flush()
        return proto


# ---------- решение рекрутера (ФТ-07, ПР-02) ----------


def create_decision(db: Database, user: User, application_id: int, action: str) -> Decision:
    if action not in DECISION_TEMPLATES:
        raise Conflict("Действие: invite или reject")
    with db.session() as s:
        app = get_application(s, user, application_id)
        if app.status not in REVIEWABLE:
            raise Conflict(f"Решение недоступно: статус «{STATUS_LABELS[app.status]}»")
        text = DECISION_TEMPLATES[action].format(
            name=app.candidate.full_name, vacancy=app.vacancy.title
        )
        d = Decision(application_id=app.id, action=action, message=text, created_by=user.id)
        s.add(d)
        s.flush()
        return d


def _decision(s: Session, user: User, decision_id: int) -> tuple[Decision, Application]:
    d = s.get(Decision, decision_id)
    if d is None:
        raise NotFound("Решение не найдено")
    return d, get_application(s, user, d.application_id)


def edit_decision(db: Database, user: User, decision_id: int, message: str) -> Decision:
    with db.session() as s:
        d, _ = _decision(s, user, decision_id)
        if d.sent_at:
            raise Conflict("Сообщение уже отправлено")
        if message != d.message:
            d.message = message
            d.confirmed_hash = ""  # изменённое сообщение требует нового подтверждения
            d.confirmed_at = None
        return d


def confirm_decision(db: Database, user: User, decision_id: int, message: str) -> Decision:
    """Рекрутер подтверждает именно этот текст."""
    with db.session() as s:
        d, _ = _decision(s, user, decision_id)
        if d.sent_at:
            raise Conflict("Сообщение уже отправлено")
        if message != d.message:
            raise Conflict("Текст отличается от сохранённого — сохраните и подтвердите заново")
        d.confirmed_hash = text_hash(message)
        d.confirmed_by = user.id
        d.confirmed_at = utcnow()
        return d


def send_decision(db: Database, core: CoreClient, user: User, decision_id: int) -> Decision:
    """Отправка только подтверждённого текста; статус отклика меняется после отправки."""
    with db.session() as s:
        d, app = _decision(s, user, decision_id)
        if d.sent_at:
            return d  # повтор — без второго сообщения
        if not d.confirmed_hash or d.confirmed_hash != text_hash(d.message):
            raise Conflict(
                "Сообщение не подтверждено или изменено после подтверждения — подтвердите его снова"
            )
        if app.status not in REVIEWABLE:
            raise Conflict(f"Решение недоступно: статус «{STATUS_LABELS[app.status]}»")
        core.send_to_candidate(s, app.id, "decision", d.message, f"decision:{d.id}")
        d.sent_at = utcnow()
        app.status = "APPROVED" if d.action == "invite" else "REJECTED"
        app.postponed_until = None
        return d


# ---------- откладывание (ФТ-08) ----------


def postpone(
    db: Database, user: User, application_id: int, days: int, now: datetime | None = None
) -> Application:
    if days not in (1, 2):
        raise Conflict("Отложить можно на 1 или 2 рабочих дня")
    with db.session() as s:
        app = get_application(s, user, application_id)
        if app.status not in REVIEWABLE:
            raise Conflict(f"Отложить нельзя: статус «{STATUS_LABELS[app.status]}»")
        app.postponed_until = add_workdays(now or utcnow(), days)
        app.reminder_sent = False
        app.status = "POSTPONED"
        s.add(
            Decision(
                application_id=app.id,
                action="postpone",
                postpone_days=days,
                created_by=user.id,
                confirmed_by=user.id,
                confirmed_at=utcnow(),
            )
        )
        return app


# ---------- фоновые проверки ----------


def sweep(
    db: Database,
    store: SessionStore,
    registry: ModelRegistry,
    core: CoreClient,
    now: datetime | None = None,
) -> dict:
    """Напоминания по отложенным, истёкшие ссылки, повтор несформированных протоколов."""
    now = now or utcnow()
    done = {"reminders": 0, "expired": 0, "protocols": 0}
    with db.session() as s:
        for app in s.scalars(
            select(Application).where(
                Application.status == "POSTPONED", Application.reminder_sent.is_(False)
            )
        ):
            if _aware(app.postponed_until) and _aware(app.postponed_until) <= now:
                core.notify_recruiter(
                    s,
                    app.id,
                    "postponed_due",
                    f"Срок откладывания истёк: вернитесь к отклику {app.candidate.full_name}, "
                    f"«{app.vacancy.title}».",
                    f"/r/applications/{app.id}",
                    f"due:{app.id}:{_aware(app.postponed_until).isoformat()}",
                )
                app.reminder_sent = True
                app.status = "UNDER_REVIEW"  # решение по-прежнему за рекрутером
                done["reminders"] += 1
        for app in s.scalars(
            select(Application).where(Application.status.in_(("INVITED", "IN_PROGRESS")))
        ):
            sess = latest_session(s, app.id)
            if sess and _aware(sess.expires_at) < now:
                entry = store.get_by_id(sess.id)
                if entry and not entry.runner.finished:
                    app.status = "EXPIRED"
                    done["expired"] += 1
        pending = [
            sess.id
            for app in s.scalars(select(Application).where(Application.status == "REPORT_PENDING"))
            if (sess := latest_session(s, app.id))
        ]
    for session_id in pending:
        if finalize_protocol(db, store, registry, core, session_id):
            done["protocols"] += 1
    return done
