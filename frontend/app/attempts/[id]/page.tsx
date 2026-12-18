"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, Attempt, Doc, Exam, GradingDone, Source, TYPE_NAMES } from "@/lib/api";
import { Back, Badge, ErrorText, Spinner, message } from "@/components/ui";

export default function AttemptPage() {
  const { id } = useParams<{ id: string }>();
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [files, setFiles] = useState<Record<string, string>>({});
  const [grading, setGrading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const a = await api<Attempt>(`/attempts/${id}`);
      setAttempt(a);
      const exam = await api<Exam>(`/exams/${a.exam_id}`);
      setSessionId(exam.session_id);
      const docs = await api<Doc[]>(`/sessions/${exam.session_id}/documents`);
      setFiles(Object.fromEntries(docs.map((d) => [d.id, d.filename])));
    } catch (err) {
      setError(message(err));
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  async function grade() {
    setGrading(true);
    setError(null);
    try {
      const done = await api<GradingDone>(`/attempts/${id}/grade`, { method: "POST" });
      if (done.status !== "graded") setNotice(done.reply);
      await load();
    } catch (err) {
      setError(message(err));
    } finally {
      setGrading(false);
    }
  }

  if (!attempt) return error ? <ErrorText error={error} /> : <p className="muted">Loading…</p>;
  const graded = attempt.status === "graded";
  const cite = (s: Source) => `${files[s.document_id] ?? "a deleted file"}, page ${s.page}`;

  return (
    <div>
      <Back href={`/exams/${attempt.exam_id}`} label="Exam" />
      <h1 className="h1 mb-1">Results: {attempt.exam_title}</h1>
      {graded ? (
        <p className="mb-6 text-3xl font-semibold text-indigo-700">
          {attempt.score} / {attempt.max_score}
          <span className="ml-3 text-base font-normal text-slate-500">
            {attempt.max_score ? Math.round((100 * (attempt.score ?? 0)) / attempt.max_score) : 0}%
          </span>
        </p>
      ) : (
        <div className="card mb-6 space-y-3">
          <p className="text-sm">
            {attempt.status === "grading_failed"
              ? "Grading stopped before every answer had a grade. The grades so far are kept."
              : attempt.status === "grading"
                ? "This attempt is being graded."
                : "Your written answers haven't been graded yet."}{" "}
            Results and the answer key appear once grading is done.
          </p>
          {notice && <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800">{notice}</p>}
          {grading ? (
            <Spinner label="The Grader agent is grading your written answers…" />
          ) : (
            <button className="btn" onClick={grade}>
              {attempt.status === "grading_failed" ? "Regrade" : "Grade now"}
            </button>
          )}
        </div>
      )}

      <div className="space-y-4">
        {attempt.questions.map((q, index) => (
          <div key={q.id} className="card">
            <div className="mb-2 flex items-center justify-between text-sm">
              <span className="font-semibold">
                {q.result ? (q.result.correct ? "✅" : "❌") : "•"} Question {index + 1}
              </span>
              <span className="muted">
                {TYPE_NAMES[q.type]} · {q.topic}
              </span>
            </div>
            <p className="mb-3 whitespace-pre-wrap">{q.prompt}</p>
            <div className="mb-3 rounded-md bg-slate-50 px-3 py-2 text-sm">
              <div className="muted mb-1">Your answer</div>
              <div className="whitespace-pre-wrap">{q.your_answer || <em className="text-slate-400">(no answer)</em>}</div>
            </div>
            {q.result && (
              <div className="space-y-2 text-sm">
                <div>
                  <Badge tone={q.result.correct ? "green" : q.result.points_earned > 0 ? "amber" : "red"}>
                    {q.result.points_earned} / {q.points} points
                  </Badge>
                </div>
                <p>{q.result.feedback}</p>
                <div className="rounded-md border border-green-200 bg-green-50 px-3 py-2">
                  <div className="mb-1 text-green-800">{q.type === "multiple_choice" ? "Correct answer" : "Model answer"}</div>
                  <div className="whitespace-pre-wrap">{q.result.answer}</div>
                  {q.result.rubric.length > 0 && (
                    <ul className="mt-2 list-disc pl-5 text-slate-600">
                      {q.result.rubric.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  )}
                </div>
                <p className="muted">
                  Study: {[...q.result.citations, ...q.result.sources].filter((s, i, all) => all.findIndex((o) => o.document_id === s.document_id && o.page === s.page) === i).map(cite).join("; ")}
                </p>
              </div>
            )}
          </div>
        ))}
      </div>
      {sessionId && <Back href={`/sessions/${sessionId}`} label="Back to the session" />}
      <ErrorText error={error} />
    </div>
  );
}
