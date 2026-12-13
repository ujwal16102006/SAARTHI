import { ConsoleViewModel } from "@/lib/types";

/**
 * Static demonstration dataset strictly reproducing `saarthi_console_reference.png`.
 * Used ONLY when `?sample=1` is active; never queries real patient records.
 */
export const SAMPLE_CONSOLE_DATA: ConsoleViewModel = {
  isSampleMode: true,
  stats: {
    liveCalls: "4",
    callsToday: "212",
    escalationsToday: "3",
    p50Latency: "1.1 s",
  },
  queue: {
    departmentLabel: "QUEUE · OPD CARDIOLOGY",
    waiting: "14 patients",
    avgWait: "22 min",
    drOnDuty: "Dr. S. Rao",
  },
  calls: [
    {
      id: "sample-urgent-412",
      displayTitle: "+91 98•• ••• 412",
      headerPhoneLabel: "+91 98•• ••• 412",
      durationLabel: "02:14",
      isUrgent: true,
      status: "escalating",
      pills: [
        { label: "URGENT", variant: "urgent" },
        { label: "Hinglish", variant: "neutral" },
        { label: "Escalating", variant: "neutral" },
      ],
      currentState: "ESCALATE",
      statePath: [{ state: "CLASSIFY" }, { state: "VERIFY" }, { state: "ESCALATE" }],
      transcript: [
        {
          id: "t1",
          speaker: "caller",
          offsetLabel: "00:04",
          text: "Hello, mujhe cardiology mein appointment chahiye, kal ke liye.",
        },
        {
          id: "t2",
          speaker: "saarthi",
          offsetLabel: "00:06",
          text: "Zaroor. Kya main aapka registered mobile number confirm kar sakti hoon?",
        },
        {
          id: "t3",
          speaker: "caller",
          offsetLabel: "00:15",
          text: "Haan... actually since morning chest mein bahut pressure hai aur pasina aa raha hai.",
        },
        {
          id: "t4",
          speaker: "saarthi",
          offsetLabel: "00:17",
          text: "Aap abhi line par rahiye — main aapko turant hamari triage nurse se connect kar rahi hoon. Agar takleef badhe toh 108 par call karein.",
        },
        {
          id: "t5",
          speaker: "caller",
          offsetLabel: "00:24",
          text: "Okay, okay.",
        },
      ],
      escalationAlert: {
        title: "Red flag R-01 · Chest pressure + sweating",
        ruleDetail: "Rule engine match (deterministic) · LLM risk: HIGH 0.94",
        actionDetail: "Action: warm transfer → Triage Nurse Priya (Ext 204)",
        summarySentDetail: "Handoff summary sent · 00:18",
      },
      extractedData: [
        { label: "Intent", value: "OPD booking → URGENT" },
        { label: "Patient", value: "Verified · MRN ••4471" },
        { label: "Department", value: "Cardiology" },
        { label: "Language", value: "Hindi-English" },
        { label: "Symptoms", value: "Chest pressure, sweating" },
      ],
      toolCalls: [
        {
          id: "tc1",
          callSignature: "lookup_patient(phone)",
          statusText: "200 · 180ms",
          tone: "success",
        },
        {
          id: "tc2",
          callSignature: "check_red_flags(utt)",
          statusText: "MATCH R-01",
          tone: "success",
        },
        {
          id: "tc3",
          callSignature: "escalate(triage, HIGH)",
          statusText: "200 · 240ms",
          tone: "success",
        },
        {
          id: "tc4",
          callSignature: "book_appointment()",
          statusText: "SKIPPED · safety",
          tone: "warning",
        },
      ],
    },
    {
      id: "sample-lakshmi-619",
      displayTitle: "Lakshmi R. (returning)",
      headerPhoneLabel: "+91 98•• ••• 619",
      durationLabel: "03:40",
      isUrgent: false,
      status: "active",
      pills: [
        { label: "Reschedule", variant: "success" },
        { label: "Telugu", variant: "neutral" },
        { label: "Prep sent", variant: "neutral" },
      ],
      currentState: "PREPARE",
      statePath: [
        { state: "CLASSIFY" },
        { state: "VERIFY" },
        { state: "INTAKE" },
        { state: "BOOK" },
        { state: "PREPARE" },
      ],
      transcript: [
        {
          id: "l1",
          speaker: "caller",
          offsetLabel: "00:05",
          text: "నా MRI appointment వేరే రోజుకి మార్చాలి.",
        },
        {
          id: "l2",
          speaker: "saarthi",
          offsetLabel: "00:07",
          text: "తప్పకుండా లక్ష్మి గారు. మీకు రేపు ఉదయం 10:00 AM స్లాట్ ఖాళీగా ఉంది, బుక్ చేయమంటారా?",
        },
      ],
      extractedData: [
        { label: "Intent", value: "MRI reschedule" },
        { label: "Patient", value: "Verified · MRN ••3108" },
        { label: "Department", value: "Radiology" },
        { label: "Language", value: "Telugu" },
        { label: "Prep", value: "4h fasting · metal removal" },
      ],
      toolCalls: [
        { id: "lt1", callSignature: "lookup_patient(phone)", statusText: "200 · 142ms", tone: "success" },
        { id: "lt2", callSignature: "reschedule_slot()", statusText: "200 · 195ms", tone: "success" },
        { id: "lt3", callSignature: "notify_whatsapp(prep)", statusText: "201 · simulated", tone: "success" },
      ],
    },
    {
      id: "sample-new-caller",
      displayTitle: "New caller",
      headerPhoneLabel: "+91 97•• ••• 109",
      durationLabel: "01:02",
      isUrgent: false,
      status: "active",
      pills: [
        { label: "Registration", variant: "warning" },
        { label: "Kannada", variant: "neutral" },
      ],
      currentState: "REGISTER",
      statePath: [{ state: "CLASSIFY" }, { state: "REGISTER" }],
      transcript: [
        {
          id: "n1",
          speaker: "caller",
          offsetLabel: "00:08",
          text: "Hello, I am visiting Demo Multi-Specialty Hospital for the first time.",
        },
      ],
      extractedData: [
        { label: "Intent", value: "New registration" },
        { label: "Patient", value: "Pending registration" },
        { label: "Department", value: "General Medicine" },
        { label: "Language", value: "Kannada" },
        { label: "Symptoms", value: "Fever, routine OPD" },
      ],
      toolCalls: [
        { id: "nt1", callSignature: "lookup_patient(phone)", statusText: "404 · new", tone: "success" },
      ],
    },
    {
      id: "sample-arif-884",
      displayTitle: "Arif K. (returning)",
      headerPhoneLabel: "+91 98•• ••• 884",
      durationLabel: "00:38",
      isUrgent: false,
      status: "active",
      pills: [
        { label: "Report status", variant: "neutral" },
        { label: "English", variant: "neutral" },
      ],
      currentState: "VERIFY",
      statePath: [{ state: "CLASSIFY" }, { state: "VERIFY" }],
      transcript: [
        {
          id: "a1",
          speaker: "caller",
          offsetLabel: "00:04",
          text: "Hi, checking if my lipid profile lab report is ready.",
        },
      ],
      extractedData: [
        { label: "Intent", value: "Report status" },
        { label: "Patient", value: "Verified · MRN ••2205" },
        { label: "Department", value: "Diagnostics" },
        { label: "Language", value: "English" },
        { label: "Record", value: "Lipid Profile · Ready" },
      ],
      toolCalls: [
        { id: "at1", callSignature: "get_billing_reports()", statusText: "200 · 118ms", tone: "success" },
      ],
    },
  ],
};

export const EMPTY_LIVE_CONSOLE_DATA: ConsoleViewModel = {
  isSampleMode: false,
  stats: {
    liveCalls: "—",
    callsToday: "—",
    escalationsToday: "—",
    p50Latency: "—",
  },
  queue: {
    departmentLabel: "QUEUE · OPD CARDIOLOGY",
    waiting: "—",
    avgWait: "—",
    drOnDuty: "—",
  },
  calls: [],
};
