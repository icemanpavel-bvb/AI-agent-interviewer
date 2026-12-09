"""Чат кандидата по ссылке-токену: согласие, ответы, досрочное завершение (ФТ-02, ФТ-03).

Доступ — только к своей сессии по токену из ссылки (НФТ-01): токен в БД хранится хэшем.
Кандидат рабочего контура не видит ни разбор ответов, ни оценку, ни протокол; отладка и
протокол в чате доступны только в демо-сессиях.

Эндпоинты синхронные: вызов модели блокирующий, FastAPI выполняет их в пуле потоков.
"""

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel

from app.api.deps import CoreDep, DbDep, RegistryDep, StoreDep
from app.core.security import text_hash
from app.interview.runner import CONSENT_TEXT, Turn
from app.interview.store import SessionEntry, SessionStore
from app.llm.base import LLMUnavailable
from app.llm.registry import LOCAL_ID, FallbackProvider, ModelRegistry
from app.models import ProcessedRequest
from app.reporting.protocol import build_protocol
from app.schemas.interview import (
    DebugOut,
    LLMCallOut,
    MessageOut,
    ProbeOut,
    ScenarioBrief,
    SendIn,
    SessionOut,
)
from app.services import applications as svc

router = APIRouter()


def _entry(
    token: str, sessions: SessionStore, registry: ModelRegistry | None = None
) -> SessionEntry:
    entry = sessions.get(token)
    if entry is None or (entry.closed and not entry.runner.finished):
        raise HTTPException(404, "Ссылка недействительна")
    if entry.expired:
        raise HTTPException(
            410,
            "Срок действия ссылки истёк. Если вы хотите пройти интервью, свяжитесь с рекрутером.",
        )
    if registry is not None:
        # Модель берётся по имени при каждом ходе: сессия могла загрузиться с диска,
        # а ключ в llm_keys.json — поменяться. Нет модели — LLMUnavailable (503).
        # Цепочка: выбранная модель и запасные за ней (D-014).
        entry.runner.provider = registry.chain(getattr(entry.runner, "model_id", "local"))
    return entry


def session_out(entry: SessionEntry) -> SessionOut:
    r = entry.runner
    numbers = {q.id: i + 1 for i, q in enumerate(r.plan)}
    messages = [
        MessageOut(
            role=t.role,
            kind=t.kind,
            text=t.text,
            question_id=t.question_id,
            question_number=numbers.get(t.question_id) if t.question_id else None,
            at=t.at,
        )
        for t in r.transcript
    ]

    debug = None
    last_answer = next((t for t in reversed(r.transcript) if t.role == "candidate"), None)
    if entry.demo and last_answer and last_answer.question_id in numbers:
        idx = numbers[last_answer.question_id] - 1
        st = r.states[idx]
        debug = DebugOut(
            question_id=st.question.id,
            question_number=idx + 1,
            completeness=st.completeness,
            followups=st.followups,
            max_followups=st.question.max_followups,
            probes=[
                ProbeOut(
                    id=p.id,
                    text=p.text,
                    status=p.status,
                    quote=p.quote,
                    model_status=p.model_status,
                    model_quote=p.model_quote,
                    quote_check=p.quote_check,
                )
                for p in st.probes
            ],
            last_calls=[
                LLMCallOut(
                    purpose=c.purpose,
                    latency_ms=c.latency_ms,
                    valid_json=c.valid_json,
                    attempts=c.attempts,
                )
                for c in r.llm_log[-2:]
            ],
        )

    sc = r.scenario
    return SessionOut(
        token=entry.token,
        model=getattr(r, "model_label", ""),
        model_local=getattr(r, "model_id", "local") == "local",
        scenario=ScenarioBrief(id=sc.id, title=sc.title, kind=sc.kind, level=sc.level),
        question_number=min(r.index + 1, len(r.plan)),
        total_questions=len(r.plan),
        finished=r.finished,
        stopped=r.stopped,
        messages=messages,
        debug=debug,
        demo=entry.demo,
        awaiting_consent=r.awaiting_consent,
        consent_text=CONSENT_TEXT if r.awaiting_consent else "",
        declined=getattr(r, "declined", False),
        expires_at=None if entry.demo else entry.expires_at.isoformat(),
        protocol_status=getattr(r, "protocol_status", "ready"),
    )


def _note_switch(entry: SessionEntry, registry: ModelRegistry) -> None:
    """Модель сменилась по ходу ответа: дальше сессия идёт на той, что ответила, — в чате пометка."""
    provider, r = entry.runner.provider, entry.runner
    if not isinstance(provider, FallbackProvider) or not provider.switches:
        return
    first, now = provider.switches[0][0], provider.current_id
    r.model_id = now
    r.model_label = now if now != LOCAL_ID else registry.local.model
    label = "локальная модель" if now == LOCAL_ID else f"«{now}»"
    note = f"Модель «{first}» не справилась — дальше ответы проверяет {label}."
    last = max(i for i, t in enumerate(r.transcript) if t.role == "candidate")
    r.transcript.insert(last + 1, Turn("assistant", "notice", note, r.transcript[last].question_id))


class ConsentIn(BaseModel):
    accept: bool


def _after_change(
    entry: SessionEntry,
    sessions: SessionStore,
    db,
    bg: BackgroundTasks,
    registry: ModelRegistry,
    core,
) -> None:
    """Сохранить, обновить статус отклика; по завершении — оценка и протокол в фоне."""
    if entry.runner.finished:
        entry.closed = True
    sessions.save(entry)
    svc.sync_status(db, entry)
    r = entry.runner
    if r.finished and not r.declined and getattr(r, "protocol_status", "") != "ready":
        bg.add_task(svc.finalize_protocol, db, sessions, registry, core, entry.id)


@router.get("/{token}", response_model=SessionOut)
def get_session(token: str, sessions: StoreDep) -> SessionOut:
    return session_out(_entry(token, sessions))


@router.post("/{token}/consent", response_model=SessionOut)
def consent(
    token: str,
    body: ConsentIn,
    bg: BackgroundTasks,
    sessions: StoreDep,
    db: DbDep,
    registry: RegistryDep,
    core: CoreDep,
) -> SessionOut:
    """ФТ-03: без согласия интервью не начинается; явный отказ закрывает сессию."""
    entry = _entry(token, sessions)
    with entry.lock:
        entry = _entry(token, sessions)
        r = entry.runner
        if not r.awaiting_consent:
            raise HTTPException(
                409, "Согласие уже получено" if r.consent == "accepted" else "Сессия закрыта"
            )
        r.accept_consent() if body.accept else r.decline_consent()
        _after_change(entry, sessions, db, bg, registry, core)
        return session_out(entry)


@router.post("/{token}/messages", response_model=SessionOut)
def send_message(
    token: str,
    body: SendIn,
    bg: BackgroundTasks,
    sessions: StoreDep,
    db: DbDep,
    registry: RegistryDep,
    core: CoreDep,
) -> SessionOut:
    probe = _entry(token, sessions)
    if not probe.lock.acquire(blocking=False):
        raise HTTPException(409, "Предыдущий ответ ещё обрабатывается")
    try:
        try:
            entry = _entry(token, sessions, registry)  # свежая копия под блокировкой
        except LLMUnavailable as e:
            raise HTTPException(503, _unavailable(probe, e)) from e
        if body.request_id and _seen(db, entry, body):
            return session_out(entry)  # НФТ-02: повтор того же запроса — без второго ответа
        if entry.runner.finished:
            raise HTTPException(409, "Интервью уже завершено")
        if entry.runner.awaiting_consent:
            raise HTTPException(409, "Сначала подтвердите согласие на прохождение интервью")
        try:
            entry.runner.handle(body.text)
            _note_switch(entry, registry)
        except LLMUnavailable as e:
            raise HTTPException(503, _unavailable(entry, e)) from e
        if body.request_id:
            with db.session() as s:
                s.add(
                    ProcessedRequest(
                        session_id=entry.id,
                        request_id=body.request_id,
                        body_hash=text_hash(body.text),
                    )
                )
        _after_change(entry, sessions, db, bg, registry, core)
        return session_out(entry)
    finally:
        probe.lock.release()


def _unavailable(entry: SessionEntry, e: Exception) -> str:
    base = "Не удалось обработать ответ: сервис временно недоступен. Ответ не засчитан и не потерян — отправьте его ещё раз."
    return f"{base} {e}" if entry.demo else base


def _seen(db, entry: SessionEntry, body: SendIn) -> bool:
    with db.session() as s:
        row = s.get(ProcessedRequest, (entry.id, body.request_id))
        if row is None:
            return False
        if row.body_hash != text_hash(body.text):
            raise HTTPException(409, "Идентификатор запроса уже использован для другого ответа")
        return True


@router.post("/{token}/stop", response_model=SessionOut)
def stop(
    token: str,
    bg: BackgroundTasks,
    sessions: StoreDep,
    db: DbDep,
    registry: RegistryDep,
    core: CoreDep,
) -> SessionOut:
    """Кандидат завершает досрочно: сохранённые ответы уходят в протокол."""
    entry = _entry(token, sessions)
    with entry.lock:
        entry = _entry(token, sessions)
        if entry.runner.awaiting_consent:
            raise HTTPException(409, "Интервью ещё не начато")
        entry.runner.stop()
        _after_change(entry, sessions, db, bg, registry, core)
    return session_out(entry)


@router.get("/{token}/protocol")
def protocol(token: str, sessions: StoreDep, registry: RegistryDep) -> dict:
    """Протокол в чате — только для демо; в рабочем контуре его видит рекрутер в кабинете."""
    entry = _entry(token, sessions)
    if not entry.demo:
        raise HTTPException(404, "Протокол доступен рекрутеру в кабинете")
    result = build_protocol(entry.runner)
    sc = entry.runner.scenario
    if sc.kind == "knowledge_check":
        # Эталоны показываем только в проверке знаний — для повторения материала.
        result["references"] = {q.id: q.reference_answer for q in sc.questions}
    return result
