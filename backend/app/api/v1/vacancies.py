"""Вакансии и их сценарии (ФТ-01, ПР-03).

У вакансии — не больше одного черновика и опубликованные версии. Публикация проверяет полноту
сценария (вопросы, эталоны, критерии, шкалы); опубликованная версия не меняется — правки идут
в новый черновик, а начатые интервью продолжают свою версию.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from app.api.deps import DbDep, UserDep
from app.models import Application, ScenarioVersion, Vacancy
from app.scenarios import scenario_version
from app.schemas.recruiter import (
    CheckOut,
    ScenarioDraftIn,
    ScenarioVersionOut,
    VacancyIn,
    VacancyOut,
)
from app.services.scenario_rules import parse_scenario, publish_problems

router = APIRouter()


def _version_out(v: ScenarioVersion | None) -> ScenarioVersionOut | None:
    if v is None:
        return None
    return ScenarioVersionOut(
        id=v.id,
        number=v.number,
        status=v.status,
        content_hash=v.content_hash,
        created_at=v.created_at,
        published_at=v.published_at,
        data=v.data,
    )


def _vacancy(s, user, vacancy_id: int) -> Vacancy:
    v = s.get(Vacancy, vacancy_id)
    if v is None or v.org_id != user.org_id:
        raise HTTPException(404, "Вакансия не найдена")
    return v


def _versions(s, vacancy_id: int, status: str) -> ScenarioVersion | None:
    return s.scalar(
        select(ScenarioVersion)
        .where(ScenarioVersion.vacancy_id == vacancy_id, ScenarioVersion.status == status)
        .order_by(ScenarioVersion.number.desc())
    )


def _out(s, v: Vacancy) -> VacancyOut:
    count = (
        s.scalar(
            select(func.count()).select_from(Application).where(Application.vacancy_id == v.id)
        )
        or 0
    )
    return VacancyOut(
        id=v.id,
        title=v.title,
        description=v.description,
        published=_version_out(_versions(s, v.id, "published")),
        draft=_version_out(_versions(s, v.id, "draft")),
        applications=count,
    )


def _require_editor(user) -> None:
    if not user.can_edit_scenarios:
        raise HTTPException(403, "Нет права настраивать сценарии вакансий")


@router.get("", response_model=list[VacancyOut])
def list_vacancies(db: DbDep, user: UserDep) -> list[VacancyOut]:
    with db.session() as s:
        rows = s.scalars(select(Vacancy).where(Vacancy.org_id == user.org_id).order_by(Vacancy.id))
        return [_out(s, v) for v in rows]


@router.post("", response_model=VacancyOut, status_code=201)
def create_vacancy(body: VacancyIn, db: DbDep, user: UserDep) -> VacancyOut:
    with db.session() as s:
        v = Vacancy(org_id=user.org_id, title=body.title.strip(), description=body.description)
        s.add(v)
        s.flush()
        return _out(s, v)


@router.get("/{vacancy_id}", response_model=VacancyOut)
def get_vacancy(vacancy_id: int, db: DbDep, user: UserDep) -> VacancyOut:
    with db.session() as s:
        return _out(s, _vacancy(s, user, vacancy_id))


@router.post("/scenario/check", response_model=CheckOut)
def check(body: ScenarioDraftIn, user: UserDep) -> CheckOut:
    problems = publish_problems(body.data)
    return CheckOut(ok=not problems, problems=problems)


@router.put("/{vacancy_id}/draft", response_model=VacancyOut)
def save_draft(vacancy_id: int, body: ScenarioDraftIn, db: DbDep, user: UserDep) -> VacancyOut:
    """Сохранить черновик. Структуру проверяем сразу; полноту — при публикации."""
    _require_editor(user)
    sc, problems = parse_scenario(body.data)
    if sc is None:
        raise HTTPException(422, "Сценарий не прошёл проверку: " + "; ".join(problems[:5]))
    with db.session() as s:
        v = _vacancy(s, user, vacancy_id)
        draft = _versions(s, v.id, "draft")
        if draft is None:
            last = (
                s.scalar(
                    select(func.max(ScenarioVersion.number)).where(
                        ScenarioVersion.vacancy_id == v.id
                    )
                )
                or 0
            )
            draft = ScenarioVersion(
                vacancy_id=v.id, number=last + 1, status="draft", data={}, author_id=user.id
            )
            s.add(draft)
        draft.data = body.data
        draft.content_hash = scenario_version(sc)
        s.flush()
        return _out(s, v)


@router.post("/{vacancy_id}/publish", response_model=VacancyOut)
def publish(vacancy_id: int, db: DbDep, user: UserDep) -> VacancyOut:
    _require_editor(user)
    with db.session() as s:
        v = _vacancy(s, user, vacancy_id)
        draft = _versions(s, v.id, "draft")
        if draft is None:
            raise HTTPException(409, "Нет черновика для публикации")
        problems = publish_problems(draft.data)
        if problems:
            raise HTTPException(409, "Публикация заблокирована: " + "; ".join(problems))
        for old in s.scalars(
            select(ScenarioVersion).where(
                ScenarioVersion.vacancy_id == v.id, ScenarioVersion.status == "published"
            )
        ):
            old.status = "archived"
        draft.status = "published"
        draft.published_at = datetime.now(UTC)
        s.flush()
        return _out(s, v)
