"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, Course } from "@/lib/api";
import { ErrorText, message } from "@/components/ui";

export default function CoursesPage() {
  const [courses, setCourses] = useState<Course[] | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = () => api<Course[]>("/courses").then(setCourses).catch((e) => setError(message(e)));
  useEffect(() => {
    load();
  }, []);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api("/courses", { json: { name } });
      setName("");
      load();
    } catch (err) {
      setError(message(err));
    }
  }

  return (
    <div>
      <h1 className="h1">Your courses</h1>
      <div className="card mb-6">
        {courses === null ? (
          <p className="muted">Loading…</p>
        ) : courses.length === 0 ? (
          <p className="muted">No courses yet. Create one below.</p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {courses.map((c) => (
              <li key={c.id} className="py-2">
                <Link href={`/courses/${c.id}`} className="link font-medium">
                  {c.name}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
      <form onSubmit={create} className="card flex gap-2">
        <input className="input" placeholder="New course, e.g. EECS 491" value={name} onChange={(e) => setName(e.target.value)} />
        <button className="btn shrink-0" disabled={!name.trim()}>
          + New course
        </button>
      </form>
      <ErrorText error={error} />
    </div>
  );
}
