"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { BookOpen, FileText, MessageSquare, RefreshCw, ShieldAlert } from "lucide-react";
import { StaffNavBar, StaffSessionInfo } from "@/components/console/StaffNavBar";

interface CallSummary {
  id: string;
  caller_phone_masked: string;
  current_state: string;
  state_path: Array<{ state: string; ts?: string; reason?: string }>;
  language: string;
  status: string;
  is_urgent: boolean;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  started_at: string;
}

interface EscalationDetail {
  id: string;
  rule_id: string | null;
  matched_symptoms: string;
  trigger_type: string;
  llm_risk_label: string;
  llm_risk_score: number;
  action_taken: string;
  assigned_nurse_name: string;
  assigned_nurse_ext: string;
  handoff_summary: string;
  status: string;
}

interface CallDetail extends CallSummary {
  extracted_data: Record<string, unknown>;
  transcripts: Array<{
    id: string;
    speaker: string;
    text: string;
    offset_sec: number;
    latency_ms: number | null;
    latency_mode: string;
  }>;
  tool_calls: Array<{
    id: string;
    tool_name: string;
    args_summary: string;
    status_label: string;
    duration_ms: number | null;
    skipped_reason: string | null;
  }>;
  escalation: EscalationDetail | null;
}

interface ApprovedDoc {
  id: string;
  title: string;
  department_code: string;
  approved_by: string;
  content: string;
  embedding_model: string;
  embedding_dim: number;
}

interface RagResult {
  grounded: boolean;
  handoff_required: boolean;
  score: number;
  title: string | null;
  department_code: string | null;
  approved_by: string | null;
  answer: string | null;
  embedding_model: string | null;
}

interface NotificationLog {
  id: string;
  recipient_masked: string;
  template_type: string;
  message_body: string;
  delivery_status: string;
  provider_sid: string | null;
  provider_code: string | null;
  error_detail: string | null;
  scheduled_for: string | null;
  sent_at: string | null;
}

export function AuditExplorerView({ initialUser }: { initialUser?: StaffSessionInfo | null } = {}) {
  const [activeTab, setActiveTab] = useState<"calls" | "rag" | "notify">("calls");
  const [calls, setCalls] = useState<CallSummary[]>([]);
  const [selected, setSelected] = useState<CallDetail | null>(null);
  const [callSearch, setCallSearch] = useState("");
  const [callFilter, setCallFilter] = useState<"all" | "urgent" | "active" | "ended">("all");
  const [refreshing, setRefreshing] = useState(false);

  // RAG state
  const [docs, setDocs] = useState<ApprovedDoc[]>([]);
  const [ragQueryText, setRagQueryText] = useState("What fasting rules apply before an MRI scan?");
  const [ragDept, setRagDept] = useState<string>("");
  const [ragResult, setRagResult] = useState<RagResult | null>(null);
  const [ragBusy, setRagBusy] = useState(false);

  // Notifications state
  const [notifLogs, setNotifLogs] = useState<NotificationLog[]>([]);
  const [notifyPhone, setNotifyPhone] = useState("+919849000619");
  const [notifyTemplate, setNotifyTemplate] = useState("booking_confirmation");
  const [notifyBody, setNotifyBody] = useState(
    "Reminder: Demo Multi-Specialty Hospital appointment tomorrow at 10:00 AM.",
  );
  const [notifyConsent, setNotifyConsent] = useState(false);
  const [notifyBusy, setNotifyBusy] = useState(false);
  const [notifyFeedback, setNotifyFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const loadAll = useCallback(async (showSpinner = false) => {
    if (showSpinner) setRefreshing(true);
    try {
      const [callsRes, docsRes, logsRes] = await Promise.all([
        fetch("/api/v1/calls", { cache: "no-store" }),
        fetch("/api/v1/rag/documents", { cache: "no-store" }),
        fetch("/api/v1/notify/logs", { cache: "no-store" }),
      ]);
      if (callsRes.ok) {
        const list: CallSummary[] = await callsRes.json();
        setCalls(list);
        if (list[0]) {
          const dRes = await fetch(`/api/v1/calls/${list[0].id}`, { cache: "no-store" });
          if (dRes.ok) setSelected(await dRes.json());
        } else {
          setSelected(null);
        }
      }
      if (docsRes.ok) setDocs(await docsRes.json());
      if (logsRes.ok) setNotifLogs(await logsRes.json());
    } finally {
      if (showSpinner) setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function selectCall(id: string) {
    const res = await fetch(`/api/v1/calls/${id}`, { cache: "no-store" });
    if (res.ok) setSelected(await res.json());
  }

  async function runRagQuery(customQ?: string, customDept?: string) {
    const q = (customQ ?? ragQueryText).trim();
    const d = customDept !== undefined ? customDept : ragDept;
    if (!q) return;
    if (customQ !== undefined) setRagQueryText(customQ);
    if (customDept !== undefined) setRagDept(customDept);
    setRagBusy(true);
    try {
      const params = new URLSearchParams({ q });
      if (d) params.set("department", d);
      const res = await fetch(`/api/v1/rag/query?${params.toString()}`, { cache: "no-store" });
      if (res.ok) setRagResult(await res.json());
    } finally {
      setRagBusy(false);
    }
  }

  async function reindexRag() {
    setRagBusy(true);
    try {
      await fetch("/api/v1/rag/index", { method: "POST" });
      const docsRes = await fetch("/api/v1/rag/documents", { cache: "no-store" });
      if (docsRes.ok) setDocs(await docsRes.json());
    } finally {
      setRagBusy(false);
    }
  }

  async function sendWhatsAppTest(e: FormEvent) {
    e.preventDefault();
    setNotifyFeedback(null);
    if (!notifyConsent) {
      setNotifyFeedback({
        ok: false,
        text: "Patient WhatsApp notification consent must be confirmed before sending.",
      });
      return;
    }
    setNotifyBusy(true);
    try {
      const res = await fetch("/api/v1/notify/whatsapp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          recipient_phone: notifyPhone.trim(),
          template_type: notifyTemplate,
          message_body: notifyBody.trim(),
          consent_confirmed: notifyConsent,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setNotifyFeedback({
          ok: false,
          text: typeof data?.detail === "string" ? data.detail : "Notification request rejected.",
        });
        return;
      }
      const statusText =
        data.delivery_status === "sent"
          ? `Delivered via Twilio (SID: ${data.provider_sid || "-"})`
          : data.delivery_status === "simulated"
            ? "Simulated delivery recorded (Twilio credentials unconfigured)."
            : data.delivery_status === "failed"
              ? `Twilio delivery FAILED${data.error_detail ? ` (${data.error_detail})` : " (check Twilio sandbox opt-in or approved template)"}`
              : `Notification status: ${data.delivery_status}`;
      setNotifyFeedback({ ok: data.delivery_status !== "failed", text: statusText });
      const logsRes = await fetch("/api/v1/notify/logs", { cache: "no-store" });
      if (logsRes.ok) setNotifLogs(await logsRes.json());
    } finally {
      setNotifyBusy(false);
    }
  }

  async function runReminders() {
    setNotifyBusy(true);
    setNotifyFeedback(null);
    try {
      const res = await fetch("/api/v1/rag/reminders/run", { method: "POST" });
      if (res.ok) {
        const data = await res.json();
        setNotifyFeedback({
          ok: true,
          text: `Checked due T-24h reminders: ${data.dispatched} dispatched.`,
        });
        const logsRes = await fetch("/api/v1/notify/logs", { cache: "no-store" });
        if (logsRes.ok) setNotifLogs(await logsRes.json());
      }
    } finally {
      setNotifyBusy(false);
    }
  }

  const filteredCalls = useMemo(() => {
    const q = callSearch.trim().toLowerCase();
    return calls.filter((c) => {
      if (callFilter === "urgent" && !c.is_urgent) return false;
      if (callFilter === "active" && c.status === "ended") return false;
      if (callFilter === "ended" && c.status !== "ended") return false;
      if (!q) return true;
      return `${c.caller_phone_masked} ${c.current_state} ${c.language}`.toLowerCase().includes(q);
    });
  }, [callFilter, callSearch, calls]);

  return (
    <main className="min-h-screen bg-saarthi-page p-4 md:p-6">
      <div className="max-w-[1360px] mx-auto space-y-5">
        <StaffNavBar initialUser={initialUser} />

        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-[24px] font-bold text-saarthi-textPrimary m-0">
              Saarthi<span className="text-saarthi-red">.</span> Audit, RAG & Notification Explorer
            </h1>
            <p className="text-[13px] text-saarthi-textMuted m-0">
              Masked Transcripts, Safety Escalations, Grounded Knowledge Base & WhatsApp Logs
            </p>
          </div>
          <button
            type="button"
            disabled={refreshing}
            onClick={() => void loadAll(true)}
            className="inline-flex items-center gap-1.5 h-[36px] px-4 rounded-[8px] bg-saarthi-panel border border-saarthi-border text-[12.5px] text-saarthi-textPrimary hover:border-[#42424E]"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`} />
            <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
          </button>
        </header>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setActiveTab("calls")}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[8px] text-[12.5px] font-medium border ${
              activeTab === "calls"
                ? "bg-saarthi-red text-white border-saarthi-red"
                : "bg-saarthi-panel text-saarthi-textPrimary border-saarthi-border"
            }`}
          >
            <FileText className="w-3.5 h-3.5" />
            <span>Call Audit ({calls.length})</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("rag")}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[8px] text-[12.5px] font-medium border ${
              activeTab === "rag"
                ? "bg-saarthi-red text-white border-saarthi-red"
                : "bg-saarthi-panel text-saarthi-textPrimary border-saarthi-border"
            }`}
          >
            <BookOpen className="w-3.5 h-3.5" />
            <span>RAG Knowledge Base ({docs.length})</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("notify")}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[8px] text-[12.5px] font-medium border ${
              activeTab === "notify"
                ? "bg-saarthi-red text-white border-saarthi-red"
                : "bg-saarthi-panel text-saarthi-textPrimary border-saarthi-border"
            }`}
          >
            <MessageSquare className="w-3.5 h-3.5" />
            <span>WhatsApp & Reminders ({notifLogs.length})</span>
          </button>
        </div>

        {activeTab === "calls" && (
          <div className="grid grid-cols-1 lg:grid-cols-[360px_1fr] gap-4">
            <section className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted m-0">
                  CALL LOGS ({filteredCalls.length})
                </h2>
                <select
                  aria-label="Filter audit calls"
                  value={callFilter}
                  onChange={(e) => setCallFilter(e.target.value as "all" | "urgent" | "active" | "ended")}
                  className="h-[26px] rounded bg-saarthi-card border border-saarthi-cardBorder px-2 text-[11px]"
                >
                  <option value="all">All</option>
                  <option value="urgent">Urgent</option>
                  <option value="active">Active</option>
                  <option value="ended">Ended</option>
                </select>
              </div>
              <input
                type="text"
                value={callSearch}
                onChange={(e) => setCallSearch(e.target.value)}
                placeholder="Search phone, state, language..."
                className="w-full h-[32px] rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder px-2.5 text-[12px]"
              />
              {filteredCalls.length === 0 ? (
                <p className="text-[12.5px] text-saarthi-textMuted">No recorded calls yet.</p>
              ) : (
                <div className="space-y-2 max-h-[520px] overflow-y-auto pr-1">
                  {filteredCalls.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => void selectCall(c.id)}
                      className={`w-full text-left rounded-[8px] border p-3 ${
                        selected?.id === c.id
                          ? "bg-saarthi-urgentCard border-saarthi-red"
                          : "bg-saarthi-card border-saarthi-cardBorder"
                      }`}
                    >
                      <div className="flex justify-between text-[13px] font-semibold">
                        <span>{c.caller_phone_masked}</span>
                        <span className="text-saarthi-textMuted text-[11.5px]">{c.current_state}</span>
                      </div>
                      <div className="text-[11px] text-saarthi-textMuted mt-1">
                        {c.language} · {c.status} · p50:{" "}
                        {c.p50_latency_ms !== null ? `${c.p50_latency_ms.toFixed(0)} ms` : "—"}
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </section>

            <section className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-5 space-y-5">
              {!selected ? (
                <p className="text-[13px] text-saarthi-textMuted">Select a call to inspect its audit trail.</p>
              ) : (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-[14px] font-semibold">
                      Call {selected.caller_phone_masked} · {selected.current_state}
                    </div>
                    <div className="text-[12px] text-saarthi-textMuted tabular-nums">
                      p50: {selected.p50_latency_ms ? `${selected.p50_latency_ms.toFixed(0)} ms` : "—"} · p95:{" "}
                      {selected.p95_latency_ms ? `${selected.p95_latency_ms.toFixed(0)} ms` : "—"}
                    </div>
                  </div>

                  {selected.escalation && (
                    <div className="bg-saarthi-alertBg border border-saarthi-red rounded-[8px] p-3.5 space-y-1 text-[12px]">
                      <div className="flex items-center gap-1.5 font-semibold text-saarthi-alertTitle">
                        <ShieldAlert className="w-4 h-4" />
                        <span>
                          Escalation {selected.escalation.rule_id || ""} · {selected.escalation.matched_symptoms}
                        </span>
                      </div>
                      <div className="text-saarthi-alertBody">
                        Risk: {selected.escalation.llm_risk_label} {selected.escalation.llm_risk_score.toFixed(2)} · Nurse:{" "}
                        {selected.escalation.assigned_nurse_name} (Ext {selected.escalation.assigned_nurse_ext}) · Status:{" "}
                        {selected.escalation.status}
                      </div>
                      <div className="text-saarthi-alertBody">{selected.escalation.handoff_summary}</div>
                    </div>
                  )}

                  <div>
                    <h3 className="text-[11px] uppercase tracking-[0.08em] text-saarthi-textMuted mb-2">
                      STATE PATH
                    </h3>
                    <div className="flex flex-wrap gap-1.5">
                      {selected.state_path.map((s, idx) => (
                        <span
                          key={idx}
                          className="px-2 py-1 rounded-[5px] text-[11px] bg-saarthi-greenBg text-saarthi-greenText"
                        >
                          {s.state}
                        </span>
                      ))}
                    </div>
                  </div>

                  <div>
                    <h3 className="text-[11px] uppercase tracking-[0.08em] text-saarthi-textMuted mb-2">
                      TRANSCRIPT (MASKED)
                    </h3>
                    <div className="space-y-2 max-h-[260px] overflow-y-auto">
                      {selected.transcripts.map((t) => (
                        <div key={t.id} className="bg-saarthi-card rounded-[8px] px-3 py-2 text-[12.5px]">
                          <div className="text-[10.5px] text-saarthi-textMuted mb-0.5">
                            {t.speaker} · {t.offset_sec}s
                            {t.latency_ms !== null ? ` · ${t.latency_ms.toFixed(0)} ms (${t.latency_mode})` : ""}
                          </div>
                          <div>{t.text}</div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div>
                    <h3 className="text-[11px] uppercase tracking-[0.08em] text-saarthi-textMuted mb-2">
                      TOOL CALLS
                    </h3>
                    <div className="space-y-1.5">
                      {selected.tool_calls.map((tc) => (
                        <div
                          key={tc.id}
                          className="bg-saarthi-card rounded-[6px] px-3 py-1.5 font-mono text-[11.5px] flex justify-between gap-2"
                        >
                          <span className="truncate">
                            {tc.tool_name} {tc.args_summary ? `(${tc.args_summary})` : ""}
                          </span>
                          <span className={tc.skipped_reason ? "text-saarthi-amberText shrink-0" : "text-saarthi-greenText shrink-0"}>
                            {tc.status_label}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </section>
          </div>
        )}

        {activeTab === "rag" && (
          <div className="grid grid-cols-1 lg:grid-cols-[1fr_1fr] gap-4">
            <section className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-5 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-[14px] font-semibold m-0">Grounded RAG Query Tester</h2>
                <button
                  type="button"
                  disabled={ragBusy}
                  onClick={() => void reindexRag()}
                  className="px-3 py-1 rounded-[6px] bg-saarthi-card border border-saarthi-cardBorder text-[12px]"
                >
                  Re-index Documents
                </button>
              </div>
              <div className="flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => void runRagQuery("What fasting rules apply before MRI scan?", "RAD")}
                  className="px-2.5 py-1 rounded bg-saarthi-card border border-saarthi-cardBorder text-[11.5px]"
                >
                  MRI Prep Query
                </button>
                <button
                  type="button"
                  onClick={() => void runRagQuery("Where is Cardiology OPD located?", "CARDIO")}
                  className="px-2.5 py-1 rounded bg-saarthi-card border border-saarthi-cardBorder text-[11.5px]"
                >
                  Cardiology Directions
                </button>
                <button
                  type="button"
                  onClick={() => void runRagQuery("What is the hospital CEO personal home address?", "")}
                  className="px-2.5 py-1 rounded bg-saarthi-card border border-saarthi-cardBorder text-[11.5px]"
                >
                  Out-of-Scope Safety Fallback
                </button>
              </div>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={ragQueryText}
                  onChange={(e) => setRagQueryText(e.target.value)}
                  className="flex-1 h-[36px] rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder px-3 text-[12.5px]"
                />
                <select
                  aria-label="RAG Department Filter"
                  value={ragDept}
                  onChange={(e) => setRagDept(e.target.value)}
                  className="h-[36px] rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder px-2 text-[12px]"
                >
                  <option value="">All Depts</option>
                  <option value="CARDIO">CARDIO</option>
                  <option value="ORTHO">ORTHO</option>
                  <option value="RAD">RAD</option>
                  <option value="GEN_MED">GEN_MED</option>
                </select>
                <button
                  type="button"
                  disabled={ragBusy}
                  onClick={() => void runRagQuery()}
                  className="h-[36px] px-4 rounded-[7px] bg-saarthi-red text-white text-[12.5px] font-semibold"
                >
                  {ragBusy ? "..." : "Query"}
                </button>
              </div>

              {ragResult && (
                <div
                  className={`rounded-[10px] border p-4 space-y-2 text-[12.5px] ${
                    ragResult.grounded
                      ? "bg-saarthi-greenBg border-saarthi-greenText/40"
                      : "bg-saarthi-amberBg border-saarthi-amberText/40"
                  }`}
                >
                  <div className="font-semibold">
                    {ragResult.grounded
                      ? `Grounded Answer · Score ${ragResult.score.toFixed(3)}`
                      : `No Approved Document (Handoff Required) · Score ${ragResult.score.toFixed(3)}`}
                  </div>
                  {ragResult.title && (
                    <div className="text-[11.5px] text-saarthi-textMuted">
                      Source: {ragResult.title} · Approved by: {ragResult.approved_by} ({ragResult.embedding_model})
                    </div>
                  )}
                  <div>
                    {ragResult.answer ||
                      "Safely refused ungrounded query — routing to triage/desk staff instead of hallucinating."}
                  </div>
                </div>
              )}
            </section>

            <section className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-5 space-y-3">
              <h2 className="text-[14px] font-semibold m-0">Approved Knowledge Documents ({docs.length})</h2>
              <div className="space-y-2.5 max-h-[420px] overflow-y-auto pr-1">
                {docs.map((doc) => (
                  <div key={doc.id} className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3 space-y-1">
                    <div className="flex items-center justify-between text-[13px] font-semibold">
                      <span>{doc.title}</span>
                      <span className="font-mono text-[11px] text-saarthi-textMuted">{doc.department_code}</span>
                    </div>
                    <div className="text-[11px] text-saarthi-textMuted">
                      Approved by {doc.approved_by} · {doc.embedding_model} ({doc.embedding_dim}d)
                    </div>
                    <p className="text-[12px] text-saarthi-textPrimary m-0">{doc.content}</p>
                  </div>
                ))}
              </div>
            </section>
          </div>
        )}

        {activeTab === "notify" && (
          <div className="grid grid-cols-1 lg:grid-cols-[420px_1fr] gap-4">
            <section className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-5 space-y-4">
              <h2 className="text-[14px] font-semibold m-0">WhatsApp Dispatch & Reminders</h2>
              <form onSubmit={(e) => void sendWhatsAppTest(e)} className="space-y-3">
                <div>
                  <label className="block text-[11.5px] text-saarthi-textMuted mb-1">
                    Destination Mobile (+E.164 / 10-digit)
                  </label>
                  <input
                    type="tel"
                    required
                    value={notifyPhone}
                    onChange={(e) => setNotifyPhone(e.target.value)}
                    className="w-full h-[36px] rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder px-3 text-[12.5px]"
                  />
                </div>
                <div>
                  <label className="block text-[11.5px] text-saarthi-textMuted mb-1">Template Type</label>
                  <select
                    value={notifyTemplate}
                    onChange={(e) => setNotifyTemplate(e.target.value)}
                    className="w-full h-[36px] rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder px-3 text-[12.5px]"
                  >
                    <option value="booking_confirmation">booking_confirmation</option>
                    <option value="reschedule_confirmation">reschedule_confirmation</option>
                    <option value="t24_reminder">t24_reminder</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11.5px] text-saarthi-textMuted mb-1">Message Body</label>
                  <textarea
                    rows={3}
                    required
                    value={notifyBody}
                    onChange={(e) => setNotifyBody(e.target.value)}
                    className="w-full rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder p-2.5 text-[12.5px]"
                  />
                </div>
                <label className="flex items-center gap-2 text-[12px] text-saarthi-textPrimary">
                  <input
                    type="checkbox"
                    checked={notifyConsent}
                    onChange={(e) => setNotifyConsent(e.target.checked)}
                  />
                  <span>Patient WhatsApp consent verified</span>
                </label>

                {notifyFeedback && (
                  <div
                    className={`rounded-[7px] border px-3 py-2 text-[12px] ${
                      notifyFeedback.ok
                        ? "bg-saarthi-greenBg border-saarthi-greenText/40 text-saarthi-greenText"
                        : "bg-saarthi-alertBg border-saarthi-red text-saarthi-alertTitle"
                    }`}
                  >
                    {notifyFeedback.text}
                  </div>
                )}

                <div className="flex gap-2">
                  <button
                    type="submit"
                    disabled={notifyBusy}
                    className="flex-1 h-[36px] rounded-[8px] bg-saarthi-red text-white text-[12.5px] font-semibold disabled:opacity-50"
                  >
                    {notifyBusy ? "Sending..." : "Send WhatsApp"}
                  </button>
                  <button
                    type="button"
                    disabled={notifyBusy}
                    onClick={() => void runReminders()}
                    className="h-[36px] px-3 rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder text-[12px]"
                  >
                    Run Due Reminders
                  </button>
                </div>
              </form>
            </section>

            <section className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-5 space-y-3">
              <h2 className="text-[14px] font-semibold m-0">Notification Audit Logs ({notifLogs.length})</h2>
              {notifLogs.length === 0 ? (
                <p className="text-[12.5px] text-saarthi-textMuted">No notifications recorded yet.</p>
              ) : (
                <div className="space-y-2 max-h-[440px] overflow-y-auto pr-1">
                  {notifLogs.map((n) => (
                    <div key={n.id} className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3 text-[12px] space-y-1">
                      <div className="flex items-center justify-between gap-2 font-semibold">
                        <span>
                          {n.recipient_masked} · {n.template_type}
                        </span>
                        <span
                          className={`px-2 py-0.5 rounded text-[11px] uppercase ${
                            n.delivery_status === "sent"
                              ? "bg-saarthi-greenBg text-saarthi-greenText"
                              : n.delivery_status === "failed"
                                ? "bg-saarthi-alertBg text-saarthi-alertTitle"
                                : "bg-saarthi-amberBg text-saarthi-amberText"
                          }`}
                        >
                          {n.delivery_status}
                        </span>
                      </div>
                      <div className="text-saarthi-textMuted">{n.message_body}</div>
                      {n.provider_sid && (
                        <div className="font-mono text-[11px] text-saarthi-textMuted">SID: {n.provider_sid}</div>
                      )}
                      {n.error_detail && (
                        <div className="text-[11px] text-saarthi-alertTitle">{n.error_detail}</div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        )}
      </div>
    </main>
  );
}
