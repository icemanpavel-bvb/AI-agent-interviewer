"""Предварительная оценка по критериям, согласие, протокол JSON/PDF (ТЗ v3: ФТ-03…ФТ-06, ПР-01)."""

import json

import pytest

from app.interview.runner import InterviewRunner
from app.interview.scoring import score_criteria
from app.llm.base import LLMUnavailable
from app.llm.fake import FakeLLM
from app.reporting.pdf import protocol_pdf
from app.reporting.protocol import build_protocol, content_hash
from app.scenarios import load_scenario

ANSWER = (
    "Делал классификатор отзывов на логистической регрессии, сам собрал датасет и настроил TF-IDF"
)


def answered_runner(score_reply, n_answers=None):
    """Интервью по ml_junior, где на каждый вопрос дан один полный ответ; оценка — score_reply."""
    sc = load_scenario("ml_junior")

    def respond(messages):
        system = messages[0]["content"]
        if "предварительной оценки" in system:
            return score_reply(messages) if callable(score_reply) else score_reply
        q = messages[1]["content"]
        ids = [line[2:].split(":")[0] for line in q.splitlines() if line.startswith("- p")]
        quote = " ".join(ANSWER.split()[:3])
        return {
            "intent": "answer",
            "probes": [{"id": i, "status": "covered", "quote": quote} for i in ids],
        }

    llm = FakeLLM(default=respond)
    r = InterviewRunner(sc, llm)
    r.accept_consent()
    for _ in range(n_answers or len(r.plan)):
        if r.finished:
            break
        r.handle(ANSWER)
    return r, llm


def test_consent_required_before_interview():
    sc = load_scenario("ml_junior")
    r = InterviewRunner(sc, FakeLLM())
    assert r.awaiting_consent
    with pytest.raises(RuntimeError):
        r.handle("ответ")
    declined = InterviewRunner(sc, FakeLLM())
    reply = declined.decline_consent()
    assert declined.finished and declined.declined and reply.finished
    assert build_protocol(declined)["consent"]["status"] == "declined"
    # проверка знаний — без согласия
    assert not InterviewRunner(load_scenario("student_course"), FakeLLM()).awaiting_consent


def test_scores_in_scale_with_grounded_quotes():
    reply = {
        "score": 3,
        "insufficient_data": False,
        "justification": "Описывает задачу и свои действия.",
        "quotes": ["сам собрал датасет"],
    }
    r, llm = answered_runner(reply)
    assert r.finalize() and r.protocol_status == "ready"
    by_id = {s.id: s for s in r.scores}
    j03 = by_id["J03"]
    assert j03.status == "scored" and j03.score == 3 and j03.quotes and j03.trace_id
    # шкалы видит только шаг оценки, заметки recruiter_only — никогда
    score_prompts = [m for m in llm.requests if "предварительной оценки" in m[0]["content"]]
    assert score_prompts and "<answer>" in score_prompts[0][1]["content"]
    interview_prompts = [m for m in llm.requests if "предварительной оценки" not in m[0]["content"]]
    rubric_text = load_scenario("ml_junior").criteria[0].recruiter_only.rubric["1"]
    assert all(rubric_text not in m[1]["content"] for m in interview_prompts)


def test_ungrounded_or_insufficient_scores_are_not_shown_as_scored():
    r, _ = answered_runner(
        {"score": 4, "justification": "Отлично", "quotes": ["этого нет в ответах"]}
    )
    r.finalize()
    statuses = {s.status for s in r.scores if s.status not in ("requires_practice", "not_scored")}
    assert statuses == {"needs_review"} and all(s.score is None for s in r.scores)
    assert any(s.model_score == 4 for s in r.scores)

    r2, _ = answered_runner(
        {"score": None, "insufficient_data": True, "justification": "", "quotes": []}
    )
    r2.finalize()
    assert {s.status for s in r2.scores if s.weight} <= {"insufficient_data", "requires_practice"}


def test_score_schema_limits_scale_and_unanswered_criteria_skip_model():
    sc = load_scenario("ml_junior")
    r = InterviewRunner(sc, FakeLLM())
    r.accept_consent()
    llm = FakeLLM()
    scores = score_criteria(llm, sc, r.states)  # ответов нет — модель не вызывается
    assert not llm.requests and all(s.score is None for s in scores)


def test_model_unavailable_keeps_protocol_pending():
    def down(messages):
        raise LLMUnavailable("нет связи")

    r, _ = answered_runner(down)
    assert r.finalize() is False and r.protocol_status == "failed"
    assert r.llm_log[-1].error.startswith("unavailable")  # НФТ-04: неуспешная попытка в журнале
    r.provider = FakeLLM(
        default={"score": 2, "justification": "Есть проект.", "quotes": ["сам собрал датасет"]}
    )
    assert r.finalize() and r.protocol_status == "ready"


def test_protocol_versions_corrections_and_pdf_match():
    r, _ = answered_runner(
        {"score": 2, "justification": "Есть проект.", "quotes": ["сам собрал датасет"]}
    )
    r.finalize()
    p1 = build_protocol(r)
    assert p1["protocol_version"] == 1 and p1["content_hash"] == content_hash(p1)
    assert all(c["trace_id"] for c in p1["llm"]["log"])  # НФТ-04
    fix = {
        "criterion_id": "J03",
        "old_score": 2,
        "new_score": 3,
        "old_justification": "Есть проект.",
        "new_justification": "Личный вклад подтверждён.",
        "reason": "уточнил по резюме",
        "author": "recruiter@demo",
        "at": "2026-12-09T10:00:00+00:00",
    }
    p2 = build_protocol(r, corrections=[fix])
    j03 = next(s for s in p2["scores"] if s["id"] == "J03")
    assert p2["protocol_version"] == 2 and j03["score"] == 3 and j03["status"] == "corrected"
    assert (
        next(s for s in p2["model_scores"] if s["id"] == "J03")["score"] == 2
    )  # исходный балл сохранён
    assert p2["questions"] == p1["questions"]  # ответы кандидата не меняются
    assert p2["content_hash"] != p1["content_hash"]
    pdf = protocol_pdf(p2, compress=False)
    assert pdf.startswith(b"%PDF") and p2["content_hash"].encode() in pdf
    json.dumps(p2, ensure_ascii=False)  # сериализуется
