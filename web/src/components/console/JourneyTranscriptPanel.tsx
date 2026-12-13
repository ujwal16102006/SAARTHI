import { deriveStageChips } from "@/lib/stageMapping";
import { ConsoleCallItem } from "@/lib/types";

interface JourneyTranscriptPanelProps {
  call: ConsoleCallItem | null;
}

export function JourneyTranscriptPanel({ call }: JourneyTranscriptPanelProps) {
  const chips = call
    ? deriveStageChips(call.currentState, call.statePath)
    : deriveStageChips("GREETING", []);

  return (
    <section className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-[16px] flex flex-col min-h-0 flex-1 min-w-0">
      <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted mb-[10px]">
        CALL {call ? call.headerPhoneLabel : "—"} · JOURNEY STATE
      </h2>

      <div className="grid grid-cols-7 gap-[4px] mb-[14px]" role="list" aria-label="Journey stages">
        {chips.map((chip) => {
          const chipStyle =
            chip.status === "current"
              ? "bg-saarthi-red text-white font-semibold"
              : chip.status === "done"
                ? "bg-saarthi-greenBg text-saarthi-greenText font-medium"
                : "bg-saarthi-bubbleCaller text-saarthi-textMuted font-medium";
          return (
            <div
              key={chip.id}
              role="listitem"
              data-stage-status={chip.status}
              className={`h-[24px] rounded-[6px] flex items-center justify-center text-[11px] min-[1500px]:text-[11.5px] whitespace-nowrap px-1 ${chipStyle}`}
            >
              {chip.label}
            </div>
          );
        })}
      </div>

      <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted mb-[10px]">
        LIVE TRANSCRIPT
      </h3>

      {!call || call.transcript.length === 0 ? (
        <div className="flex-1 flex items-center justify-center text-[13px] text-saarthi-textMuted">
          No live transcript events yet.
        </div>
      ) : (
        <div className="flex-1 overflow-y-auto flex flex-col gap-[12px] pr-1">
          {call.transcript.map((turn) => {
            const isCaller = turn.speaker === "caller";
            const speakerLabel =
              turn.speaker === "caller"
                ? "Caller"
                : turn.speaker === "saarthi"
                  ? "Saarthi"
                  : turn.speaker === "nurse"
                    ? "Nurse"
                    : "Supervisor";

            return (
              <div
                key={turn.id}
                className={
                  isCaller
                    ? "self-start max-w-[78%] bg-saarthi-bubbleCaller rounded-[10px] px-[14px] py-[10px]"
                    : "self-end max-w-[76%] bg-saarthi-bubbleAgent border border-saarthi-bubbleAgentBorder rounded-[10px] px-[14px] py-[10px]"
                }
              >
                <div className="text-[10.5px] text-saarthi-textMuted mb-[3px] tabular-nums">
                  {speakerLabel} · {turn.offsetLabel}
                </div>
                <p className="text-[13px] leading-[1.42] text-saarthi-textPrimary m-0">
                  {turn.text}
                </p>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
