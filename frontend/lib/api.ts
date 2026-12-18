// Talks to the FastAPI backend. The browser calls it directly with the login cookie
// (credentials: "include"); the API allows this origin via CORS_ORIGINS.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

type Options = { method?: string; json?: unknown; form?: FormData };

export async function api<T = unknown>(path: string, options: Options = {}): Promise<T> {
  const init: RequestInit = { method: options.method ?? (options.json || options.form ? "POST" : "GET"), credentials: "include" };
  if (options.json !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(options.json);
  } else if (options.form) {
    init.body = options.form;
  }

  let response: Response;
  try {
    response = await fetch(API_URL + path, init);
  } catch {
    throw new ApiError(0, `Can't reach the API at ${API_URL}. Is it running?`);
  }
  if (response.status === 401 && !path.startsWith("/auth/")) {
    window.location.href = "/login";
  }
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response));
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json();
    const detail = body.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      // Our own lists of sentences, or FastAPI's validation errors ({loc, msg}).
      return detail.map((d) => (typeof d === "string" ? d : readable(d))).join("\n");
    }
  } catch {
    // not JSON
  }
  return `Request failed (${response.status})`;
}

function readable(d: { loc?: string[]; msg?: string; type?: string }): string {
  const field = d.loc?.slice(1).join(".") ?? "";
  if (field === "username" && d.type === "string_pattern_mismatch") {
    return "Username: use 3–30 letters, digits or _ (no spaces, dots or @).";
  }
  return `${field}: ${d.msg}`;
}

// --- shapes returned by the API ---------------------------------------------------------

export type User = { id: string; username: string };
export type Course = { id: string; name: string; created_at: string };
export type Topic = {
  id: string;
  name: string;
  documents: number;
  pages: number;
  score: number | null;
  points_earned: number;
  points_possible: number;
};
export type Session = {
  id: string;
  course_id: string;
  name: string;
  status: "setup" | "active";
  started_at: string | null;
  created_at: string;
};
export type DocumentKind = "lecture" | "notes" | "past_exam";
export type Doc = {
  id: string;
  session_id: string;
  filename: string;
  kind: DocumentKind;
  status: "queued" | "processing" | "ready" | "failed";
  error: string | null;
  page_count: number | null;
  size_bytes: number;
  created_at: string;
};
export type ExamSummary = { id: string; title: string; question_count: number; total_points: number; created_at: string };
export type QuestionType = "multiple_choice" | "short_answer" | "long_answer";
export type PublicQuestion = { id: string; type: QuestionType; topic: string; points: number; prompt: string; choices: string[] };
export type Exam = { id: string; session_id: string; title: string; request: string; created_at: string; questions: PublicQuestion[] };
export type AttemptStatus = "submitted" | "grading" | "graded" | "grading_failed";
export type AttemptSummary = { id: string; status: AttemptStatus; score: number | null; max_score: number; created_at: string; graded_at: string | null };
export type Source = { document_id: string; page: number };
export type QuestionResult = {
  points_earned: number;
  correct: boolean;
  feedback: string;
  citations: Source[];
  answer: string;
  rubric: string[];
  sources: Source[];
};
export type Attempt = AttemptSummary & {
  exam_id: string;
  exam_title: string;
  questions: (PublicQuestion & { your_answer: string; result: QuestionResult | null })[];
};
export type ExamWritten = { exam_id: string | null; reply: string; error: string | null };
export type GradingDone = { status: AttemptStatus | null; score: number | null; max_score: number | null; reply: string; error: string | null };

export const TYPE_NAMES: Record<QuestionType, string> = {
  multiple_choice: "Multiple choice",
  short_answer: "Short answer",
  long_answer: "Long answer",
};
