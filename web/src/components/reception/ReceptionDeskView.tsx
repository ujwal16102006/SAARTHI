"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { CalendarCheck, CheckCircle2, RefreshCw, Search, UserPlus, X } from "lucide-react";
import { StaffNavBar, StaffSessionInfo } from "@/components/console/StaffNavBar";

interface DoctorInfo {
  id: string;
  name: string;
  specialization: string;
  is_on_duty: boolean;
  extension: string | null;
}

interface DepartmentInfo {
  id: string;
  code: string;
  name: string;
  floor_directions: string;
  is_active: boolean;
  doctors: DoctorInfo[];
}

interface QueueSummary {
  department_code: string;
  department_name: string;
  waiting_count: number;
  avg_wait_min: number;
  dr_on_duty: string;
}

interface PatientSummary {
  patient_id: string;
  full_name: string;
  masked_mrn: string;
  masked_phone: string;
  dob: string | null;
  preferred_language: string;
}

interface SlotItem {
  id: string;
  department_id: string;
  department_code: string;
  doctor_id: string;
  doctor_name: string;
  modality: string;
  start_time: string;
  end_time: string;
  status: string;
}

interface AppointmentDetail {
  id: string;
  patient_id: string;
  patient_name: string;
  masked_mrn: string;
  masked_phone: string;
  department_code: string;
  department_name: string;
  doctor_name: string;
  modality: string;
  slot_id: string;
  start_time: string;
  end_time: string;
  status: string;
  reason: string;
  prep_sent: boolean;
  rescheduled_from_id: string | null;
  created_at: string;
}

function validatePhoneInput(raw: string): string | null {
  const digits = raw.replace(/\D/g, "");
  if (digits.length === 10 && /^[6-9]/.test(digits)) return null;
  if (raw.trim().startsWith("+") && digits.length >= 10 && digits.length <= 15) return null;
  if (digits.length === 12 && digits.startsWith("91") && /^[6-9]/.test(digits[2] || "")) return null;
  return "Enter a valid 10-digit Indian mobile number or +E.164 format.";
}

export function ReceptionDeskView({ initialUser }: { initialUser?: StaffSessionInfo | null } = {}) {
  const [departments, setDepartments] = useState<DepartmentInfo[]>([]);
  const [queues, setQueues] = useState<Record<string, QueueSummary>>({});
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [appointments, setAppointments] = useState<AppointmentDetail[]>([]);
  const [slots, setSlots] = useState<SlotItem[]>([]);

  const [refreshing, setRefreshing] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);
  const [bannerSuccess, setBannerSuccess] = useState<string | null>(null);

  // Booking wizard state
  const [wizardStep, setWizardStep] = useState<1 | 2 | 3>(1);
  const [patientSearch, setPatientSearch] = useState("");
  const [selectedPatient, setSelectedPatient] = useState<PatientSummary | null>(null);
  const [showRegisterForm, setShowRegisterForm] = useState(false);
  const [regName, setRegName] = useState("");
  const [regPhone, setRegPhone] = useState("");
  const [regDob, setRegDob] = useState("");
  const [regLang, setRegLang] = useState("en");
  const [regBusy, setRegBusy] = useState(false);
  const [regError, setRegError] = useState<string | null>(null);

  const [deptFilter, setDeptFilter] = useState("ORTHO");
  const [doctorFilter, setDoctorFilter] = useState("all");
  const [selectedSlot, setSelectedSlot] = useState<SlotItem | null>(null);
  const [reason, setReason] = useState("OPD Consultation");
  const [sendWhatsappConsent, setSendWhatsappConsent] = useState(false);
  const [whatsappPhoneOverride, setWhatsappPhoneOverride] = useState("");
  const [bookingBusy, setBookingBusy] = useState(false);
  const [bookedConfirmation, setBookedConfirmation] = useState<{
    appointmentId: string;
    patientName: string;
    mrn: string;
    department: string;
    doctor: string;
    slotTime: string;
    whatsappStatus?: string;
    whatsappError?: string;
  } | null>(null);

  // Appointments filters & modals
  const [apptSearch, setApptSearch] = useState("");
  const [apptStatusFilter, setApptStatusFilter] = useState("all");
  const [rescheduleTarget, setRescheduleTarget] = useState<AppointmentDetail | null>(null);
  const [rescheduleSlots, setRescheduleSlots] = useState<SlotItem[]>([]);
  const [rescheduleNewSlot, setRescheduleNewSlot] = useState<SlotItem | null>(null);
  const [rescheduleBusy, setRescheduleBusy] = useState(false);
  const [cancelTarget, setCancelTarget] = useState<AppointmentDetail | null>(null);
  const [cancelBusy, setCancelBusy] = useState(false);
  const [checkinBusyDept, setCheckinBusyDept] = useState<string | null>(null);

  const loadSlots = useCallback(async (dept: string) => {
    const res = await fetch(
      `/api/v1/slots?department=${encodeURIComponent(dept)}&only_available=true`,
      { cache: "no-store" },
    );
    if (res.ok) {
      setSlots(await res.json());
    }
  }, []);

  const loadPatients = useCallback(async (q?: string) => {
    const queryStr = q ? `?q=${encodeURIComponent(q)}` : "";
    const res = await fetch(`/api/v1/admin/patients${queryStr}`, { cache: "no-store" });
    if (res.ok) {
      setPatients(await res.json());
    }
  }, []);

  const loadAppointments = useCallback(async () => {
    const res = await fetch("/api/v1/admin/appointments", { cache: "no-store" });
    if (res.ok) {
      setAppointments(await res.json());
    }
  }, []);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    setBannerError(null);
    try {
      const [deptRes] = await Promise.all([
        fetch("/api/v1/departments", { cache: "no-store" }),
        loadPatients(patientSearch),
        loadAppointments(),
        loadSlots(deptFilter),
      ]);
      if (deptRes.ok) {
        const deptList = (await deptRes.json()) as DepartmentInfo[];
        setDepartments(deptList);
        const queueEntries = await Promise.all(
          deptList.map(async (d) => {
            const qRes = await fetch(`/api/v1/queue?department=${d.code}`, { cache: "no-store" });
            return qRes.ok ? ([d.code, await qRes.json()] as const) : null;
          }),
        );
        const qMap: Record<string, QueueSummary> = {};
        for (const entry of queueEntries) {
          if (entry) qMap[entry[0]] = entry[1];
        }
        setQueues(qMap);
      }
    } catch {
      setBannerError("Failed to load reception desk data from backend.");
    } finally {
      setRefreshing(false);
    }
  }, [deptFilter, loadAppointments, loadPatients, loadSlots, patientSearch]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  async function handleDepartmentSwitch(code: string) {
    setDeptFilter(code);
    setDoctorFilter("all");
    setSelectedSlot(null);
    await loadSlots(code);
  }

  async function handleRegisterPatient(e: FormEvent) {
    e.preventDefault();
    setRegError(null);
    setBannerSuccess(null);

    if (regName.trim().length < 2) {
      setRegError("Full name must be at least 2 characters.");
      return;
    }
    const phoneErr = validatePhoneInput(regPhone);
    if (phoneErr) {
      setRegError(phoneErr);
      return;
    }
    if (regDob && new Date(regDob) > new Date()) {
      setRegError("Date of birth cannot be in the future.");
      return;
    }

    setRegBusy(true);
    try {
      const res = await fetch("/api/v1/admin/patients/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          full_name: regName.trim(),
          phone: regPhone.trim(),
          dob: regDob || null,
          preferred_language: regLang,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setRegError(
          typeof err?.detail === "string"
            ? err.detail
            : "Registration failed. Check fields and try again.",
        );
        return;
      }
      const created = (await res.json()) as PatientSummary;
      setSelectedPatient(created);
      setWhatsappPhoneOverride(regPhone.trim());
      setShowRegisterForm(false);
      setRegName("");
      setRegPhone("");
      setRegDob("");
      setBannerSuccess(`Patient registered: ${created.full_name} (${created.masked_mrn})`);
      await loadPatients();
      setWizardStep(2);
    } catch {
      setRegError("Unable to reach registration endpoint.");
    } finally {
      setRegBusy(false);
    }
  }

  async function handleConfirmBooking() {
    if (!selectedPatient || !selectedSlot || bookingBusy) return;
    if (sendWhatsappConsent) {
      const phoneErr = validatePhoneInput(whatsappPhoneOverride);
      if (phoneErr) {
        setBannerError(`WhatsApp destination invalid: ${phoneErr}`);
        return;
      }
    }

    const slotSnapshot = selectedSlot;
    const patientSnapshot = selectedPatient;
    setBookingBusy(true);
    setBannerError(null);
    setBookedConfirmation(null);
    try {
      const res = await fetch("/api/v1/admin/slots/book", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          patient_id: patientSnapshot.patient_id,
          slot_id: slotSnapshot.id,
          reason: reason.trim() || "Desk OPD Booking",
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setBannerError(
          typeof err?.detail === "string"
            ? `${err.detail} — available slots refreshed.`
            : "Slot unavailable — refreshed available slots.",
        );
        setSelectedSlot(null);
        await loadSlots(deptFilter);
        return;
      }

      const appt = await res.json();
      let waStatus: string | undefined;
      let waError: string | undefined;
      if (sendWhatsappConsent && whatsappPhoneOverride.trim()) {
        const nRes = await fetch("/api/v1/notify/whatsapp", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            patient_id: patientSnapshot.patient_id,
            appointment_id: appt.id,
            recipient_phone: whatsappPhoneOverride.trim(),
            template_type: "booking_confirmation",
            consent_confirmed: true,
            message_body: `Appointment confirmed with ${slotSnapshot.doctor_name} (${slotSnapshot.department_code}) at ${new Date(slotSnapshot.start_time).toUTCString()}.`,
          }),
        });
        if (nRes.ok) {
          const nJson = await nRes.json();
          waStatus = nJson.delivery_status;
          if (nJson.delivery_status === "failed") {
            waError = nJson.error_detail || "Twilio delivery failed";
          }
        } else {
          const nErr = await nRes.json().catch(() => ({}));
          waStatus = "failed";
          waError = typeof nErr?.detail === "string" ? nErr.detail : "WhatsApp notification failed";
        }
      }

      const formattedTime = new Date(slotSnapshot.start_time).toUTCString().replace(":00 GMT", " UTC");
      setBookedConfirmation({
        appointmentId: String(appt.id),
        patientName: patientSnapshot.full_name,
        mrn: patientSnapshot.masked_mrn,
        department: `${slotSnapshot.department_code} (${slotSnapshot.modality})`,
        doctor: slotSnapshot.doctor_name,
        slotTime: formattedTime,
        whatsappStatus: waStatus,
        whatsappError: waError,
      });
      setSelectedSlot(null);
      await Promise.all([loadSlots(deptFilter), loadAppointments()]);
    } catch {
      setBannerError("Network error while creating appointment.");
    } finally {
      setBookingBusy(false);
    }
  }

  function bookAnother() {
    setBookedConfirmation(null);
    setSelectedSlot(null);
    setBannerError(null);
    setWizardStep(1);
  }

  function resetWizard() {
    setWizardStep(1);
    setSelectedPatient(null);
    setSelectedSlot(null);
    setBookedConfirmation(null);
    setBannerError(null);
    setSendWhatsappConsent(false);
    setWhatsappPhoneOverride("");
  }

  async function openRescheduleModal(appt: AppointmentDetail) {
    setRescheduleTarget(appt);
    setRescheduleNewSlot(null);
    setBannerError(null);
    const res = await fetch(
      `/api/v1/slots?department=${encodeURIComponent(appt.department_code)}&only_available=true`,
      { cache: "no-store" },
    );
    if (res.ok) {
      setRescheduleSlots(await res.json());
    }
  }

  async function handleConfirmReschedule() {
    if (!rescheduleTarget || !rescheduleNewSlot) return;
    setRescheduleBusy(true);
    setBannerError(null);
    try {
      const res = await fetch("/api/v1/admin/slots/reschedule", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          patient_id: rescheduleTarget.patient_id,
          appointment_id: rescheduleTarget.id,
          new_slot_id: rescheduleNewSlot.id,
          reason: "Rescheduled at reception desk",
          prep_sent: true,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setBannerError(typeof err?.detail === "string" ? err.detail : "Reschedule failed — refreshing slots.");
        const sRes = await fetch(
          `/api/v1/slots?department=${encodeURIComponent(rescheduleTarget.department_code)}&only_available=true`,
          { cache: "no-store" },
        );
        if (sRes.ok) setRescheduleSlots(await sRes.json());
        setRescheduleNewSlot(null);
        return;
      }
      const successMsg = `Appointment rescheduled cleanly to ${new Date(rescheduleNewSlot.start_time).toUTCString()}.`;
      await Promise.all([loadAppointments(), loadSlots(deptFilter)]);
      setBannerSuccess(successMsg);
      setRescheduleTarget(null);
      setRescheduleNewSlot(null);
    } finally {
      setRescheduleBusy(false);
    }
  }

  async function handleConfirmCancel() {
    if (!cancelTarget) return;
    setCancelBusy(true);
    setBannerError(null);
    try {
      const res = await fetch("/api/v1/admin/slots/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          appointment_id: cancelTarget.id,
          reason: "Cancelled at reception desk",
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setBannerError(typeof err?.detail === "string" ? err.detail : "Unable to cancel appointment.");
        return;
      }
      const cancelMsg = `Cancelled appointment for ${cancelTarget.patient_name}; slot released.`;
      await Promise.all([loadAppointments(), loadSlots(deptFilter)]);
      setBannerSuccess(cancelMsg);
      setCancelTarget(null);
    } finally {
      setCancelBusy(false);
    }
  }

  async function handleWalkinCheckin(deptCode: string) {
    setCheckinBusyDept(deptCode);
    try {
      const res = await fetch("/api/v1/queue/checkin", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ department_code: deptCode, estimated_wait_min: 15 }),
      });
      if (res.ok) {
        const updated = (await res.json()) as QueueSummary;
        setQueues((prev) => ({ ...prev, [deptCode]: updated }));
        setBannerSuccess(`Checked walk-in patient into ${updated.department_name} queue.`);
      } else {
        setBannerError("Walk-in check-in failed.");
      }
    } finally {
      setCheckinBusyDept(null);
    }
  }

  const activeDepartmentDoctors = useMemo(
    () => departments.find((d) => d.code === deptFilter)?.doctors ?? [],
    [departments, deptFilter],
  );

  const filteredSlots = useMemo(
    () => slots.filter((s) => doctorFilter === "all" || s.doctor_id === doctorFilter),
    [doctorFilter, slots],
  );

  const filteredAppointments = useMemo(() => {
    const q = apptSearch.trim().toLowerCase();
    return appointments.filter((a) => {
      if (apptStatusFilter !== "all" && a.status !== apptStatusFilter) return false;
      if (!q) return true;
      return `${a.patient_name} ${a.masked_mrn} ${a.department_name} ${a.doctor_name}`
        .toLowerCase()
        .includes(q);
    });
  }, [appointments, apptSearch, apptStatusFilter]);

  return (
    <main className="min-h-screen bg-saarthi-page p-4 md:p-6">
      <div className="max-w-[1440px] mx-auto space-y-5">
        <StaffNavBar initialUser={initialUser} />

        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-[24px] font-bold text-saarthi-textPrimary m-0">
              Saarthi<span className="text-saarthi-red">.</span> Reception & Appointment Desk
            </h1>
            <p className="text-[13px] text-saarthi-textMuted m-0">
              Patient Registration, Transactional Slot Booking, Rescheduling & Department Queues
            </p>
          </div>
          <button
            type="button"
            disabled={refreshing}
            onClick={() => void refreshAll()}
            className="inline-flex items-center gap-1.5 h-[36px] px-4 rounded-[8px] bg-saarthi-panel border border-saarthi-border text-[12.5px] text-saarthi-textPrimary hover:border-[#42424E] disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`} />
            <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
          </button>
        </header>

        {bannerError && (
          <div role="alert" className="rounded-[8px] bg-saarthi-alertBg border border-saarthi-red px-4 py-2.5 text-[12.5px] text-saarthi-alertTitle flex items-center justify-between gap-2">
            <span>{bannerError}</span>
            <button type="button" onClick={() => setBannerError(null)} aria-label="Close">
              <X className="w-4 h-4" />
            </button>
          </div>
        )}

        {bannerSuccess && (
          <div className="rounded-[8px] bg-saarthi-greenBg border border-saarthi-greenText/40 px-4 py-2.5 text-[12.5px] text-saarthi-greenText flex items-center justify-between gap-2">
            <span>{bannerSuccess}</span>
            <button type="button" onClick={() => setBannerSuccess(null)} aria-label="Close">
              <X className="w-4 h-4" />
            </button>
          </div>
        )}

        {/* Department Availability & Queue Check-In */}
        <section aria-label="Department Availability" className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {departments.map((d) => {
            const q = queues[d.code];
            return (
              <div
                key={d.id}
                className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-4 flex flex-col justify-between gap-3"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[14px] font-semibold text-saarthi-textPrimary">{d.name}</span>
                    <span className="px-2 py-0.5 rounded bg-saarthi-card text-[11px] font-mono text-saarthi-chipNeutralText">
                      {d.code}
                    </span>
                  </div>
                  <p className="text-[11.5px] text-saarthi-textMuted mt-1 mb-2">{d.floor_directions}</p>
                  <div className="text-[12px] text-saarthi-textPrimary space-y-0.5">
                    {d.doctors.map((doc) => (
                      <div key={doc.id} className="flex justify-between">
                        <span>{doc.name}</span>
                        <span className="text-saarthi-greenText">
                          {doc.is_on_duty ? `On duty · Ext ${doc.extension || "-"}` : "Off duty"}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="pt-2 border-t border-saarthi-border flex items-center justify-between text-[12px]">
                  <span className="text-saarthi-textMuted">
                    Queue: <strong className="text-saarthi-textPrimary">{q ? q.waiting_count : "—"}</strong> waiting
                    {q ? ` (${q.avg_wait_min}m)` : ""}
                  </span>
                  <button
                    type="button"
                    disabled={checkinBusyDept === d.code}
                    onClick={() => void handleWalkinCheckin(d.code)}
                    className="px-2.5 py-1 rounded-[6px] bg-saarthi-card border border-saarthi-cardBorder text-[11.5px] text-saarthi-textPrimary hover:border-saarthi-red disabled:opacity-50"
                  >
                    {checkinBusyDept === d.code ? "..." : "Check-in"}
                  </button>
                </div>
              </div>
            );
          })}
        </section>

        <div className="grid grid-cols-1 xl:grid-cols-[540px_1fr] gap-5 items-start">
          {/* Booking & Registration Wizard */}
          <section className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-5 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <CalendarCheck className="w-4 h-4 text-saarthi-red" />
                <h2 className="text-[15px] font-semibold text-saarthi-textPrimary m-0">
                  Book Appointment · Step {wizardStep} of 3
                </h2>
              </div>
              <button
                type="button"
                onClick={resetWizard}
                className="text-[11.5px] px-2.5 py-1 rounded bg-saarthi-card border border-saarthi-cardBorder text-saarthi-textMuted hover:text-white"
              >
                Close
              </button>
            </div>

            {wizardStep === 1 && (
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12px] font-medium text-saarthi-textMuted">
                    1. Select Existing Patient or Register New
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setShowRegisterForm((prev) => !prev);
                      setRegError(null);
                    }}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[6px] bg-saarthi-card border border-saarthi-cardBorder text-[11.5px] text-saarthi-textPrimary hover:border-saarthi-red"
                  >
                    <UserPlus className="w-3.5 h-3.5" />
                    <span>{showRegisterForm ? "Back to Search" : "New Patient Registration"}</span>
                  </button>
                </div>

                {showRegisterForm ? (
                  <form onSubmit={(e) => void handleRegisterPatient(e)} className="space-y-3 bg-saarthi-card border border-saarthi-cardBorder rounded-[10px] p-4">
                    <div>
                      <label htmlFor="reg-name" className="block text-[11.5px] text-saarthi-textMuted mb-1">
                        Full Name *
                      </label>
                      <input
                        id="reg-name"
                        type="text"
                        required
                        value={regName}
                        onChange={(e) => setRegName(e.target.value)}
                        placeholder="e.g. Ananya Sharma"
                        className="w-full h-[36px] rounded-[7px] bg-saarthi-panel border border-saarthi-border px-3 text-[13px] text-saarthi-textPrimary"
                      />
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label htmlFor="reg-phone" className="block text-[11.5px] text-saarthi-textMuted mb-1">
                          Mobile Number *
                        </label>
                        <input
                          id="reg-phone"
                          type="tel"
                          required
                          value={regPhone}
                          onChange={(e) => setRegPhone(e.target.value)}
                          placeholder="+919876543210"
                          className="w-full h-[36px] rounded-[7px] bg-saarthi-panel border border-saarthi-border px-3 text-[13px] text-saarthi-textPrimary"
                        />
                      </div>
                      <div>
                        <label htmlFor="reg-dob" className="block text-[11.5px] text-saarthi-textMuted mb-1">
                          Date of Birth
                        </label>
                        <input
                          id="reg-dob"
                          type="date"
                          value={regDob}
                          onChange={(e) => setRegDob(e.target.value)}
                          className="w-full h-[36px] rounded-[7px] bg-saarthi-panel border border-saarthi-border px-3 text-[13px] text-saarthi-textPrimary"
                        />
                      </div>
                    </div>
                    <div>
                      <label htmlFor="reg-lang" className="block text-[11.5px] text-saarthi-textMuted mb-1">
                        Preferred Language
                      </label>
                      <select
                        id="reg-lang"
                        value={regLang}
                        onChange={(e) => setRegLang(e.target.value)}
                        className="w-full h-[36px] rounded-[7px] bg-saarthi-panel border border-saarthi-border px-3 text-[13px] text-saarthi-textPrimary"
                      >
                        <option value="en">English</option>
                        <option value="hinglish">Hinglish</option>
                        <option value="hi">Hindi</option>
                        <option value="te">Telugu</option>
                      </select>
                    </div>
                    {regError && (
                      <div className="rounded bg-saarthi-alertBg border border-saarthi-red px-3 py-2 text-[12px] text-saarthi-alertTitle">
                        {regError}
                      </div>
                    )}
                    <button
                      type="submit"
                      disabled={regBusy}
                      className="w-full h-[36px] rounded-[8px] bg-saarthi-red hover:bg-saarthi-redHover text-white text-[13px] font-semibold disabled:opacity-50"
                    >
                      {regBusy ? "Submitting registration..." : "Submit registration"}
                    </button>
                  </form>
                ) : (
                  <>
                    <div className="flex gap-2">
                      <div className="relative flex-1">
                        <Search className="w-3.5 h-3.5 text-saarthi-textMuted absolute left-3 top-1/2 -translate-y-1/2" />
                        <input
                          type="text"
                          value={patientSearch}
                          onChange={(e) => {
                            setPatientSearch(e.target.value);
                            void loadPatients(e.target.value);
                          }}
                          placeholder="Search name or MRN (e.g. Lakshmi, MRN-3108)..."
                          className="w-full h-[36px] pl-8 pr-3 rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder text-[12.5px] text-saarthi-textPrimary"
                        />
                      </div>
                    </div>

                    <div className="max-h-[240px] overflow-y-auto space-y-2 pr-1">
                      {patients.length === 0 ? (
                        <div className="text-[12.5px] text-saarthi-textMuted p-3 bg-saarthi-card rounded-[8px]">
                          No matching patients found.
                        </div>
                      ) : (
                        patients.map((p) => {
                          const isSel = selectedPatient?.patient_id === p.patient_id;
                          return (
                            <button
                              key={p.patient_id}
                              type="button"
                              onClick={() => setSelectedPatient(p)}
                              className={`w-full text-left rounded-[8px] border p-3 transition-colors ${
                                isSel
                                  ? "bg-saarthi-urgentCard border-saarthi-red"
                                  : "bg-saarthi-card border-saarthi-cardBorder hover:border-[#42424E]"
                              }`}
                            >
                              <div className="flex items-center justify-between text-[13px] font-semibold text-saarthi-textPrimary">
                                <span>{p.full_name}</span>
                                <span className="font-mono text-[11px] text-saarthi-textMuted">{p.masked_mrn}</span>
                              </div>
                              <div className="text-[11.5px] text-saarthi-textMuted mt-0.5">
                                {p.masked_phone} · Lang: {p.preferred_language}
                                {p.dob ? ` · DOB: ${p.dob}` : ""}
                              </div>
                            </button>
                          );
                        })
                      )}
                    </div>

                    <button
                      type="button"
                      disabled={!selectedPatient}
                      onClick={() => setWizardStep(2)}
                      className="w-full h-[36px] rounded-[8px] bg-saarthi-red hover:bg-saarthi-redHover disabled:opacity-45 text-white text-[13px] font-semibold"
                    >
                      Continue
                    </button>
                  </>
                )}
              </div>
            )}

            {wizardStep === 2 && (
              <div className="space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-[11px] text-saarthi-textMuted mb-1">Department</label>
                    <select
                      aria-label="Department"
                      value={deptFilter}
                      onChange={(e) => void handleDepartmentSwitch(e.target.value)}
                      className="w-full h-[36px] rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder px-2.5 text-[12.5px] text-saarthi-textPrimary"
                    >
                      {departments.map((d) => (
                        <option key={d.code} value={d.code}>
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] text-saarthi-textMuted mb-1">Doctor</label>
                    <select
                      aria-label="Doctor"
                      value={doctorFilter}
                      onChange={(e) => setDoctorFilter(e.target.value)}
                      className="w-full h-[36px] rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder px-2.5 text-[12.5px] text-saarthi-textPrimary"
                    >
                      <option value="all">All doctors</option>
                      {activeDepartmentDoctors.map((doc) => (
                        <option key={doc.id} value={doc.id}>
                          {doc.name}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="flex items-center justify-between text-[12px] text-saarthi-textMuted">
                  <span>Available Slots ({filteredSlots.length})</span>
                  <button
                    type="button"
                    onClick={() => void loadSlots(deptFilter)}
                    className="text-saarthi-textPrimary hover:underline"
                  >
                    Refresh Slots
                  </button>
                </div>

                <div className="max-h-[240px] overflow-y-auto space-y-2 pr-1">
                  {filteredSlots.length === 0 ? (
                    <div className="p-3 rounded-[8px] bg-saarthi-card text-[12.5px] text-saarthi-textMuted">
                      No open slots for this department/doctor.
                    </div>
                  ) : (
                    filteredSlots.map((s) => {
                      const isSel = selectedSlot?.id === s.id;
                      const when = new Date(s.start_time).toUTCString().replace(":00 GMT", " UTC");
                      return (
                        <div
                          key={s.id}
                          className={`rounded-[8px] border p-2.5 flex items-center justify-between gap-2 ${
                            isSel
                              ? "bg-saarthi-urgentCard border-saarthi-red"
                              : "bg-saarthi-card border-saarthi-cardBorder"
                          }`}
                        >
                          <div className="min-w-0">
                            <div className="text-[12.5px] font-semibold text-saarthi-textPrimary">
                              {s.doctor_name} · {s.modality}
                            </div>
                            <div className="text-[11.5px] text-saarthi-textMuted">{when}</div>
                          </div>
                          <button
                            type="button"
                            onClick={() => setSelectedSlot(s)}
                            className={`px-3 h-[30px] rounded-[6px] text-[12px] font-semibold shrink-0 ${
                              isSel
                                ? "bg-saarthi-red text-white"
                                : "bg-saarthi-panel border border-saarthi-border text-saarthi-textPrimary"
                            }`}
                          >
                            {isSel ? "Selected" : "Select slot"}
                          </button>
                        </div>
                      );
                    })
                  )}
                </div>

                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setWizardStep(1)}
                    className="h-[36px] px-4 rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder text-[13px] text-saarthi-textPrimary"
                  >
                    Back
                  </button>
                  <button
                    type="button"
                    disabled={!selectedSlot}
                    onClick={() => setWizardStep(3)}
                    className="flex-1 h-[36px] rounded-[8px] bg-saarthi-red hover:bg-saarthi-redHover disabled:opacity-45 text-white text-[13px] font-semibold"
                  >
                    Continue
                  </button>
                </div>
              </div>
            )}

            {wizardStep === 3 && bookedConfirmation && (
              <div className="space-y-3">
                <div className="rounded-[10px] bg-saarthi-greenBg border border-saarthi-greenText/50 p-4 space-y-1.5 text-[12.5px] text-saarthi-greenText">
                  <div className="flex items-center gap-2 font-semibold text-[13.5px]">
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                    <span>
                      Appointment booked successfully (ID: {bookedConfirmation.appointmentId.slice(0, 8)})
                    </span>
                  </div>
                  <div>
                    Patient: {bookedConfirmation.patientName} ({bookedConfirmation.mrn})
                  </div>
                  <div>
                    Department: {bookedConfirmation.department} · Doctor: {bookedConfirmation.doctor}
                  </div>
                  <div>Date & Time: {bookedConfirmation.slotTime}</div>
                  {bookedConfirmation.whatsappStatus && (
                    <div
                      className={
                        bookedConfirmation.whatsappStatus === "failed"
                          ? "text-saarthi-alertTitle font-medium"
                          : ""
                      }
                    >
                      WhatsApp status: {bookedConfirmation.whatsappStatus}
                      {bookedConfirmation.whatsappError ? ` (${bookedConfirmation.whatsappError})` : ""}
                    </div>
                  )}
                </div>

                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={bookAnother}
                    className="flex-1 h-[36px] rounded-[8px] bg-saarthi-red hover:bg-saarthi-redHover text-white text-[13px] font-semibold"
                  >
                    Book Another
                  </button>
                  <button
                    type="button"
                    onClick={resetWizard}
                    className="h-[36px] px-4 rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder text-[13px] text-saarthi-textPrimary"
                  >
                    Close
                  </button>
                </div>
              </div>
            )}

            {wizardStep === 3 && !bookedConfirmation && selectedPatient && selectedSlot && (
              <div className="space-y-3">
                <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[10px] p-4 space-y-1.5 text-[12.5px]">
                  <div className="font-semibold text-saarthi-textPrimary">Confirm Appointment Details</div>
                  <div>Patient: {selectedPatient.full_name} ({selectedPatient.masked_mrn})</div>
                  <div>Department: {selectedSlot.department_code} ({selectedSlot.modality})</div>
                  <div>Doctor: {selectedSlot.doctor_name}</div>
                  <div>Date & Time: {new Date(selectedSlot.start_time).toUTCString().replace(":00 GMT", " UTC")}</div>
                </div>

                <div>
                  <label className="block text-[11.5px] text-saarthi-textMuted mb-1">Visit Reason</label>
                  <input
                    type="text"
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    className="w-full h-[36px] rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder px-3 text-[12.5px] text-saarthi-textPrimary"
                  />
                </div>

                <div className="bg-saarthi-card border border-saarthi-cardBorder rounded-[8px] p-3 space-y-2">
                  <label className="flex items-center gap-2 text-[12px] text-saarthi-textPrimary">
                    <input
                      type="checkbox"
                      checked={sendWhatsappConsent}
                      onChange={(e) => setSendWhatsappConsent(e.target.checked)}
                    />
                    <span>Send WhatsApp confirmation (Patient verbal/written consent obtained)</span>
                  </label>
                  {sendWhatsappConsent && (
                    <input
                      type="tel"
                      value={whatsappPhoneOverride}
                      onChange={(e) => setWhatsappPhoneOverride(e.target.value)}
                      placeholder="Destination mobile (+9198...)"
                      className="w-full h-[34px] rounded-[6px] bg-saarthi-panel border border-saarthi-border px-2.5 text-[12.5px] text-saarthi-textPrimary"
                    />
                  )}
                </div>

                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setWizardStep(2)}
                    className="h-[36px] px-4 rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder text-[13px] text-saarthi-textPrimary"
                  >
                    Back
                  </button>
                  <button
                    type="button"
                    disabled={bookingBusy}
                    onClick={() => void handleConfirmBooking()}
                    className="flex-1 h-[36px] rounded-[8px] bg-saarthi-red hover:bg-saarthi-redHover disabled:opacity-50 text-white text-[13px] font-semibold"
                  >
                    {bookingBusy ? "Booking..." : "Confirm booking"}
                  </button>
                </div>
              </div>
            )}
          </section>

          {/* Appointments Ledger */}
          <section className="bg-saarthi-panel border border-saarthi-border rounded-[12px] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-[15px] font-semibold text-saarthi-textPrimary m-0">
                Hospital Appointments ({filteredAppointments.length})
              </h2>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  value={apptSearch}
                  onChange={(e) => setApptSearch(e.target.value)}
                  placeholder="Filter patient, MRN, doctor..."
                  className="h-[32px] px-3 rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder text-[12px] text-saarthi-textPrimary"
                />
                <select
                  aria-label="Appointment status filter"
                  value={apptStatusFilter}
                  onChange={(e) => setApptStatusFilter(e.target.value)}
                  className="h-[32px] px-2.5 rounded-[7px] bg-saarthi-card border border-saarthi-cardBorder text-[12px] text-saarthi-textPrimary"
                >
                  <option value="all">All statuses</option>
                  <option value="confirmed">Confirmed</option>
                  <option value="rescheduled">Rescheduled</option>
                  <option value="cancelled">Cancelled</option>
                </select>
              </div>
            </div>

            {filteredAppointments.length === 0 ? (
              <div className="p-4 rounded-[8px] bg-saarthi-card text-[12.5px] text-saarthi-textMuted">
                No appointments match the current filter.
              </div>
            ) : (
              <div className="space-y-2.5 max-h-[540px] overflow-y-auto pr-1">
                {filteredAppointments.map((a) => (
                  <div
                    key={a.id}
                    className="rounded-[10px] bg-saarthi-card border border-saarthi-cardBorder p-3.5 flex flex-wrap items-center justify-between gap-3"
                  >
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2 text-[13px] font-semibold text-saarthi-textPrimary">
                        <span>{a.patient_name}</span>
                        <span className="font-mono text-[11px] text-saarthi-textMuted">{a.masked_mrn}</span>
                        <span
                          className={`px-2 py-0.5 rounded text-[10.5px] uppercase ${
                            a.status === "confirmed"
                              ? "bg-saarthi-greenBg text-saarthi-greenText"
                              : a.status === "cancelled"
                                ? "bg-saarthi-alertBg text-saarthi-alertTitle"
                                : "bg-saarthi-amberBg text-saarthi-amberText"
                          }`}
                        >
                          {a.status}
                        </span>
                      </div>
                      <div className="text-[12px] text-saarthi-textMuted">
                        {a.department_name} ({a.modality}) · {a.doctor_name} ·{" "}
                        {new Date(a.start_time).toUTCString().replace(":00 GMT", " UTC")}
                      </div>
                      {a.reason && <div className="text-[11.5px] text-saarthi-textMuted">Reason: {a.reason}</div>}
                    </div>

                    {a.status === "confirmed" && (
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void openRescheduleModal(a)}
                          className="h-[30px] px-3 rounded-[6px] bg-saarthi-panel border border-saarthi-border text-[12px] text-saarthi-textPrimary hover:border-saarthi-red"
                        >
                          Reschedule appointment
                        </button>
                        <button
                          type="button"
                          onClick={() => setCancelTarget(a)}
                          className="h-[30px] px-3 rounded-[6px] bg-saarthi-alertBg border border-saarthi-red/60 text-[12px] text-saarthi-alertTitle"
                        >
                          Cancel booking
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>

      {/* Reschedule Modal */}
      {rescheduleTarget && (
        <div role="dialog" aria-modal="true" className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-[500px] bg-saarthi-panel border border-saarthi-border rounded-[12px] p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-[15px] font-semibold text-saarthi-textPrimary m-0">
                Reschedule · {rescheduleTarget.patient_name} ({rescheduleTarget.department_code})
              </h3>
              <button type="button" onClick={() => setRescheduleTarget(null)} aria-label="Close">
                <X className="w-4 h-4 text-saarthi-textMuted" />
              </button>
            </div>
            <div className="max-h-[240px] overflow-y-auto space-y-2">
              {rescheduleSlots.length === 0 ? (
                <p className="text-[12.5px] text-saarthi-textMuted">No open slots available in {rescheduleTarget.department_name}.</p>
              ) : (
                rescheduleSlots.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setRescheduleNewSlot(s)}
                    className={`w-full text-left rounded-[8px] border p-2.5 text-[12px] ${
                      rescheduleNewSlot?.id === s.id
                        ? "bg-saarthi-urgentCard border-saarthi-red"
                        : "bg-saarthi-card border-saarthi-cardBorder"
                    }`}
                  >
                    <div className="font-semibold text-saarthi-textPrimary">{s.doctor_name} · {s.modality}</div>
                    <div className="text-saarthi-textMuted">{new Date(s.start_time).toUTCString().replace(":00 GMT", " UTC")}</div>
                  </button>
                ))
              )}
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setRescheduleTarget(null)}
                className="h-[34px] px-4 rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder text-[12.5px]"
              >
                Close
              </button>
              <button
                type="button"
                disabled={!rescheduleNewSlot || rescheduleBusy}
                onClick={() => void handleConfirmReschedule()}
                className="h-[34px] px-4 rounded-[8px] bg-saarthi-red text-white text-[12.5px] font-semibold disabled:opacity-45"
              >
                {rescheduleBusy ? "Rescheduling..." : "Confirm Reschedule"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Cancel Confirmation Modal */}
      {cancelTarget && (
        <div role="dialog" aria-modal="true" className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-[420px] bg-saarthi-panel border border-saarthi-border rounded-[12px] p-5 space-y-4">
            <h3 className="text-[15px] font-semibold text-saarthi-alertTitle m-0">Cancel Appointment?</h3>
            <p className="text-[12.5px] text-saarthi-textMuted m-0">
              Cancel {cancelTarget.department_name} booking for {cancelTarget.patient_name} ({cancelTarget.masked_mrn}) and release the slot?
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setCancelTarget(null)}
                className="h-[34px] px-4 rounded-[8px] bg-saarthi-card border border-saarthi-cardBorder text-[12.5px]"
              >
                Close
              </button>
              <button
                type="button"
                disabled={cancelBusy}
                onClick={() => void handleConfirmCancel()}
                className="h-[34px] px-4 rounded-[8px] bg-saarthi-red text-white text-[12.5px] font-semibold disabled:opacity-45"
              >
                {cancelBusy ? "Cancelling..." : "Confirm Cancel"}
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
