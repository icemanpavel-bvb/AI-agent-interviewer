// Предварительная оценка по критериям (ФТ-04) с обоснованием и цитатами.
// В кабинете рекрутера — с правкой балла (ФТ-06): причина обязательна, история сохраняется.
import { useState } from "react";

import type { CriterionScore } from "../types";

export function scoreTone(s: CriterionScore): string {
  if (s.score === null) return s.status === "requires_practice" || s.status === "not_scored" ? "unknown" : "partial";
  const max = Math.max(...s.scale.map(Number));
  const ratio = max > 0 ? s.score / max : 0;
  return ratio >= 0.75 ? "covered" : ratio >= 0.5 ? "partial" : "missing";
}

export default function ScoresTable({
  scores,
  onCorrect,
}: {
  scores: CriterionScore[];
  onCorrect?: (body: { criterion_id: string; score: number | null; justification: string; reason: string }) => Promise<void>;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  return (
    <ul className="scores">
      {scores.map((s) => (
        <li key={s.id} className={`score crit-${scoreTone(s)}`}>
          <div className="score-head">
            <div>
              <div className="score-name">{s.name}</div>
              <div className="muted small">
                вес {s.weight}% · {s.status_label}
                {s.status === "corrected" && s.model_score === null ? "" : ""}
              </div>
            </div>
            <div className="score-value" title={s.scale.length ? `шкала ${s.scale.join("–")}` : ""}>
              {s.score ?? "—"}
              {s.scale.length > 0 && <span className="muted small"> / {s.scale[s.scale.length - 1]}</span>}
            </div>
          </div>
          {s.justification && <p className="score-why">{s.justification}</p>}
          {s.quotes.map((q) => (
            <q key={q} className="score-quote">{q}</q>
          ))}
          {s.note && <p className="muted small">{s.note}{s.model_score !== null && s.status === "needs_review" ? ` (модель предлагала ${s.model_score})` : ""}</p>}
          {onCorrect && s.scale.length > 0 && editing !== s.id && (
            <button className="btn btn-small" onClick={() => setEditing(s.id)}>Исправить</button>
          )}
          {onCorrect && editing === s.id && (
            <CorrectionForm score={s} onCancel={() => setEditing(null)}
              onSave={async (b) => { await onCorrect(b); setEditing(null); }} />
          )}
        </li>
      ))}
    </ul>
  );
}

function CorrectionForm({
  score,
  onSave,
  onCancel,
}: {
  score: CriterionScore;
  onSave: (body: { criterion_id: string; score: number | null; justification: string; reason: string }) => Promise<void>;
  onCancel: () => void;
}) {
  const [value, setValue] = useState(score.score === null ? "" : String(score.score));
  const [why, setWhy] = useState(score.justification);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await onSave({ criterion_id: score.id, score: value === "" ? null : Number(value), justification: why, reason });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="correction">
      <label className="field">
        Балл
        <select value={value} onChange={(e) => setValue(e.target.value)}>
          <option value="">— недостаточно данных</option>
          {score.scale.map((v) => <option key={v} value={v}>{v}</option>)}
        </select>
      </label>
      <label className="field">
        Обоснование
        <textarea rows={2} value={why} onChange={(e) => setWhy(e.target.value)} />
      </label>
      <label className="field">
        Причина исправления (обязательно)
        <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="например, сверил с резюме" />
      </label>
      {error && <div className="error-text">{error}</div>}
      <div className="protocol-actions">
        <button className="btn btn-primary btn-small" disabled={busy || !reason.trim()} onClick={save}>Сохранить</button>
        <button className="btn btn-small" onClick={onCancel}>Отмена</button>
      </div>
    </div>
  );
}
