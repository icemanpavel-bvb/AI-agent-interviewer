// Вакансии и их сценарии (ФТ-01, ПР-03): черновик в JSON, проверка полноты, публикация.
// Опубликованная версия не меняется; начатые интервью продолжают свою версию.
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api, ApiError } from "../api/client";
import type { Vacancy } from "../types";
import { fmt } from "./Layout";

export default function VacanciesPage() {
  const { id } = useParams();
  return id ? <ScenarioEditor id={Number(id)} /> : <VacancyList />;
}

function VacancyList() {
  const [items, setItems] = useState<Vacancy[] | null>(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();
  useEffect(() => {
    api.vacancies().then(setItems).catch((e: ApiError) => setError(e.message));
  }, []);

  async function create(e: FormEvent) {
    e.preventDefault();
    try {
      const v = await api.createVacancy(title, "");
      navigate(`/r/vacancies/${v.id}`);
    } catch (err) {
      setError((err as ApiError).message);
    }
  }

  return (
    <>
      <p className="eyebrow">Настройка</p>
      <h1>Вакансии и сценарии</h1>
      <p className="lead">Пригласить кандидата можно только по утверждённому сценарию: вопросы, эталонные ответы, критерии и шкалы.</p>
      {error && <div className="banner banner-error">{error}</div>}
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th>Вакансия</th><th>Сценарий</th><th>Черновик</th><th>Откликов</th></tr></thead>
          <tbody>
            {(items ?? []).map((v) => (
              <tr key={v.id}>
                <td><Link to={`/r/vacancies/${v.id}`}>{v.title}</Link></td>
                <td>{v.published ? <span className="pill pill-ok">версия {v.published.number}</span> : <span className="pill pill-warn">не утверждён</span>}</td>
                <td className="small muted">{v.draft ? `версия ${v.draft.number}, ${fmt(v.draft.created_at)}` : "—"}</td>
                <td>{v.applications}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <form className="row" onSubmit={create}>
        <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Название новой вакансии" />
        <button className="btn" disabled={title.trim().length < 3}>Создать вакансию</button>
      </form>
    </>
  );
}

const EMPTY_SCENARIO = {
  id: "new_vacancy",
  title: "",
  kind: "job_interview",
  level: "junior",
  questions: [],
  criteria: [],
};

function ScenarioEditor({ id }: { id: number }) {
  const [v, setV] = useState<Vacancy | null>(null);
  const [text, setText] = useState("");
  const [problems, setProblems] = useState<string[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  function show(x: Vacancy) {
    setV(x);
    const data = x.draft?.data ?? x.published?.data ?? { ...EMPTY_SCENARIO, title: x.title };
    setText(JSON.stringify(data, null, 2));
  }
  useEffect(() => {
    api.vacancy(id).then(show).catch((e: ApiError) => setError(e.message));
  }, [id]);

  function parsed(): unknown | null {
    try {
      return JSON.parse(text);
    } catch (e) {
      setError(`JSON не разобран: ${(e as Error).message}`);
      return null;
    }
  }

  async function act(kind: "check" | "save" | "publish") {
    setError(null);
    setMessage(null);
    const data = parsed();
    if (data === null) return;
    try {
      if (kind === "check") {
        const r = await api.checkScenario(data);
        setProblems(r.problems);
        setMessage(r.ok ? "Сценарий полный — его можно утвердить." : null);
      } else if (kind === "save") {
        show(await api.saveDraft(id, data));
        setMessage("Черновик сохранён.");
      } else {
        await api.saveDraft(id, data);
        show(await api.publish(id));
        setProblems([]);
        setMessage("Сценарий утверждён. Новые приглашения пойдут по этой версии.");
      }
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  if (!v) return error ? <div className="banner banner-error">{error}</div> : <p className="muted">Загружаю…</p>;
  return (
    <>
      <p className="muted small"><Link to="/r/vacancies">← Вакансии</Link></p>
      <h1>{v.title}</h1>
      <p className="lead">
        {v.published ? `Утверждена версия ${v.published.number} (${v.published.content_hash.slice(0, 12)}, ${fmt(v.published.published_at)}).` : "Утверждённой версии нет."}
        {v.draft && ` Черновик — версия ${v.draft.number}.`}
      </p>
      <p className="muted small">
        Сценарий: вопросы с эталонами и пунктами проверки, критерии с весами и шкалами. Поля <code>recruiter_only</code> и
        практические кейсы кандидату и модели в ходе интервью не показываются.
      </p>
      {error && <div className="banner banner-error">{error}</div>}
      {message && <div className="banner banner-ok">{message}</div>}
      {problems && problems.length > 0 && (
        <div className="banner banner-warn">
          <b>Чего не хватает для утверждения:</b>
          <ul>{problems.map((p) => <li key={p}>{p}</li>)}</ul>
        </div>
      )}
      <textarea className="code-editor" spellCheck={false} value={text} onChange={(e) => setText(e.target.value)} rows={28} />
      <div className="protocol-actions">
        <button className="btn" onClick={() => act("check")}>Проверить</button>
        <button className="btn" onClick={() => act("save")}>Сохранить черновик</button>
        <button className="btn btn-primary" onClick={() => act("publish")}>Утвердить</button>
      </div>
    </>
  );
}
