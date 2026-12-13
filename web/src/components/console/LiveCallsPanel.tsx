import { CallPill, ConsoleCallItem, QueueCardData } from "@/lib/types";

interface LiveCallsPanelProps {
  calls: ConsoleCallItem[];
  totalCount?: number;
  page?: number;
  totalPages?: number;
  onPageChange?: (page: number) => void;
  selectedCallId: string | null;
  onSelectCall: (id: string) => void;
  queue: QueueCardData;
  isLiveMode?: boolean;
  departmentCode?: string;
  onDepartmentChange?: (code: string) => void;
}

const DEPARTMENTS = [
  { code: "CARDIO", label: "Cardiology" },
  { code: "ORTHO", label: "Orthopedics" },
  { code: "RAD", label: "Radiology" },
  { code: "GEN_MED", label: "General Med" },
];

function pillClasses(variant: CallPill["variant"]): string {
  switch (variant) {
    case "urgent":
      return "bg-saarthi-red text-white font-semibold uppercase tracking-[0.03em]";
    case "success":
      return "bg-saarthi-greenBg text-saarthi-greenText font-medium";
    case "warning":
      return "bg-saarthi-amberBg text-saarthi-amberText font-medium";
    default:
      return "bg-saarthi-chipNeutralBg text-saarthi-chipNeutralText font-medium";
  }
}

export function LiveCallsPanel({
  calls,
  totalCount,
  page = 1,
  totalPages = 1,
  onPageChange,
  selectedCallId,
  onSelectCall,
  queue,
  isLiveMode = false,
  departmentCode = "CARDIO",
  onDepartmentChange,
}: LiveCallsPanelProps) {
  const orderedCalls = [...calls].sort((a, b) => Number(b.isUrgent) - Number(a.isUrgent));

  return (
    <aside className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-[16px] flex flex-col min-h-0 w-full lg:w-[290px] min-[1500px]:w-[329px] shrink-0">
      <div className="flex items-center justify-between mb-[12px]">
        <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted m-0">
          LIVE CALLS{typeof totalCount === "number" && isLiveMode ? ` (${totalCount})` : ""}
        </h2>
        {isLiveMode && totalPages > 1 && onPageChange && (
          <div className="flex items-center gap-1 text-[11px] text-saarthi-textMuted">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => onPageChange(page - 1)}
              className="px-1.5 py-0.5 rounded bg-saarthi-card border border-saarthi-cardBorder disabled:opacity-40"
            >
              Prev
            </button>
            <span className="tabular-nums">
              {page}/{totalPages}
            </span>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => onPageChange(page + 1)}
              className="px-1.5 py-0.5 rounded bg-saarthi-card border border-saarthi-cardBorder disabled:opacity-40"
            >
              Next
            </button>
          </div>
        )}
      </div>

      {orderedCalls.length === 0 ? (
        <div className="rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder px-[12px] py-[14px] text-[12.5px] text-saarthi-textMuted">
          {isLiveMode ? "No active calls right now. No data available yet." : "No active calls right now."}
        </div>
      ) : (
        <div className="flex flex-col gap-[10px] overflow-y-auto pr-0.5">
          {orderedCalls.map((call) => {
            const isSelected = call.id === selectedCallId;
            const cardStyle = call.isUrgent
              ? "bg-saarthi-urgentCard border-saarthi-red"
              : isSelected
                ? "bg-[#222229] border-[#42424E]"
                : "bg-saarthi-card border-saarthi-cardBorder hover:border-[#34343C]";

            return (
              <button
                key={call.id}
                type="button"
                onClick={() => onSelectCall(call.id)}
                className={`text-left w-full rounded-[8px] border px-[12px] py-[11px] transition-colors ${cardStyle}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13.5px] font-semibold text-saarthi-textPrimary truncate">
                    {call.displayTitle}
                  </span>
                  <span className="text-[12.5px] font-normal text-saarthi-textMuted tabular-nums shrink-0">
                    {call.durationLabel}
                  </span>
                </div>
                <div className="mt-[8px] flex flex-wrap gap-[6px]">
                  {call.pills.map((pill, idx) => (
                    <span
                      key={`${call.id}-${pill.label}-${idx}`}
                      className={`text-[10.5px] leading-[1.2] px-[7px] py-[3px] rounded-[5px] ${pillClasses(
                        pill.variant,
                      )}`}
                    >
                      {pill.label}
                    </span>
                  ))}
                </div>
              </button>
            );
          })}
        </div>
      )}

      <div className="mt-[18px]">
        <div className="flex items-center justify-between gap-2 mb-[9px]">
          <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-saarthi-textMuted m-0 truncate">
            {queue.departmentLabel}
          </h3>
          {isLiveMode && onDepartmentChange && (
            <select
              aria-label="Department queue"
              value={departmentCode}
              onChange={(e) => onDepartmentChange(e.target.value)}
              className="h-[24px] rounded-[5px] bg-saarthi-card border border-saarthi-cardBorder px-1.5 text-[11px] text-saarthi-textPrimary"
            >
              {DEPARTMENTS.map((d) => (
                <option key={d.code} value={d.code}>
                  {d.label}
                </option>
              ))}
            </select>
          )}
        </div>
        <dl className="grid grid-cols-[96px_1fr] gap-y-[5px] text-[12.5px]">
          <dt className="text-saarthi-textMuted">Waiting</dt>
          <dd className="text-saarthi-textPrimary">{queue.waiting}</dd>
          <dt className="text-saarthi-textMuted">Avg wait</dt>
          <dd className="text-saarthi-textPrimary">{queue.avgWait}</dd>
          <dt className="text-saarthi-textMuted">Dr on duty</dt>
          <dd className="text-saarthi-textPrimary">{queue.drOnDuty}</dd>
        </dl>
      </div>
    </aside>
  );
}
