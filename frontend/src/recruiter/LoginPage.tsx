// Вход рекрутера. Демо-учётная запись создаётся при первом запуске (см. README).
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { api, ApiError, auth } from "../api/client";

export default function LoginPage() {
  const [email, setEmail] = useState("recruiter@demo.local");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const r = await api.login(email, password);
      auth.set(r.token);
      navigate("/r");
    } catch (err) {
      setError((err as ApiError).message);
    }
  }

  return (
    <div className="page narrow">
      <p className="eyebrow">HireOS</p>
      <h1>Кабинет рекрутера</h1>
      <form className="card form" onSubmit={submit}>
        <label className="field">Почта<input value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></label>
        <label className="field">Пароль<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" autoFocus /></label>
        {error && <div className="error-text">{error}</div>}
        <button className="btn btn-primary" disabled={!email || !password}>Войти</button>
        <p className="muted small">Демо: recruiter@demo.local / demo</p>
      </form>
    </div>
  );
}
