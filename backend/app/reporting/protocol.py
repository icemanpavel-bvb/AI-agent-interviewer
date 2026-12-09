"""Протокол сессии (ТЗ v3: ФТ-05, ФТ-06; D-015).

Для каждого вопроса — пункты со статусами и цитатами; для каждого критерия — сводка по пунктам
и предварительный балл модели с обоснованием (если у критерия есть шкала). Исправления рекрутера
накладываются поверх баллов модели и хранятся историей; ответы кандидата не меняются никогда.

Версия протокола = 1 + число исправлений; content_hash — SHA-256 содержимого. JSON и PDF
строятся из одного и того же словаря и несут одну версию и хэш, поэтому не расходятся.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict

from app.interview.runner import InterviewRunner

LABELS = {
    "knowledge_check": {
        "covered": "тема раскрыта",
        "partial": "раскрыта частично",
        "missing": "не раскрыта",
    },
    "job_interview": {
        "covered": "подтверждено ответами",
        "partial": "частично",
        "missing": "нет информации",
        "unknown": "нужна практическая проверка",
    },
}


SCORE_STATUS_LABELS = {
    "scored": "балл выставлен",
    "insufficient_data": "недостаточно данных",
    "needs_review": "нужна проверка рекрутером",
    "requires_practice": "нужна практическая проверка",
    "not_scored": "без балла",
    "corrected": "исправлено рекрутером",
}


def apply_corrections(scores: list[dict], corrections: list[dict]) -> list[dict]:
    """Итоговые баллы: последнее исправление рекрутера по критерию заменяет балл модели."""
    by_id = {s["id"]: dict(s) for s in scores}
    for c in corrections:
        s = by_id.get(c["criterion_id"])
        if s is None:
            continue
        s["score"] = c["new_score"]
        s["justification"] = c["new_justification"]
        s["status"] = "corrected"
        s["status_label"] = SCORE_STATUS_LABELS["corrected"]
    return [by_id[s["id"]] for s in scores]


def content_hash(protocol: dict) -> str:
    body = {k: v for k, v in protocol.items() if k not in ("content_hash", "generated_at")}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_protocol(
    runner: InterviewRunner,
    *,
    corrections: list[dict] | None = None,
    context: dict | None = None,
    generated_at: str | None = None,
) -> dict:
    corrections = corrections or []
    sc = runner.scenario
    questions = []
    for i, st in enumerate(runner.states):
        asked = i < runner.index or (i == runner.index and bool(st.answers or st.ended_by))
        questions.append(
            {
                "id": st.question.id,
                "text": st.question.text,
                "criteria": st.question.criteria,
                "asked": asked,
                "answers": st.answers,
                "followups": st.followups,
                "ended_by": st.ended_by or ("not_asked" if not asked else ""),
                "completeness": st.completeness,
                "needs_manual_check": st.llm_failed,
                "flags": st.flags,
                "probes": [
                    {
                        "id": p.id,
                        "text": p.text,
                        "status": p.status,
                        "quote": p.quote,
                        "quote_check": p.quote_check,
                    }
                    for p in st.probes
                ],
            }
        )

    criteria = []
    for c in sc.criteria:
        related = [q for q in questions if c.id in q["criteria"] and q["asked"]]
        if not related:
            continue
        if c.requires_practice:
            status = "unknown"
        else:
            statuses = [p["status"] for q in related for p in q["probes"]]
            if statuses and all(s == "covered" for s in statuses):
                status = "covered"
            elif any(s != "missing" for s in statuses):
                status = "partial"
            else:
                status = "missing"
        criteria.append(
            {
                "id": c.id,
                "name": c.name,
                "status": status,
                "label": LABELS[sc.kind].get(status, status),
                "questions": [q["id"] for q in related],
            }
        )

    model_scores = [
        {**asdict(s), "status_label": SCORE_STATUS_LABELS.get(s.status, s.status)}
        for s in (getattr(runner, "scores", None) or [])
    ]
    calls = runner.llm_log
    protocol = {
        "protocol_version": 1 + len(corrections),
        "status": getattr(runner, "protocol_status", "ready"),
        "scenario": {
            "id": sc.id,
            "title": sc.title,
            "kind": sc.kind,
            "level": sc.level,
            "version": getattr(runner, "scenario_version", ""),
        },
        "context": context or getattr(runner, "trace_context", {}),
        "consent": {
            "status": getattr(runner, "consent", None),
            "at": getattr(runner, "consent_at", None),
        },
        "scores": apply_corrections(model_scores, corrections),
        "model_scores": model_scores,
        "corrections": corrections,
        "started_at": runner.started_at,
        "finished_at": runner.finished_at,
        "stopped_early": runner.stopped,
        "criteria": criteria,
        "questions": questions,
        "transcript": [asdict(t) for t in runner.transcript],
        "llm": {
            "model": getattr(runner, "model_label", None) or getattr(runner.provider, "model", "?"),
            "calls": len(calls),
            "invalid_json": sum(1 for c in calls if not c.valid_json),
            "avg_latency_ms": int(sum(c.latency_ms for c in calls) / len(calls)) if calls else 0,
            "max_latency_ms": max((c.latency_ms for c in calls), default=0),
            "log": [asdict(c) for c in calls],
        },
    }
    protocol["content_hash"] = content_hash(protocol)
    protocol["generated_at"] = generated_at or runner.finished_at
    return protocol
