import { ConnectionState } from "livekit-client";

export type MicPermissionState =
  | "idle"
  | "requesting"
  | "granted"
  | "muted"
  | "denied"
  | "unavailable"
  | "busy"
  | "insecure"
  | "error";

export type LiveKitUiConnectionState = ConnectionState | "simulated" | "idle";

export interface ClassifiedMediaError {
  status: Exclude<MicPermissionState, "idle" | "requesting" | "granted" | "muted">;
  message: string;
}

export interface SaarthiRoomEvent {
  type: "turn_update" | "escalation" | "human_takeover" | "caller_transcript" | string;
  call_id?: string;
  current_state?: string;
  reply?: string;
  text?: string;
  is_final?: boolean;
  escalated?: boolean;
  agent_muted?: boolean;
  rule_id?: string | null;
  language?: string;
}

export function classifyMediaError(err: unknown): ClassifiedMediaError {
  if (typeof window !== "undefined" && !window.isSecureContext && window.location.hostname !== "localhost" && window.location.hostname !== "127.0.0.1") {
    return {
      status: "insecure",
      message: "Microphone capture requires HTTPS or localhost.",
    };
  }

  const name =
    typeof err === "object" && err !== null && "name" in err
      ? String((err as { name?: unknown }).name ?? "")
      : "";
  const msg =
    err instanceof Error
      ? err.message
      : typeof err === "string"
        ? err
        : "Unable to access microphone";

  if (
    name === "NotAllowedError" ||
    name === "PermissionDeniedError" ||
    /permission/i.test(msg) ||
    /denied/i.test(msg)
  ) {
    return {
      status: "denied",
      message:
        "Microphone permission denied. Allow microphone access in browser settings and click Retry Mic.",
    };
  }
  if (
    name === "NotFoundError" ||
    name === "DevicesNotFoundError" ||
    /not found/i.test(msg) ||
    /no audio/i.test(msg) ||
    /unavailable/i.test(msg)
  ) {
    return {
      status: "unavailable",
      message: "No microphone device found. Connect a microphone or continue using text below.",
    };
  }
  if (name === "NotReadableError" || name === "TrackStartError") {
    return {
      status: "busy",
      message: "Microphone is currently in use by another app or tab.",
    };
  }
  if (name === "SecurityError") {
    return {
      status: "insecure",
      message: "Microphone access blocked by browser security policy (requires HTTPS/localhost).",
    };
  }
  return {
    status: "error",
    message: msg || "Microphone error occurred.",
  };
}

export function mapConnectionStateLabel(state: LiveKitUiConnectionState): string {
  switch (state) {
    case ConnectionState.Connected:
      return "LiveKit WebRTC Connected";
    case ConnectionState.Connecting:
      return "Connecting to LiveKit...";
    case ConnectionState.Reconnecting:
      return "Reconnecting audio...";
    case ConnectionState.SignalReconnecting:
      return "Signal reconnecting...";
    case ConnectionState.Disconnected:
      return "LiveKit Disconnected";
    case "simulated":
      return "Simulated Voice Mode";
    default:
      return "Ready";
  }
}

export function parseSaarthiDataPacket(
  payload: Uint8Array,
  topic?: string,
): SaarthiRoomEvent | null {
  if (topic && topic !== "saarthi.events") {
    return null;
  }
  try {
    const raw = new TextDecoder().decode(payload);
    const parsed = JSON.parse(raw) as unknown;
    if (typeof parsed === "object" && parsed !== null && "type" in parsed) {
      return parsed as SaarthiRoomEvent;
    }
    return null;
  } catch {
    return null;
  }
}
