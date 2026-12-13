"use client";

import { useCallback, useEffect, useState } from "react";
import { ConnectionState } from "livekit-client";
import { CheckCircle2, RefreshCw, ShieldAlert } from "lucide-react";
import { StaffNavBar, StaffSessionInfo } from "@/components/console/StaffNavBar";
import { useLiveKitCall } from "@/lib/useLiveKitCall";

interface ActiveEscalation {
  id: string;
  call_id: string;
  rule_id: string | null;
  matched_symptoms: string;
  trigger_type: string;
  llm_risk_label: string;
  llm_risk_score: number;
  action_taken: string;
  assigned_nurse_name: string;
  assigned_nurse_ext: string;
  handoff_summary: string;
  summary_sent_at: string;
  status: string;
  caller_phone_masked?: string;
  language?: string;
  patient_context?: string;
}

export function NurseHandoffView({ initialUser }: { initialUser?: StaffSessionInfo | null } = {}) {
  const [escalations, setEscalations] = useState<ActiveEscalation[]>([]);
  const [joinedInfo, setJoinedInfo] = useState<Record<string, string>>({});
  const [activeCallId, setActiveCallId] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [actionBusyId, setActionBusyId] = useState<string | null>(null);
  const [confirmResolveId, setConfirmResolveId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const livekit = useLiveKitCall();

  const loadEscalations = useCallback(async (showSpinner = false) => {
    if (showSpinner) setRefreshing(true);
    try {
      const res = await fetch("/api/v1/escalate/active", { cache: "no-store" });
      if (res.ok) {
        const list = (await res.json()) as ActiveEscalation[];
        const enriched = await Promise.all(
          list.map(async (item) => {
            try {
              const callRes = await fetch(`/api/v1/calls/${item.call_id}`, { cache: "no-store" });
              if (callRes.ok) {
                const detail = await callRes.json();
                return {
                  ...item,
                  caller_phone_masked: detail.caller_phone_masked,
                  language: detail.language,
                  patient_context: detail.extracted_data?.Patient || detail.extracted_data?.Department || undefined,
                };
              }
            } catch {
              // Ignore call detail fetch failure
            }
            return item;
          }),
        );
        setEscalations(enriched);
      }
    } catch {
      setErrorMsg("Unable to refresh active escalations.");
    } finally {
      if (showSpinner) setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadEscalations();
    const timer = window.setInterval(() => void loadEscalations(), 3000);
    return () => window.clearInterval(timer);
  }, [loadEscalations]);

  async function joinCall(esc: ActiveEscalation) {
    setActionBusyId(esc.id);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const [takeRes, tokRes] = await Promise.all([
        fetch(`/api/v1/livekit/calls/${esc.call_id}/takeover`, { method: "POST" }),
        fetch("/api/v1/livekit/token", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ role: "nurse", call_id: esc.call_id }),
        }),
      ]);
      if (!takeRes.ok || !tokRes.ok) {
        const err = await takeRes.json().catch(() => ({}));
        setErrorMsg(
          typeof err?.detail === "string"
            ? err.detail
            : "Takeover failed — check nurse authentication/permissions.",
        );
        return;
      }

      const tok = await tokRes.json();
      setActiveCallId(esc.call_id);
      await livekit.connect({
        mode: tok.mode,
        livekitUrl: tok.livekit_url,
        token: tok.token,
        roomName: tok.room_name,
        enableMic: tok.mode === "livekit",
      });
      if (tok.mode === "livekit") {
        await livekit.sendTakeoverMuteSignal(esc.call_id);
      }
      setJoinedInfo((prev) => ({
        ...prev,
        [esc.id]:
          tok.mode === "livekit"
            ? `Joined LiveKit room ${tok.room_name} (AI muted)`
            : `Joined simulated room ${tok.room_name} (AI muted)`,
      }));
      setSuccessMsg("Triage takeover active — Saarthi AI voice is muted.");
      await loadEscalations();
    } catch {
      setErrorMsg("Network error while connecting nurse takeover.");
    } finally {
      setActionBusyId(null);
    }
  }

  async function resolveEscalation(esc: ActiveEscalation) {
    setActionBusyId(esc.id);
    setErrorMsg(null);
    try {
      const res = await fetch(`/api/v1/escalate/${esc.id}/resolve`, { method: "POST" });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setErrorMsg(typeof err?.detail === "string" ? err.detail : "Unable to resolve escalation.");
        return;
      }
      if (activeCallId === esc.call_id) {
        await livekit.disconnect();
        setActiveCallId(null);
      }
      setConfirmResolveId(null);
      setSuccessMsg("Escalation marked resolved and call log finalized.");
      await loadEscalations();
    } finally {
      setActionBusyId(null);
    }
  }

  async function leaveVoiceRoom() {
    await livekit.disconnect();
    setActiveCallId(null);
  }

  return (
    <main className="min-h-screen bg-saarthi-page p-4 md:p-6">
      <div ref={livekit.audioContainerRef} className="hidden" aria-hidden="true" />

      <div className="max-w-[1040px] mx-auto space-y-5">
        <StaffNavBar initialUser={initialUser} />

        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-[24px] font-bold text-saarthi-textPrimary m-0">
              Saarthi<span className="text-saarthi-red">.</span> Triage Nurse Handoff
            </h1>
            <p className="text-[13px] text-saarthi-textMuted m-0">
              Incoming Red-Flag & Distress Escalations · Demo Multi-Specialty Hospital
            </p>
          </div>
          <button
            type="button"
            disabled={refreshing}
            onClick={() => void loadEscalations(true)}
            className="inline-flex items-center gap-1.5 h-[36px] px-4 rounded-[8px] bg-saarthi-panel border border-saarthi-border text-[12.5px] text-saarthi-textPrimary hover:border-[#42424E] disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`} />
            <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
          </button>
        </header>

        {errorMsg && (
          <div role="alert" className="rounded-[8px] bg-saarthi-alertBg border border-saarthi-red px-4 py-2.5 text-[12.5px] text-saarthi-alertTitle">
            {errorMsg}
          </div>
        )}

        {successMsg && (
          <div className="rounded-[8px] bg-saarthi-greenBg border border-saarthi-greenText/40 px-4 py-2.5 text-[12.5px] text-saarthi-greenText flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{successMsg}</span>
          </div>
        )}

        {activeCallId && livekit.connectionState !== "idle" && (
          <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[10px] p-3.5 flex flex-wrap items-center gap-3 text-[12px] text-saarthi-textPrimary">
            <span className="font-semibold">{livekit.connectionLabel}</span>
            <span className="text-saarthi-textMuted">
              Audio tracks: {livekit.remoteAudioCount} · Mic: {livekit.micStatus}
            </span>
            {(livekit.micStatus === "granted" || livekit.micStatus === "muted") && (
              <button
                type="button"
                onClick={() => void livekit.toggleMicMute()}
                className="px-2.5 py-1 rounded bg-saarthi-panel border border-saarthi-border"
              >
                {livekit.micStatus === "muted" ? "Unmute Nurse Mic" : "Mute Nurse Mic"}
              </button>
            )}
            {(livekit.micStatus === "denied" || livekit.micStatus === "error" || livekit.micStatus === "unavailable") && (
              <button
                type="button"
                onClick={() => void livekit.enableMicrophone()}
                className="px-2.5 py-1 rounded bg-saarthi-red text-white font-semibold"
              >
                Retry Mic
              </button>
            )}
            {livekit.audioPlaybackBlocked && (
              <button
                type="button"
                onClick={() => void livekit.enablePlaybackAudio()}
                className="px-2.5 py-1 rounded bg-saarthi-red text-white font-semibold"
              >
                Enable Speaker Audio
              </button>
            )}
            {livekit.connectionState === ConnectionState.Disconnected && (
              <button
                type="button"
                onClick={() => void livekit.reconnect()}
                className="px-2.5 py-1 rounded bg-saarthi-panel border border-saarthi-border"
              >
                Reconnect
              </button>
            )}
            <button
              type="button"
              onClick={() => void leaveVoiceRoom()}
              className="ml-auto px-2.5 py-1 rounded border border-saarthi-red text-saarthi-alertTitle"
            >
              Leave Audio
            </button>
            {(livekit.micError || livekit.connectionError) && (
              <div className="w-full text-saarthi-alertTitle">
                {livekit.micError || livekit.connectionError}
              </div>
            )}
          </div>
        )}

        {escalations.length === 0 ? (
          <div className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-6 text-[13px] text-saarthi-textMuted">
            No active escalations right now.
          </div>
        ) : (
          <div className="space-y-4">
            {escalations.map((esc) => {
              const busyThis = actionBusyId === esc.id;
              return (
                <div
                  key={esc.id}
                  className="bg-saarthi-alertBg border border-saarthi-red rounded-[12px] p-5 flex flex-col gap-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-[14px] font-semibold text-saarthi-alertTitle">
                      <ShieldAlert className="w-4 h-4 shrink-0" />
                      <span>
                        {esc.rule_id ? `Red flag ${esc.rule_id}` : "Clinical Escalation"} ·{" "}
                        {esc.matched_symptoms || "Urgent triage"}
                      </span>
                    </div>
                    <span className="px-2.5 py-1 rounded-[6px] text-[11px] font-semibold bg-saarthi-red text-white">
                      {esc.llm_risk_label} {esc.llm_risk_score.toFixed(2)} · {esc.status}
                    </span>
                  </div>

                  <div className="text-[12.5px] text-saarthi-alertBody space-y-1">
                    <div>
                      Assigned: {esc.assigned_nurse_name} (Ext {esc.assigned_nurse_ext}) · {esc.trigger_type}
                    </div>
                    {(esc.caller_phone_masked || esc.patient_context) && (
                      <div>
                        Caller: {esc.caller_phone_masked || "—"}
                        {esc.language ? ` · Language: ${esc.language}` : ""}
                        {esc.patient_context ? ` · ${esc.patient_context}` : ""}
                      </div>
                    )}
                    <div>Summary: {esc.handoff_summary}</div>
                  </div>

                  {confirmResolveId === esc.id && (
                    <div className="rounded-[8px] bg-saarthi-panel border border-saarthi-border p-3 text-[12px] flex flex-wrap items-center justify-between gap-2">
                      <span className="text-saarthi-textPrimary">
                        Confirm clinical handoff complete and resolve this escalation?
                      </span>
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={busyThis}
                          onClick={() => void resolveEscalation(esc)}
                          className="px-3 h-[30px] rounded bg-saarthi-red text-white font-semibold"
                        >
                          {busyThis ? "Resolving..." : "Confirm Resolve"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmResolveId(null)}
                          className="px-3 h-[30px] rounded bg-saarthi-card border border-saarthi-cardBorder"
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-3 pt-1">
                    <button
                      type="button"
                      disabled={busyThis}
                      onClick={() => void joinCall(esc)}
                      className="h-[36px] px-4 rounded-[8px] bg-saarthi-red hover:bg-saarthi-redHover disabled:opacity-50 text-white text-[13px] font-semibold"
                    >
                      {busyThis ? "Connecting..." : "Join call"}
                    </button>
                    <button
                      type="button"
                      disabled={busyThis}
                      onClick={() => setConfirmResolveId(esc.id)}
                      className="h-[36px] px-4 rounded-[8px] bg-saarthi-panel border border-saarthi-border text-[13px] text-saarthi-textPrimary hover:border-saarthi-greenText/60 disabled:opacity-50"
                    >
                      Resolve Escalation
                    </button>
                    {joinedInfo[esc.id] && (
                      <span className="text-[12px] text-saarthi-greenText">{joinedInfo[esc.id]}</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </main>
  );
}
