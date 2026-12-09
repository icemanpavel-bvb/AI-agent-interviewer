// ФТ-03: до начала интервью — обработка данных, участие ИИ, предварительный характер оценки.
// Без согласия интервью не начинается; явный отказ закрывает сессию.
import { useState } from "react";

export default function ConsentScreen({
  title,
  text,
  onAnswer,
}: {
  title: string;
  text: string;
  onAnswer: (accept: boolean) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [checked, setChecked] = useState(false);

  async function answer(accept: boolean) {
    if (!accept && !window.confirm("Отказаться от интервью? Ссылка перестанет работать.")) return;
    setBusy(true);
    try {
      await onAnswer(accept);
    } finally {
      setBusy(false);
    }
  }

  const [intro, ...rest] = text.split("\n");
  const question = rest.filter((l) => l && !l.startsWith("•")).join(" ");
  const points = rest.filter((l) => l.startsWith("•")).map((l) => l.slice(1).trim());

  return (
    <div className="page narrow">
      <p className="eyebrow">Первичное интервью</p>
      <h1>{title}</h1>
      <div className="consent card">
        <h2>{intro}</h2>
        <ul className="consent-list">
          {points.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
        <label className="check">
          <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
          <span>{question}</span>
        </label>
        <div className="protocol-actions">
          <button className="btn btn-primary" disabled={!checked || busy} onClick={() => answer(true)}>
            Согласен, начать интервью
          </button>
          <button className="btn" disabled={busy} onClick={() => answer(false)}>
            Отказаться
          </button>
        </div>
      </div>
    </div>
  );
}
