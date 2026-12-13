import { ConsoleKpiStats } from "@/lib/types";

interface ConsoleHeaderProps {
  isSampleMode: boolean;
  stats: ConsoleKpiStats;
}

export function ConsoleHeader({ isSampleMode, stats }: ConsoleHeaderProps) {
  const cards: Array<{ value: string; label: string; sublabel?: string; wider?: boolean }> = [
    { value: stats.liveCalls, label: "Live calls" },
    { value: stats.callsToday, label: "Calls today" },
    { value: stats.escalationsToday, label: "Escalations today" },
    {
      value: stats.p50Latency,
      label: "p50 response latency",
      sublabel: !isSampleMode && stats.p95Latency && stats.p95Latency !== "—" ? `p95: ${stats.p95Latency}` : undefined,
      wider: true,
    },
  ];

  return (
    <header className="flex flex-wrap items-center justify-between gap-3 min-h-[66px]">
      <div className="flex items-baseline gap-3">
        <h1 className="text-[26px] font-bold tracking-[-0.02em] leading-none text-saarthi-textPrimary">
          Saarthi<span className="text-saarthi-red">.</span>
        </h1>
        <p className="text-[13px] font-normal text-saarthi-textMuted">
          Supervisor Console · Demo Multi-Specialty Hospital
          {isSampleMode ? " · Sample data" : ""}
        </p>
      </div>

      <div className="flex items-center gap-[12px]">
        {cards.map((card) => (
          <div
            key={card.label}
            className={`h-[66px] rounded-[10px] bg-saarthi-stat border border-saarthi-cardBorder px-[14px] flex flex-col justify-center ${
              card.wider ? "w-[138px] min-[1500px]:w-[155px]" : "w-[126px] min-[1500px]:w-[149px]"
            }`}
          >
            <div className="text-[22px] font-semibold leading-[1.15] text-saarthi-textPrimary tabular-nums">
              {card.value}
            </div>
            <div className="text-[11px] font-normal text-saarthi-textMuted mt-[4px] whitespace-nowrap">
              {card.label}
            </div>
            {card.sublabel && (
              <div className="text-[10px] text-saarthi-textMuted/80 leading-none mt-[2px]">
                {card.sublabel}
              </div>
            )}
          </div>
        ))}
      </div>
    </header>
  );
}
