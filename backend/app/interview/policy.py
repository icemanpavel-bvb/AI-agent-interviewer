"""Детерминированные правила диалога. LLM только сообщает о полноте ответа, решение принимает этот модуль."""

from dataclasses import dataclass
from enum import StrEnum

from app.schemas.scenario import MAX_FOLLOWUPS, MAX_TOTAL_QUESTIONS


class NextStep(StrEnum):
    FOLLOWUP = "followup"
    NEXT_QUESTION = "next_question"
    FINALIZE = "finalize"


@dataclass
class PolicyInput:
    completeness: str  # complete | partial | empty
    followups_used: int  # уточнений по текущему вопросу
    max_followups: int  # из вопроса, не больше 2
    question_index: int  # 0-based
    total_questions: int
    followups_total: int = 0  # уточнений за всё интервью


def followup_budget_left(total_questions: int, followups_total: int) -> int:
    """Сколько уточнений ещё можно задать, чтобы всего вопросов было не больше MAX_TOTAL_QUESTIONS."""
    return max(0, MAX_TOTAL_QUESTIONS - total_questions - followups_total)


def decide(p: PolicyInput) -> NextStep:
    if (
        p.completeness != "complete"
        and p.followups_used < min(p.max_followups, MAX_FOLLOWUPS)
        and followup_budget_left(p.total_questions, p.followups_total) > 0
    ):
        return NextStep.FOLLOWUP
    if p.question_index + 1 < p.total_questions:
        return NextStep.NEXT_QUESTION
    return NextStep.FINALIZE
