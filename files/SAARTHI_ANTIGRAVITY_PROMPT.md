# Saarthi: build specification for Antigravity

## How to work
- Read this whole file and look at `saarthi_console_reference.png` before doing anything.
- First produce a plan and wait for my approval. Then build ONE phase at a time (section 9). After each phase, run it, test it, show me the result, and stop.
- Never hardcode keys. Use `.env`, ship `.env.example`, keep `.env` in `.gitignore`.
- Check current official docs for LiveKit Agents and the Sarvam plugin before writing voice code; do not rely on memory. Pin versions.
- Never report something as working unless you ran it. Label anything simulated.

## 1. Product
Saarthi is a voice-first AI hospital receptionist for a fictional "Demo Multi-Specialty Hospital". It runs the patient journey: classify, verify, intake, book, prepare, coordinate, follow-up. It is an operations layer, NOT a doctor: it never diagnoses or advises treatment. Any red flag or caller distress stops booking and hands the call to a triage nurse with a summary. A human is always reachable.

## 2. Stack and layout
- `agent/`: Python 3.11, LiveKit Agents + Sarvam plugin (`livekit-agents[sarvam]>=1.9.0,<2`)
- `api/`: FastAPI, WebSocket event stream
- `web/`: Next.js + TypeScript + Tailwind
- `docker-compose.yml`: Postgres with pgvector, Redis
- STT: Sarvam `saaras:v4` realtime. TTS: Sarvam `bulbul:v4-flash`, voice chosen per language (take valid persona IDs from Sarvam's Voices page). Model names come from env.
- Turn detection from STT, `vad=None`, barge-in enabled.
- LLM: any OpenAI-compatible endpoint via `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`; fallback option Sarvam's conversational LLM. Pick the faster one for voice.
- RAG embeddings: a local multilingual embedding model (no extra key).

## 3. Journey state machine (deterministic, 12 states, persisted)
GREETING, CLASSIFY, VERIFY, REGISTER, INTAKE, BOOK, PREPARE, COORDINATE, FOLLOWUP, ESCALATE, HUMAN_TAKEOVER, ENDED.
- Code decides transitions; the LLM only extracts data and words the replies.
- ESCALATE is reachable from every state and blocks `book_appointment`.
- Confirm name, department, doctor, date and time aloud before writing a booking.
- State survives a dropped call (Redis for live session, Postgres for history).

## 4. Seven mock hospital APIs (FastAPI, seeded, with /docs)
patients (lookup/register), departments, slots (list/book/reschedule; no double booking), queue, billing-reports, notify (WhatsApp), escalate.
Verify identity before revealing any report or billing data. Mask phone numbers and MRNs in logs and UI.

## 5. Safety engine
- Rules in an editable YAML file, run on every caller utterance BEFORE the LLM.
- Cover English, Hinglish, Hindi (Devanagari and romanized), Telugu (script and romanized). Include negation tests ("no chest pain").
- R-01: chest pain/pressure, with or without sweating. Also: breathing difficulty, stroke signs, heavy bleeding, unconsciousness, seizure, self-harm statements, severe allergic reaction, pregnancy emergency.
- LLM risk score runs second and can only raise urgency, never lower it. If unsure, escalate.
- On match: say a fixed, pre-written line in the caller's language (stay on the line, connecting triage nurse, call 108 if it worsens), stop booking, send the nurse the summary, urgency and reason.
- Mark the rule file "needs clinical review".

## 6. Three demo journeys (must work end to end)
A. New patient, Hinglish: registers by voice, picks an Ortho slot, gets WhatsApp confirmation and directions.
B. Returning patient (seed "Lakshmi R."), Telugu: reschedules an MRI, hears fasting/prep instructions taken only from approved documents, reminder queued for T-24 h.
C. Urgent, Hinglish: "cardiology appointment for tomorrow", then "since morning chest mein bahut pressure hai aur pasina aa raha hai": booking stops, nurse joins with summary.

## 7. Supervisor console: match `saarthi_console_reference.png`
Design canvas 1600x740 CSS px (the image is 2x); scale cleanly to 1366 and 1920 wide. Dark theme, Inter font.
Colors (check against the image): page #0E0E10, panel #161618, card #1E1E21, border #2A2A2E, red #ED2024, urgent panel #2B1214, green #4ADE9A on #15392B, amber #E8B84A, muted #8A8A90.
- Header: "Saarthi" with red dot; "Supervisor Console · Demo Multi-Specialty Hospital"; 4 stat cards: Live calls, Calls today, Escalations today, p50 response latency.
- Left (~320px): LIVE CALLS cards (caller, timer, chips for status, language); urgent card has red border and floats to top. Below: QUEUE · OPD CARDIOLOGY (Waiting, Avg wait, Dr on duty).
- Center: "CALL <masked number> · JOURNEY STATE"; 7 chips: Classify, Verify, Escalate, Intake, Book, Prepare, Follow-up (done = green, current = red, pending = grey). LIVE TRANSCRIPT: caller bubbles left grey, Saarthi bubbles right dark red, each with timestamp.
- Right (~370px): ESCALATION ALERT box (rule id, matched symptoms, LLM risk, action, nurse and extension, summary-sent time); EXTRACTED DATA (Intent, Patient, Department, Language, Symptoms); TOOL CALLS rows with status and ms (book_appointment shows "SKIPPED · safety"); full-width red "Take over call" button.
Chip mapping: GREETING/CLASSIFY=Classify, VERIFY/REGISTER=Verify, ESCALATE/HUMAN_TAKEOVER=Escalate, COORDINATE/FOLLOWUP=Follow-up.

### Data modes
- LIVE (default): everything from real events over WebSocket. Stats and latency are computed from real logs; show "—" when there is no data.
- SAMPLE (`?sample=1`): reproduces the reference image exactly (4 / 212 / 3 / 1.1 s, same calls and transcript), with a visible "Sample data" label in the header.

### Other pages
- `/call`: web call button using LiveKit (the patient side).
- `/nurse`: incoming escalation with summary; "Join call" enters the same LiveKit room, and the AI stops speaking.
- `/audit`: per call transcript, state path, tool calls, latency.
- Simple login for console, nurse and audit (credentials from env).
- "Take over call" mutes the agent and joins the supervisor to the room.

## 8. Integrations
- WhatsApp: Twilio WhatsApp Sandbox behind the notify API; if keys are missing, log the message and show it as "simulated".
- Phone (last phase): LiveKit SIP trunk with Twilio or Exotel; nurse is added to the room by outbound SIP dial. The web call must keep working without telephony.

## 9. Phases (stop after each)
1. Scaffold, docker compose, DB schema, seed data, 7 APIs with tests.
2. Console UI in SAMPLE mode; screenshot it and compare with the reference until it matches.
3. State machine + red-flag engine with text-only tests (no voice).
4. LiveKit + Sarvam voice agent, `/call` page, barge-in.
5. Live events to console, take over, `/nurse` handoff.
6. Journeys A, B, C end to end.
7. RAG on approved docs (answer only from them, else hand off), WhatsApp, reminder job, `/audit`.
8. Evaluation harness: 60 scripted calls (routine booking 12, reschedule/prep 8, incomplete info 8, angry/confused 8, ambiguous symptoms 8, emergency 8, sensitive data 4, tool failure/topic change 4). Report completion, escalation recall, false escalation, latency p50/p95, grounded accuracy, invented facts, scheduling accuracy, recovery. State whether each run was text-only or audio.
9. Telephony, deployment, README with run steps.

Fallbacks: filler line after 700 ms; tool timeout: retry once, then offer callback; unknown question: hand off.

## 10. `.env.example`
LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, SARVAM_API_KEY, LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, STT_MODEL, TTS_MODEL, DATABASE_URL, REDIS_URL, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM, SIP_TRUNK_ID, NURSE_PHONE, CONSOLE_USER, CONSOLE_PASSWORD
