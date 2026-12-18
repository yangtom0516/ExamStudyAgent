"use client";

import Link from "next/link";

export function ErrorText({ error }: { error: string | null }) {
  if (!error) return null;
  return <p className="mt-2 whitespace-pre-line rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>;
}

export function Spinner({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-3 rounded-md bg-indigo-50 px-4 py-3 text-sm text-indigo-800">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-indigo-300 border-t-indigo-700" />
      {label}
    </div>
  );
}

export function Back({ href, label }: { href: string; label: string }) {
  return (
    <Link href={href} className="link mb-3 inline-block text-sm">
      ← {label}
    </Link>
  );
}

export function Badge({ children, tone = "slate" }: { children: React.ReactNode; tone?: "slate" | "green" | "red" | "amber" | "indigo" }) {
  const tones = {
    slate: "bg-slate-100 text-slate-700",
    green: "bg-green-100 text-green-800",
    red: "bg-red-100 text-red-800",
    amber: "bg-amber-100 text-amber-800",
    indigo: "bg-indigo-100 text-indigo-800",
  };
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${tones[tone]}`}>{children}</span>;
}

export function message(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}
