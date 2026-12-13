"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ConnectionState, RemoteTrack, Room, RoomEvent, Track } from "livekit-client";
import {
  classifyMediaError,
  LiveKitUiConnectionState,
  mapConnectionStateLabel,
  MicPermissionState,
  parseSaarthiDataPacket,
  SaarthiRoomEvent,
} from "@/lib/livekitMedia";

export interface LiveKitConnectParams {
  mode: "livekit" | "simulated" | string;
  livekitUrl: string | null;
  token: string;
  roomName: string;
  enableMic?: boolean;
}

export interface TranscriptionChunkEvent {
  text: string;
  participantIdentity: string;
  isFinal: boolean;
}

export interface UseLiveKitCallOptions {
  onRoomEvent?: (ev: SaarthiRoomEvent) => void;
  onTranscription?: (chunk: TranscriptionChunkEvent) => void;
  onRequestFreshToken?: () => Promise<LiveKitConnectParams | null>;
}

export function useLiveKitCall(options: UseLiveKitCallOptions = {}) {
  const { onRoomEvent, onTranscription, onRequestFreshToken } = options;

  const roomRef = useRef<Room | null>(null);
  const lastConnectRef = useRef<LiveKitConnectParams | null>(null);
  const audioContainerRef = useRef<HTMLDivElement | null>(null);
  const onRoomEventRef = useRef(onRoomEvent);
  const onTranscriptionRef = useRef(onTranscription);
  onRoomEventRef.current = onRoomEvent;
  onTranscriptionRef.current = onTranscription;

  const [connectionState, setConnectionState] = useState<LiveKitUiConnectionState>("idle");
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [micStatus, setMicStatus] = useState<MicPermissionState>("idle");
  const [micError, setMicError] = useState<string | null>(null);
  const [audioPlaybackBlocked, setAudioPlaybackBlocked] = useState(false);
  const [silenceDetected, setSilenceDetected] = useState(false);
  const [remoteAudioCount, setRemoteAudioCount] = useState(0);
  const [remoteParticipants, setRemoteParticipants] = useState<string[]>([]);
  const [activeSpeakers, setActiveSpeakers] = useState<string[]>([]);
  const [audioInputDevices, setAudioInputDevices] = useState<MediaDeviceInfo[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>("");
  const [aiMuted, setAiMuted] = useState(false);

  const clearAttachedAudioElements = useCallback(() => {
    const container = audioContainerRef.current;
    if (container) {
      container.innerHTML = "";
    }
    setRemoteAudioCount(0);
  }, []);

  const refreshAudioDevices = useCallback(async () => {
    try {
      const devices = await Room.getLocalDevices("audioinput", false);
      setAudioInputDevices(devices);
    } catch {
      // Ignore if enumerateDevices is blocked prior to mic grant
    }
  }, []);

  const enableMicrophone = useCallback(async (): Promise<{ ok: boolean; error: string | null }> => {
    const room = roomRef.current;
    if (!room) {
      return { ok: false, error: "Room not initialized" };
    }
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      const errInfo = classifyMediaError(new Error("navigator.mediaDevices unavailable"));
      setMicStatus(errInfo.status);
      setMicError(errInfo.message);
      return { ok: false, error: errInfo.message };
    }

    setMicStatus("requesting");
    setMicError(null);
    setSilenceDetected(false);

    try {
      const pub = await room.localParticipant.setMicrophoneEnabled(true, {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      });
      if (!pub) {
        const msg = "Microphone track could not be published to LiveKit.";
        setMicStatus("error");
        setMicError(msg);
        return { ok: false, error: msg };
      }
      setMicStatus("granted");
      await refreshAudioDevices();
      const activeId = room.getActiveDevice("audioinput");
      if (activeId) {
        setSelectedDeviceId(activeId);
      }
      return { ok: true, error: null };
    } catch (err) {
      const info = classifyMediaError(err);
      setMicStatus(info.status);
      setMicError(info.message);
      return { ok: false, error: info.message };
    }
  }, [refreshAudioDevices]);

  const disconnect = useCallback(async () => {
    const existing = roomRef.current;
    roomRef.current = null;
    if (existing) {
      try {
        await existing.disconnect(true);
      } catch {
        // Ignore teardown failures
      }
    }
    clearAttachedAudioElements();
    setRemoteParticipants([]);
    setActiveSpeakers([]);
    setAudioPlaybackBlocked(false);
    setSilenceDetected(false);
    setConnectionState("idle");
    setMicStatus("idle");
    setMicError(null);
  }, [clearAttachedAudioElements]);

  const connect = useCallback(
    async (
      params: LiveKitConnectParams,
    ): Promise<{ mode: string; connected: boolean; micEnabled: boolean; micError: string | null }> => {
      await disconnect();
      lastConnectRef.current = params;
      setConnectionError(null);
      setAiMuted(false);

      if (params.mode !== "livekit" || !params.livekitUrl || !params.token) {
        setConnectionState("simulated");
        return { mode: "simulated", connected: false, micEnabled: false, micError: null };
      }

      const room = new Room({
        adaptiveStream: false,
        dynacast: false,
        disconnectOnPageLeave: true,
      });
      roomRef.current = room;

      const syncRemoteParticipants = () => {
        setRemoteParticipants(Array.from(room.remoteParticipants.values()).map((p) => p.identity));
      };

      const attachAudioTrack = (track: RemoteTrack) => {
        if (track.kind !== Track.Kind.Audio) return;
        const container = audioContainerRef.current;
        if (!container) return;
        const el = track.attach();
        el.autoplay = true;
        el.setAttribute("data-track-sid", track.sid ?? "");
        container.appendChild(el);
        setRemoteAudioCount(container.querySelectorAll("audio").length);
      };

      room.on(RoomEvent.ConnectionStateChanged, (state) => {
        setConnectionState(state);
      });
      room.on(RoomEvent.Reconnecting, () => {
        setConnectionState(ConnectionState.Reconnecting);
        setConnectionError("Connection interrupted — attempting automatic reconnect...");
      });
      room.on(RoomEvent.SignalReconnecting, () => {
        setConnectionState(ConnectionState.SignalReconnecting);
      });
      room.on(RoomEvent.Reconnected, () => {
        setConnectionState(ConnectionState.Connected);
        setConnectionError(null);
      });
      room.on(RoomEvent.Disconnected, () => {
        clearAttachedAudioElements();
        setConnectionState(ConnectionState.Disconnected);
      });
      room.on(RoomEvent.ParticipantConnected, syncRemoteParticipants);
      room.on(RoomEvent.ParticipantDisconnected, syncRemoteParticipants);
      room.on(RoomEvent.TrackSubscribed, (track) => {
        if (track.kind === Track.Kind.Audio) {
          attachAudioTrack(track);
        }
      });
      room.on(RoomEvent.TrackUnsubscribed, (track) => {
        track.detach().forEach((el) => el.remove());
        const container = audioContainerRef.current;
        setRemoteAudioCount(container ? container.querySelectorAll("audio").length : 0);
      });
      room.on(RoomEvent.AudioPlaybackStatusChanged, () => {
        setAudioPlaybackBlocked(!room.canPlaybackAudio);
      });
      room.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
        setActiveSpeakers(speakers.map((s) => s.identity));
      });
      room.on(RoomEvent.LocalAudioSilenceDetected, () => {
        setSilenceDetected(true);
      });
      room.on(RoomEvent.MediaDevicesChanged, () => {
        void refreshAudioDevices();
      });
      room.on(RoomEvent.DataReceived, (payload, _participant, _kind, topic) => {
        const ev = parseSaarthiDataPacket(payload, topic);
        if (!ev) return;
        if (ev.type === "human_takeover" || ev.agent_muted) {
          setAiMuted(true);
        }
        onRoomEventRef.current?.(ev);
      });

      try {
        room.registerTextStreamHandler("lk.transcription", (reader, participantInfo) => {
          void (async () => {
            try {
              const text = (await reader.readAll()).trim();
              if (text) {
                onTranscriptionRef.current?.({
                  text,
                  participantIdentity: participantInfo.identity,
                  isFinal: true,
                });
              }
            } catch {
              // Ignore aborted text streams on disconnect
            }
          })();
        });
      } catch {
        // Ignore if handler already registered
      }

      setConnectionState(ConnectionState.Connecting);
      try {
        await room.connect(params.livekitUrl, params.token, { autoSubscribe: true });
        setConnectionState(room.state);
        syncRemoteParticipants();

        // Attach any audio tracks already published before join
        for (const p of room.remoteParticipants.values()) {
          for (const pub of p.audioTrackPublications.values()) {
            if (pub.track && pub.isSubscribed) {
              attachAudioTrack(pub.track);
            }
          }
        }

        try {
          await room.startAudio();
          setAudioPlaybackBlocked(!room.canPlaybackAudio);
        } catch {
          setAudioPlaybackBlocked(!room.canPlaybackAudio);
        }

        let micEnabled = false;
        let resolvedMicError: string | null = null;
        if (params.enableMic !== false) {
          const micRes = await enableMicrophone();
          micEnabled = micRes.ok;
          resolvedMicError = micRes.error;
        }
        return { mode: "livekit", connected: true, micEnabled, micError: resolvedMicError };
      } catch (err) {
        setConnectionState(ConnectionState.Disconnected);
        const msg = err instanceof Error ? err.message : "Failed to connect to LiveKit WebRTC server";
        setConnectionError(msg);
        return { mode: "livekit", connected: false, micEnabled: false, micError: msg };
      }
    },
    [clearAttachedAudioElements, disconnect, enableMicrophone, refreshAudioDevices],
  );

  const toggleMicMute = useCallback(async () => {
    const room = roomRef.current;
    if (!room) return;
    const currentlyEnabled = room.localParticipant.isMicrophoneEnabled;
    if (currentlyEnabled) {
      await room.localParticipant.setMicrophoneEnabled(false);
      setMicStatus("muted");
    } else {
      await enableMicrophone();
    }
  }, [enableMicrophone]);

  const switchMicrophoneDevice = useCallback(async (deviceId: string) => {
    const room = roomRef.current;
    if (!room || !deviceId) return;
    const ok = await room.switchActiveDevice("audioinput", deviceId, true);
    if (ok) {
      setSelectedDeviceId(deviceId);
    }
  }, []);

  const enablePlaybackAudio = useCallback(async () => {
    const room = roomRef.current;
    if (!room) return;
    await room.startAudio();
    setAudioPlaybackBlocked(!room.canPlaybackAudio);
  }, []);

  const reconnect = useCallback(async () => {
    let target = lastConnectRef.current;
    if (onRequestFreshToken) {
      const fresh = await onRequestFreshToken();
      if (fresh) {
        target = fresh;
      }
    }
    if (target) {
      await connect(target);
    }
  }, [connect, onRequestFreshToken]);

  const sendTakeoverMuteSignal = useCallback(async (callId: string) => {
    const room = roomRef.current;
    setAiMuted(true);
    if (!room || room.state !== ConnectionState.Connected) return;
    try {
      const encoded = new TextEncoder().encode(
        JSON.stringify({
          type: "human_takeover",
          call_id: callId,
          agent_muted: true,
        }),
      );
      const bytes = new Uint8Array(encoded.buffer.slice(encoded.byteOffset, encoded.byteOffset + encoded.byteLength)) as Uint8Array<ArrayBuffer>;
      await room.localParticipant.publishData(bytes, {
        reliable: true,
        topic: "saarthi.events",
      });
    } catch {
      // Ignore if room disconnected concurrently
    }
  }, []);

  useEffect(() => {
    return () => {
      const existing = roomRef.current;
      roomRef.current = null;
      if (existing) {
        void existing.disconnect(true);
      }
    };
  }, []);

  return {
    connectionState,
    connectionLabel: mapConnectionStateLabel(connectionState),
    connectionError,
    micStatus,
    micError,
    audioPlaybackBlocked,
    silenceDetected,
    remoteAudioCount,
    remoteParticipants,
    activeSpeakers,
    audioInputDevices,
    selectedDeviceId,
    aiMuted,
    audioContainerRef,
    connect,
    disconnect,
    enableMicrophone,
    toggleMicMute,
    switchMicrophoneDevice,
    enablePlaybackAudio,
    reconnect,
    sendTakeoverMuteSignal,
  };
}
