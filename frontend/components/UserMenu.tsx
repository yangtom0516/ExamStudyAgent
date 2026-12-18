"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, User } from "@/lib/api";

export default function UserMenu() {
  const [user, setUser] = useState<User | null>(null);
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    api<User>("/auth/me")
      .then(setUser)
      .catch(() => {
        setUser(null);
        if (pathname !== "/login") router.push("/login");
      });
  }, [pathname, router]);

  if (!user) return null;
  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="text-slate-600">{user.username}</span>
      <button
        className="btn-secondary"
        onClick={async () => {
          await api("/auth/logout", { method: "POST" });
          setUser(null);
          router.push("/login");
        }}
      >
        Log out
      </button>
    </div>
  );
}
