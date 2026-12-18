"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, Doc, DocumentKind, ExamSummary, ExamWritten, Session } from "@/lib/api";
import { Back, Badge, ErrorText, Spinner, message } from "@/components/ui";

const KIND_NAMES: Record<DocumentKind, string> = { lecture: "Lecture slides", notes: "Notes", past_exam: "Past exam" };
const STATUS_TONE = { queued: "slate", processing: "amber", ready: "green", failed: "red" } as const;

export default function SessionPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [session, setSession] = useState<Session | null>(null);
  const [docs, setDocs] = useState<Doc[]>([]);
  const [exams, setExams] = useState<ExamSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [s, d] = await Promise.all([api<Session>(`/sessions/${id}`), api<Doc[]>(`/sessions/${id}/documents`)]);
      setSession(s);
      setDocs(d);
      if (s.status === "active") setExams(await api<ExamSummary[]>(`/sessions/${id}/exams`));
    } catch (err) {
      setError(message(err));
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  // While files are being processed, refresh the list every 2 seconds.
  const processing = docs.some((d) => d.status === "queued" || d.status === "processing");
  useEffect(() => {
    if (!processing) return;
    const timer = setInterval(load, 2000);
    return () => clearInterval(timer);
  }, [processing, load]);

  if (!session) return <p className="muted">Loading…</p>;
  const setup = session.status === "setup";

  return (
    <div>
      <Back href={`/courses/${session.course_id}`} label="Course" />
      <div className="mb-4 flex items-center gap-3">
        <h1 className="h1 mb-0">{session.name}</h1>
        <Badge tone={setup ? "slate" : "green"}>{setup ? "setting up" : "started"}</Badge>
      </div>

      <h2 className="h2">Files</h2>
      <div className="card mb-4">
        {docs.length === 0 ? (
          <p className="muted">No files yet. Upload lecture slides (PDF or PPTX), and past exams if you have them.</p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {docs.map((d) => (
              <li key={d.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                <div className="min-w-0">
                  <div className="truncate font-medium">{d.filename}</div>
                  <div className="muted">
                    {KIND_NAMES[d.kind]}
                    {d.page_count ? ` · ${d.page_count} pages` : ""}
                  </div>
                  {d.error && <div className="text-xs text-red-700">{d.error}</div>}
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <Badge tone={STATUS_TONE[d.status]}>{d.status}</Badge>
                  {setup && d.status === "failed" && (
                    <button className="btn-secondary" onClick={() => api(`/documents/${d.id}/retry`, { method: "POST" }).then(load, (e) => setError(message(e)))}>
                      Retry
                    </button>
                  )}
                  {setup && (
                    <button className="btn-secondary" onClick={() => api(`/documents/${d.id}`, { method: "DELETE" }).then(load, (e) => setError(message(e)))}>
                      Delete
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
        {processing && <p className="muted mt-3">Processing files (reading text, finding topics, indexing)… this page updates by itself.</p>}
      </div>

      {setup ? (
        <SetupActions session={session} docs={docs} reload={load} setError={setError} />
      ) : (
        <>
          <WriteExam sessionId={id} onWritten={(examId) => router.push(`/exams/${examId}`)} reload={load} />
          <h2 className="h2 mt-8">Mock exams</h2>
          <div className="card">
            {exams.length === 0 ? (
              <p className="muted">No exams yet.</p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {exams.map((e) => (
                  <li key={e.id} className="flex items-center justify-between py-2 text-sm">
                    <Link href={`/exams/${e.id}`} className="link font-medium">
                      {e.title}
                    </Link>
                    <span className="muted">
                      {e.question_count} questions · {e.total_points} points
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}
      <ErrorText error={error} />
    </div>
  );
}

function SetupActions({
  session,
  docs,
  reload,
  setError,
}: {
  session: Session;
  docs: Doc[];
  reload: () => Promise<void>;
  setError: (e: string | null) => void;
}) {
  const [kind, setKind] = useState<DocumentKind>("lecture");
  const [uploading, setUploading] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const canStart = docs.length > 0 && docs.every((d) => d.status === "ready");

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setUploading(true);
    setError(null);
    try {
      for (const file of Array.from(files)) {
        const form = new FormData();
        form.append("file", file);
        form.append("kind", kind);
        await api(`/sessions/${session.id}/documents`, { form });
      }
    } catch (err) {
      setError(message(err));
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
      reload();
    }
  }

  return (
    <div className="card space-y-4">
      <div>
        <h2 className="h2">Upload files</h2>
        <div className="flex flex-wrap items-center gap-2">
          <select className="input w-auto" value={kind} onChange={(e) => setKind(e.target.value as DocumentKind)}>
            {Object.entries(KIND_NAMES).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <input ref={fileInput} type="file" multiple accept=".pdf,.pptx" disabled={uploading} onChange={(e) => upload(e.target.files)} className="text-sm" />
          {uploading && <span className="muted">Uploading…</span>}
        </div>
        <p className="muted mt-2">PDF or PPTX, up to 50 MB each. Pick the kind first, then the files.</p>
      </div>
      <div className="border-t border-slate-100 pt-4">
        <button
          className="btn"
          disabled={!canStart}
          onClick={() =>
            api(`/sessions/${session.id}/start`, { method: "POST" }).then(reload, (e) => setError(message(e)))
          }
        >
          Start session
        </button>
        <p className="muted mt-2">
          {canStart ? "Starting locks the file list; then you can write mock exams." : "Available once every file is ready."}
        </p>
      </div>
    </div>
  );
}

function WriteExam({ sessionId, onWritten, reload }: { sessionId: string; onWritten: (examId: string) => void; reload: () => Promise<void> }) {
  const [request, setRequest] = useState("");
  const [busy, setBusy] = useState(false);
  const [reply, setReply] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function write(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setReply(null);
    try {
      const result = await api<ExamWritten>(`/sessions/${sessionId}/exams`, { json: { request } });
      if (result.exam_id) {
        onWritten(result.exam_id);
      } else {
        setReply(result.reply);
        reload();
      }
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={write} className="card space-y-3">
      <h2 className="h2">Write a mock exam</h2>
      <textarea
        className="input min-h-20"
        placeholder='e.g. "5 questions on Paxos, mostly multiple choice" or "a practice midterm"'
        value={request}
        onChange={(e) => setRequest(e.target.value)}
        disabled={busy}
      />
      {busy ? (
        <Spinner label="The ExamWriter agent is reading your slides and writing questions. This takes 1–3 minutes…" />
      ) : (
        <button className="btn" disabled={!request.trim()}>
          Write exam
        </button>
      )}
      {reply && <p className="rounded-md bg-slate-100 px-3 py-2 text-sm">{reply}</p>}
      <ErrorText error={error} />
    </form>
  );
}
