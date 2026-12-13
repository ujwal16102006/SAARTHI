export type JourneyStageId =
  | "classify"
  | "verify"
  | "escalate"
  | "intake"
  | "book"
  | "prepare"
  | "followup";

export type ChipStatus = "done" | "current" | "pending";

export interface StageChip {
  id: JourneyStageId;
  label: string;
  status: ChipStatus;
}

export const STAGE_ORDER: ReadonlyArray<{ id: JourneyStageId; label: string }> = [
  { id: "classify", label: "Classify" },
  { id: "verify", label: "Verify" },
  { id: "escalate", label: "Escalate" },
  { id: "intake", label: "Intake" },
  { id: "book", label: "Book" },
  { id: "prepare", label: "Prepare" },
  { id: "followup", label: "Follow-up" },
];

const BACKEND_STATE_TO_STAGE: Record<string, JourneyStageId> = {
  GREETING: "classify",
  CLASSIFY: "classify",
  VERIFY: "verify",
  REGISTER: "verify",
  ESCALATE: "escalate",
  HUMAN_TAKEOVER: "escalate",
  INTAKE: "intake",
  BOOK: "book",
  PREPARE: "prepare",
  COORDINATE: "followup",
  FOLLOWUP: "followup",
  ENDED: "followup",
};

export function mapBackendStateToStage(state: string): JourneyStageId {
  return BACKEND_STATE_TO_STAGE[state.toUpperCase()] ?? "classify";
}

export function deriveStageChips(
  currentState: string,
  statePath: ReadonlyArray<{ state: string }> = [],
): StageChip[] {
  const normalizedCurrent = currentState.toUpperCase();
  const currentStage = mapBackendStateToStage(normalizedCurrent);
  const visitedStages = new Set<JourneyStageId>(
    statePath.map((entry) => mapBackendStateToStage(entry.state)),
  );

  return STAGE_ORDER.map(({ id, label }) => {
    if (normalizedCurrent !== "ENDED" && id === currentStage) {
      return { id, label, status: "current" as const };
    }
    if (visitedStages.has(id)) {
      return { id, label, status: "done" as const };
    }
    return { id, label, status: "pending" as const };
  });
}
