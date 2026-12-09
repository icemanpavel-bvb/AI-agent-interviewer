"""Демо-данные при первом запуске (SEED_DEMO_DATA=true): организация, рекрутер, вакансии.

Вакансии создаются из сценариев собеседований в scenarios/*.json. Полный сценарий публикуется,
неполный (например, ml_middle без шкал) остаётся черновиком — на нём видно блокировку публикации.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from app.core.config import settings
from app.core.security import hash_password
from app.db import Database
from app.models import Organization, ScenarioVersion, User, Vacancy
from app.scenarios import list_scenarios, scenario_version
from app.services.scenario_rules import publish_problems


def seed(db: Database) -> bool:
    with db.session() as s:
        if s.scalar(select(Organization.id)) is not None:
            return False
        org = Organization(name="Демо-организация")
        s.add(org)
        s.flush()
        s.add(
            User(
                org_id=org.id,
                email=settings.seed_recruiter_email.lower(),
                name="Рекрутер (демо)",
                password_hash=hash_password(settings.seed_recruiter_password),
            )
        )
        for sc in list_scenarios():
            if sc.kind != "job_interview":
                continue
            v = Vacancy(org_id=org.id, title=sc.title, description=sc.description)
            s.add(v)
            s.flush()
            data = sc.model_dump(mode="json")
            ok = not publish_problems(data)
            s.add(
                ScenarioVersion(
                    vacancy_id=v.id,
                    number=1,
                    status="published" if ok else "draft",
                    data=data,
                    content_hash=scenario_version(sc),
                    published_at=datetime.now(UTC) if ok else None,
                )
            )
        return True
