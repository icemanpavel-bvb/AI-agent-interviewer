"""Отклики: создание (данные Core), приглашение, протокол, исправления, решения, откладывание."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select

from app.api.deps import CoreDep, DbDep, RegistryDep, StoreDep, UserDep
from app.models import (
    Application,
    Candidate,
    CoreMessage,
    Decision,
    Protocol,
    Vacancy,
)
from app.reporting.pdf import protocol_pdf
from app.schemas.recruiter import (
    ApplicationIn,
    ApplicationOut,
    ApplicationRow,
    CorrectionIn,
    DecisionIn,
    DecisionOut,
    DecisionTextIn,
    InviteIn,
    MessageLog,
    PostponeIn,
    SessionInfo,
)
from app.services import applications as svc

router = APIRouter()


def _summary(proto: Protocol | None) -> str:
    if proto is None:
        return ""
    scored = [x for x in proto.data.get("scores", []) if x.get("score") is not None]
    return ", ".join(f"{x['id']}: {x['score']}" for x in scored)


@router.get("", response_model=list[ApplicationRow])
def list_applications(db: DbDep, user: UserDep, status: str | None = None) -> list[ApplicationRow]:
    with db.session() as s:
        q = select(Application).where(Application.org_id == user.org_id)
        if status:
            q = q.where(Application.status == status)
        rows = []
        for a in s.scalars(q.order_by(Application.updated_at.desc())):
            rows.append(
                ApplicationRow(
                    id=a.id,
                    candidate=a.candidate.full_name,
                    vacancy=a.vacancy.title,
                    vacancy_id=a.vacancy_id,
                    status=a.status,
                    status_label=svc.STATUS_LABELS[a.status],
                    postponed_until=a.postponed_until,
                    updated_at=a.updated_at,
                    score_summary=_summary(svc.latest_protocol(s, a.id)),
                )
            )
        return rows


@router.post("", response_model=ApplicationOut, status_code=201)
def create_application(
    body: ApplicationIn, db: DbDep, store: StoreDep, user: UserDep
) -> ApplicationOut:
    """В рабочем контуре отклик приходит из Core; в заглушке его заводит рекрутер."""
    with db.session() as s:
        vacancy = s.get(Vacancy, body.vacancy_id)
        if vacancy is None or vacancy.org_id != user.org_id:
            raise svc.NotFound("Вакансия не найдена")
        c = Candidate(
            org_id=user.org_id,
            full_name=body.full_name.strip(),
            email=body.email.strip(),
            resume=body.resume,
        )
        s.add(c)
        s.flush()
        a = Application(
            org_id=user.org_id,
            candidate_id=c.id,
            vacancy_id=vacancy.id,
            recruiter_id=user.id,
            status="NEW",
        )
        s.add(a)
        s.flush()
        app_id = a.id
    return get_application(app_id, db, store, user)


@router.get("/{application_id}", response_model=ApplicationOut)
def get_application(
    application_id: int, db: DbDep, store: StoreDep, user: UserDep
) -> ApplicationOut:
    with db.session() as s:
        a = svc.get_application(s, user, application_id)
        sess = svc.latest_session(s, a.id)
        info = None
        if sess:
            entry = store.get_by_id(sess.id)
            r = entry.runner
            info = SessionInfo(
                id=sess.id,
                invited_at=sess.invited_at,
                expires_at=sess.expires_at,
                expired=entry.expired,
                consent=r.consent,
                finished=r.finished,
                protocol_status=getattr(r, "protocol_status", "pending"),
                question_number=min(r.index + 1, len(r.plan)),
                total_questions=len(r.plan),
            )
        msgs = list(
            s.scalars(
                select(CoreMessage)
                .where(CoreMessage.application_id == a.id)
                .order_by(CoreMessage.id)
            )
        )
        invitation = next((m for m in reversed(msgs) if m.kind == "invitation"), None)
        proto = svc.latest_protocol(s, a.id)
        versions = [
            p.version
            for p in s.scalars(
                select(Protocol).where(Protocol.application_id == a.id).order_by(Protocol.version)
            )
        ]
        decisions = [
            DecisionOut(
                id=d.id,
                action=d.action,
                message=d.message,
                confirmed=bool(d.confirmed_hash),
                confirmed_at=d.confirmed_at,
                sent_at=d.sent_at,
                postpone_days=d.postpone_days,
                created_at=d.created_at,
            )
            for d in s.scalars(
                select(Decision).where(Decision.application_id == a.id).order_by(Decision.id.desc())
            )
        ]
        published = svc.published_scenario(s, a.vacancy_id) is not None
        return ApplicationOut(
            id=a.id,
            status=a.status,
            status_label=svc.STATUS_LABELS[a.status],
            candidate={
                "name": a.candidate.full_name,
                "email": a.candidate.email,
                "resume": a.candidate.resume,
            },
            vacancy={"id": a.vacancy.id, "title": a.vacancy.title},
            postponed_until=a.postponed_until,
            session=info,
            invitation=MessageLog(
                kind=invitation.kind, body=invitation.body, created_at=invitation.created_at
            )
            if invitation
            else None,
            messages=[MessageLog(kind=m.kind, body=m.body, created_at=m.created_at) for m in msgs],
            protocol=proto.data if proto else None,
            protocol_versions=versions,
            decisions=decisions,
            can_invite=a.status in svc.INVITABLE and published,
            can_decide=a.status in svc.REVIEWABLE,
            scenario_published=published,
        )


@router.post("/{application_id}/invite", response_model=ApplicationOut)
def invite(
    application_id: int,
    body: InviteIn,
    db: DbDep,
    store: StoreDep,
    registry: RegistryDep,
    core: CoreDep,
    user: UserDep,
) -> ApplicationOut:
    svc.invite(
        db,
        store,
        registry,
        core,
        user,
        application_id,
        idempotency_key=body.idempotency_key,
        model_id=body.model or "local",
    )
    return get_application(application_id, db, store, user)


def _protocol(db, user, application_id: int, version: int | None) -> Protocol:
    with db.session() as s:
        a = svc.get_application(s, user, application_id)
        q = select(Protocol).where(Protocol.application_id == a.id)
        q = q.where(Protocol.version == version) if version else q.order_by(Protocol.version.desc())
        proto = s.scalar(q)
        if proto is None:
            raise svc.NotFound("Протокол не найден")
        s.expunge(proto)
        return proto


@router.get("/{application_id}/protocol.json")
def protocol_json(application_id: int, db: DbDep, user: UserDep, version: int | None = None):
    p = _protocol(db, user, application_id, version)
    return JSONResponse(
        p.data,
        headers={
            "Content-Disposition": f'attachment; filename="protocol-{application_id}-v{p.version}.json"'
        },
    )


@router.get("/{application_id}/protocol.pdf")
def protocol_file(application_id: int, db: DbDep, user: UserDep, version: int | None = None):
    p = _protocol(db, user, application_id, version)
    try:
        pdf = protocol_pdf(p.data)
    except Exception as e:  # НФТ-03: категория ошибки без подробностей
        from fastapi import HTTPException

        raise HTTPException(
            500,
            "Не удалось сформировать PDF — JSON-версия доступна",
            headers={"X-Error-Category": "pdf"},
        ) from e
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="protocol-{application_id}-v{p.version}.pdf"'
        },
    )


@router.post("/{application_id}/protocol/retry", response_model=ApplicationOut)
def retry_protocol(
    application_id: int,
    bg: BackgroundTasks,
    request: Request,
    db: DbDep,
    store: StoreDep,
    registry: RegistryDep,
    core: CoreDep,
    user: UserDep,
):
    with db.session() as s:
        a = svc.get_application(s, user, application_id)
        sess = svc.latest_session(s, a.id)
        if a.status != "REPORT_PENDING" or sess is None:
            raise svc.Conflict("Протокол уже сформирован или интервью не завершено")
        session_id = sess.id
    bg.add_task(svc.finalize_protocol, db, store, registry, core, session_id)
    return get_application(application_id, db, store, user)


@router.post("/{application_id}/corrections", response_model=ApplicationOut)
def correct(application_id: int, body: CorrectionIn, db: DbDep, store: StoreDep, user: UserDep):
    svc.correct_score(
        db,
        store,
        user,
        application_id,
        criterion_id=body.criterion_id,
        new_score=body.score,
        new_justification=body.justification,
        reason=body.reason,
    )
    return get_application(application_id, db, store, user)


@router.post("/{application_id}/decisions", response_model=DecisionOut, status_code=201)
def new_decision(application_id: int, body: DecisionIn, db: DbDep, user: UserDep) -> DecisionOut:
    d = svc.create_decision(db, user, application_id, body.action)
    return _decision_out(d)


def _decision_out(d: Decision) -> DecisionOut:
    return DecisionOut(
        id=d.id,
        action=d.action,
        message=d.message,
        confirmed=bool(d.confirmed_hash),
        confirmed_at=d.confirmed_at,
        sent_at=d.sent_at,
        postpone_days=d.postpone_days,
        created_at=d.created_at,
    )


@router.patch("/decisions/{decision_id}", response_model=DecisionOut)
def edit_decision(decision_id: int, body: DecisionTextIn, db: DbDep, user: UserDep) -> DecisionOut:
    return _decision_out(svc.edit_decision(db, user, decision_id, body.message))


@router.post("/decisions/{decision_id}/confirm", response_model=DecisionOut)
def confirm_decision(
    decision_id: int, body: DecisionTextIn, db: DbDep, user: UserDep
) -> DecisionOut:
    return _decision_out(svc.confirm_decision(db, user, decision_id, body.message))


@router.post("/decisions/{decision_id}/send", response_model=DecisionOut)
def send_decision(decision_id: int, db: DbDep, core: CoreDep, user: UserDep) -> DecisionOut:
    return _decision_out(svc.send_decision(db, core, user, decision_id))


@router.post("/{application_id}/postpone", response_model=ApplicationOut)
def postpone(application_id: int, body: PostponeIn, db: DbDep, store: StoreDep, user: UserDep):
    svc.postpone(db, user, application_id, body.days)
    return get_application(application_id, db, store, user)
