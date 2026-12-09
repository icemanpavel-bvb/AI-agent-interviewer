// Отклики организации: статусы, оценка, «Новый отклик» (в рабочем контуре отклики приходят из HireOS Core).
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { api, ApiError } from "../api/client";
import type { ApplicationRow, Vacancy } from "../types";
import { fmt, StatusPill } from "./Layout";

const FILTERS: [string, string][] = [
  ["", "Все"],
  ["REPORT_READY", "Протокол готов"],
  ["UNDER_REVIEW", "На рассмотрении"],
  ["POSTPONED", "Отложенные"],
  ["INVITED", "Приглашены"],
  ["IN_PROGRESS", "Проходят"],
];

export default function ApplicationsPage() {
  const [rows, setRows] = useState<ApplicationRow[] | null>(null);
  const [vacancies, setVacancies] = useState<Vacancy[]>([]);
  const [filter, setFilter] = useState("");
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = () => api.applications().then(setRows).catch((e: ApiError) => setError(e.message));
    void load();
    api.vacancies().then(setVacancies).catch(() => {});
    const id = window.setInterval(load, 15000);
    return () => window.clearInterval(id);
  }, []);

  const shown = (rows ?? []).filter((r) => !filter || r.status === filter);
  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Первичный скрининг</p>
          <h1>Отклики</h1>
          <p className="lead">Кандидат проходит интервью с ИИ-ассистентом по ссылке. Предварительная оценка — подсказка; решение принимаете вы.</p>
        </div>
        <button className="btn btn-primary" onClick={() => setAdding(!adding)}>Новый отклик</button>
      </div>
      {error && <div className="banner banner-error">{error}</div>}
      {adding && <NewApplication vacancies={vacancies} onClose={() => setAdding(false)} />}
      <div className="filters">
        {FILTERS.map(([value, label]) => (
          <button key={value} className={`btn btn-small ${filter === value ? "btn-on" : ""}`} onClick={() => setFilter(value)}>{label}</button>
        ))}
      </div>
      {rows === null ? <p className="muted">Загружаю…</p> : shown.length === 0 ? (
        <p className="muted">Откликов нет. Создайте отклик кнопкой «Новый отклик».</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr><th>Кандидат</th><th>Вакансия</th><th>Статус</th><th>Оценка ИИ</th><th>Обновлён</th></tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.id}>
                  <td><Link to={`/r/applications/${r.id}`}>{r.candidate}</Link></td>
                  <td>{r.vacancy}</td>
                  <td>
                    <StatusPill status={r.status} label={r.status_label} />
                    {r.postponed_until && r.status === "POSTPONED" && <div className="muted small">до {fmt(r.postponed_until)}</div>}
                  </td>
                  <td className="small">{r.score_summary || "—"}</td>
                  <td className="small muted">{fmt(r.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function NewApplication({ vacancies, onClose }: { vacancies: Vacancy[]; onClose: () => void }) {
  const [vacancy, setVacancy] = useState<number | "">(vacancies.find((v) => v.published)?.id ?? "");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [resume, setResume] = useState("");
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const a = await api.createApplication({ vacancy_id: Number(vacancy), full_name: name, email, resume });
      navigate(`/r/applications/${a.id}`);
    } catch (err) {
      setError((err as ApiError).message);
    }
  }

  return (
    <form className="card form" onSubmit={submit}>
      <h2>Новый отклик</h2>
      <p className="muted small">В рабочем контуре отклик и резюме приходят из HireOS Core; здесь — заглушка Core.</p>
      <label className="field">Вакансия
        <select value={vacancy} onChange={(e) => setVacancy(Number(e.target.value))}>
          <option value="">— выберите —</option>
          {vacancies.map((v) => (
            <option key={v.id} value={v.id}>{v.title}{v.published ? "" : " (сценарий не утверждён)"}</option>
          ))}
        </select>
      </label>
      <label className="field">ФИО кандидата<input value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className="field">Почта<input value={email} onChange={(e) => setEmail(e.target.value)} /></label>
      <label className="field">Резюме (текст)<textarea rows={4} value={resume} onChange={(e) => setResume(e.target.value)} /></label>
      {error && <div className="error-text">{error}</div>}
      <div className="protocol-actions">
        <button className="btn btn-primary" disabled={!vacancy || name.trim().length < 2}>Создать</button>
        <button type="button" className="btn" onClick={onClose}>Отмена</button>
      </div>
    </form>
  );
}
