// Все запросы к бэкенду в одном месте. Базовый путь /api/v1 (в разработке — прокси Vite на :8000).
import type {
  ApplicationDetail,
  ApplicationRow,
  DecisionInfo,
  Health,
  ModelInfo,
  NotificationInfo,
  Protocol,
  ScenarioCard,
  Session,
  User,
  Vacancy,
} from "../types";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public category = "",
  ) {
    super(message);
  }
}

// Токен входа рекрутера живёт в sessionStorage вкладки; без хранилища — только в памяти.
let memoryToken: string | null = null;
export const auth = {
  get(): string | null {
    try {
      return sessionStorage.getItem("hireos_token") ?? memoryToken;
    } catch {
      return memoryToken;
    }
  },
  set(token: string | null) {
    memoryToken = token;
    try {
      if (token) sessionStorage.setItem("hireos_token", token);
      else sessionStorage.removeItem("hireos_token");
    } catch {
      /* приватный режим — остаётся в памяти */
    }
  },
};

async function raw(path: string, init?: RequestInit): Promise<Response> {
  const token = auth.get();
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(init?.headers ?? {}),
      },
    });
  } catch {
    throw new ApiError(0, "Нет связи с сервером", "network");
  }
  if (!res.ok) {
    let message = res.status >= 500 && res.status !== 503
      ? "Сервер не отвечает. Запущен ли бэкенд (см. README)?"
      : res.statusText;
    let category = "";
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
      if (typeof body.category === "string") category = body.category;
    } catch {
      /* ответ не JSON — оставляем сообщение по умолчанию */
    }
    if (res.status === 401 && path !== "/auth/login") auth.set(null);
    throw new ApiError(res.status, message, category);
  }
  return res;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return (await (await raw(path, init)).json()) as T;
}

const post = (body?: unknown): RequestInit => ({
  method: "POST",
  body: body === undefined ? undefined : JSON.stringify(body),
});
const send = (method: string, body?: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export function newId(): string {
  try {
    return crypto.randomUUID().replace(/-/g, "");
  } catch {
    return `${Date.now()}${Math.random().toString(36).slice(2)}`;
  }
}

export async function download(path: string, filename: string) {
  const blob = await (await raw(path)).blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const api = {
  // демо и чат кандидата
  models: () => request<ModelInfo[]>("/demo/models"),
  health: (model?: string) =>
    request<Health>(`/demo/health${model ? `?model=${encodeURIComponent(model)}` : ""}`),
  scenarios: () => request<ScenarioCard[]>("/demo/scenarios"),
  start: (body: { scenario_id: string; topic?: string; size?: number; model?: string }) =>
    request<Session>("/demo/start", post(body)),
  session: (token: string) => request<Session>(`/interview/${token}`),
  consent: (token: string, accept: boolean) =>
    request<Session>(`/interview/${token}/consent`, post({ accept })),
  send: (token: string, text: string, requestId: string) =>
    request<Session>(`/interview/${token}/messages`, post({ text, request_id: requestId })),
  stop: (token: string) => request<Session>(`/interview/${token}/stop`, post()),
  protocol: (token: string) => request<Protocol>(`/interview/${token}/protocol`),

  // кабинет рекрутера
  login: (email: string, password: string) =>
    request<{ token: string; user: User }>("/auth/login", post({ email, password })),
  me: () => request<User>("/auth/me"),
  vacancies: () => request<Vacancy[]>("/vacancies"),
  vacancy: (id: number) => request<Vacancy>(`/vacancies/${id}`),
  createVacancy: (title: string, description: string) =>
    request<Vacancy>("/vacancies", post({ title, description })),
  checkScenario: (data: unknown) =>
    request<{ ok: boolean; problems: string[] }>("/vacancies/scenario/check", post({ data })),
  saveDraft: (id: number, data: unknown) => request<Vacancy>(`/vacancies/${id}/draft`, send("PUT", { data })),
  publish: (id: number) => request<Vacancy>(`/vacancies/${id}/publish`, post()),
  applications: () => request<ApplicationRow[]>("/applications"),
  createApplication: (body: { vacancy_id: number; full_name: string; email: string; resume: string }) =>
    request<ApplicationDetail>("/applications", post(body)),
  application: (id: number) => request<ApplicationDetail>(`/applications/${id}`),
  invite: (id: number, key: string, model?: string) =>
    request<ApplicationDetail>(`/applications/${id}/invite`, post({ idempotency_key: key, model })),
  retryProtocol: (id: number) => request<ApplicationDetail>(`/applications/${id}/protocol/retry`, post()),
  correct: (id: number, body: { criterion_id: string; score: number | null; justification: string; reason: string }) =>
    request<ApplicationDetail>(`/applications/${id}/corrections`, post(body)),
  newDecision: (id: number, action: "invite" | "reject") =>
    request<DecisionInfo>(`/applications/${id}/decisions`, post({ action })),
  editDecision: (id: number, message: string) =>
    request<DecisionInfo>(`/applications/decisions/${id}`, send("PATCH", { message })),
  confirmDecision: (id: number, message: string) =>
    request<DecisionInfo>(`/applications/decisions/${id}/confirm`, post({ message })),
  sendDecision: (id: number) => request<DecisionInfo>(`/applications/decisions/${id}/send`, post()),
  postpone: (id: number, days: 1 | 2) =>
    request<ApplicationDetail>(`/applications/${id}/postpone`, post({ days })),
  notifications: () => request<NotificationInfo[]>("/notifications"),
  readNotifications: () => request<{ ok: boolean }>("/notifications/read", post()),
};
