"use client";

import { FormEvent, useCallback, useEffect, useState, useRef } from "react";
import { ConnectionState } from "livekit-client";
import { CalendarCheck, CheckCircle2, Loader2, PhoneOff, Radio } from "lucide-react";
import { useLiveKitCall } from "@/lib/useLiveKitCall";

interface CallMessage {
  speaker: "caller" | "saarthi" | "nurse";
  text: string;
  state?: string;
}

interface SlotOption {
  slot_id: string;
  doctor_id: string;
  doctor_name: string;
  department_code: string;
  department_name: string;
  modality: string;
  start_time: string;
  display_time: string;
}

interface BookedAppointmentSummary {
  appointment_id: string;
  patient_name: string;
  department: string;
  doctor: string;
  slot_time: string;
  status: string;
  rescheduled_from_id?: string | null;
}

interface AgentStatusInfo {
  mode: string;
  livekit_configured: boolean;
  worker_online: boolean;
  agent_in_room: boolean;
  participants: string[];
}

export default function PatientCallPage() {
  const [language, setLanguage] = useState<"en" | "hinglish" | "hi" | "te">("hinglish");
  const [callId, setCallId] = useState<string | null>(null);
  const [roomMode, setRoomMode] = useState<string>("idle");
  const [roomName, setRoomName] = useState<string | null>(null);
  const [currentState, setCurrentState] = useState<string>("GREETING");
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<CallMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [agentStatus, setAgentStatus] = useState<AgentStatusInfo | null>(null);

  const [departmentName, setDepartmentName] = useState<string | null>(null);
  const [availableSlots, setAvailableSlots] = useState<SlotOption[]>([]);
  const [pendingSlot, setPendingSlot] = useState<SlotOption | null>(null);
  const [bookedAppt, setBookedAppt] = useState<BookedAppointmentSummary | null>(null);
  const [whatsappStatus, setWhatsappStatus] = useState<string | null>(null);

  const lastTokenRef = useRef<{ callId: string; roomName: string } | null>(null);

  const livekit = useLiveKitCall({
    onRoomEvent: (ev) => {
      if (ev.current_state) {
        setCurrentState(ev.current_state);
      }
      if (ev.type === "caller_transcript" && ev.is_final && ev.text) {
        setMessages((prev) => [...prev, { speaker: "caller", text: String(ev.text) }]);
      } else if (ev.type === "human_takeover" || ev.agent_muted) {
        setCurrentState("HUMAN_TAKEOVER");
        setMessages((prev) => [
          ...prev,
          {
            speaker: "saarthi",
            text: "[AI muted — human triage nurse/supervisor active on room audio]",
            state: "HUMAN_TAKEOVER",
          },
        ]);
      } else if ((ev.type === "turn_update" || ev.type === "escalation") && ev.reply) {
        setMessages((prev) => [
          ...prev,
          { speaker: "saarthi", text: String(ev.reply), state: ev.current_state },
        ]);
      }
    },
    onRequestFreshToken: async () => {
      const ref = lastTokenRef.current;
      if (!ref) return null;
      const tokRes = await fetch("/api/v1/livekit/token", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role: "patient", call_id: ref.callId, room_name: ref.roomName }),
      });
      if (!tokRes.ok) return null;
      const tok = await tokRes.json();
      return {
        mode: tok.mode,
        livekitUrl: tok.livekit_url,
        token: tok.token,
        roomName: tok.room_name,
        enableMic: true,
      };
    },
  });

  const pollAgentStatus = useCallback(async (targetRoom: string | null) => {
    try {
      const qs = targetRoom ? `?room_name=${encodeURIComponent(targetRoom)}` : "";
      const res = await fetch(`/api/v1/livekit/agent-status${qs}`, { cache: "no-store" });
      if (res.ok) {
        setAgentStatus(await res.json());
      }
    } catch {
      // Ignore transient status poll error
    }
  }, []);

  useEffect(() => {
    void pollAgentStatus(roomName);
    const timer = window.setInterval(() => void pollAgentStatus(roomName), 4000);
    return () => window.clearInterval(timer);
  }, [pollAgentStatus, roomName]);

  const applyTurnResponseMeta = useCallback((data: {
    current_state?: string;
    department_name?: string | null;
    available_slots?: SlotOption[];
    pending_slot?: SlotOption | null;
    booked_appointment?: BookedAppointmentSummary | null;
    whatsapp_status?: string | null;
  }) => {
    if (data.current_state) setCurrentState(data.current_state);
    if (data.department_name) setDepartmentName(data.department_name);
    if (Array.isArray(data.available_slots) && data.available_slots.length > 0) {
      setAvailableSlots(data.available_slots);
    }
    if (data.pending_slot !== undefined) {
      setPendingSlot(data.pending_slot);
    }
    if (data.booked_appointment) {
      setBookedAppt(data.booked_appointment);
      setAvailableSlots([]);
      setPendingSlot(null);
    }
    if (data.whatsapp_status) {
      setWhatsappStatus(data.whatsapp_status);
    }
  }, []);

  const startCall = useCallback(async () => {
    setBusy(true);
    setActionError(null);
    setBookedAppt(null);
    setPendingSlot(null);
    setAvailableSlots([]);
    setDepartmentName(null);
    setWhatsappStatus(null);
    try {
      const callRes = await fetch("/api/v1/calls", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ caller_phone: "Unknown", language }),
      });
      if (!callRes.ok) {
        setActionError("Unable to create call session. Verify backend API is running.");
        return;
      }
      const callJson = await callRes.json();
      setCallId(callJson.id);
      setCurrentState(callJson.current_state);

      const tokRes = await fetch("/api/v1/livekit/token", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role: "patient", call_id: callJson.id }),
      });
      if (!tokRes.ok) {
        setActionError("Unable to obtain room token.");
        return;
      }
      const tokJson = await tokRes.json();
      setRoomMode(tokJson.mode);
      setRoomName(tokJson.room_name);
      lastTokenRef.current = { callId: callJson.id, roomName: tokJson.room_name };

      await livekit.connect({
        mode: tokJson.mode,
        livekitUrl: tokJson.livekit_url,
        token: tokJson.token,
        roomName: tokJson.room_name,
        enableMic: true,
      });

      const statusRes = await fetch(
        `/api/v1/livekit/agent-status?room_name=${encodeURIComponent(tokJson.room_name)}`,
        { cache: "no-store" },
      );
      const stJson: AgentStatusInfo | null = statusRes.ok ? await statusRes.json() : null;
      if (stJson) setAgentStatus(stJson);

      if (tokJson.mode !== "livekit") {
        const greetings: Record<string, string> = {
          en: "Namaste! Welcome to Demo Multi-Specialty Hospital. How may I help you today?",
          hinglish:
            "Namaste! Demo Multi-Specialty Hospital mein aapka swagat hai. Aaj main aapki kya madad kar sakti hoon?",
          hi: "नमस्ते! डेमो मल्टी-स्पेशलिटी हॉस्पिटल में आपका स्वागत है। आज मैं आपकी क्या सहायता कर सकती हूँ?",
          te: "నమస్కారం! డెమో మల్టీ-స్పెషాలిటీ హాస్పిటల్‌కు స్వాగతం. ఈరోజు నేను మీకు ఎలా సహాయం చేయగలను?",
        };
        setMessages([{ speaker: "saarthi", text: greetings[language], state: "GREETING" }]);
      } else if (stJson?.worker_online) {
        setMessages([
          {
            speaker: "saarthi",
            text: "Connected to LiveKit WebRTC room. Speak into your microphone or type below.",
            state: "GREETING",
          },
        ]);
      } else {
        setMessages([
          {
            speaker: "saarthi",
            text: "WebRTC room ready, but live voice worker is currently offline. Use the message box below for full appointment, triage & RAG interaction.",
            state: "GREETING",
          },
        ]);
      }
    } finally {
      setBusy(false);
    }
  }, [language, livekit]);

  async function endCall() {
    setBusy(true);
    try {
      if (callId) {
        await fetch(`/api/v1/calls/${callId}/end`, { method: "POST" }).catch(() => {});
      }
      await livekit.disconnect();
      setCallId(null);
      setRoomMode("idle");
      setRoomName(null);
      setMessages([]);
      setCurrentState("GREETING");
      setAvailableSlots([]);
      setPendingSlot(null);
      setBookedAppt(null);
      setActionError(null);
    } finally {
      setBusy(false);
    }
  }

  async function sendUtterance(e: FormEvent) {
    e.preventDefault();
    if (!callId || !input.trim() || busy) return;
    const text = input.trim();
    setInput("");
    setActionError(null);
    setMessages((prev) => [...prev, { speaker: "caller", text }]);
    setBusy(true);
    try {
      const res = await fetch("/api/v1/agent/turn", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          call_id: callId,
          utterance: text,
          language,
          latency_mode: roomMode === "livekit" ? "audio" : "text",
        }),
      });
      if (!res.ok) {
        setActionError("Turn processing failed. Please try again.");
        return;
      }
      const data = await res.json();
      applyTurnResponseMeta(data);
      if (data.reply) {
        setMessages((prev) => [
          ...prev,
          { speaker: "saarthi", text: data.reply, state: data.current_state },
        ]);
      } else if (data.agent_muted) {
        setMessages((prev) => [
          ...prev,
          {
            speaker: "saarthi",
            text: "[AI muted — human triage nurse/supervisor active]",
            state: data.current_state,
          },
        ]);
      }
    } catch {
      setActionError("Network error communicating with Saarthi API.");
    } finally {
      setBusy(false);
    }
  }

  async function selectSlotOption(slot: SlotOption) {
    if (!callId || busy) return;
    setBusy(true);
    setActionError(null);
    try {
      const res = await fetch("/api/v1/agent/select-slot", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ call_id: callId, slot_id: slot.slot_id }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setActionError(typeof data?.detail === "string" ? data.detail : "Slot could not be selected.");
        return;
      }
      applyTurnResponseMeta(data);
      if (data.reply) {
        setMessages((prev) => [...prev, { speaker: "saarthi", text: data.reply, state: data.current_state }]);
      }
    } finally {
      setBusy(false);
    }
  }

  async function confirmPendingSlot() {
    if (!callId || !pendingSlot || busy) return;
    setBusy(true);
    setActionError(null);
    try {
      const res = await fetch("/api/v1/agent/confirm-pending", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ call_id: callId, slot_id: pendingSlot.slot_id }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setActionError(
          typeof data?.detail === "string"
            ? data.detail
            : "Booking failed — refreshing available slots.",
        );
        const sRes = await fetch(
          `/api/v1/slots?department=${encodeURIComponent(pendingSlot.department_code)}&only_available=true`,
          { cache: "no-store" },
        );
        if (sRes.ok) {
          const fresh = (await sRes.json()) as Array<{
            id: string;
            doctor_id: string;
            doctor_name: string;
            department_code: string;
            modality: string;
            start_time: string;
          }>;
          setAvailableSlots(
            fresh.slice(0, 6).map((s) => ({
              slot_id: s.id,
              doctor_id: s.doctor_id,
              doctor_name: s.doctor_name,
              department_code: s.department_code,
              department_name: pendingSlot.department_name,
              modality: s.modality,
              start_time: s.start_time,
              display_time: new Date(s.start_time).toISOString().replace("T", " ").slice(0, 16) + " UTC",
            })),
          );
          setPendingSlot(null);
        }
        return;
      }
      applyTurnResponseMeta(data);
      if (data.reply) {
        setMessages((prev) => [...prev, { speaker: "saarthi", text: data.reply, state: data.current_state }]);
      }
    } finally {
      setBusy(false);
    }
  }

  async function cancelPendingSelection() {
    if (!callId || busy) return;
    setBusy(true);
    try {
      const res = await fetch("/api/v1/agent/cancel-pending", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ call_id: callId }),
      });
      if (res.ok) {
        const data = await res.json();
        setPendingSlot(null);
        setCurrentState(data.current_state);
        setMessages((prev) => [...prev, { speaker: "saarthi", text: data.reply, state: data.current_state }]);
      }
    } finally {
      setBusy(false);
    }
  }

  const isLiveKitRoom = roomMode === "livekit";
  const agentRemotePresent = livekit.remoteParticipants.some(
    (p) => p.startsWith("agent-") || p.includes("saarthi-agent"),
  );
  const agentConnected = Boolean(isLiveKitRoom && (agentRemotePresent || agentStatus?.agent_in_room));

  const micBadge =
    livekit.micStatus === "granted"
      ? "Mic Live"
      : livekit.micStatus === "muted"
        ? "Mic Muted"
        : livekit.micStatus === "requesting"
          ? "Requesting Mic..."
          : livekit.micStatus === "denied"
            ? "Mic Permission Denied"
            : livekit.micStatus === "unavailable"
              ? "No Mic Found"
              : livekit.micStatus === "error" || livekit.micStatus === "busy" || livekit.micStatus === "insecure"
                ? "Mic Unavailable"
                : "Mic Idle";

  return (
    <main className="min-h-screen bg-saarthi-page flex items-center justify-center p-4">
      <div ref={livekit.audioContainerRef} className="hidden" aria-hidden="true" />

      <div className="w-full max-w-[780px] bg-saarthi-panel border border-saarthi-border rounded-[12px] p-6 flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-[22px] font-bold text-saarthi-textPrimary m-0">
              Saarthi<span className="text-saarthi-red">.</span> Patient Call
            </h1>
            <p className="text-[12.5px] text-saarthi-textMuted m-0">
              Demo Multi-Specialty Hospital · Voice & Interactive Desk Interface
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="px-2.5 py-1 rounded-[6px] text-[11px] bg-saarthi-card border border-saarthi-cardBorder text-saarthi-chipNeutralText">
              {isLiveKitRoom
                ? `${livekit.connectionLabel}: ${roomName}`
                : roomMode === "simulated"
                  ? "Simulated Voice Mode (LiveKit keys unconfigured)"
                  : agentStatus?.livekit_configured
                    ? agentStatus.worker_online
                      ? "Ready · Voice Worker Online"
                      : "Ready · Voice Worker Offline (Text Mode Ready)"
                    : "Ready · Simulated Mode"}
            </span>
          </div>
        </div>

        {!callId ? (
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3 pt-2">
            <select
              aria-label="Language"
              value={language}
              onChange={(e) => setLanguage(e.target.value as "en" | "hinglish" | "hi" | "te")}
              className="h-[40px] rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder px-3 text-[13px] text-saarthi-textPrimary"
            >
              <option value="hinglish">Hinglish (Hindi-English)</option>
              <option value="te">Telugu</option>
              <option value="hi">Hindi</option>
              <option value="en">English</option>
            </select>
            <button
              type="button"
              disabled={busy}
              onClick={() => void startCall()}
              className="h-[40px] px-5 rounded-[8px] bg-saarthi-red hover:bg-saarthi-redHover disabled:opacity-50 text-white text-[13px] font-semibold"
            >
              {busy ? "Starting Call..." : "Start Call"}
            </button>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-saarthi-textMuted">
              <div className="flex flex-wrap items-center gap-2">
                <span>Call ID: {callId.slice(0, 8)}</span>
                <span className="px-2 py-0.5 rounded bg-saarthi-card border border-saarthi-cardBorder text-saarthi-textPrimary">
                  State: {currentState}
                </span>
                {isLiveKitRoom && (
                  <span
                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border ${
                      agentConnected
                        ? "bg-saarthi-greenBg text-saarthi-greenText border-saarthi-greenText/40"
                        : "bg-saarthi-amberBg text-saarthi-amberText border-saarthi-amberText/40"
                    }`}
                  >
                    <Radio className="w-3 h-3" />
                    <span>
                      {agentConnected
                        ? "AI Agent Connected"
                        : agentStatus?.worker_online
                          ? "AI Agent Joining..."
                          : "AI Agent Disconnected (Use Text)"}
                    </span>
                  </span>
                )}
                {livekit.aiMuted && (
                  <span className="px-2 py-0.5 rounded bg-saarthi-alertBg text-saarthi-alertTitle border border-saarthi-red">
                    AI Muted (Human Active)
                  </span>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {isLiveKitRoom && (
                  <>
                    <span className="px-2 py-0.5 rounded bg-saarthi-card border border-saarthi-cardBorder text-saarthi-textPrimary">
                      {micBadge}
                    </span>
                    <span className="px-2 py-0.5 rounded bg-saarthi-card border border-saarthi-cardBorder">
                      Audio In: {livekit.remoteAudioCount}
                    </span>
                  </>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void endCall()}
                  className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded border border-saarthi-red text-saarthi-alertTitle hover:bg-saarthi-alertBg"
                >
                  <PhoneOff className="w-3 h-3" />
                  <span>End Call</span>
                </button>
              </div>
            </div>

            {isLiveKitRoom && (
              <div className="flex flex-wrap items-center gap-2 bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-2.5 text-[12px]">
                {(livekit.micStatus === "granted" || livekit.micStatus === "muted") && (
                  <button
                    type="button"
                    onClick={() => void livekit.toggleMicMute()}
                    className="h-[30px] px-3 rounded-[6px] bg-saarthi-panel border border-saarthi-border text-saarthi-textPrimary"
                  >
                    {livekit.micStatus === "muted" ? "Unmute Mic" : "Mute Mic"}
                  </button>
                )}

                {(livekit.micStatus === "denied" ||
                  livekit.micStatus === "unavailable" ||
                  livekit.micStatus === "busy" ||
                  livekit.micStatus === "insecure" ||
                  livekit.micStatus === "error") && (
                  <button
                    type="button"
                    onClick={() => void livekit.enableMicrophone()}
                    className="h-[30px] px-3 rounded-[6px] bg-saarthi-red text-white font-semibold"
                  >
                    Retry Mic
                  </button>
                )}

                {livekit.audioPlaybackBlocked && (
                  <button
                    type="button"
                    onClick={() => void livekit.enablePlaybackAudio()}
                    className="h-[30px] px-3 rounded-[6px] bg-saarthi-red text-white font-semibold"
                  >
                    Enable Speaker Audio
                  </button>
                )}

                {(livekit.connectionState === ConnectionState.Disconnected ||
                  livekit.connectionState === ConnectionState.Reconnecting ||
                  livekit.connectionError) && (
                  <button
                    type="button"
                    onClick={() => void livekit.reconnect()}
                    className="h-[30px] px-3 rounded-[6px] bg-saarthi-panel border border-saarthi-border text-saarthi-textPrimary"
                  >
                    Reconnect
                  </button>
                )}

                {livekit.audioInputDevices.length > 1 && (
                  <select
                    aria-label="Microphone device"
                    value={livekit.selectedDeviceId}
                    onChange={(e) => void livekit.switchMicrophoneDevice(e.target.value)}
                    className="h-[30px] rounded-[6px] bg-saarthi-panel border border-saarthi-border px-2 text-saarthi-textPrimary"
                  >
                    {livekit.audioInputDevices.map((d) => (
                      <option key={d.deviceId} value={d.deviceId}>
                        {d.label || `Mic ${d.deviceId.slice(0, 6)}`}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            )}

            {(livekit.micError || livekit.connectionError || livekit.silenceDetected || actionError) && (
              <div role="alert" className="bg-saarthi-alertBg border border-saarthi-red rounded-[8px] px-3 py-2 text-[12px] text-saarthi-alertBody">
                {actionError ||
                  livekit.micError ||
                  livekit.connectionError ||
                  "Microphone input appears silent — verify your input device or unmute hardware mic."}
              </div>
            )}

            {/* Interactive Slot Picker & Booking Confirmation Card */}
            {!bookedAppt && (availableSlots.length > 0 || pendingSlot) && currentState !== "ESCALATE" && currentState !== "HUMAN_TAKEOVER" && (
              <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[10px] p-3.5 space-y-2.5">
                <div className="flex items-center justify-between text-[12px] font-semibold text-saarthi-textPrimary">
                  <span className="inline-flex items-center gap-1.5">
                    <CalendarCheck className="w-4 h-4 text-saarthi-red" />
                    <span>{departmentName || "Appointment"} Slots</span>
                  </span>
                  <span className="text-[11px] font-normal text-saarthi-textMuted">
                    Select a slot below or respond by voice/text
                  </span>
                </div>

                {availableSlots.length > 0 && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {availableSlots.map((s) => {
                      const isSel = pendingSlot?.slot_id === s.slot_id;
                      return (
                        <button
                          key={s.slot_id}
                          type="button"
                          disabled={busy}
                          onClick={() => void selectSlotOption(s)}
                          className={`text-left rounded-[7px] border p-2 text-[11.5px] transition-colors ${
                            isSel
                              ? "bg-saarthi-urgentCard border-saarthi-red"
                              : "bg-saarthi-panel border-saarthi-border hover:border-[#42424E]"
                          }`}
                        >
                          <div className="font-semibold text-saarthi-textPrimary">
                            {s.doctor_name} · {s.modality}
                          </div>
                          <div className="text-saarthi-textMuted">{s.display_time}</div>
                        </button>
                      );
                    })}
                  </div>
                )}

                {pendingSlot && (
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-saarthi-border text-[12px]">
                    <span className="text-saarthi-textPrimary">
                      Selected: <strong>{pendingSlot.doctor_name}</strong> ({pendingSlot.display_time})
                    </span>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void cancelPendingSelection()}
                        className="h-[30px] px-3 rounded-[6px] bg-saarthi-panel border border-saarthi-border text-saarthi-textMuted"
                      >
                        Cancel booking
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void confirmPendingSlot()}
                        className="h-[30px] px-3 rounded-[6px] bg-saarthi-red text-white font-semibold disabled:opacity-50"
                      >
                        {busy ? "Booking..." : "Confirm booking"}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {bookedAppt && (
              <div className="rounded-[10px] bg-saarthi-greenBg border border-saarthi-greenText/50 p-3.5 text-[12.5px] text-saarthi-greenText flex items-start gap-2">
                <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />
                <div>
                  <div className="font-semibold">
                    Appointment booked successfully (ID: {bookedAppt.appointment_id.slice(0, 8)})
                  </div>
                  <div>
                    {bookedAppt.department} with {bookedAppt.doctor} · {bookedAppt.slot_time}
                    {whatsappStatus ? ` · WhatsApp: ${whatsappStatus}` : ""}
                  </div>
                </div>
              </div>
            )}

            <div className="h-[320px] overflow-y-auto bg-saarthi-page border border-saarthi-border rounded-[10px] p-4 flex flex-col gap-3">
              {messages.map((m, idx) => (
                <div
                  key={idx}
                  className={
                    m.speaker === "caller"
                      ? "self-end max-w-[78%] bg-saarthi-bubbleCaller rounded-[10px] px-3.5 py-2.5 text-[13px]"
                      : "self-start max-w-[82%] bg-saarthi-bubbleAgent border border-saarthi-bubbleAgentBorder rounded-[10px] px-3.5 py-2.5 text-[13px]"
                  }
                >
                  <div className="text-[10.5px] text-saarthi-textMuted mb-0.5">
                    {m.speaker === "caller" ? "You" : m.speaker === "nurse" ? "Nurse" : "Saarthi"}
                  </div>
                  <div>{m.text}</div>
                </div>
              ))}
              {busy && (
                <div className="self-start inline-flex items-center gap-1.5 text-[12px] text-saarthi-textMuted">
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  <span>Saarthi is processing...</span>
                </div>
              )}
            </div>

            <form onSubmit={(e) => void sendUtterance(e)} className="flex gap-2">
              <input
                type="text"
                placeholder="Speak or type your message (e.g. knee pain ortho, MRI reschedule, or urgent symptoms)..."
                value={input}
                onChange={(e) => setInput(e.target.value)}
                className="flex-1 h-[40px] rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder px-3 text-[13px] text-saarthi-textPrimary focus:outline-none focus:border-saarthi-red"
              />
              <button
                type="submit"
                disabled={busy}
                className="h-[40px] px-4 rounded-[8px] bg-saarthi-red hover:bg-saarthi-redHover disabled:opacity-50 text-white text-[13px] font-semibold"
              >
                {busy ? "Sending..." : "Send"}
              </button>
            </form>
          </>
        )}
      </div>
    </main>
  );
}
