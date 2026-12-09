"""Схемы API кабинета рекрутера."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    can_edit_scenarios: bool


class LoginOut(BaseModel):
    token: str
    user: UserOut


class VacancyIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = ""


class ScenarioVersionOut(BaseModel):
    id: int
    number: int
    status: str
    content_hash: str
    created_at: datetime
    published_at: datetime | None
    data: dict


class VacancyOut(BaseModel):
    id: int
    title: str
    description: str
    published: ScenarioVersionOut | None = None
    draft: ScenarioVersionOut | None = None
    applications: int = 0


class ScenarioDraftIn(BaseModel):
    data: dict


class CheckOut(BaseModel):
    ok: bool
    problems: list[str]


class ApplicationIn(BaseModel):
    vacancy_id: int
    full_name: str = Field(min_length=2, max_length=300)
    email: str = ""
    resume: str = Field(default="", max_length=20000)


class ApplicationRow(BaseModel):
    id: int
    candidate: str
    vacancy: str
    vacancy_id: int
    status: str
    status_label: str
    postponed_until: datetime | None
    updated_at: datetime
    score_summary: str = ""


class SessionInfo(BaseModel):
    id: int
    invited_at: datetime
    expires_at: datetime
    expired: bool
    consent: str | None
    finished: bool
    protocol_status: str
    question_number: int
    total_questions: int


class MessageLog(BaseModel):
    kind: str
    body: str
    created_at: datetime


class DecisionOut(BaseModel):
    id: int
    action: str
    message: str
    confirmed: bool
    confirmed_at: datetime | None
    sent_at: datetime | None
    postpone_days: int | None
    created_at: datetime


class ApplicationOut(BaseModel):
    id: int
    status: str
    status_label: str
    candidate: dict
    vacancy: dict
    postponed_until: datetime | None
    session: SessionInfo | None
    invitation: MessageLog | None
    messages: list[MessageLog]
    protocol: dict | None
    protocol_versions: list[int]
    decisions: list[DecisionOut]
    can_invite: bool
    can_decide: bool
    scenario_published: bool


class InviteIn(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=64)
    model: str | None = None


class CorrectionIn(BaseModel):
    criterion_id: str
    score: int | None
    justification: str = Field(default="", max_length=2000)
    reason: str = Field(min_length=1, max_length=1000)


class DecisionIn(BaseModel):
    action: str  # invite | reject


class DecisionTextIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class PostponeIn(BaseModel):
    days: int = Field(ge=1, le=2)


class NotificationOut(BaseModel):
    id: int
    kind: str
    text: str
    link: str
    created_at: datetime
    read: bool
