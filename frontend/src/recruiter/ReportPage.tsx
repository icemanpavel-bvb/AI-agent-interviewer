// Отклик: приглашение (ФТ-02), протокол с оценкой и правкой (ФТ-04…ФТ-06), решение (ФТ-07) и откладывание (ФТ-08).
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api, ApiError, download, newId } from "../api/client";
import ProtocolView from "../components/ProtocolView";
import ScoresTable from "../components/ScoresTable";
import type { ApplicationDetail, DecisionInfo, ModelInfo } from "../types";
import { fmt, StatusPill } from "./Layout";

export default function ReportPage() {
  const id = Number(useParams().id);
  const [a, setA] = useState<ApplicationDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.application(id).then(setA).catch((e: ApiError) => setError(e.message));
  }, [id]);
  useEffect(() => {
    load();
    const t = window.setInterval(load, 10000);
    return () => window.clearInterval(t);
  }, [load]);

  async function run(action: () => Promise<ApplicationDetail | unknown>) {
    setError(null);
    try {
      const r = await action();
      if (r && typeof r === "object" && "candidate" in (r as object)) setA(r as ApplicationDetail);
      else load();
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  if (!a) return error ? <div className="banner banner-error">{error}</div> : <p className="muted">Загружаю…</p>;
  const p = a.protocol;
  return (
    <>
      <p className="muted small"><Link to="/r">← Отклики</Link></p>
      <div className="page-head">
        <div>
          <p className="eyebrow">{a.vacancy.title}</p>
          <h1>{a.candidate.name}</h1>
          <p className="lead">{a.candidate.email || "почта не указана"}</p>
        </div>
        <div className="r-status">
          <StatusPill status={a.status} label={a.status_label} />
          {a.status === "POSTPONED" && <div className="muted small">напомним {fmt(a.postponed_until)}</div>}
        </div>
      </div>
      {error && <div className="banner banner-error">{error}</div>}

      <div className="r-grid">
        <div className="r-main">
          {p ? (
            <section className="card">
              <div className="section-head">
                <h2>Протокол v{p.protocol_version}</h2>
                <div className="protocol-actions">
                  <button className="btn btn-small" onClick={() => download(`/applications/${a.id}/protocol.pdf`, `protocol-${a.id}-v${p.protocol_version}.pdf`).catch((e) => setError(e.message))}>PDF</button>
                  <button className="btn btn-small" onClick={() => download(`/applications/${a.id}/protocol.json`, `protocol-${a.id}-v${p.protocol_version}.json`).catch((e) => setError(e.message))}>JSON</button>
                </div>
              </div>
              <p className="muted small">
                Оценка предварительная. Сценарий {p.scenario.version} · контрольная сумма {p.content_hash?.slice(0, 12)}
                {p.consent?.at && ` · согласие ${fmt(p.consent.at)}`}
              </p>
              <h3>Предварительная оценка</h3>
              <ScoresTable scores={p.scores ?? []} onCorrect={async (b) => { setA(await api.correct(a.id, b)); }} />
              {(p.corrections ?? []).length > 0 && (
                <>
                  <h3>История исправлений</h3>
                  <ul className="history">
                    {p.corrections!.map((c, i) => (
                      <li key={i}>
                        <b>{p.scores?.find((x) => x.id === c.criterion_id)?.name ?? c.criterion_id}</b>: {c.old_score ?? "—"} → {c.new_score ?? "—"} · {c.reason}
                        <span className="muted small"> — {c.author}, {fmt(c.at)}</span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <h3>Ответы кандидата</h3>
              <ProtocolView protocol={p} embedded />
            </section>
          ) : (
            <InterviewCard a={a} onRun={run} />
          )}
        </div>
        <aside className="r-side">
          {p && <InterviewCard a={a} onRun={run} compact />}
          {a.can_decide && <DecisionPanel a={a} onRun={run} reload={load} />}
          <Decisions items={a.decisions} />
          {a.messages.length > 0 && (
            <section className="card">
              <h3>Сообщения кандидату (через Core)</h3>
              {a.messages.map((m, i) => (
                <details key={i} className="msg">
                  <summary>{m.kind === "invitation" ? "Приглашение" : "Решение"} · {fmt(m.created_at)}</summary>
                  <p className="small">{m.body}</p>
                </details>
              ))}
            </section>
          )}
          {a.candidate.resume && (
            <section className="card">
              <h3>Резюме</h3>
              <p className="small pre">{a.candidate.resume}</p>
            </section>
          )}
        </aside>
      </div>
    </>
  );
}

function InterviewCard({ a, onRun, compact = false }: { a: ApplicationDetail; onRun: (f: () => Promise<unknown>) => Promise<void>; compact?: boolean }) {
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [model, setModel] = useState("local");
  const link = a.invitation?.body.match(/https?:\/\/\S+/)?.[0];
  useEffect(() => {
    if (a.can_invite) api.models().then(setModels).catch(() => setModels([]));
  }, [a.can_invite]);
  const s = a.session;
  return (
    <section className="card">
      <h3>Интервью</h3>
      {!a.scenario_published && <div className="banner banner-warn">Сценарий вакансии не утверждён — пригласить нельзя. <Link to={`/r/vacancies/${a.vacancy.id}`}>Открыть сценарий</Link></div>}
      {s && (
        <p className="small">
          {s.finished ? "Интервью завершено" : s.consent === "accepted" ? `Идёт: вопрос ${s.question_number} из ${s.total_questions}` : "Кандидат ещё не начал"}
          {!s.finished && <> · ссылка до {fmt(s.expires_at)}{s.expired && " (истекла)"}</>}
        </p>
      )}
      {link && !s?.finished && !compact && (
        <div className="copy">
          <code>{link}</code>
          <button className="btn btn-small" onClick={() => navigator.clipboard?.writeText(link)}>Копировать</button>
        </div>
      )}
      {a.status === "REPORT_PENDING" && (
        <div className="banner banner-warn">
          Протокол формируется{s?.protocol_status === "failed" ? ": модель была недоступна, повтор идёт автоматически" : "…"}
          {s?.protocol_status === "failed" && <button className="btn btn-small" onClick={() => onRun(() => api.retryProtocol(a.id))}>Повторить сейчас</button>}
        </div>
      )}
      {a.can_invite && (
        <div className="invite">
          {models.length > 1 && (
            <label className="field">Модель для анализа
              <select value={model} onChange={(e) => setModel(e.target.value)}>
                {models.map((m) => <option key={m.id} value={m.id}>{m.local ? `Локальная · ${m.model}` : m.id}</option>)}
              </select>
            </label>
          )}
          <button className="btn btn-primary" onClick={() => onRun(() => api.invite(a.id, newId(), model))}>
            {s ? "Пригласить повторно" : "Направить на интервью с ИИ"}
          </button>
          <p className="muted small">Ссылка действует 3 дня. Приглашение отправляется через HireOS Core.</p>
        </div>
      )}
    </section>
  );
}

function DecisionPanel({ a, onRun, reload }: { a: ApplicationDetail; onRun: (f: () => Promise<unknown>) => Promise<void>; reload: () => void }) {
  const draft = a.decisions.find((d) => !d.sent_at && d.action !== "postpone");
  const [text, setText] = useState(draft?.message ?? "");
  useEffect(() => setText(draft?.message ?? ""), [draft?.id, draft?.message]);
  const dirty = draft !== undefined && text !== draft.message;

  return (
    <section className="card">
      <h3>Решение по отклику</h3>
      <p className="muted small">Приглашение или отказ уходят кандидату только после вашего подтверждения текста.</p>
      {!draft && (
        <div className="decide">
          <button className="btn btn-primary" onClick={() => onRun(() => api.newDecision(a.id, "invite"))}>Пригласить на следующий этап</button>
          <button className="btn" onClick={() => onRun(() => api.newDecision(a.id, "reject"))}>Отклонить</button>
          <div className="row">
            <span className="muted small">Отложить на</span>
            <button className="btn btn-small" onClick={() => onRun(() => api.postpone(a.id, 1))}>1 рабочий день</button>
            <button className="btn btn-small" onClick={() => onRun(() => api.postpone(a.id, 2))}>2 рабочих дня</button>
          </div>
        </div>
      )}
      {draft && (
        <div className="decide">
          <b>{draft.action === "invite" ? "Приглашение на следующий этап" : "Отказ"}</b>
          <textarea rows={6} value={text} onChange={(e) => setText(e.target.value)} />
          {draft.confirmed && !dirty && <div className="pill pill-ok">Текст подтверждён</div>}
          {dirty && <div className="muted small">Текст изменён — сохраните и подтвердите заново.</div>}
          <div className="protocol-actions">
            {dirty && <button className="btn btn-small" onClick={() => onRun(() => api.editDecision(draft.id, text))}>Сохранить текст</button>}
            {!dirty && !draft.confirmed && (
              <button className="btn btn-small" onClick={() => onRun(() => api.confirmDecision(draft.id, text))}>Подтвердить текст</button>
            )}
            <button
              className="btn btn-primary btn-small"
              disabled={dirty || !draft.confirmed}
              onClick={() => {
                if (window.confirm(`Отправить кандидату ${draft.action === "invite" ? "приглашение" : "отказ"}?`))
                  void onRun(() => api.sendDecision(draft.id)).then(reload);
              }}
            >
              Отправить кандидату
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

const ACTION_LABEL: Record<DecisionInfo["action"], string> = { invite: "Приглашение", reject: "Отказ", postpone: "Отложено" };

function Decisions({ items }: { items: DecisionInfo[] }) {
  const done = items.filter((d) => d.sent_at || d.action === "postpone");
  if (!done.length) return null;
  return (
    <section className="card">
      <h3>История решений</h3>
      <ul className="history">
        {done.map((d) => (
          <li key={d.id}>
            {ACTION_LABEL[d.action]}
            {d.postpone_days && ` на ${d.postpone_days} раб. дн.`}
            <span className="muted small"> — {fmt(d.sent_at ?? d.created_at)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
