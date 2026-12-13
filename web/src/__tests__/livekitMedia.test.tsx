import { act, cleanup, renderHook } from "@testing-library/react";
import { ConnectionState, RoomEvent, Track } from "livekit-client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  classifyMediaError,
  mapConnectionStateLabel,
  parseSaarthiDataPacket,
} from "@/lib/livekitMedia";

const mockRoomControl = vi.hoisted(() => ({
  shouldFailMicWith: null as Error | null,
  handlers: new Map<string, Array<(...args: unknown[]) => void>>(),
  micCalls: [] as boolean[],
  publishedData: [] as Array<{ payload: string; topic?: string }>,
  connectCalls: [] as Array<{ url: string; token: string }>,
  disconnectCount: 0,
  startAudioCount: 0,
}));

vi.mock("livekit-client", async () => {
  const actual = await vi.importActual<typeof import("livekit-client")>("livekit-client");

  class MockRoom {
    state = actual.ConnectionState.Disconnected;
    remoteParticipants = new Map();
    canPlaybackAudio = true;
    localParticipant = {
      isMicrophoneEnabled: false,
      setMicrophoneEnabled: vi.fn(async (enabled: boolean) => {
        mockRoomControl.micCalls.push(enabled);
        if (enabled && mockRoomControl.shouldFailMicWith) {
          throw mockRoomControl.shouldFailMicWith;
        }
        this.localParticipant.isMicrophoneEnabled = enabled;
        return enabled ? { trackSid: "local-mic-1" } : undefined;
      }),
      publishData: vi.fn(async (bytes: Uint8Array, opts?: { topic?: string }) => {
        mockRoomControl.publishedData.push({
          payload: new TextDecoder().decode(bytes),
          topic: opts?.topic,
        });
      }),
    };

    static getLocalDevices = vi.fn(async () => []);

    on(event: string, fn: (...args: unknown[]) => void) {
      const list = mockRoomControl.handlers.get(event) ?? [];
      list.push(fn);
      mockRoomControl.handlers.set(event, list);
      return this;
    }

    registerTextStreamHandler = vi.fn();

    getActiveDevice = vi.fn(() => "default-mic");

    switchActiveDevice = vi.fn(async () => true);

    connect = vi.fn(async (url: string, token: string) => {
      mockRoomControl.connectCalls.push({ url, token });
      this.state = actual.ConnectionState.Connected;
    });

    startAudio = vi.fn(async () => {
      mockRoomControl.startAudioCount += 1;
    });

    disconnect = vi.fn(async () => {
      mockRoomControl.disconnectCount += 1;
      this.state = actual.ConnectionState.Disconnected;
    });
  }

  return {
    ...actual,
    Room: MockRoom,
  };
});

import { useLiveKitCall } from "@/lib/useLiveKitCall";

function emitMockRoomEvent(event: string, ...args: unknown[]) {
  const listeners = mockRoomControl.handlers.get(event) ?? [];
  for (const fn of listeners) {
    fn(...args);
  }
}

beforeEach(() => {
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: {
      getUserMedia: vi.fn(),
      enumerateDevices: vi.fn(async () => []),
    },
  });
});

afterEach(() => {
  cleanup();
  mockRoomControl.shouldFailMicWith = null;
  mockRoomControl.handlers.clear();
  mockRoomControl.micCalls = [];
  mockRoomControl.publishedData = [];
  mockRoomControl.connectCalls = [];
  mockRoomControl.disconnectCount = 0;
  mockRoomControl.startAudioCount = 0;
});

describe("livekitMedia helpers", () => {
  it("classifies microphone permission, hardware, busy, and security errors", () => {
    expect(classifyMediaError(Object.assign(new Error("denied"), { name: "NotAllowedError" })).status).toBe(
      "denied",
    );
    expect(classifyMediaError(Object.assign(new Error("missing"), { name: "NotFoundError" })).status).toBe(
      "unavailable",
    );
    expect(classifyMediaError(Object.assign(new Error("busy"), { name: "NotReadableError" })).status).toBe(
      "busy",
    );
    expect(classifyMediaError(Object.assign(new Error("blocked"), { name: "SecurityError" })).status).toBe(
      "insecure",
    );
  });

  it("maps LiveKit connection states cleanly", () => {
    expect(mapConnectionStateLabel(ConnectionState.Connected)).toBe("LiveKit WebRTC Connected");
    expect(mapConnectionStateLabel(ConnectionState.Reconnecting)).toBe("Reconnecting audio...");
    expect(mapConnectionStateLabel("simulated")).toBe("Simulated Voice Mode");
  });

  it("parses saarthi.events data packets safely", () => {
    const valid = new TextEncoder().encode(
      JSON.stringify({ type: "human_takeover", call_id: "c1", agent_muted: true }),
    );
    expect(parseSaarthiDataPacket(valid, "saarthi.events")?.agent_muted).toBe(true);
    expect(parseSaarthiDataPacket(valid, "other-topic")).toBeNull();
    expect(parseSaarthiDataPacket(new TextEncoder().encode("not-json"), "saarthi.events")).toBeNull();
  });
});

describe("useLiveKitCall hook", () => {
  it("connects WebRTC room, publishes microphone, subscribes audio tracks, handles reconnect & takeover mute", async () => {
    const events: Array<{ type: string }> = [];
    const container = document.createElement("div");

    const { result } = renderHook(() =>
      useLiveKitCall({
        onRoomEvent: (ev) => events.push(ev),
      }),
    );

    result.current.audioContainerRef.current = container;

    await act(async () => {
      const res = await result.current.connect({
        mode: "livekit",
        livekitUrl: "wss://demo.livekit.cloud",
        token: "jwt-token-1",
        roomName: "saarthi-call-1",
        enableMic: true,
      });
      expect(res.connected).toBe(true);
      expect(res.micEnabled).toBe(true);
    });

    expect(mockRoomControl.connectCalls).toEqual([
      { url: "wss://demo.livekit.cloud", token: "jwt-token-1" },
    ]);
    expect(mockRoomControl.startAudioCount).toBe(1);
    expect(result.current.connectionState).toBe(ConnectionState.Connected);
    expect(result.current.micStatus).toBe("granted");

    // Simulate remote Saarthi/Nurse audio track attach & unsubscribe cleanup
    const fakeAudioEl = document.createElement("audio");
    const fakeRemoteTrack = {
      kind: Track.Kind.Audio,
      sid: "TR_AUD_1",
      attach: vi.fn(() => fakeAudioEl),
      detach: vi.fn(() => [fakeAudioEl]),
    };

    act(() => {
      emitMockRoomEvent(RoomEvent.TrackSubscribed, fakeRemoteTrack);
    });
    expect(result.current.remoteAudioCount).toBe(1);
    expect(container.querySelectorAll("audio")).toHaveLength(1);

    // Simulate Reconnecting -> Reconnected lifecycle
    act(() => {
      emitMockRoomEvent(RoomEvent.Reconnecting);
    });
    expect(result.current.connectionState).toBe(ConnectionState.Reconnecting);
    expect(result.current.connectionLabel).toBe("Reconnecting audio...");

    act(() => {
      emitMockRoomEvent(RoomEvent.Reconnected);
    });
    expect(result.current.connectionState).toBe(ConnectionState.Connected);
    expect(result.current.connectionError).toBeNull();

    // Simulate Nurse/Supervisor human takeover AI mute packet over LiveKit data channel
    act(() => {
      emitMockRoomEvent(
        RoomEvent.DataReceived,
        new TextEncoder().encode(
          JSON.stringify({ type: "human_takeover", call_id: "c1", agent_muted: true }),
        ),
        undefined,
        undefined,
        "saarthi.events",
      );
    });
    expect(result.current.aiMuted).toBe(true);
    expect(events.some((e) => e.type === "human_takeover")).toBe(true);

    // Simulate TrackUnsubscribed cleanup + mic mute toggle
    act(() => {
      emitMockRoomEvent(RoomEvent.TrackUnsubscribed, fakeRemoteTrack);
    });
    expect(result.current.remoteAudioCount).toBe(0);

    await act(async () => {
      await result.current.toggleMicMute();
    });
    expect(result.current.micStatus).toBe("muted");
  });

  it("handles microphone permission denial gracefully and supports retry + simulated mode", async () => {
    mockRoomControl.shouldFailMicWith = Object.assign(new Error("Permission denied"), {
      name: "NotAllowedError",
    });

    const { result } = renderHook(() => useLiveKitCall());

    await act(async () => {
      const res = await result.current.connect({
        mode: "livekit",
        livekitUrl: "wss://demo.livekit.cloud",
        token: "jwt-token-2",
        roomName: "saarthi-call-2",
        enableMic: true,
      });
      expect(res.connected).toBe(true);
      expect(res.micEnabled).toBe(false);
    });

    expect(result.current.micStatus).toBe("denied");
    expect(result.current.micError).toMatch(/permission denied/i);

    // Retry succeeds after user grants mic permission
    mockRoomControl.shouldFailMicWith = null;
    await act(async () => {
      const retry = await result.current.enableMicrophone();
      expect(retry.ok).toBe(true);
    });
    expect(result.current.micStatus).toBe("granted");

    // Simulated mode never connects WebRTC
    await act(async () => {
      const sim = await result.current.connect({
        mode: "simulated",
        livekitUrl: null,
        token: "simulated-token",
        roomName: "saarthi-call-sim",
      });
      expect(sim.mode).toBe("simulated");
      expect(sim.connected).toBe(false);
    });
    expect(result.current.connectionState).toBe("simulated");
  });
});
