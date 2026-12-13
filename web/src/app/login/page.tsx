"use client";

import Link from "next/link";
import { FormEvent, Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  CalendarCheck,
  CheckCircle2,
  Eye,
  EyeOff,
  ShieldCheck,
  Sparkles,
  Stethoscope,
  UserCog,
} from "lucide-react";

interface DemoAccount {
  role: string;
  title: string;
  username: string;
  password: string;
  route: string;
  summary: string;
}

const STATIC_ROLE_META: Array<{
  role: string;
  title: string;
  route: string;
  summary: string;
  icon: typeof ShieldCheck;
}> = [
  {
    role: "supervisor",
    title: "Supervisor",
    route: "/",
    summary: "Live call telemetry, department queues, audit oversight & operational settings",
    icon: ShieldCheck,
  },
  {
    role: "receptionist",
    title: "Receptionist",
    route: "/reception",
    summary: "Patient registration, identity verification & appointment scheduling desk",
    icon: CalendarCheck,
  },
  {
    role: "nurse",
    title: "Nurse",
    route: "/nurse",
    summary: "Red-flag triage alerts, escalation summaries, live call takeover & resolution",
    icon: Stethoscope,
  },
];

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [selectedRole, setSelectedRole] = useState<string | null>(null);
  const [demoEnabled, setDemoEnabled] = useState(false);
  const [demoAccounts, setDemoAccounts] = useState<Record<string, DemoAccount>>({});
  const [demoLoading, setDemoLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const requestedNext = searchParams.get("next");
  const expiredReason = searchParams.get("reason") === "expired";

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const res = await fetch("/api/v1/auth/demo-accounts", { cache: "no-store" });
        if (!res.ok || !active) return;
        const data = (await res.json()) as {
          demo_enabled?: boolean;
          accounts?: DemoAccount[];
        };
        if (!active) return;
        const enabled = Boolean(data.demo_enabled && Array.isArray(data.accounts) && data.accounts.length > 0);
        setDemoEnabled(enabled);
        if (enabled && data.accounts) {
          const map: Record<string, DemoAccount> = {};
          for (const acct of data.accounts) {
            map[acct.role] = acct;
          }
          setDemoAccounts(map);
          setSelectedRole((current) => {
            if (current && map[current]) {
              setUsername((u) => u || map[current].username);
              setPassword((p) => p || map[current].password);
            }
            return current;
          });
        }
      } catch {
        // Fallback silently to standard manual login
      } finally {
        if (active) setDemoLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  function handleSelectRole(roleId: string) {
    setError(null);
    setSelectedRole(roleId);
    const demo = demoAccounts[roleId];
    if (demoEnabled && demo) {
      setUsername(demo.username);
      setPassword(demo.password);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const cleanUser = username.trim();
    if (!cleanUser || !password) {
      setError("Please enter both username and password.");
      return;
    }
    setError(null);
    setLoading(true);
    try {
      const res = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: cleanUser, password }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        setError(body?.detail || "Invalid username or password");
        return;
      }
      const user = (await res.json()) as { role?: string; redirect_to?: string };
      const roleHome = user.redirect_to || "/";
      let target = roleHome;
      if (requestedNext) {
        const role = user.role || "supervisor";
        const allowedNext =
          role === "supervisor" ||
          (role === "receptionist" &&
            (requestedNext.startsWith("/reception") || requestedNext.startsWith("/audit"))) ||
          ((role === "nurse" || role === "triage_nurse") &&
            (requestedNext.startsWith("/nurse") || requestedNext.startsWith("/audit")));
        if (allowedNext) {
          target = requestedNext;
        }
      }
      router.push(target);
      router.refresh();
    } catch {
      setError("Authentication service unavailable. Ensure backend API is running.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="w-full max-w-[860px] grid grid-cols-1 md:grid-cols-[1.15fr_370px] gap-5 items-stretch">
      <div className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-6 flex flex-col justify-between">
        <div>
          <div className="flex items-center justify-between gap-2 mb-2">
            <h1 className="text-[26px] font-bold tracking-[-0.02em] text-saarthi-textPrimary">
              Saarthi<span className="text-saarthi-red">.</span>
            </h1>
            <span className="px-2.5 py-0.5 rounded-[6px] text-[11px] bg-saarthi-card border border-saarthi-cardBorder text-saarthi-chipNeutralText">
              Demo Multi-Specialty Hospital
            </span>
          </div>
          <p className="text-[13px] text-saarthi-textMuted mb-5">
            Role-Based Staff Portal · Voice Operations, Reception Desk & Triage Handoff
          </p>

          <div className="space-y-2.5">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted">
              <span>
                {demoEnabled
                  ? "Quick Demo Login · Click a Role Card to Autofill"
                  : "Hospital Staff Roles"}
              </span>
              {demoEnabled && (
                <span className="inline-flex items-center gap-1 text-[10.5px] font-medium normal-case tracking-normal text-saarthi-greenText bg-saarthi-greenBg border border-saarthi-greenBorder px-2 py-0.5 rounded">
                  <Sparkles className="w-3 h-3" /> Local Demo Mode
                </span>
              )}
            </div>

            <div className="grid grid-cols-1 gap-2.5" role="group" aria-label="Role Selection">
              {STATIC_ROLE_META.map((card) => {
                const Icon = card.icon;
                const demoAcct = demoAccounts[card.role];
                const selected = selectedRole === card.role;
                const disabled = demoLoading || !demoEnabled;
                return (
                  <button
                    key={card.role}
                    type="button"
                    data-testid={`role-card-${card.role}`}
                    aria-pressed={selected}
                    onClick={() => handleSelectRole(card.role)}
                    disabled={disabled}
                    className={`w-full text-left rounded-[10px] border p-3.5 transition-all flex items-start gap-3 ${
                      selected
                        ? "bg-saarthi-urgentCard border-saarthi-red shadow-[0_0_0_1px_rgba(229,72,77,0.35)]"
                        : "bg-saarthi-card border-saarthi-cardBorder hover:border-[#4A4A5A]"
                    } disabled:opacity-60 disabled:cursor-not-allowed`}
                  >
                    <div
                      className={`w-8 h-8 rounded-[8px] flex items-center justify-center shrink-0 mt-0.5 ${
                        selected ? "bg-saarthi-red/20 text-saarthi-red" : "bg-saarthi-panel text-saarthi-red"
                      }`}
                    >
                      <Icon className="w-4 h-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 text-[13.5px] font-semibold text-saarthi-textPrimary">
                          <span>{demoAcct?.title || card.title}</span>
                          <span className="font-mono text-[11px] font-normal text-saarthi-textMuted">
                            → {demoAcct?.route || card.route}
                          </span>
                        </div>
                        {selected && (
                          <span className="inline-flex items-center gap-1 text-[10.5px] font-medium text-saarthi-alertTitle bg-saarthi-alertBg border border-saarthi-red/50 px-2 py-0.5 rounded">
                            <CheckCircle2 className="w-3 h-3" /> Selected
                          </span>
                        )}
                      </div>
                      <p className="text-[12px] text-saarthi-textMuted mt-0.5 m-0">
                        {demoAcct?.summary || card.summary}
                      </p>
                      {demoEnabled && demoAcct && (
                        <div className="mt-1.5 text-[11px] font-mono text-saarthi-textMuted">
                          user: <span className="text-saarthi-textPrimary">{demoAcct.username}</span> · password masked until revealed
                        </div>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <div className="mt-5 pt-4 border-t border-saarthi-border flex flex-wrap items-center justify-between gap-2 text-[12px] text-saarthi-textMuted">
          <span>Testing patient voice interface?</span>
          <Link
            href="/call"
            className="text-saarthi-textPrimary underline underline-offset-4 hover:text-saarthi-red"
          >
            Open Patient Call UI →
          </Link>
        </div>
      </div>

      <div className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-6 flex flex-col justify-center">
        <div className="flex items-center gap-2 mb-1">
          <UserCog className="w-4 h-4 text-saarthi-red" />
          <h2 className="text-[16px] font-semibold text-saarthi-textPrimary">Staff Sign-In</h2>
        </div>
        <p className="text-[12.5px] text-saarthi-textMuted mb-4">
          {demoEnabled && selectedRole
            ? `Demo credentials pre-filled for ${STATIC_ROLE_META.find((r) => r.role === selectedRole)?.title ?? selectedRole}. Review or edit and click Login.`
            : demoEnabled
              ? "Click a role card on the left or enter staff credentials manually."
              : "Enter credentials configured in your environment."}
        </p>

        {expiredReason && !error && (
          <div className="mb-4 rounded-[6px] bg-saarthi-amberBg border border-saarthi-amberText/40 px-3 py-2 text-[12px] text-saarthi-amberText">
            Your previous session expired or lacks permission for that route. Please sign in again.
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="username" className="block text-[12px] text-saarthi-textMuted mb-1.5">
              Username
            </label>
            <input
              id="username"
              name="username"
              type="text"
              autoComplete="username"
              required
              placeholder="supervisor, receptionist, or nurse"
              value={username}
              onChange={(e) => {
                const nextVal = e.target.value;
                setUsername(nextVal);
                if (selectedRole && demoAccounts[selectedRole]?.username !== nextVal) {
                  setSelectedRole(null);
                }
              }}
              className="w-full h-[38px] rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder px-3 text-[13px] text-saarthi-textPrimary focus:outline-none focus:border-saarthi-red"
            />
          </div>

          <div>
            <label htmlFor="password" className="block text-[12px] text-saarthi-textMuted mb-1.5">
              Password
            </label>
            <div className="relative">
              <input
                id="password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                required
                placeholder="Enter staff password"
                value={password}
                onChange={(e) => {
                  const nextVal = e.target.value;
                  setPassword(nextVal);
                  if (selectedRole && demoAccounts[selectedRole]?.password !== nextVal) {
                    setSelectedRole(null);
                  }
                }}
                className="w-full h-[38px] rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder pl-3 pr-10 text-[13px] text-saarthi-textPrimary focus:outline-none focus:border-saarthi-red"
              />
              <button
                type="button"
                data-testid="toggle-password-visibility"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? "Mask credential" : "Reveal credential"}
                title={showPassword ? "Hide password" : "Show password"}
                className="absolute right-2 top-1/2 -translate-y-1/2 p-1 rounded text-saarthi-textMuted hover:text-saarthi-textPrimary"
              >
                {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
          </div>

          {error && (
            <div role="alert" className="rounded-[6px] bg-saarthi-alertBg border border-saarthi-red px-3 py-2 text-[12px] text-saarthi-alertTitle">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full h-[38px] rounded-[8px] bg-saarthi-red hover:bg-saarthi-redHover disabled:opacity-50 text-white text-[13px] font-semibold transition-colors"
          >
            {loading ? "Logging in..." : "Login"}
          </button>
        </form>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <main className="min-h-screen bg-saarthi-page flex items-center justify-center p-4">
      <Suspense fallback={<div className="text-[13px] text-saarthi-textMuted">Loading...</div>}>
        <LoginForm />
      </Suspense>
    </main>
  );
}
