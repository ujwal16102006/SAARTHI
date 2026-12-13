import { describe, expect, it } from "vitest";
import { deriveStageChips, mapBackendStateToStage } from "@/lib/stageMapping";
import { formatCountStat, formatLatencySeconds } from "@/lib/formatters";
import { EMPTY_LIVE_CONSOLE_DATA, SAMPLE_CONSOLE_DATA } from "@/data/sampleConsoleData";

describe("12-to-7 stage chip mapping", () => {
  it("maps all 12 backend states to the 7 console chips", () => {
    expect(mapBackendStateToStage("GREETING")).toBe("classify");
    expect(mapBackendStateToStage("CLASSIFY")).toBe("classify");
    expect(mapBackendStateToStage("VERIFY")).toBe("verify");
    expect(mapBackendStateToStage("REGISTER")).toBe("verify");
    expect(mapBackendStateToStage("ESCALATE")).toBe("escalate");
    expect(mapBackendStateToStage("HUMAN_TAKEOVER")).toBe("escalate");
    expect(mapBackendStateToStage("INTAKE")).toBe("intake");
    expect(mapBackendStateToStage("BOOK")).toBe("book");
    expect(mapBackendStateToStage("PREPARE")).toBe("prepare");
    expect(mapBackendStateToStage("COORDINATE")).toBe("followup");
    expect(mapBackendStateToStage("FOLLOWUP")).toBe("followup");
    expect(mapBackendStateToStage("ENDED")).toBe("followup");
  });

  it("derives green done, red current, and grey pending states matching the reference", () => {
    const chips = deriveStageChips("ESCALATE", [
      { state: "CLASSIFY" },
      { state: "VERIFY" },
      { state: "ESCALATE" },
    ]);
    expect(chips.map((c) => [c.label, c.status])).toEqual([
      ["Classify", "done"],
      ["Verify", "done"],
      ["Escalate", "current"],
      ["Intake", "pending"],
      ["Book", "pending"],
      ["Prepare", "pending"],
      ["Follow-up", "pending"],
    ]);
  });
});

describe("sample and live data models", () => {
  it("matches exact sample KPI numbers and urgent call ordering", () => {
    expect(SAMPLE_CONSOLE_DATA.stats).toEqual({
      liveCalls: "4",
      callsToday: "212",
      escalationsToday: "3",
      p50Latency: "1.1 s",
    });
    expect(SAMPLE_CONSOLE_DATA.calls[0].isUrgent).toBe(true);
    expect(SAMPLE_CONSOLE_DATA.calls[0].displayTitle).toBe("+91 98•• ••• 412");
  });

  it("uses em-dash placeholders when LIVE mode has no logs", () => {
    expect(EMPTY_LIVE_CONSOLE_DATA.stats).toEqual({
      liveCalls: "—",
      callsToday: "—",
      escalationsToday: "—",
      p50Latency: "—",
    });
    expect(formatLatencySeconds(null)).toBe("—");
    expect(formatLatencySeconds(1100)).toBe("1.1 s");
    expect(formatCountStat(null)).toBe("—");
  });
});
