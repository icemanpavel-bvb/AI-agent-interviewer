// Типы ответов API (backend/app/schemas/interview.py и reporting/protocol.py).

export type Kind = "job_interview" | "knowledge_check";

// Совпадает с MAX_INPUT_CHARS в backend/app/interview/guardrails.py и SendIn в API.
export const MAX_ANSWER_CHARS = 3000;
export type ProbeStatus = "covered" | "partial" | "missing";

export interface Topic {
  id: string;
  name: string;
  questions: number;
}

export interface ScenarioCard {
  id: string;
  title: string;
  kind: Kind;
  level: string;
  status: "draft" | "ready";
  tags: string[];
  description: string;
  questions_total: number;
  session_size: number;
  topics: Topic[];
}

export interface Message {
  role: "assistant" | "candidate";
  kind:
    | "consent"
    | "greeting"
    | "base_question"
    | "followup"
    | "clarify"
    | "answer"
    | "redirect"
    | "notice"
    | "closing";
  text: string;
  question_id: string | null;
  question_number: number | null;
  at: string;
}

export interface Probe {
  id: string;
  text: string;
  status: ProbeStatus;
  quote: string | null;
  // Отладка: что сказала модель до проверки цитаты кодом.
  model_status?: string | null;
  model_quote?: string | null;
  quote_check?: "exact" | "fuzzy" | "rejected" | "";
}

export interface LLMCallInfo {
  purpose: string;
  latency_ms: number;
  valid_json: boolean;
  attempts: number;
}

export interface Debug {
  question_id: string;
  question_number: number;
  completeness: "complete" | "partial" | "empty";
  followups: number;
  max_followups: number;
  probes: Probe[];
  last_calls: LLMCallInfo[];
}

export interface Session {
  token: string;
  model: string; // local-модель или имя из llm_keys.json
  model_local: boolean;
  scenario: { id: string; title: string; kind: Kind; level: string };
  question_number: number;
  total_questions: number;
  finished: boolean;
  stopped: boolean;
  messages: Message[];
  debug: Debug | null;
  demo: boolean;
  awaiting_consent: boolean; // ФТ-03: до начала интервью — согласие
  consent_text: string;
  declined: boolean;
  expires_at: string | null;
  protocol_status: "pending" | "ready" | "failed";
}

// Модель для проверки ответов (D-013): локальная или облачная из llm_keys.json, без ключа.
export interface ModelInfo {
  id: string;
  provider: string;
  model: string;
  local: boolean;
  note: string;
}

export interface Health {
  ok: boolean;
  model: string;
  url: string;
  message: string;
}

export interface ProtocolCriterion {
  id: string;
  name: string;
  status: ProbeStatus | "unknown";
  label: string;
  questions: string[];
}

export interface ProtocolQuestion {
  id: string;
  text: string;
  criteria: string[];
  asked: boolean;
  answers: string[];
  followups: number;
  ended_by: string;
  completeness: string;
  needs_manual_check: boolean;
  flags: string[];
  probes: Probe[];
}

// Предварительный балл по критерию (ФТ-04) и исправления рекрутера (ФТ-06).
export type ScoreStatus =
  | "scored"
  | "insufficient_data"
  | "needs_review"
  | "requires_practice"
  | "not_scored"
  | "corrected";

export interface CriterionScore {
  id: string;
  name: string;
  weight: number;
  scale: string[];
  status: ScoreStatus;
  status_label: string;
  score: number | null;
  justification: string;
  quotes: string[];
  note: string;
  model_score: number | null;
  trace_id: string;
}

export interface CorrectionRecord {
  criterion_id: string;
  old_score: number | null;
  new_score: number | null;
  old_justification: string;
  new_justification: string;
  reason: string;
  author: string;
  at: string;
}

export interface Protocol {
  protocol_version?: number;
  content_hash?: string;
  status?: string;
  scores?: CriterionScore[];
  model_scores?: CriterionScore[];
  corrections?: CorrectionRecord[];
  consent?: { status: string | null; at: string | null };
  context?: Record<string, unknown>;
  scenario: { id: string; title: string; kind: Kind; level: string; version?: string };
  started_at: string;
  finished_at: string | null;
  stopped_early: boolean;
  criteria: ProtocolCriterion[];
  questions: ProtocolQuestion[];
  llm: {
    model: string;
    calls: number;
    invalid_json: number;
    avg_latency_ms: number;
    max_latency_ms: number;
  };
  references?: Record<string, string>;
}

// ---------- кабинет рекрутера ----------

export interface User {
  id: number;
  email: string;
  name: string;
  can_edit_scenarios: boolean;
}

export interface ScenarioVersion {
  id: number;
  number: number;
  status: "draft" | "published" | "archived";
  content_hash: string;
  created_at: string;
  published_at: string | null;
  data: Record<string, unknown>;
}

export interface Vacancy {
  id: number;
  title: string;
  description: string;
  published: ScenarioVersion | null;
  draft: ScenarioVersion | null;
  applications: number;
}

export interface ApplicationRow {
  id: number;
  candidate: string;
  vacancy: string;
  vacancy_id: number;
  status: string;
  status_label: string;
  postponed_until: string | null;
  updated_at: string;
  score_summary: string;
}

export interface DecisionInfo {
  id: number;
  action: "invite" | "reject" | "postpone";
  message: string;
  confirmed: boolean;
  confirmed_at: string | null;
  sent_at: string | null;
  postpone_days: number | null;
  created_at: string;
}

export interface ApplicationDetail {
  id: number;
  status: string;
  status_label: string;
  candidate: { name: string; email: string; resume: string };
  vacancy: { id: number; title: string };
  postponed_until: string | null;
  session: {
    id: number;
    invited_at: string;
    expires_at: string;
    expired: boolean;
    consent: string | null;
    finished: boolean;
    protocol_status: string;
    question_number: number;
    total_questions: number;
  } | null;
  invitation: { kind: string; body: string; created_at: string } | null;
  messages: { kind: string; body: string; created_at: string }[];
  protocol: Protocol | null;
  protocol_versions: number[];
  decisions: DecisionInfo[];
  can_invite: boolean;
  can_decide: boolean;
  scenario_published: boolean;
}

export interface NotificationInfo {
  id: number;
  kind: string;
  text: string;
  link: string;
  created_at: string;
  read: boolean;
}
