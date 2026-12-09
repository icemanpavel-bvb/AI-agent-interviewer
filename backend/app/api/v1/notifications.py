"""Уведомления рекрутера (ФТ-08, ФТ-09). В рабочем контуре их доставляет Core."""

from datetime import UTC, datetime

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import DbDep, UserDep
from app.models import Notification
from app.schemas.recruiter import NotificationOut

router = APIRouter()


@router.get("", response_model=list[NotificationOut])
def list_notifications(db: DbDep, user: UserDep) -> list[NotificationOut]:
    with db.session() as s:
        rows = s.scalars(
            select(Notification)
            .where(Notification.org_id == user.org_id)
            .order_by(Notification.id.desc())
            .limit(50)
        )
        return [
            NotificationOut(
                id=n.id,
                kind=n.kind,
                text=n.text,
                link=n.link,
                created_at=n.created_at,
                read=n.read_at is not None,
            )
            for n in rows
        ]


@router.post("/read")
def mark_read(db: DbDep, user: UserDep) -> dict:
    with db.session() as s:
        for n in s.scalars(
            select(Notification).where(
                Notification.org_id == user.org_id, Notification.read_at.is_(None)
            )
        ):
            n.read_at = datetime.now(UTC)
    return {"ok": True}
