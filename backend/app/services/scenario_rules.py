"""Проверки сценария перед публикацией (ФТ-01, Т-07).

Схема (app/schemas/scenario.py) проверяет структуру и лимиты; здесь — требования ТЗ к
утверждённому сценарию: без вопросов, эталонных ответов, критериев или шкал публиковать нельзя.
"""

from __future__ import annotations

from pydantic import ValidationError

from app.schemas.scenario import Scenario


def parse_scenario(data: dict) -> tuple[Scenario | None, list[str]]:
    try:
        return Scenario.model_validate(data), []
    except ValidationError as e:
        problems = []
        for err in e.errors():
            where = ".".join(str(x) for x in err["loc"])
            problems.append(f"{where}: {err['msg']}" if where else err["msg"])
        return None, problems


def publish_problems(data: dict) -> list[str]:
    sc, problems = parse_scenario(data)
    if sc is None:
        return problems
    if sc.kind != "job_interview":
        problems.append(
            "Для вакансии публикуется только сценарий собеседования (kind: job_interview)"
        )
    if not sc.questions:
        problems.append("Нет вопросов")
    for q in sc.ordered_questions():
        if not q.reference_answer.strip():
            problems.append(f"{q.id}: нет эталонного ответа")
    if not sc.criteria:
        problems.append("Нет критериев оценки")
    for c in sc.criteria:
        rubric = c.recruiter_only.rubric if c.recruiter_only else {}
        if not rubric:
            problems.append(f"{c.id} «{c.name}»: нет шкалы оценки")
        elif any(not k.isdigit() for k in rubric):
            problems.append(f"{c.id}: уровни шкалы должны быть числами (1, 2, 3…)")
    return problems
