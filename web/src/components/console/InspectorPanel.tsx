"use client";

import { useState } from "react";
import { ConsoleCallItem } from "@/lib/types";

interface InspectorPanelProps {
  call: ConsoleCallItem | null;
  isSampleMode?: boolean;
  onTakeOver?: (callId: string) => void;
  onEndCall?: (callId: string) => void;
  onLeaveAudio?: () => void;
  takeOverStatus?: string | null;
  takeOverBusy?: boolean;
  endCallBusy?: boolean;
  audioConnected?: boolean;
}

export function InspectorPanel({
  call,
  isSampleMode = false,
  onTakeOver,
  onEndCall,
  onLeaveAudio,
  takeOverStatus,
  takeOverBusy = false,
  endCallBusy = false,
  audioConnected = false,
}: InspectorPanelProps) {
  const [confirmTakeover, setConfirmTakeover] = useState(false);
  const [confirmEndCall, setConfirmEndCall] = useState(false);

  const alert = call?.escalationAlert;
  const isEnded = call?.status === "ended";

  function handlePrimaryTakeOver() {
    if (!call) return;
    if (isSampleMode) {
      onTakeOver?.(call.id);
      return;
    }
    setConfirmTakeover(true);
  }

  return (
    <aside className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-[16px] flex flex-col min-h-0 w-full lg:w-[336px] min-[1500px]:w-[379px] shrink-0">
      <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted mb-[10px]">
        ESCALATION ALERT
      </h2>

      {alert ? (
        <div className="bg-saarthi-alertBg border border-saarthi-red rounded-[8px] px-[14px] py-[12px] mb-[14px]">
          <div className="flex items-start gap-[7px] text-saarthi-alertTitle text-[13px] font-semibold leading-[1.35] mb-[7px]">
            <svg
              aria-hidden="true"
              viewBox="0 0 16 14"
              className="w-[13px] h-[12px] mt-[3px] shrink-0 fill-current"
            >
              <path d="M8 0.5L15.5 13.5H0.5L8 0.5Z" />
            </svg>
            <span>{alert.title}</span>
          </div>
          <div className="text-[12px] leading-[1.45] text-saarthi-alertBody space-y-[4px]">
            <p className="m-0">{alert.ruleDetail}</p>
            <p className="m-0">{alert.actionDetail}</p>
            <p className="m-0 tabular-nums">{alert.summarySentDetail}</p>
          </div>
        </div>
      ) : (
        <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] px-[14px] py-[12px] mb-[14px] text-[12px] text-saarthi-textMuted">
          No active escalation for this call.
        </div>
      )}

      <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted mb-[8px]">
        EXTRACTED DATA
      </h3>

      {call && call.extractedData.length > 0 ? (
        <dl className="grid grid-cols-[96px_1fr] gap-y-[5px] text-[12.5px] mb-[14px]">
          {call.extractedData.map((row) => (
            <div key={row.label} className="contents">
              <dt className="text-saarthi-textMuted">{row.label}</dt>
              <dd className="text-saarthi-textPrimary">{row.value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <div className="text-[12.5px] text-saarthi-textMuted mb-[14px]">—</div>
      )}

      <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted mb-[8px]">
        TOOL CALLS
      </h3>

      <div className="space-y-[10px] overflow-y-auto pr-0.5 flex-1 min-h-0">
        {!call || call.toolCalls.length === 0 ? (
          <div className="h-[28px] bg-saarthi-card rounded-[6px] px-[10px] flex items-center text-[11.5px] text-saarthi-textMuted">
            —
          </div>
        ) : (
          call.toolCalls.map((tc) => {
            const statusColor =
              tc.tone === "success"
                ? "text-saarthi-greenText"
                : tc.tone === "warning"
                  ? "text-saarthi-amberText"
                  : "text-saarthi-alertTitle";

            return (
              <div
                key={tc.id}
                className="h-[28px] bg-saarthi-card rounded-[6px] px-[10px] flex items-center justify-between gap-2 font-mono text-[11.5px]"
              >
                <span className="text-saarthi-chipNeutralText truncate">{tc.callSignature}</span>
                <span className={`shrink-0 ${statusColor}`}>{tc.statusText}</span>
              </div>
            );
          })
        )}
      </div>

      <div className="mt-[16px] space-y-2">
        {confirmTakeover && call && !isSampleMode && (
          <div className="rounded-[8px] bg-saarthi-alertBg border border-saarthi-red p-3 text-[12px] space-y-2">
            <p className="m-0 font-semibold text-saarthi-alertTitle">
              Take over call & mute AI?
            </p>
            <p className="m-0 text-saarthi-alertBody">
              Saarthi voice output stops immediately while you speak with the caller.
            </p>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={takeOverBusy}
                onClick={() => {
                  setConfirmTakeover(false);
                  onTakeOver?.(call.id);
                }}
                className="flex-1 h-[30px] rounded-[6px] bg-saarthi-red text-white font-semibold"
              >
                Confirm Takeover
              </button>
              <button
                type="button"
                onClick={() => setConfirmTakeover(false)}
                className="px-3 h-[30px] rounded-[6px] bg-saarthi-card border border-saarthi-cardBorder text-saarthi-textPrimary"
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {confirmEndCall && call && !isSampleMode && (
          <div className="rounded-[8px] bg-saarthi-card border border-saarthi-red p-3 text-[12px] space-y-2">
            <p className="m-0 font-semibold text-saarthi-textPrimary">
              Close this call session?
            </p>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={endCallBusy}
                onClick={() => {
                  setConfirmEndCall(false);
                  onEndCall?.(call.id);
                }}
                className="flex-1 h-[30px] rounded-[6px] bg-saarthi-red text-white font-semibold"
              >
                Confirm Close
              </button>
              <button
                type="button"
                onClick={() => setConfirmEndCall(false)}
                className="px-3 h-[30px] rounded-[6px] bg-saarthi-panel border border-saarthi-border text-saarthi-textPrimary"
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        <button
          type="button"
          disabled={!call || takeOverBusy || (!isSampleMode && isEnded)}
          onClick={handlePrimaryTakeOver}
          className="w-full h-[36px] bg-saarthi-red hover:bg-saarthi-redHover disabled:opacity-45 text-white text-[13px] font-semibold rounded-[8px] transition-colors"
        >
          {takeOverBusy ? "Connecting takeover..." : takeOverStatus || "Take over call"}
        </button>

        {!isSampleMode && call && (
          <div className="flex gap-2">
            {audioConnected && onLeaveAudio && (
              <button
                type="button"
                onClick={onLeaveAudio}
                className="flex-1 h-[30px] rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder text-[12px] text-saarthi-textPrimary"
              >
                Leave Audio
              </button>
            )}
            {!isEnded && onEndCall && (
              <button
                type="button"
                disabled={endCallBusy}
                onClick={() => setConfirmEndCall(true)}
                className="flex-1 h-[30px] rounded-[7px] bg-saarthi-card border border-saarthi-red/60 text-[12px] text-saarthi-alertTitle disabled:opacity-45"
              >
                {endCallBusy ? "Closing..." : "Close Call"}
              </button>
            )}
          </div>
        )}
      </div>
    </aside>
  );
}
