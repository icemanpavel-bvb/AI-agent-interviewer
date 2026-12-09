"""API демо и чата кандидата на фейковой модели: старт, согласие, ход, недоступность модели."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from app.api.deps import get_registry
from app.core.config import settings
from app.db import Database
from app.interview.store import SessionStore
from app.llm.base import LLMUnavailable
from app.llm.fake import FakeLLM
from app.llm.registry import ModelRegistry
from app.main import app


def cover_all(messages):
    """Фейковый анализ: все пункты раскрыты, цитата — первые слова ответа."""
    user = messages[1]["content"]
    answer = user.split("<answer>")[1].split("</answer>")[0].strip().split("\n")[-1]
    ids = [line[2:].split(":")[0] for line in user.splitlines() if line.startswith("- p")]
    quote = " ".join(answer.split()[:3])
    return {
        "intent": "answer",
        "probes": [{"id": i, "status": "covered", "quote": quote} for i in ids],
    }


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "llm_warmup_on_start", False)
    monkeypatch.setattr(settings, "sweep_interval_seconds", 0)
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path / 'test.db'}")
    llm = FakeLLM(default=cover_all)
    registry = ModelRegistry(llm, tmp_path / "llm_keys.json")
    app.dependency_overrides[get_registry] = lambda: registry
    with TestClient(app) as c:
        c.llm = llm
        c.registry = registry
        yield c
    app.dependency_overrides.clear()


def start_job(client, **kw):
    """Демо-собеседование: старт и согласие кандидата (ФТ-03)."""
    s = client.post("/api/v1/demo/start", json={"scenario_id": "ml_junior", **kw}).json()
    assert s["awaiting_consent"] and "ИИ-ассистент" in s["consent_text"]
    return client.post(f"/api/v1/interview/{s['token']}/consent", json={"accept": True}).json()


def test_scenarios_list(client):
    cards = {c["id"]: c for c in client.get("/api/v1/demo/scenarios").json()}
    assert {"ml_junior", "omto_analyst", "ml_middle", "student_course"} <= set(cards)
    assert cards["student_course"]["session_size"] == 10
    assert cards["student_course"]["topics"] and not cards["ml_junior"]["topics"]


def test_full_flow(client):
    r = client.post(
        "/api/v1/demo/start", json={"scenario_id": "student_course", "size": 2, "seed": 1}
    )
    assert r.status_code == 201
    s = r.json()
    token = s["token"]
    assert s["total_questions"] == 2 and s["question_number"] == 1
    assert [m["kind"] for m in s["messages"]] == ["greeting", "base_question"]

    s = client.post(
        f"/api/v1/interview/{token}/messages", json={"text": "Подробный ответ по теме"}
    ).json()
    assert s["question_number"] == 2
    assert s["debug"]["completeness"] == "complete" and s["debug"]["question_number"] == 1

    s = client.post(
        f"/api/v1/interview/{token}/messages", json={"text": "Второй подробный ответ"}
    ).json()
    assert s["finished"] and s["messages"][-1]["kind"] == "closing"

    p = client.get(f"/api/v1/interview/{token}/protocol").json()
    assert p["criteria"] and "references" in p
    assert (
        client.post(f"/api/v1/interview/{token}/messages", json={"text": "ещё"}).status_code == 409
    )


def test_model_unavailable_keeps_state(client):
    token = start_job(client)["token"]

    def down(_):
        raise LLMUnavailable("Ollama недоступна")

    client.llm.responses.append(down)
    r = client.post(f"/api/v1/interview/{token}/messages", json={"text": "ответ"})
    assert r.status_code == 503
    s = client.get(f"/api/v1/interview/{token}").json()
    assert len(s["messages"]) == 3 and s["question_number"] == 1  # ответ не засчитан


def test_job_interview_has_no_references_and_stop(client):
    raw = client.post("/api/v1/demo/start", json={"scenario_id": "ml_junior"}).json()["token"]
    assert client.post(f"/api/v1/interview/{raw}/messages", json={"text": "x"}).status_code == 409
    token = client.post(f"/api/v1/interview/{raw}/consent", json={"accept": True}).json()["token"]
    s = client.post(f"/api/v1/interview/{token}/stop").json()
    assert s["finished"] and s["stopped"]
    assert "references" not in client.get(f"/api/v1/interview/{token}/protocol").json()


def test_errors(client, monkeypatch):
    assert client.post("/api/v1/demo/start", json={"scenario_id": "nope"}).status_code == 404
    bad_topic = {"scenario_id": "ml_junior", "topic": "J01"}
    assert client.post("/api/v1/demo/start", json=bad_topic).status_code == 400
    assert client.get("/api/v1/interview/unknown").status_code == 404
    monkeypatch.setattr(settings, "demo_mode", False)
    assert client.get("/api/v1/demo/scenarios").status_code == 404


def test_session_survives_restart(tmp_path):
    """Сессия в БД поднимается новым хранилищем (как после перезапуска сервера)."""
    from datetime import timedelta

    from app.interview.runner import InterviewRunner
    from app.scenarios import load_scenario

    url = f"sqlite:///{tmp_path / 'db.sqlite'}"
    db = Database(url)
    db.create_all()
    runner = InterviewRunner(load_scenario("ml_junior"), FakeLLM())
    runner.accept_consent()
    entry = SessionStore(db).create(runner, ttl=timedelta(days=3))

    second = SessionStore(Database(url))  # «новый процесс»
    restored = second.get(entry.token)
    assert restored is not None and restored.runner.provider is None
    assert [t.kind for t in restored.runner.transcript] == ["consent", "greeting", "base_question"]
    assert second.get("../../etc/passwd") is None  # токен проверяется перед обращением к БД


def test_too_long_message_rejected(client):
    token = start_job(client)["token"]
    assert (
        client.post(f"/api/v1/interview/{token}/messages", json={"text": "а" * 3001}).status_code
        == 422
    )


def test_models_and_cloud_choice(client):
    models = client.get("/api/v1/demo/models").json()
    assert [m["id"] for m in models] == ["local"]
    r = client.post("/api/v1/demo/start", json={"scenario_id": "ml_junior", "model": "groq/нет"})
    assert r.status_code == 400

    cloud = FakeLLM(default=cover_all)
    client.registry.keys_file.write_text(
        '{"groq/llama-3.3-70b-versatile": "gsk_secret", "_comment": "x"}', encoding="utf-8"
    )
    models = client.get("/api/v1/demo/models").json()
    assert [m["id"] for m in models] == ["local", "groq/llama-3.3-70b-versatile"]
    assert "gsk_secret" not in str(models)
    client.registry.get("groq/llama-3.3-70b-versatile")  # создаём провайдер и подменяем фейком
    client.registry._providers["groq/llama-3.3-70b-versatile"] = cloud

    s = start_job(client, model="groq/llama-3.3-70b-versatile")
    assert s["model"] == "groq/llama-3.3-70b-versatile" and not s["model_local"]
    client.post(f"/api/v1/interview/{s['token']}/messages", json={"text": "Пять лет делал модели."})
    assert cloud.requests and not client.llm.requests  # ответ проверила выбранная модель
    proto = client.get(f"/api/v1/interview/{s['token']}/protocol").json()
    assert proto["llm"]["model"] == "groq/llama-3.3-70b-versatile"

    # ключ убрали из файла — ход не засчитывается, понятная ошибка
    client.registry.keys_file.write_text("{}", encoding="utf-8")
    import os
    import time

    os.utime(client.registry.keys_file, (time.time() + 5, time.time() + 5))
    r = client.post(f"/api/v1/interview/{s['token']}/messages", json={"text": "ещё"})
    assert r.status_code == 503 and "llm_keys.json" in r.json()["detail"]


def test_cloud_model_falls_back_and_session_switches(client):
    def down(messages):
        raise LLMUnavailable("openrouter: перегружена (HTTP 429)")

    client.registry.keys_file.write_text(
        '{"openrouter/a:free": "k1", "openrouter/b:free": "k2"}', encoding="utf-8"
    )
    client.registry.list()
    client.registry.get("openrouter/a:free")
    client.registry.get("openrouter/b:free")
    backup = FakeLLM(default=cover_all)
    client.registry._providers["openrouter/a:free"] = FakeLLM(default=down)
    client.registry._providers["openrouter/b:free"] = backup

    s = start_job(client, model="openrouter/a:free")
    r = client.post(
        f"/api/v1/interview/{s['token']}/messages", json={"text": "Пять лет делал модели."}
    )
    assert r.status_code == 200
    s = r.json()
    assert s["model"] == "openrouter/b:free" and backup.requests
    notes = [m["text"] for m in s["messages"] if m["kind"] == "notice"]
    assert notes and "openrouter/a:free" in notes[0]
    # следующий ход сразу идёт на модель, которая ответила
    client.post(f"/api/v1/interview/{s['token']}/messages", json={"text": "Ещё ответ про модели."})
    assert (
        len(
            [
                m
                for m in client.get(f"/api/v1/interview/{s['token']}").json()["messages"]
                if m["kind"] == "notice"
            ]
        )
        == 1
    )
