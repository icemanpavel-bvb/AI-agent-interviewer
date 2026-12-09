"""Policy: лимит уточнений и порядок вопросов."""

from app.interview.policy import NextStep, PolicyInput, decide


def test_followup_when_partial_and_limit_not_reached():
    assert decide(PolicyInput("partial", 0, 2, 0, 5)) == NextStep.FOLLOWUP


def test_no_more_than_two_followups():
    assert decide(PolicyInput("partial", 2, 2, 0, 5)) == NextStep.NEXT_QUESTION


def test_finalize_after_last_question():
    assert decide(PolicyInput("complete", 0, 2, 4, 5)) == NextStep.FINALIZE


def test_total_question_budget():
    # 10 основных + 10 уточнений = 20: дальше уточнять нельзя, хотя по вопросу лимит не исчерпан
    assert decide(PolicyInput("partial", 0, 2, 5, 10, followups_total=9)) == NextStep.FOLLOWUP
    assert decide(PolicyInput("partial", 0, 2, 5, 10, followups_total=10)) == NextStep.NEXT_QUESTION
    # 20 основных вопросов — уточнений не остаётся
    assert decide(PolicyInput("partial", 0, 2, 0, 20)) == NextStep.NEXT_QUESTION
