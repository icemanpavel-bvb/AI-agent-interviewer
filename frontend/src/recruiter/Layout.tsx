// Каркас кабинета рекрутера: навигация, уведомления (ФТ-08, ФТ-09), выход. Без входа — на /r/login.
import { useEffect, useState } from "react";
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";

import { api, auth } from "../api/client";
import type { NotificationInfo, User } from "../types";

export const STATUS_TONE: Record<string, string> = {
  NEW: "muted",
  INVITED: "accent",
  IN_PROGRESS: "accent",
  CONSENT_DECLINED: "bad",
  EXPIRED: "bad",
  REPORT_PENDING: "warn",
  REPORT_READY: "ok",
  UNDER_REVIEW: "ok",
  POSTPONED: "warn",
  APPROVED: "ok",
  REJECTED: "muted",
};

export function StatusPill({ status, label }: { status: string; label: string }) {
  return <span className={`pill pill-${STATUS_TONE[status] ?? "muted"}`}>{label}</span>;
}

export function fmt(dt: string | null | undefined): string {
  if (!dt) return "—";
  return new Date(dt).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" });
}

export default function Layout() {
  const [user, setUser] = useState<User | null>(null);
  const [notes, setNotes] = useState<NotificationInfo[]>([]);
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    if (!auth.get()) return;
    api.me().then(setUser).catch(() => navigate("/r/login"));
  }, [navigate]);

  useEffect(() => {
    if (!auth.get()) return;
    const load = () => api.notifications().then(setNotes).catch(() => {});
    void load();
    const id = window.setInterval(load, 20000);
    return () => window.clearInterval(id);
  }, [location.pathname]);

  if (!auth.get()) return <Navigate to="/r/login" replace />;
  const unread = notes.filter((n) => !n.read).length;

  return (
    <div className="r-shell">
      <header className="r-head">
        <Link to="/r" className="r-brand">HireOS · ИИ-интервьюер</Link>
        <nav className="r-nav">
          <NavLink to="/r" end>Отклики</NavLink>
          <NavLink to="/r/vacancies">Вакансии и сценарии</NavLink>
        </nav>
        <div className="r-tools">
          <button className="btn btn-small" onClick={() => { setOpen(!open); if (!open && unread) api.readNotifications().catch(() => {}); }}>
            Уведомления{unread > 0 && <span className="badge">{unread}</span>}
          </button>
          <span className="muted small">{user?.name}</span>
          <button className="btn btn-small" onClick={() => { auth.set(null); navigate("/r/login"); }}>Выйти</button>
        </div>
      </header>
      {open && (
        <div className="notes card">
          {notes.length === 0 && <p className="muted">Уведомлений нет</p>}
          {notes.map((n) => (
            <Link key={n.id} to={n.link.replace(/^\/r/, "/r")} className={`note ${n.read ? "" : "note-new"}`} onClick={() => setOpen(false)}>
              <span>{n.text}</span>
              <span className="muted small">{fmt(n.created_at)}</span>
            </Link>
          ))}
        </div>
      )}
      <main className="page">
        <Outlet />
      </main>
    </div>
  );
}
