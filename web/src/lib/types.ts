export interface CallPill {
  label: string;
  variant: "urgent" | "success" | "warning" | "neutral";
}

export interface TranscriptMessage {
  id: string;
  speaker: "caller" | "saarthi" | "nurse" | "supervisor";
  offsetLabel: string;
  text: string;
}

export interface EscalationAlertInfo {
  title: string;
  ruleDetail: string;
  actionDetail: string;
  summarySentDetail: string;
}

export interface ExtractedDataRow {
  label: string;
  value: string;
}

export interface ToolCallItem {
  id: string;
  callSignature: string;
  statusText: string;
  tone: "success" | "warning" | "error";
}

export interface ConsoleCallItem {
  id: string;
  displayTitle: string;
  headerPhoneLabel: string;
  durationLabel: string;
  isUrgent: boolean;
  status: string;
  pills: CallPill[];
  currentState: string;
  statePath: Array<{ state: string }>;
  transcript: TranscriptMessage[];
  escalationAlert?: EscalationAlertInfo;
  extractedData: ExtractedDataRow[];
  toolCalls: ToolCallItem[];
}

export interface QueueCardData {
  departmentLabel: string;
  waiting: string;
  avgWait: string;
  drOnDuty: string;
}

export interface ConsoleKpiStats {
  liveCalls: string;
  callsToday: string;
  escalationsToday: string;
  p50Latency: string;
  p95Latency?: string;
  sampleCount?: number;
}

export interface DepartmentQueueSummary {
  department_code: string;
  department_name: string;
  waiting_count: number;
  avg_wait_min: number;
  dr_on_duty: string;
}

export interface RecentAppointmentItem {
  id: string;
  patient_name: string;
  masked_mrn: string;
  masked_phone: string;
  department_code: string;
  department_name: string;
  doctor_name: string;
  modality: string;
  start_time: string;
  status: string;
  created_at: string;
}

export interface RecentActivityItem {
  kind: string;
  title: string;
  detail: string;
  ts: string;
}

export interface OpsOverviewData {
  totalInteractions: number;
  activeCallsCount: number;
  totalAppointments: number;
  todaysAppointments: number;
  confirmedAppointments: number;
  rescheduledAppointments: number;
  cancelledAppointments: number;
  pendingNurseAlerts: number;
  departmentQueues: DepartmentQueueSummary[];
  recentAppointments: RecentAppointmentItem[];
  recentActivity: RecentActivityItem[];
}

export interface ConsoleViewModel {
  isSampleMode: boolean;
  stats: ConsoleKpiStats;
  calls: ConsoleCallItem[];
  queue: QueueCardData;
  ops?: OpsOverviewData;
  apiError?: string | null;
}
