"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { LogOut, ShieldCheck } from "lucide-react";

export interface StaffSessionInfo {
  username: string;
  role: string;
  redirect_to?: string;
  permissions?: string[];
}

interface StaffNavBarProps {
  initialUser?: StaffSessionInfo | null;
}

const ROLE_LABELS: Record<string, string> = {
  supervisor: "Hospital Supervisor",
  receptionist: "Reception Desk",
  nurse: "Triage Nurse",
  triage_nurse: "Triage Nurse",
};

export function StaffNavBar({ initialUser }: StaffNavBarProps) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<StaffSessionInfo | null>(initialUser ?? null);
  const [loggingOut, setLoggingOut] = useState(false);

  useEffect(() => {
    if (initialUser) return;
    let active = true;
    void (async () => {
      try {
        const res = await fetch("/api/v1/auth/me", { cache: "no-store" });
        if (res.ok && active) {
          setUser(await res.json());
        }
      } catch {
        // Ignore transient failure
      }
    })();
    return () => {
      active = false;
    };
  }, [initialUser]);

  async function handleLogout() {
    setLoggingOut(true);
    try {
      await fetch("/api/v1/auth/logout", { method: "POST" });
      router.push("/login");
      router.refresh();
    } finally {
      setLoggingOut(false);
    }
  }

  const role = user?.role || "supervisor";
  const isSupervisor = role === "supervisor";
  const isReception = isSupervisor || role === "receptionist";
  const isNurse = isSupervisor || role === "nurse" || role === "triage_nurse";

  const navItems: Array<{ href: string; label: string; show: boolean }> = [
    { href: "/", label: "Supervisor Console", show: isSupervisor },
    { href: "/reception", label: "Reception Desk", show: isReception },
    { href: "/nurse", label: "Nurse Handoff", show: isNurse },
    { href: "/audit", label: "Audit & RAG", show: true },
    { href: "/call", label: "Patient Call UI", show: true },
  ];

  return (
    <nav
      aria-label="Hospital navigation"
      className="w-full bg-saarthi-panel border border-saarthi-border rounded-[10px] px-4 py-2 mb-3 flex flex-wrap items-center justify-between gap-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1.5 text-[12px] font-semibold text-saarthi-textPrimary mr-2">
          <ShieldCheck className="w-4 h-4 text-saarthi-red" />
          <span>{ROLE_LABELS[role] || role}</span>
          {user?.username && (
            <span className="text-[11px] font-normal text-saarthi-textMuted">({user.username})</span>
          )}
        </span>

        {navItems
          .filter((item) => item.show)
          .map((item) => {
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`px-3 py-1 rounded-[7px] text-[12px] font-medium transition-colors border ${
                  active
                    ? "bg-saarthi-red text-white border-saarthi-red"
                    : "bg-saarthi-card text-saarthi-chipNeutralText border-saarthi-cardBorder hover:border-[#42424E]"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
      </div>

      <button
        type="button"
        disabled={loggingOut}
        onClick={() => void handleLogout()}
        className="inline-flex items-center gap-1.5 px-3 py-1 rounded-[7px] text-[12px] font-medium bg-saarthi-card border border-saarthi-cardBorder text-saarthi-textPrimary hover:border-saarthi-red disabled:opacity-50"
      >
        <LogOut className="w-3.5 h-3.5" />
        <span>{loggingOut ? "Signing out..." : "Sign out"}</span>
      </button>
    </nav>
  );
}
