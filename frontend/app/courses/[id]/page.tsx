"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, Course, Session, Topic } from "@/lib/api";
import { Back, Badge, ErrorText, message } from "@/components/ui";

const WEAK_BELOW = 70; // same rule as the API's weak topics

export default function CoursePage() {
  const { id } = useParams<{ id: string }>();
  const [course, setCourse] = useState<Course | null>(null);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      const [c, s, t] = await Promise.all([
        api<Course>(`/courses/${id}`),
        api<Session[]>(`/courses/${id}/sessions`),
        api<Topic[]>(`/courses/${id}/topics`),
      ]);
      setCourse(c);
      setSessions(s);
      setTopics(t);
    } catch (err) {
      setError(message(err));
    }
  };
  useEffect(() => {
    load();
  }, [id]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api(`/courses/${id}/sessions`, { json: { name } });
      setName("");
      load();
    } catch (err) {
      setError(message(err));
    }
  }

  return (
    <div>
      <Back href="/" label="Courses" />
      <h1 className="h1">{course?.name ?? "…"}</h1>

      <h2 className="h2">Study sessions</h2>
      <div className="card mb-4">
        {sessions.length === 0 ? (
          <p className="muted">No sessions yet. A session holds the files for one exam you're preparing for.</p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {sessions.map((s) => (
              <li key={s.id} className="flex items-center justify-between py-2">
                <Link href={`/sessions/${s.id}`} className="link font-medium">
                  {s.name}
                </Link>
                <Badge tone={s.status === "active" ? "green" : "slate"}>{s.status === "active" ? "started" : "setting up"}</Badge>
              </li>
            ))}
          </ul>
        )}
      </div>
      <form onSubmit={create} className="card mb-8 flex gap-2">
        <input className="input" placeholder="New session, e.g. Midterm 1 prep" value={name} onChange={(e) => setName(e.target.value)} />
        <button className="btn shrink-0" disabled={!name.trim()}>
          + New session
        </button>
      </form>

      <h2 className="h2">Topics</h2>
      <div className="card">
        {topics.length === 0 ? (
          <p className="muted">Topics appear here once lecture files are processed.</p>
        ) : (
          <table className="w-full text-sm">
            <thead className="text-left text-slate-500">
              <tr>
                <th className="pb-2 font-normal">Topic</th>
                <th className="pb-2 font-normal">Material</th>
                <th className="pb-2 font-normal">Score</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {topics.map((t) => (
                <tr key={t.id}>
                  <td className="py-1.5">{t.name}</td>
                  <td className="py-1.5 text-slate-500">{t.pages} pages</td>
                  <td className="py-1.5">
                    {t.score === null ? (
                      <Badge>untested</Badge>
                    ) : (
                      <Badge tone={t.score < WEAK_BELOW ? "red" : "green"}>
                        {t.score}% ({t.points_earned}/{t.points_possible})
                      </Badge>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="muted mt-3">Scores count the first graded attempt of each mock exam. Red = below {WEAK_BELOW}%.</p>
      </div>
      <ErrorText error={error} />
    </div>
  );
}
