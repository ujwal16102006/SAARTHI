from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


# --- Patients ---
class PatientLookupPreVerifyResponse(BaseModel):
    found: bool
    verified: bool = False
    verification_required: bool
    lookup_token: str | None = None
    preferred_language: str | None = None


class PatientVerifiedProfile(BaseModel):
    found: bool = True
    verified: bool = True
    verification_token: str | None = None
    patient_id: UUID
    full_name: str
    masked_mrn: str
    masked_phone: str
    preferred_language: str


class PatientVerifyRequest(BaseModel):
    lookup_token: str | None = None
    phone: str | None = None
    mrn: str | None = None
    dob: date | None = None
    full_name: str | None = None
    phone_last4: str | None = None
    call_id: UUID | None = None


class PatientRegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=24)
    dob: date | None = None
    preferred_language: str = Field(default="en", max_length=24)
    call_id: UUID | None = None


class PatientRegisterResponse(BaseModel):
    patient_id: UUID
    full_name: str
    masked_mrn: str
    masked_phone: str
    preferred_language: str
    verified: bool


# --- Departments ---
class DoctorOut(BaseModel):
    id: UUID
    name: str
    specialization: str
    is_on_duty: bool
    extension: str | None = None


class DepartmentOut(BaseModel):
    id: UUID
    code: str
    name: str
    floor_directions: str
    is_active: bool
    doctors: list[DoctorOut] = []


# --- Slots & Appointments ---
class SlotOut(BaseModel):
    id: UUID
    department_id: UUID
    department_code: str
    doctor_id: UUID
    doctor_name: str
    modality: str
    start_time: datetime
    end_time: datetime
    status: str


class SlotBookRequest(BaseModel):
    call_id: UUID  # Mandatory for all agent-originated bookings
    patient_id: UUID
    slot_id: UUID
    reason: str = Field(default="", max_length=500)


class SlotRescheduleRequest(BaseModel):
    call_id: UUID  # Mandatory for all agent-originated reschedules
    patient_id: UUID
    appointment_id: UUID
    new_slot_id: UUID
    reason: str = Field(default="", max_length=500)
    prep_sent: bool = False


class AdminSlotBookRequest(BaseModel):
    patient_id: UUID
    slot_id: UUID
    reason: str = Field(default="", max_length=500)


class AdminSlotRescheduleRequest(BaseModel):
    patient_id: UUID
    appointment_id: UUID
    new_slot_id: UUID
    reason: str = Field(default="", max_length=500)
    prep_sent: bool = False


class AppointmentOut(BaseModel):
    id: UUID
    patient_id: UUID
    slot_id: UUID
    department_id: UUID
    doctor_id: UUID
    rescheduled_from_id: UUID | None = None
    reason: str
    status: str
    prep_sent: bool
    reminder_scheduled_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


# --- Queue ---
class QueueSummaryOut(BaseModel):
    department_code: str
    department_name: str
    waiting_count: int
    avg_wait_min: int
    dr_on_duty: str


class QueueCheckinRequest(BaseModel):
    department_code: str
    patient_id: UUID | None = None
    estimated_wait_min: int = Field(default=20, ge=1, le=240)


# --- Billing & Reports ---
class BillingReportItem(BaseModel):
    id: UUID
    record_type: str
    title: str
    status: str
    amount_inr: Decimal
    summary: str
    issued_at: datetime


class BillingReportsOut(BaseModel):
    patient_id: UUID
    masked_mrn: str
    masked_phone: str
    items: list[BillingReportItem]


# --- Notify ---
class WhatsAppNotifyRequest(BaseModel):
    patient_id: UUID | None = None
    appointment_id: UUID | None = None
    recipient_phone: str = Field(min_length=8, max_length=24)
    template_type: str = Field(min_length=2, max_length=48)
    message_body: str = Field(min_length=1, max_length=2000)
    scheduled_for: datetime | None = None
    consent_confirmed: bool = True


class NotificationOut(BaseModel):
    id: UUID
    patient_id: UUID | None = None
    appointment_id: UUID | None = None
    channel: str
    recipient_masked: str
    template_type: str
    message_body: str
    delivery_status: str
    scheduled_for: datetime | None = None
    sent_at: datetime | None = None
    provider_sid: str | None = None
    provider_code: str | None = None
    error_detail: str | None = None


# --- Escalate ---
class EscalateRequest(BaseModel):
    call_id: UUID
    patient_id: UUID | None = None
    rule_id: str | None = Field(default=None, max_length=32)
    matched_symptoms: str = Field(default="", max_length=500)
    trigger_type: str = Field(default="Rule engine match (deterministic)", max_length=64)
    llm_risk_label: str = Field(default="HIGH", max_length=24)
    llm_risk_score: float = Field(default=0.9, ge=0.0, le=1.0)
    action_taken: str = Field(default="warm transfer", max_length=64)
    handoff_summary: str = Field(min_length=5, max_length=2000)


class EscalationOut(BaseModel):
    id: UUID
    call_id: UUID
    patient_id: UUID | None = None
    rule_id: str | None = None
    matched_symptoms: str
    trigger_type: str
    llm_risk_label: str
    llm_risk_score: float
    action_taken: str
    assigned_nurse_name: str
    assigned_nurse_ext: str
    handoff_summary: str
    summary_sent_at: datetime
    joined_at: datetime | None = None
    status: str


# --- Calls, Confirmations, Auth & Metrics ---
class CallCreateRequest(BaseModel):
    caller_phone: str = Field(default="Unknown", max_length=24)
    language: str = Field(default="en", max_length=32)
    livekit_room: str | None = None


class CallConfirmBookingRequest(BaseModel):
    patient_name: str = Field(min_length=1, max_length=120)
    department: str = Field(min_length=1, max_length=80)
    doctor: str = Field(min_length=1, max_length=120)
    slot_id: UUID
    slot_time_display: str = Field(min_length=1, max_length=80)
    caller_confirmed: bool = True


class TranscriptTurnCreateRequest(BaseModel):
    speaker: str = Field(pattern="^(caller|saarthi|nurse|supervisor)$")
    text: str = Field(min_length=1)
    language: str | None = None
    offset_sec: int = Field(default=0, ge=0)
    latency_ms: float | None = Field(default=None, ge=0.0)
    latency_mode: str = Field(default="text", pattern="^(text|audio)$")


class TranscriptTurnOut(BaseModel):
    id: UUID
    speaker: str
    text: str
    language: str | None = None
    offset_sec: int
    latency_ms: float | None = None
    latency_mode: str
    created_at: datetime


class ToolCallOut(BaseModel):
    id: UUID
    tool_name: str
    args_summary: str
    status_label: str
    http_status: int | None = None
    duration_ms: int | None = None
    skipped_reason: str | None = None
    created_at: datetime


class CallSummaryOut(BaseModel):
    id: UUID
    livekit_room: str | None = None
    patient_id: UUID | None = None
    caller_phone_masked: str
    current_state: str
    state_path: list[dict[str, Any]]
    language: str
    intent: str | None = None
    status: str
    is_urgent: bool
    is_escalated: bool
    is_verified: bool
    booking_confirmed: bool
    extracted_data: dict[str, Any]
    p50_latency_ms: float | None = None
    p95_latency_ms: float | None = None
    started_at: datetime
    ended_at: datetime | None = None


class CallDetailOut(CallSummaryOut):
    transcripts: list[TranscriptTurnOut] = []
    tool_calls: list[ToolCallOut] = []
    escalation: EscalationOut | None = None


class DashboardMetricsOut(BaseModel):
    live_calls: int | None
    calls_today: int | None
    escalations_today: int | None
    p50_response_latency_ms: float | None
    p95_response_latency_ms: float | None
    sample_count: int = 0
    total_interactions: int = 0
    active_calls_count: int = 0
    total_appointments: int = 0
    todays_appointments: int = 0
    confirmed_appointments: int = 0
    rescheduled_appointments: int = 0
    cancelled_appointments: int = 0
    pending_nurse_alerts: int = 0
    department_queues: list[dict[str, Any]] = []
    recent_appointments: list[dict[str, Any]] = []
    recent_activity: list[dict[str, Any]] = []


class LoginRequest(BaseModel):
    username: str
    password: str


class AuthUserOut(BaseModel):
    username: str
    role: str
    redirect_to: str = "/"
    permissions: list[str] = []


class DemoAccountOut(BaseModel):
    role: str
    title: str
    username: str
    password: str
    route: str
    summary: str


class DemoAccountsResponseOut(BaseModel):
    demo_enabled: bool
    accounts: list[DemoAccountOut] = []


class AdminSlotCancelRequest(BaseModel):
    appointment_id: UUID
    reason: str = Field(default="Cancelled at reception desk", max_length=500)


class AdminAppointmentDetailOut(BaseModel):
    id: UUID
    patient_id: UUID
    patient_name: str
    masked_mrn: str
    masked_phone: str
    department_code: str
    department_name: str
    doctor_name: str
    modality: str
    slot_id: UUID
    start_time: datetime
    end_time: datetime
    status: str
    reason: str
    prep_sent: bool
    rescheduled_from_id: UUID | None = None
    created_at: datetime


class AdminPatientSummaryOut(BaseModel):
    patient_id: UUID
    full_name: str
    masked_mrn: str
    masked_phone: str
    dob: date | None = None
    preferred_language: str


class AdminPatientRegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=24)
    dob: date | None = None
    preferred_language: str = Field(default="en", max_length=24)


class OperationalSettingsOut(BaseModel):
    hospital_name: str
    timezone: str
    voice_provider: str
    llm_model: str
    embedding_model: str
    livekit_configured: bool
    sarvam_configured: bool
    smallest_configured: bool
    twilio_configured: bool
    sip_configured: bool
    auto_reminders_enabled: bool
    emergency_banner: str


class OperationalSettingsUpdate(BaseModel):
    auto_reminders_enabled: bool
    emergency_banner: str = Field(default="", max_length=240)
