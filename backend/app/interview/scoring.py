"""Предварительная оценка по критериям (ТЗ v3: ФТ-04, ПР-01; D-015).

Балл ставит модель — по шкале критерия из сценария и только по ответам кандидата.
Код проверяет каждый балл, прежде чем он попадёт в протокол:
- уровень есть в шкале (схема ответа к тому же ограничивает его перечнем уровней);
- есть обоснование;
- хотя бы одна цитата действительно есть в ответах (иначе балл снимается — «нужна проверка»).

Шкалы (recruiter_only.rubric) видит только этот шаг: он идёт после интервью, и его результат
получает рекрутер, а не кандидат. Заметки recruiter_only.notes (там могут быть ключи кейсов)
в модель не передаются никогда.

Критерии с requires_practice не оцениваются: рассказ в чате не заменяет практическую проверку.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, create_model

from app.interview.analyzer import fit_answers
from app.llm.base import LLMCall, LLMError, LLMProvider, LLMUnavailable, complete_json
from app.llm.prompts import load_prompt, render
from app.reporting.validators import best_fragment, quote_match
from app.schemas.scenario import Criterion, Scenario

PROMPT_VERSION = "v1"
MAX_QUOTE_CHARS = 160

ScoreStatus = Literal[
    "scored",  # балл выставлен и подтверждён цитатой
    "insufficient_data",  # в ответах недостаточно сведений (так сказала модель или ответов нет)
    "needs_review",  # модель не справилась или балл не подтвердился — решает рекрутер
    "requires_practice",  # критерий проверяется только практикой
    "not_scored",  # у критерия нет шкалы (например, темы в проверке знаний)
]


@dataclass
class CriterionScore:
    id: str
    name: str
    weight: int
    scale: list[str]
    status: ScoreStatus
    score: int | None = None
    justification: str = ""
    quotes: list[str] = field(default_factory=list)  # дословные фрагменты ответов
    note: str = ""  # почему балла нет — для рекрутера
    model_score: int | None = None  # что предложила модель (для разбора, если балл снят)
    trace_id: str = ""


class ScoreOut(BaseModel):
    score: int | None = None
    insufficient_data: bool = False
    justification: str = ""
    quotes: list[str] = Field(default_factory=list, max_length=3)


def _schema_for(levels: list[int]) -> type[BaseModel]:
    """Схема ответа, где score — только уровни шкалы или null: Ollama не даст выйти за шкалу."""
    allowed = Literal[tuple(levels)]  # type: ignore[valid-type]
    return create_model(
        "ScoreOut",
        __base__=ScoreOut,
        score=(allowed | None, None),  # type: ignore[valid-type]
    )


def _scale(c: Criterion) -> dict[int, str]:
    rubric = c.recruiter_only.rubric if c.recruiter_only else {}
    scale: dict[int, str] = {}
    for key, text in rubric.items():
        try:
            scale[int(key)] = text
        except ValueError:
            continue
    return dict(sorted(scale.items()))


def score_criteria(
    provider: LLMProvider,
    scenario: Scenario,
    states: list,  # list[QuestionState] — без импорта runner, чтобы не было цикла
    *,
    log: list[LLMCall] | None = None,
) -> list[CriterionScore]:
    """Оценка по всем критериям сценария. LLMUnavailable пробрасывается: протокол не готов."""
    results = []
    for c in scenario.criteria:
        scale = _scale(c)
        base = {"id": c.id, "name": c.name, "weight": c.weight, "scale": [str(k) for k in scale]}
        related = [s for s in states if c.id in s.question.criteria and s.answers]
        if c.requires_practice:
            results.append(
                CriterionScore(
                    **base,
                    status="requires_practice",
                    note="Оценивается только по практическому заданию",
                )
            )
            continue
        if not scale:
            results.append(CriterionScore(**base, status="not_scored", note="У критерия нет шкалы"))
            continue
        if not related:
            results.append(
                CriterionScore(
                    **base,
                    status="insufficient_data",
                    note="Нет ответов на вопросы по этому критерию",
                )
            )
            continue
        results.append(_score_one(provider, c, scale, related, log))
    return results


def _score_one(provider, c: Criterion, scale: dict[int, str], related, log) -> CriterionScore:
    base = {"id": c.id, "name": c.name, "weight": c.weight, "scale": [str(k) for k in scale]}
    prompt = load_prompt("score_criterion", PROMPT_VERSION)
    blocks, probes = [], []
    for s in related:
        blocks.append(
            f"Вопрос: {s.question.text}\n<answer>\n{fit_answers(s.answers, 3000)}\n</answer>"
        )
        probes += [f"- {p.text}: {p.status}" for p in s.probes]
    user = render(
        prompt.user,
        criterion=c.name,
        description=c.description or "—",
        rubric="\n".join(f"{k} — {v}" for k, v in scale.items()),
        questions="\n\n".join(blocks),
        probes="\n".join(probes) or "—",
    )
    messages = [{"role": "system", "content": prompt.system}, {"role": "user", "content": user}]
    calls_before = len(log) if log is not None else 0
    try:
        out = complete_json(
            provider,
            messages,
            _schema_for(list(scale)),
            purpose="score",
            prompt_version=prompt.tag,
            log=log,
        )
    except LLMUnavailable:
        raise
    except LLMError:
        return CriterionScore(
            **base,
            status="needs_review",
            note="Модель не вернула оценку",
            trace_id=_trace(log, calls_before),
        )
    trace = _trace(log, calls_before)
    answers = "\n".join(a for s in related for a in s.answers)

    if out.score is None or out.insufficient_data:
        return CriterionScore(
            **base,
            status="insufficient_data",
            trace_id=trace,
            justification=out.justification.strip(),
            note="Недостаточно сведений в ответах",
        )
    if out.score not in scale:  # схема это исключает, но проверяем и здесь (ПР-01)
        return CriterionScore(
            **base,
            status="needs_review",
            model_score=out.score,
            trace_id=trace,
            note="Балл вне шкалы",
        )
    quotes = []
    for q in out.quotes:
        if quote_match(q[:MAX_QUOTE_CHARS], answers):
            frag = best_fragment(q, answers)
            if frag and frag not in quotes:
                quotes.append(frag)
    if not out.justification.strip():
        return CriterionScore(
            **base,
            status="needs_review",
            model_score=out.score,
            trace_id=trace,
            note="Модель не обосновала балл",
        )
    if not quotes:
        return CriterionScore(
            **base,
            status="needs_review",
            model_score=out.score,
            trace_id=trace,
            justification=out.justification.strip(),
            note="Балл не подтверждён цитатой из ответов",
        )
    return CriterionScore(
        **base,
        status="scored",
        score=out.score,
        justification=out.justification.strip(),
        quotes=quotes,
        trace_id=trace,
    )


def _trace(log, before: int) -> str:
    return log[-1].trace_id if log is not None and len(log) > before else ""
