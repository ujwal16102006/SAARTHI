import { cookies } from "next/headers";
import { StaffSessionInfo } from "@/components/console/StaffNavBar";
import { SupervisorConsole } from "@/components/console/SupervisorConsole";
import { EMPTY_LIVE_CONSOLE_DATA, SAMPLE_CONSOLE_DATA } from "@/data/sampleConsoleData";
import { formatCountStat, formatLatencySeconds, formatOffsetClock } from "@/lib/formatters";
import { enforceStaffRoute } from "@/lib/serverAuth";
import { ConsoleCallItem, ConsoleViewModel } from "@/lib/types";

export const dynamic = "force-dynamic";

async function loadLiveConsoleData(): Promise<{
  view: ConsoleViewModel;
  user: StaffSessionInfo | null;
}> {
  try {
    const cookieStore = await cookies();
    const backendUrl = (process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
    const cookieHeader = cookieStore
      .getAll()
      .map((c) => `${c.name}=${c.value}`)
      .join("; ");
    const reqHeaders: HeadersInit = cookieHeader ? { cookie: cookieHeader } : {};

    const [meRes, metricsRes, callsRes, queueRes] = await Promise.all([
      fetch(`${backendUrl}/api/v1/auth/me`, { cache: "no-store", headers: reqHeaders }),
      fetch(`${backendUrl}/api/v1/calls/metrics`, { cache: "no-store", headers: reqHeaders }),
      fetch(`${backendUrl}/api/v1/calls`, { cache: "no-store", headers: reqHeaders }),
      fetch(`${backendUrl}/api/v1/queue?department=CARDIO`, { cache: "no-store", headers: reqHeaders }),
    ]);

    const user: StaffSessionInfo | null = meRes.ok ? await meRes.json() : null;
    if (!metricsRes.ok || !callsRes.ok) {
      return {
        user,
        view: {
          ...EMPTY_LIVE_CONSOLE_DATA,
          apiError: `Backend telemetry unavailable (metrics HTTP ${metricsRes.status}, calls HTTP ${callsRes.status}). Click Retry to reload.`,
        },
      };
    }

    const metrics = await metricsRes.json();
    const rawCalls = (await callsRes.json()) as Array<{
      id: string;
      caller_phone_masked: string;
      current_state: string;
      state_path: Array<{ state: string }>;
      language: string;
      intent: string | null;
      status: string;
      is_urgent: boolean;
      extracted_data: Record<string, string>;
      started_at: string;
    }>;

    const queueJson = queueRes.ok ? await queueRes.json() : null;

    const calls: ConsoleCallItem[] = await Promise.all(
      rawCalls.map(async (c) => {
        const detailRes = await fetch(`${backendUrl}/api/v1/calls/${c.id}`, {
          cache: "no-store",
          headers: reqHeaders,
        });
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

    return {
      user,
      view: {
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
          : EMPTY_LIVE_CONSOLE_DATA.queue,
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
      },
    };
  } catch {
    return {
      user: null,
      view: {
        ...EMPTY_LIVE_CONSOLE_DATA,
        apiError: "Unable to connect to FastAPI backend API.",
      },
    };
  }
}

export default async function ConsolePage({
  searchParams,
}: {
  searchParams: Promise<{ sample?: string }>;
}) {
  const params = await searchParams;
  const isSample = params?.sample === "1";

  const verifiedUser = await enforceStaffRoute({
    pathname: "/",
    search: isSample ? "?sample=1" : "",
  });

  // SAMPLE mode strictly uses static fixture data in non-production environments
  if (isSample && !verifiedUser) {
    return <SupervisorConsole initialData={SAMPLE_CONSOLE_DATA} />;
  }

  const { view, user } = await loadLiveConsoleData();
  return <SupervisorConsole initialData={view} initialUser={user ?? verifiedUser} />;
}
