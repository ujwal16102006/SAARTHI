"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Activity, ChevronDown, ChevronUp, RefreshCw, Search, Settings, Wifi, WifiOff, X } from "lucide-react";
import { ConsoleHeader } from "@/components/console/ConsoleHeader";
import { InspectorPanel } from "@/components/console/InspectorPanel";
import { JourneyTranscriptPanel } from "@/components/console/JourneyTranscriptPanel";
import { LiveCallsPanel } from "@/components/console/LiveCallsPanel";
import { StaffNavBar, StaffSessionInfo } from "@/components/console/StaffNavBar";
import { formatCountStat, formatLatencySeconds, formatOffsetClock } from "@/lib/formatters";
import { ConsoleCallItem, ConsoleViewModel } from "@/lib/types";
import { useLiveKitCall } from "@/lib/useLiveKitCall";

interface SupervisorConsoleProps {
  initialData: ConsoleViewModel;
  initialUser?: StaffSessionInfo | null;
}

interface OperationalSettings {
  hospital_name: string;
  timezone: string;
  voice_provider: string;
  llm_model: string;
  embedding_model: string;
  livekit_configured: boolean;
  sarvam_configured: boolean;
  smallest_configured: boolean;
  twilio_configured: boolean;
  sip_configured: boolean;
  auto_reminders_enabled: boolean;
  emergency_banner: string;
}

const PAGE_SIZE = 6;

export function SupervisorConsole({ initialData, initialUser }: SupervisorConsoleProps) {
  const [data, setData] = useState<ConsoleViewModel>(initialData);
  const [selectedCallId, setSelectedCallId] = useState<string | null>(
    initialData.calls[0]?.id ?? null,
  );
  const [takeOverMsg, setTakeOverMsg] = useState<string | null>(null);
  const [takeOverBusy, setTakeOverBusy] = useState(false);
  const [endCallBusy, setEndCallBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [apiError, setApiError] = useState<string | null>(initialData.apiError ?? null);
  const [wsState, setWsState] = useState<"connected" | "reconnecting" | "disconnected">("disconnected");
  const [departmentCode, setDepartmentCode] = useState<string>("CARDIO");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "urgent" | "ended">("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [page, setPage] = useState(1);
  const [opsExpanded, setOpsExpanded] = useState(true);

  const [settingsOpen, setSettingsOpen] = useState(false);
  const [opsSettings, setOpsSettings] = useState<OperationalSettings | null>(null);
  const [settingsMsg, setSettingsMsg] = useState<string | null>(null);
  const [savingSettings, setSavingSettings] = useState(false);

  const livekit = useLiveKitCall();
  const refreshRef = useRef<(dept?: string, showSpinner?: boolean) => Promise<void>>(async () => {});

  const refreshLive = useCallback(
    async (deptOverride?: string, showSpinner = false) => {
      if (initialData.isSampleMode) return;
      const targetDept = deptOverride || departmentCode;
      if (showSpinner) setRefreshing(true);
      try {
        const [metricsRes, callsRes, queueRes] = await Promise.all([
          fetch("/api/v1/calls/metrics", { cache: "no-store" }),
          fetch("/api/v1/calls", { cache: "no-store" }),
          fetch(`/api/v1/queue?department=${encodeURIComponent(targetDept)}`, { cache: "no-store" }),
        ]);
        if (!metricsRes.ok || !callsRes.ok) {
          setApiError(
            `Dashboard API error (metrics ${metricsRes.status}, calls ${callsRes.status}). Click Retry.`,
          );
          return;
        }
        setApiError(null);
        const metrics = await metricsRes.json();
        const rawCalls = (await callsRes.json()) as Array<{
          id: string;
          caller_phone_masked: string;
          current_state: string;
          state_path: Array<{ state: string }>;
          language: string;
          status: string;
          is_urgent: boolean;
          extracted_data: Record<string, string>;
          started_at: string;
        }>;
        const queueJson = queueRes.ok ? await queueRes.json() : null;

        const calls: ConsoleCallItem[] = await Promise.all(
          rawCalls.map(async (c) => {
            const detailRes = await fetch(`/api/v1/calls/${c.id}`, { cache: "no-store" });
            const detail = detailRes.ok ? await detailRes.json() : null;
            const elapsedSec = Math.max(
              0,
              Math.floor((Date.now() - new Date(c.started_at).getTime()) / 1000),
            );
            return {
              id: c.id,
              displayTitle: c.caller_phone_masked,
              headerPhoneLabel: c.caller_phone_masked,
              durationLabel: formatOffsetClock(elapsedSec),
              isUrgent: c.is_urgent,
              status: c.status,
              pills: [
                ...(c.is_urgent ? [{ label: "URGENT", variant: "urgent" as const }] : []),
                { label: c.language, variant: "neutral" as const },
                { label: c.status, variant: "neutral" as const },
              ],
              currentState: c.current_state,
              statePath: c.state_path ?? [],
              transcript: (detail?.transcripts ?? []).map(
                (t: { id: string; speaker: "caller" | "saarthi" | "nurse" | "supervisor"; offset_sec: number; text: string }) => ({
                  id: t.id,
                  speaker: t.speaker,
                  offsetLabel: formatOffsetClock(t.offset_sec),
                  text: t.text,
                }),
              ),
              escalationAlert: detail?.escalation
                ? {
                    title: `Red flag ${detail.escalation.rule_id || ""} · ${detail.escalation.matched_symptoms}`,
                    ruleDetail: `${detail.escalation.trigger_type} · LLM risk: ${detail.escalation.llm_risk_label} ${Number(detail.escalation.llm_risk_score).toFixed(2)}`,
                    actionDetail: `Action: ${detail.escalation.action_taken} → ${detail.escalation.assigned_nurse_name} (Ext ${detail.escalation.assigned_nurse_ext})`,
                    summarySentDetail: `Handoff summary sent · ${detail.escalation.status}`,
                  }
                : undefined,
              extractedData: Object.entries(c.extracted_data || {}).map(([k, v]) => ({
                label: k,
                value: String(v),
              })),
              toolCalls: (detail?.tool_calls ?? []).map(
                (tc: { id: string; tool_name: string; status_label: string; skipped_reason: string | null }) => ({
                  id: tc.id,
                  callSignature: tc.tool_name,
                  statusText: tc.status_label,
                  tone: tc.skipped_reason ? ("warning" as const) : ("success" as const),
                }),
              ),
            };
          }),
        );

        setData({
          isSampleMode: false,
          apiError: null,
          stats: {
            liveCalls: formatCountStat(metrics.live_calls),
            callsToday: formatCountStat(metrics.calls_today),
            escalationsToday: formatCountStat(metrics.escalations_today),
            p50Latency: formatLatencySeconds(metrics.p50_response_latency_ms),
            p95Latency: formatLatencySeconds(metrics.p95_response_latency_ms),
            sampleCount: metrics.sample_count ?? 0,
          },
          queue: queueJson
            ? {
                departmentLabel: `QUEUE · OPD ${String(queueJson.department_name).toUpperCase()}`,
                waiting: `${queueJson.waiting_count} patients`,
                avgWait: `${queueJson.avg_wait_min} min`,
                drOnDuty: queueJson.dr_on_duty,
              }
            : initialData.queue,
          calls,
          ops: {
            totalInteractions: metrics.total_interactions ?? 0,
            activeCallsCount: metrics.active_calls_count ?? 0,
            totalAppointments: metrics.total_appointments ?? 0,
            todaysAppointments: metrics.todays_appointments ?? 0,
            confirmedAppointments: metrics.confirmed_appointments ?? 0,
            rescheduledAppointments: metrics.rescheduled_appointments ?? 0,
            cancelledAppointments: metrics.cancelled_appointments ?? 0,
            pendingNurseAlerts: metrics.pending_nurse_alerts ?? 0,
            departmentQueues: metrics.department_queues ?? [],
            recentAppointments: metrics.recent_appointments ?? [],
            recentActivity: metrics.recent_activity ?? [],
          },
        });
      } catch {
        setApiError("Network failure fetching Supervisor Console data. Click Retry.");
      } finally {
        if (showSpinner) setRefreshing(false);
      }
    },
    [departmentCode, initialData.isSampleMode, initialData.queue],
  );

  refreshRef.current = refreshLive;

  useEffect(() => {
    if (initialData.isSampleMode) return;
    let disposed = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let backoffMs = 1000;

    const wsProto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const localBackendPort =
      window.location.port === "3001" ? "8008" : window.location.port === "3000" ? "8000" : "";
    const wsHost = localBackendPort
      ? `${window.location.hostname}:${localBackendPort}`
      : window.location.host;
    const wsUrl =
      process.env.NEXT_PUBLIC_WS_URL || `${wsProto}//${wsHost}/ws/console`;

    const connectWs = () => {
      if (disposed) return;
      try {
        ws = new WebSocket(wsUrl);
        ws.onopen = () => {
          backoffMs = 1000;
          setWsState("connected");
        };
        ws.onmessage = () => {
          void refreshRef.current();
        };
        ws.onerror = () => {
          setWsState("reconnecting");
        };
        ws.onclose = () => {
          if (disposed) return;
          setWsState("reconnecting");
          reconnectTimer = window.setTimeout(connectWs, backoffMs);
          backoffMs = Math.min(8000, backoffMs * 2);
        };
      } catch {
        setWsState("disconnected");
      }
    };

    connectWs();
    const timer = window.setInterval(() => void refreshRef.current(), 5000);
    return () => {
      disposed = true;
      window.clearInterval(timer);
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [initialData.isSampleMode]);

  const filteredCalls = useMemo(() => {
    if (data.isSampleMode) return data.calls;
    const q = searchQuery.trim().toLowerCase();
    return data.calls.filter((c) => {
      if (statusFilter === "active" && c.status === "ended") return false;
      if (statusFilter === "urgent" && !c.isUrgent) return false;
      if (statusFilter === "ended" && c.status !== "ended") return false;
      if (!q) return true;
      const blob = `${c.displayTitle} ${c.currentState} ${c.status} ${c.extractedData
        .map((r) => `${r.label} ${r.value}`)
        .join(" ")}`.toLowerCase();
      return blob.includes(q);
    });
  }, [data.calls, data.isSampleMode, searchQuery, statusFilter]);

  const totalPages = data.isSampleMode ? 1 : Math.max(1, Math.ceil(filteredCalls.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const visibleCalls = data.isSampleMode
    ? filteredCalls
    : filteredCalls.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

  const selectedCall =
    filteredCalls.find((c) => c.id === selectedCallId) ?? visibleCalls[0] ?? filteredCalls[0] ?? null;

  const handleTakeOver = async (callId: string) => {
    if (data.isSampleMode) {
      setTakeOverMsg(`Sample preview: takeover triggered (${callId.slice(-3)})`);
      return;
    }
    setTakeOverBusy(true);
    setTakeOverMsg("Connecting supervisor...");
    try {
      const [takeRes, tokRes] = await Promise.all([
        fetch(`/api/v1/livekit/calls/${callId}/takeover`, { method: "POST" }),
        fetch("/api/v1/livekit/token", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ role: "supervisor", call_id: callId }),
        }),
      ]);
      if (takeRes.ok && tokRes.ok) {
        const tok = await tokRes.json();
        const connRes = await livekit.connect({
          mode: tok.mode,
          livekitUrl: tok.livekit_url,
          token: tok.token,
          roomName: tok.room_name,
          enableMic: tok.mode === "livekit",
        });
        if (tok.mode === "livekit") {
          await livekit.sendTakeoverMuteSignal(callId);
        }
        setTakeOverMsg(
          tok.mode === "livekit"
            ? connRes.micError
              ? `Joined room (AI muted · ${connRes.micError})`
              : "Supervisor joined LiveKit room (AI muted)"
            : "Supervisor joined · simulated room (AI muted)",
        );
        await refreshLive();
      } else {
        const err = await takeRes.json().catch(() => ({}));
        setTakeOverMsg(err?.detail || "Takeover failed — check role permission");
      }
    } catch {
      setTakeOverMsg("Takeover request error");
    } finally {
      setTakeOverBusy(false);
    }
  };

  const handleEndCall = async (callId: string) => {
    setEndCallBusy(true);
    try {
      const res = await fetch(`/api/v1/calls/${callId}/end`, { method: "POST" });
      if (res.ok) {
        await livekit.disconnect();
        setTakeOverMsg(null);
        await refreshLive();
      }
    } finally {
      setEndCallBusy(false);
    }
  };

  async function openSettings() {
    setSettingsOpen(true);
    setSettingsMsg(null);
    const res = await fetch("/api/v1/admin/settings", { cache: "no-store" });
    if (res.ok) {
      setOpsSettings(await res.json());
    } else {
      setSettingsMsg("Failed to load supervisor settings");
    }
  }

  async function saveSettings() {
    if (!opsSettings) return;
    setSavingSettings(true);
    setSettingsMsg(null);
    try {
      const res = await fetch("/api/v1/admin/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          auto_reminders_enabled: opsSettings.auto_reminders_enabled,
          emergency_banner: opsSettings.emergency_banner,
        }),
      });
      if (res.ok) {
        setOpsSettings(await res.json());
        setSettingsMsg("Settings saved");
      } else {
        setSettingsMsg("Unable to update settings");
      }
    } finally {
      setSavingSettings(false);
    }
  }

  return (
    <main className="min-h-screen w-full bg-saarthi-page flex justify-center">
      <div ref={livekit.audioContainerRef} className="hidden" aria-hidden="true" />
      <div className="w-full max-w-[1720px] min-[1600px]:max-w-[1600px] min-h-screen flex flex-col p-[12px] min-[1500px]:p-[18px]">
        {!data.isSampleMode && <StaffNavBar initialUser={initialUser} />}
        <ConsoleHeader isSampleMode={data.isSampleMode} stats={data.stats} />

        {!data.isSampleMode && apiError && (
          <div
            role="alert"
            className="mt-2.5 rounded-[8px] bg-saarthi-alertBg border border-saarthi-red px-4 py-2.5 text-[12.5px] text-saarthi-alertTitle flex items-center justify-between gap-2"
          >
            <span>{apiError}</span>
            <button
              type="button"
              onClick={() => void refreshLive(undefined, true)}
              className="px-3 py-1 rounded bg-saarthi-red text-white text-[12px] font-semibold"
            >
              Retry
            </button>
          </div>
        )}

        {!data.isSampleMode && (
          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 bg-saarthi-panel border border-saarthi-border rounded-[10px] px-3 py-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {(["all", "active", "urgent", "ended"] as const).map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => {
                    setStatusFilter(f);
                    setPage(1);
                  }}
                  className={`px-2.5 py-1 rounded-[6px] text-[11.5px] font-medium capitalize border ${
                    statusFilter === f
                      ? "bg-saarthi-red text-white border-saarthi-red"
                      : "bg-saarthi-card text-saarthi-chipNeutralText border-saarthi-cardBorder"
                  }`}
                >
                  {f}
                </button>
              ))}
              <span
                className={`ml-2 inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] border ${
                  wsState === "connected"
                    ? "bg-saarthi-greenBg text-saarthi-greenText border-saarthi-greenText/40"
                    : "bg-saarthi-amberBg text-saarthi-amberText border-saarthi-amberText/40"
                }`}
              >
                {wsState === "connected" ? <Wifi className="w-3 h-3" /> : <WifiOff className="w-3 h-3" />}
                <span>{wsState === "connected" ? "WS Live" : "WS Reconnecting"}</span>
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-saarthi-textMuted absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  aria-label="Search calls"
                  placeholder="Search phone, intent, state..."
                  value={searchQuery}
                  onChange={(e) => {
                    setSearchQuery(e.target.value);
                    setPage(1);
                  }}
                  className="h-[30px] pl-8 pr-2.5 rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder text-[12px] text-saarthi-textPrimary focus:outline-none focus:border-saarthi-red"
                />
              </div>
              <button
                type="button"
                disabled={refreshing}
                onClick={() => void refreshLive(undefined, true)}
                className="inline-flex items-center gap-1.5 h-[30px] px-3 rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder text-[12px] text-saarthi-textPrimary hover:border-[#42424E] disabled:opacity-50"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`} />
                <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
              </button>
              <button
                type="button"
                onClick={() => setOpsExpanded((v) => !v)}
                className="inline-flex items-center gap-1 h-[30px] px-2.5 rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder text-[12px] text-saarthi-textPrimary"
              >
                <Activity className="w-3.5 h-3.5 text-saarthi-red" />
                <span>Operations</span>
                {opsExpanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
              </button>
              <button
                type="button"
                onClick={() => void openSettings()}
                className="inline-flex items-center gap-1.5 h-[30px] px-3 rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder text-[12px] text-saarthi-textPrimary hover:border-[#42424E]"
              >
                <Settings className="w-3.5 h-3.5" />
                <span>Settings</span>
              </button>
            </div>
          </div>
        )}

        <div className="mt-[12px] min-[1500px]:mt-[15px] flex-1 min-h-[460px] flex flex-col lg:flex-row gap-[12px] min-[1500px]:gap-[15px]">
          <LiveCallsPanel
            calls={visibleCalls}
            totalCount={filteredCalls.length}
            page={safePage}
            totalPages={totalPages}
            onPageChange={setPage}
            selectedCallId={selectedCall?.id ?? null}
            onSelectCall={(id) => {
              setSelectedCallId(id);
              setTakeOverMsg(null);
            }}
            queue={data.queue}
            isLiveMode={!data.isSampleMode}
            departmentCode={departmentCode}
            onDepartmentChange={(code) => {
              setDepartmentCode(code);
              void refreshLive(code, true);
            }}
          />
          <JourneyTranscriptPanel call={selectedCall} />
          <InspectorPanel
            call={selectedCall}
            isSampleMode={data.isSampleMode}
            onTakeOver={(id) => void handleTakeOver(id)}
            onEndCall={(id) => void handleEndCall(id)}
            onLeaveAudio={() => void livekit.disconnect()}
            takeOverStatus={takeOverMsg}
            takeOverBusy={takeOverBusy}
            endCallBusy={endCallBusy}
            audioConnected={livekit.connectionState !== "idle"}
          />
        </div>

        {/* Live PostgreSQL Operations Telemetry (Appointments, Queues, Nurse Alerts, Activity) */}
        {!data.isSampleMode && opsExpanded && data.ops && (
          <section
            aria-label="Hospital Operations Telemetry"
            className="mt-3 bg-saarthi-panel border border-saarthi-border rounded-[12px] p-4 space-y-4"
          >
            <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-2.5 text-[12px]">
              <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3">
                <div className="text-[18px] font-semibold tabular-nums">{data.ops.totalInteractions}</div>
                <div className="text-saarthi-textMuted">Total Interactions</div>
              </div>
              <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3">
                <div className="text-[18px] font-semibold tabular-nums">{data.ops.activeCallsCount}</div>
                <div className="text-saarthi-textMuted">Active Calls</div>
              </div>
              <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3">
                <div className="text-[18px] font-semibold tabular-nums">{data.ops.totalAppointments}</div>
                <div className="text-saarthi-textMuted">
                  Total Appointments ({data.ops.todaysAppointments} today)
                </div>
              </div>
              <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3">
                <div className="text-[18px] font-semibold tabular-nums text-saarthi-greenText">
                  {data.ops.confirmedAppointments}
                </div>
                <div className="text-saarthi-textMuted">
                  Confirmed ({data.ops.rescheduledAppointments} resch · {data.ops.cancelledAppointments} canc)
                </div>
              </div>
              <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3">
                <div className="text-[18px] font-semibold tabular-nums text-saarthi-alertTitle">
                  {data.ops.pendingNurseAlerts}
                </div>
                <div className="text-saarthi-textMuted">Pending Nurse Alerts</div>
              </div>
              <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3">
                <div className="text-[18px] font-semibold tabular-nums">
                  {data.ops.departmentQueues.reduce((acc, q) => acc + q.waiting_count, 0)}
                </div>
                <div className="text-saarthi-textMuted">Total Queue Waiting</div>
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 text-[12px]">
              <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3 space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted m-0">
                  DEPARTMENT QUEUES
                </h3>
                {data.ops.departmentQueues.length === 0 ? (
                  <div className="text-saarthi-textMuted">No data available yet.</div>
                ) : (
                  <div className="space-y-1.5">
                    {data.ops.departmentQueues.map((q) => (
                      <div key={q.department_code} className="flex justify-between gap-2">
                        <span className="font-medium text-saarthi-textPrimary">
                          {q.department_name} ({q.dr_on_duty})
                        </span>
                        <span className="text-saarthi-textMuted tabular-nums">
                          {q.waiting_count} waiting · {q.avg_wait_min}m
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3 space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted m-0">
                  RECENT APPOINTMENTS ({data.ops.recentAppointments.length})
                </h3>
                {data.ops.recentAppointments.length === 0 ? (
                  <div className="text-saarthi-textMuted">No data available yet.</div>
                ) : (
                  <div className="space-y-1.5 max-h-[150px] overflow-y-auto">
                    {data.ops.recentAppointments.map((a) => (
                      <div key={a.id} className="flex justify-between gap-2">
                        <span className="truncate text-saarthi-textPrimary">
                          {a.patient_name} ({a.masked_mrn}) · {a.department_code}
                        </span>
                        <span className="shrink-0 text-saarthi-greenText uppercase text-[10.5px]">
                          {a.status}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3 space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted m-0">
                  RECENT SYSTEM ACTIVITY ({data.ops.recentActivity.length})
                </h3>
                {data.ops.recentActivity.length === 0 ? (
                  <div className="text-saarthi-textMuted">No data available yet.</div>
                ) : (
                  <div className="space-y-1.5 max-h-[150px] overflow-y-auto">
                    {data.ops.recentActivity.map((ev, i) => (
                      <div key={`${ev.kind}-${i}`} className="flex justify-between gap-2">
                        <span className="truncate text-saarthi-textPrimary">{ev.title}</span>
                        <span className="shrink-0 text-saarthi-textMuted truncate max-w-[130px]">
                          {ev.detail}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </section>
        )}
      </div>

      {settingsOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Supervisor Operational Settings"
          className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4"
        >
          <div className="w-full max-w-[480px] bg-saarthi-panel border border-saarthi-border rounded-[12px] p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-[16px] font-semibold text-saarthi-textPrimary m-0">
                Operational Settings
              </h2>
              <button
                type="button"
                aria-label="Close"
                onClick={() => setSettingsOpen(false)}
                className="p-1 rounded bg-saarthi-card text-saarthi-textMuted hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {!opsSettings ? (
              <div className="text-[13px] text-saarthi-textMuted">
                {settingsMsg || "Loading settings..."}
              </div>
            ) : (
              <>
                <div className="grid grid-cols-2 gap-2 text-[12px] bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3">
                  <div>Voice Provider: {opsSettings.voice_provider}</div>
                  <div>LLM: {opsSettings.llm_model}</div>
                  <div>Embeddings: {opsSettings.embedding_model}</div>
                  <div>Timezone: {opsSettings.timezone}</div>
                  <div>LiveKit: {opsSettings.livekit_configured ? "Configured" : "Simulated"}</div>
                  <div>Sarvam AI: {opsSettings.sarvam_configured ? "Configured" : "Missing"}</div>
                  <div>Twilio: {opsSettings.twilio_configured ? "Configured" : "Simulated"}</div>
                  <div>SIP Trunk: {opsSettings.sip_configured ? "Configured" : "Simulated"}</div>
                </div>

                <label className="flex items-center gap-2 text-[13px] text-saarthi-textPrimary">
                  <input
                    type="checkbox"
                    checked={opsSettings.auto_reminders_enabled}
                    onChange={(e) =>
                      setOpsSettings({ ...opsSettings, auto_reminders_enabled: e.target.checked })
                    }
                  />
                  <span>Enable automated T-24h WhatsApp reminders</span>
                </label>

                <div>
                  <label className="block text-[12px] text-saarthi-textMuted mb-1">
                    Reception Operations Note
                  </label>
                  <input
                    type="text"
                    value={opsSettings.emergency_banner}
                    onChange={(e) =>
                      setOpsSettings({ ...opsSettings, emergency_banner: e.target.value })
                    }
                    placeholder="Optional notice for staff console..."
                    className="w-full h-[36px] rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder px-3 text-[13px] text-saarthi-textPrimary"
                  />
                </div>

                {settingsMsg && (
                  <div className="text-[12px] text-saarthi-greenText">{settingsMsg}</div>
                )}

                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setSettingsOpen(false)}
                    className="h-[34px] px-4 rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder text-[12.5px] text-saarthi-textPrimary"
                  >
                    Close
                  </button>
                  <button
                    type="button"
                    disabled={savingSettings}
                    onClick={() => void saveSettings()}
                    className="h-[34px] px-4 rounded-[8px] bg-saarthi-red text-white text-[12.5px] font-semibold disabled:opacity-50"
                  >
                    {savingSettings ? "Saving..." : "Save Settings"}
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </main>
  );
}
