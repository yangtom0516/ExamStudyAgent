"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";
import { ErrorText, message } from "@/components/ui";

export default function LoginPage() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(path: "/auth/login" | "/auth/register") {
    setBusy(true);
    setError(null);
    try {
      await api(path, { json: { username, password } });
      router.push("/");
      router.refresh();
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-sm">
      <h1 className="h1">Log in</h1>
      <form
        className="card space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          submit("/auth/login");
        }}
      >
        <input className="input" placeholder="Username (3–30 letters, digits or _)" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
        <input
          className="input"
          type="password"
          placeholder="Password (at least 8 characters)"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password"
        />
        <div className="flex gap-2">
          <button className="btn" disabled={busy || !username || !password}>
            Log in
          </button>
          <button type="button" className="btn-secondary" disabled={busy || !username || !password} onClick={() => submit("/auth/register")}>
            Create account
          </button>
        </div>
        <ErrorText error={error} />
      </form>
    </div>
  );
}
