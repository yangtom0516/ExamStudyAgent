"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, AttemptSummary, Exam, TYPE_NAMES } from "@/lib/api";
import { Back, Badge, ErrorText, Spinner, message } from "@/components/ui";

export default function ExamPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [exam, setExam] = useState<Exam | null>(null);
  const [attempts, setAttempts] = useState<AttemptSummary[]>([]);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<Exam>(`/exams/${id}`), api<AttemptSummary[]>(`/exams/${id}/attempts`)])
      .then(([e, a]) => {
        setExam(e);
        setAttempts(a);
      })
      .catch((err) => setError(message(err)));
  }, [id]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      setBusy("Saving your answers…");
      const created = await api<{ attempt_id: string; status: string }>(`/exams/${id}/attempts`, { json: { answers } });
      if (created.status !== "graded") {
        // Multiple choice is graded at once; written answers go to the Grader agent.
        setBusy("The Grader agent is grading your written answers. This takes up to a minute…");
        await api(`/attempts/${created.attempt_id}/grade`, { method: "POST" });
      }
      router.push(`/attempts/${created.attempt_id}`);
    } catch (err) {
      setError(message(err));
      setBusy(null);
    }
  }

  if (!exam) return error ? <ErrorText error={error} /> : <p className="muted">Loading…</p>;
  const total = exam.questions.reduce((sum, q) => sum + q.points, 0);

  return (
    <div>
      <Back href={`/sessions/${exam.session_id}`} label="Session" />
      <h1 className="h1 mb-1">{exam.title}</h1>
      <p className="muted mb-6">
        {exam.questions.length} questions · {total} points · you asked: “{exam.request}”
      </p>

      {attempts.length > 0 && (
        <div className="card mb-6">
          <h2 className="h2">Your attempts</h2>
          <ul className="divide-y divide-slate-100 text-sm">
            {attempts.map((a) => (
              <li key={a.id} className="flex items-center justify-between py-2">
                <Link href={`/attempts/${a.id}`} className="link">
                  {new Date(a.created_at).toLocaleString()}
                </Link>
                {a.status === "graded" ? (
                  <Badge tone="indigo">
                    {a.score} / {a.max_score}
                  </Badge>
                ) : (
                  <Badge tone="amber">{a.status.replace("_", " ")}</Badge>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      <form onSubmit={submit} className="space-y-4">
        {exam.questions.map((q, index) => (
          <div key={q.id} className="card">
            <div className="mb-2 flex items-center justify-between text-sm">
              <span className="font-semibold">Question {index + 1}</span>
              <span className="muted">
                {TYPE_NAMES[q.type]} · {q.topic} · {q.points} {q.points === 1 ? "point" : "points"}
              </span>
            </div>
            <p className="mb-3 whitespace-pre-wrap">{q.prompt}</p>
            {q.type === "multiple_choice" ? (
              <div className="space-y-2">
                {q.choices.map((choice) => (
                  <label key={choice} className="flex cursor-pointer items-start gap-2 rounded-md p-2 text-sm hover:bg-slate-50">
                    <input
                      type="radio"
                      name={q.id}
                      className="mt-0.5"
                      checked={answers[q.id] === choice}
                      onChange={() => setAnswers({ ...answers, [q.id]: choice })}
                      disabled={!!busy}
                    />
                    {choice}
                  </label>
                ))}
              </div>
            ) : (
              <textarea
                className={`input ${q.type === "long_answer" ? "min-h-48" : "min-h-24"}`}
                value={answers[q.id] ?? ""}
                onChange={(e) => setAnswers({ ...answers, [q.id]: e.target.value })}
                disabled={!!busy}
                placeholder="Your answer"
              />
            )}
          </div>
        ))}
        {busy ? (
          <Spinner label={busy} />
        ) : (
          <button className="btn">Submit answers</button>
        )}
        <ErrorText error={error} />
      </form>
    </div>
  );
}
