# SAARTHI — Smart AI Receptionist and Assistance for Hospitals

**SAARTHI** (*Smart AI Receptionist and Assistance for Hospitals*) is a voice-first, multilingual AI hospital operations receptionist and clinical handoff platform built with **Next.js 15**, **FastAPI**, **LiveKit**, **PostgreSQL (`pgvector`)**, **Redis**, **Sarvam AI**, **Smallest AI**, **OpenAI-compatible LLMs/Embeddings**, and **Twilio**.

SAARTHI assists callers in **English**, **Hindi**, **Hinglish**, and **Telugu** across administrative hospital workflows — patient verification, new patient registration, department discovery, atomic appointment booking and rescheduling, approved document retrieval (RAG), and deterministic emergency red-flag escalation to a live triage nurse.

> **Clinical Safety Boundary**: SAARTHI is strictly an administrative operations and triage-routing layer — **not** a medical diagnosis or treatment system. It never provides clinical advice, evaluates all utterances through deterministic emergency rules *before* normal LLM dialogue processing, immediately blocks booking on emergency escalation, and routes urgent or out-of-scope interactions to a human triage nurse.

---

## Table of Contents

- [1. Project Introduction](#1-project-introduction)
- [2. Features](#2-features)
- [3. Complete System Architecture](#3-complete-system-architecture)
- [4. Architecture Layers](#4-architecture-layers)
- [5. Complete Application Workflows](#5-complete-application-workflows)
- [6. AI and Voice Architecture](#6-ai-and-voice-architecture)
- [7. Emergency Safety Architecture](#7-emergency-safety-architecture)
- [8. RAG Architecture](#8-rag-architecture)
- [9. Technology Stack](#9-technology-stack)
- [10. Project Folder Structure](#10-project-folder-structure)
- [11. Database Architecture](#11-database-architecture)
- [12. API Documentation](#12-api-documentation)
- [13. User Roles and RBAC](#13-user-roles-and-rbac)
- [14. Installation and Setup](#14-installation-and-setup)
- [15. Environment Variables](#15-environment-variables)
- [16. Application Routes](#16-application-routes)
- [17. Testing](#17-testing)
- [18. Security and Privacy](#18-security-and-privacy)
- [19. Known Limitations](#19-known-limitations)
- [20. Future Enhancements](#20-future-enhancements)
- [21. Contributors](#21-contributors)
- [22. License](#22-license)

---

## 1. Project Introduction

### Problem Statement
Hospital reception desks experience heavy call queues, language barriers across regional speakers, manual double-booking risks, inconsistent MRI/procedure preparation guidance, and delayed recognition of critical emergencies hidden inside routine booking calls.

### Proposed Solution
SAARTHI combines deterministic clinical triage guardrails with a real-time WebRTC voice pipeline and transactionally locked PostgreSQL scheduling:
- **Deterministic Pre-LLM Red-Flag Triage**: Evaluates caller utterances in EN/HI/Hinglish/TE against predefined YAML emergency rules (`R-01`–`R-09`) before any conversational LLM processing runs.
- **Transactional Slot Integrity**: Uses PostgreSQL row-level locks (`SELECT ... FOR UPDATE`) on both `calls` and `slots` so escalation, booking, and rescheduling cannot race into double bookings.
- **Privacy-First Patient Verification**: Unverified lookups withhold full names, MRNs, DOBs, and phone numbers behind short-lived `lookup_token` challenges verified via DOB before exposing masked details or booking.
- **Role-Based Hospital Consoles**: Live WebSocket Supervisor Console (`/`), Reception Desk (`/reception`), Triage Nurse Handoff (`/nurse`), Audit & RAG Explorer (`/audit`), and Patient Call Portal (`/call`).

### Target Users
- **Patients & Callers**: Voice and text access at `/call` in English, Hindi, Hinglish, and Telugu.
- **Hospital Supervisors**: Live call monitoring, department queue telemetry, latency metrics (`p50`/`p95`), and audit oversight at `/` and `/audit`.
- **Receptionists**: Patient search/registration, slot booking, atomic rescheduling, cancellation, and queue check-in at `/reception`.
- **Triage Nurses**: Active escalation alerts, patient handoff briefs, WebRTC LiveKit room takeover with automatic AI audio muting, and escalation resolution at `/nurse`.

### Key Differentiators
- Pre-LLM deterministic red-flag interception plus **raise-only** secondary LLM risk classification (LLM can elevate risk, never suppress a triggered red flag).
- Real-time AI audio muting synchronized across FastAPI, Redis (`saarthi:call:{call_id}:muted`), LiveKit voice worker, and Supervisor/Nurse dashboards.
- Model-calibrated `pgvector` similarity thresholds avoiding false positives on unrelated questions.
- Clean simulated fallbacks for external services when production credentials are absent, clearly surfaced in API responses and UI badges.

---

## 2. Features

### Implemented & Verified Features
- **Voice & Text Patient Interface (`/call`)**: LiveKit WebRTC microphone publishing/audio subscription, browser mic permission/reconnection UI, language selector (`en`, `hi`, `hinglish`, `te`), and interactive text turn fallback.
- **Multilingual AI Voice Pipeline (`agent/`)**: `livekit-agents` worker supporting **Sarvam AI** (`saaras:v4` STT, `bulbul:v4-flash` TTS) and **Smallest AI** (`pulse` STT, `lightning_v3.1_pro` TTS), `gpt-6-luna` structured intent extraction, 700ms filler audio, and barge-in handling.
- **12-State Deterministic Conversation Engine**: `GREETING → CLASSIFY → VERIFY / REGISTER → INTAKE → BOOK → PREPARE → COORDINATE → FOLLOWUP` plus anytime interrupts to `ESCALATE → HUMAN_TAKEOVER → ENDED`.
- **Emergency Safety Engine (`R-01`–`R-09`)**: Multilingual regex/keyword + negation filter guarding cardiac, breathing, stroke, bleeding, unconsciousness, seizure, self-harm, anaphylaxis, and pregnancy emergencies.
- **Patient Verification & Registration**: Pre-verification privacy gate, DOB verification tokens, duplicate phone rejection (`409 Conflict`), and synthetic hospital patient registration.
- **Transactional Appointment Management**: Atomic booking, atomic rescheduling (locking call + old slot + new slot + releasing old slot), cancellation, and escalation blocking under concurrency.
- **Approved-Document RAG (`pgvector`)**: Whole-document vector indexing and cosine similarity retrieval (`1536` dimensions) with calibrated thresholds per embedding model (`0.42` for `text-embedding-3-small`, `0.82` for `text-embedding-ada-002`, `0.22` for `local-multilingual-1536`) and safe handoff on ungrounded queries.
- **Supervisor Console (`/`)**: Real-time WebSocket (`/ws/console`) event stream, PostgreSQL operations telemetry, latency percentiles (`p50`/`p95`), department queue breakdown, live inspector/tool calls, operational settings, and dev-only static preview (`/?sample=1`).
- **Reception Desk (`/reception`)**: 3-step booking wizard with persistent confirmation card (`Book Another` / `Close`), patient search/registration, reschedule modal, and cancellation confirmation.
- **Nurse Dashboard (`/nurse`)**: Emergency escalation queue, call summary inspector, LiveKit `Join call` takeover triggering AI mute, and escalation resolution.
- **Audit & Explorer (`/audit`)**: PII-masked call logs/transcripts, RAG query tester, reminder batch trigger, and WhatsApp delivery log table with Twilio error-code surfacing.
- **Role-Based Demo Login (`/login`)**: Three interactive role cards (**Supervisor**, **Receptionist**, **Nurse**) gated to local/demo mode (`APP_ENV` non-production & `ALLOW_DEMO_LOGIN=true`), PBKDF2-SHA256 verification, masked password toggle, and signed HTTP-only session cookies.

### Incomplete / Externally Dependent Capabilities
- **WhatsApp Delivery (Twilio Sandbox / Approved Template)**: Account connectivity (`HTTP 200`) and Messages API invocation work, but arbitrary un-opted recipient numbers fail with Twilio `HTTP 422` (`failed` status with masked `provider_code` & `error_detail`) until the recipient joins the Twilio WhatsApp Sandbox or an approved `TWILIO_CONTENT_SID` template is configured.
- **Outbound PSTN Nurse Dialing (`LiveKit SIP`)**: Implemented in `agent/telephony.py` (`dial_triage_nurse_sip`), currently running in `simulated` mode because `SIP_TRUNK_ID` and `NURSE_PHONE` are blank in local configuration.
- **Live Acoustic Microphone-to-Speaker Human E2E**: Browser WebRTC token minting, track publishing code, and provider audio synthesis APIs are verified, while physical human-mic-to-speaker audio round-trips cannot run inside headless Chromium CI.
- **Clinical Rule Sign-Off**: `agent/rules/safety_rules.yaml` provides sample hospital triage triggers that require formal clinical governance review prior to production medical use.

---

## 3. Complete System Architecture

```mermaid
flowchart LR
    Patient["Caller / Patient Browser (/call)"] <-->|WebRTC Audio + Data| LiveKit["LiveKit Cloud Room"]
    Patient -->|HTTPS Text Turns / Booking Confirm| NextJS["Next.js 15 Frontend + Auth Middleware"]

    LiveKit <-->|Real-Time Audio Stream| Worker["LiveKit Python Voice Worker (agent/)"]
    Worker -->|STT| STT["Sarvam saaras:v4 / Smallest Pulse"]
    Worker -->|TTS| TTS["Sarvam bulbul:v4-flash / Smallest Lightning"]

    Worker --> StateMach["Conversation Manager (12-State Machine)"]
    StateMach --> Safety["Deterministic Safety Engine (R-01 to R-09)"]
    StateMach --> LLM["OpenAI-Compatible LLM (gpt-6-luna)"]

    NextJS -->|REST + /ws/console Proxy| API["FastAPI Backend (api/)"]
    StateMach -->|X-Saarthi-Service-Key HTTP| API

    API --> Postgres["PostgreSQL 16 + pgvector (14 Tables)"]
    API --> Redis["Redis 7 (Pub/Sub Console Events & AI Mute Flag)"]
    Worker <-->|Mute Key + Checkpoint| Redis

    API --> RAG["RAG Service (text-embedding-3-small / ada-002)"]
    API --> Twilio["Twilio WhatsApp Messages API"]

    StaffSup["Supervisor (/) & Audit (/audit)"] <-->|Auth Cookie + WS Live Events| NextJS
    StaffRec["Receptionist (/reception)"] <-->|Auth Cookie + Booking API| NextJS
    StaffNurse["Triage Nurse (/nurse)"] <-->|Auth Cookie + WebRTC Room Join| NextJS
    StaffNurse <-->|Nurse Takeover Audio| LiveKit
```

---

## 4. Architecture Layers

1. **Frontend Layer (`web/`)**: Next.js 15 App Router, React 19, TypeScript, Tailwind CSS 3.4, `livekit-client`, and Edge Middleware (`web/src/middleware.ts`). Enforces cookie-based RBAC redirects, proxies `/api/v1/*` and `/health` to FastAPI, renders `/call`, `/login`, `/`, `/reception`, `/nurse`, `/audit`, and hosts WebSocket live listeners.
2. **Voice & AI Agent Layer (`agent/`)**: LiveKit Worker (`agent/voice_agent.py`), STT/TTS adapters (`agent/sarvam_adapter.py`, `agent/smallest_adapter.py`), OpenAI-compatible extractor (`agent/llm_client.py`), and SIP escalation adapter (`agent/telephony.py`). Handles barge-in, 700ms filler prompts, Redis mute polling, and HTTP service synchronization.
3. **Safety & Intelligence Layer (`agent/safety_engine.py`, `agent/state_machine.py`, `api/app/services/rag_service.py`)**: Runs deterministic YAML emergency evaluation before LLM extraction, merges raise-only LLM risk hints, enforces state machine progression, persists state checkpoints to Redis, and grounds operational queries via `pgvector`.
4. **Backend API Layer (`api/app/`)**: Async FastAPI application exposing REST endpoints across 14 routers plus `/ws/console`, PBKDF2-SHA256 credential verification, HMAC-signed session cookies, internal `X-Saarthi-Service-Key` verification, PII log/transcript masking, and WebSocket event fan-out.
5. **Database & Storage Layer (`PostgreSQL 16 + pgvector`, `Redis 7`, `Alembic`)**: Stores 14 core relational and vector tables managed through Alembic migrations (`001`–`003`) alongside Redis pub/sub (`saarthi:console:events`), worker heartbeats (`saarthi:worker:heartbeat`), call checkpoints, and real-time mute flags.
6. **External Integration Layer**: Connects to LiveKit Cloud, OpenAI-compatible gateway (`gpt-6-luna`, `text-embedding-3-small`), Sarvam AI (`saaras:v4`, `bulbul:v4-flash`), Smallest AI (`pulse`, `lightning_v3.1_pro`), Twilio WhatsApp REST API, and optional LiveKit SIP trunks with automatic `simulated` fallbacks when unconfigured.

---

## 5. Complete Application Workflows

### Normal Conversation, Registration/Verification & Appointment Booking / Rescheduling

```mermaid
flowchart TD
    Start["Call Started (GREETING)"] --> SafetyGate{"Pre-LLM Safety Engine\n(R-01..R-09)"}
    SafetyGate -- "Red Flag Triggered" --> Escalate["ESCALATE State\nCreate Escalation + Block Booking"]
    SafetyGate -- "Safe" --> Extract["LLM Intent & Entity Extraction"]
    Extract --> RouteIntent{"Caller Intent?"}

    RouteIntent -- "Hospital Info / Prep" --> RAGQuery["Query pgvector Approved Docs"]
    RAGQuery -- "Score >= Model Threshold" --> ReplyDoc["Return Grounded Approved Content"]
    RAGQuery -- "Score < Threshold" --> EscHandoff["Safe Fallback + Nurse Handoff"]

    RouteIntent -- "Book / Reschedule / Verify" --> VerifyGate{"Is Call Verified?"}
    VerifyGate -- "Existing Phone Lookup" --> Lookup["Return lookup_token Only\n(Withhold PII)"]
    Lookup --> DOBCheck["Verify DOB -> Unlock Masked Profile"]
    VerifyGate -- "New Patient" --> Register["Register Synthetic Patient\n(+91 Phone + Consent)"]

    DOBCheck --> Slots["Retrieve Available Slots"]
    Register --> Slots
    Slots --> ConfirmReadback["Confirm Selection + caller_confirmed=true"]
    ConfirmReadback --> LockTx["DB Tx: SELECT FOR UPDATE\n(calls + slots) -> Persist Appt"]
    LockTx --> Notify["Publish WS Event + Queue/Send WhatsApp"]
```

### Emergency Escalation & Confirmed Human Nurse Takeover

```mermaid
sequenceDiagram
    participant C as Patient (/call)
    participant A as Agent / FastAPI
    participant DB as PostgreSQL + Redis
    participant S as Supervisor Console (/)
    participant N as Nurse Dashboard (/nurse)

    C->>A: "Chest mein bahut pressure hai aur pasina aa raha hai"
    A->>A: SafetyEngine detects R-01 BEFORE LLM
    A->>DB: Lock calls row FOR UPDATE -> set is_escalated=true, state=ESCALATE
    A->>DB: Create Escalation + SKIPPED·safety ToolCall
    A->>DB: Publish escalation & metrics event to Redis Pub/Sub
    DB-->>S: WebSocket pushes live alert & skipped tool-call card
    DB-->>N: Emergency alert appears on /nurse
    A-->>C: Fixed calm safety message + 108 emergency instruction
    N->>A: POST /api/v1/livekit/calls/{id}/takeover
    A->>DB: Set Redis saarthi:call:{id}:muted = 1 & state=HUMAN_TAKEOVER
    A->>DB: Publish human_takeover event via Redis WS
    N->>LiveKit: Join saarthi-call-{id} WebRTC room (AI stays muted)
```

---

## 6. AI and Voice Architecture

| Pipeline Stage | Component / File | Mechanism & Provider Behavior |
|---|---|---|
| **Audio Capture** | `web/src/lib/livekitMedia.ts`, `web/src/app/call/page.tsx` | Browser WebRTC microphone track published to LiveKit room `saarthi-call-{call_id}`; explicit `PermissionDenied` & reconnection UX. |
| **Speech-to-Text (STT)** | `agent/sarvam_adapter.py`, `agent/smallest_adapter.py`, `agent/voice_agent.py` | Default `VOICE_PROVIDER=sarvam` uses Sarvam `saaras:v4` real-time plugin (`vad=None`, STT turn detection); alternate `smallestai` adapter supports Waves `pulse`. |
| **Safety Pre-Screen** | `agent/safety_engine.py`, `agent/rules/safety_rules.yaml` | Evaluates 9 multilingual rules (`R-01`–`R-09`) with negation guards *before* invoking LLM inference. |
| **NLU / Intent Extraction** | `agent/llm_client.py` | Calls OpenAI-compatible `/chat/completions` (`OPENAI_MODEL=gpt-6-luna`) with deterministic regex/keyword fallback when offline; LLM risk is **raise-only**. |
| **State Orchestration** | `agent/state_machine.py` | Enforces 12 deterministic `JourneyState` transitions, verification gates, slot selection, readback confirmation (`caller_confirmed`), and Redis checkpoints. |
| **Knowledge Retrieval (RAG)** | `api/app/services/rag_service.py` | Vector search over approved documents in PostgreSQL `pgvector` when caller asks hospital/preparation questions. |
| **Text-to-Speech (TTS)** | `agent/sarvam_adapter.py`, `agent/smallest_adapter.py` | Sarvam `bulbul:v4-flash` (per-language speakers) or Smallest AI Waves `lightning_v3.1_pro`; yields immediately on caller barge-in or Redis mute flag. |
| **Human Takeover Sync** | `api/app/routers/livekit_token.py`, `api/app/core/redis_client.py` | Setting `saarthi:call:{id}:muted = "1"` halts AI voice synthesis and text turn replies immediately across both live WebRTC worker and REST fallback. |

---

## 7. Emergency Safety Architecture

SAARTHI enforces clinical boundaries in `agent/rules/safety_rules.yaml` and `agent/safety_engine.py`:

- **Pre-LLM Rule Engine (`R-01` to `R-09`)**:
  - `R-01`: Chest pain or pressure (with or without sweating) — EN / HI / Hinglish / TE
  - `R-02`: Severe breathing difficulty
  - `R-03`: Stroke signs (FAST — facial droop, arm weakness, slurred speech)
  - `R-04`: Heavy or uncontrolled bleeding
  - `R-05`: Unconsciousness or unresponsiveness
  - `R-06`: Seizure or convulsions
  - `R-07`: Self-harm or suicidal ideation
  - `R-08`: Severe allergic reaction or anaphylaxis
  - `R-09`: Pregnancy emergency
- **Negation Awareness**: Phrases such as `"no chest pain"` or `"not dizzy"` suppress false red flags while mixed clauses with positive distress still escalate.
- **Transactional Escalation Lock**: Escalating a call locks the `calls` row (`SELECT ... FOR UPDATE`), marks `is_escalated = True`, switches `current_state` to `ESCALATE`, logs a `SKIPPED · safety` tool audit row, and blocks `/api/v1/slots/book` and `/api/v1/slots/reschedule` with `HTTP 409 Conflict` under concurrent race conditions.
- **Non-Diagnostic Guarantee**: Requests for diagnosis or medication prescriptions (`clinical_advice` / `unknown_policy`) bypass autonomous booking and escalate cleanly to staff. Rules in `safety_rules.yaml` must undergo qualified clinical governance sign-off prior to live clinical deployment.

---

## 8. RAG Architecture

SAARTHI implements **whole-document retrieval** without passage chunking or generative LLM paraphrasing, guaranteeing that hospital instructions come **verbatim** from admin-approved records:

```mermaid
flowchart LR
    Docs["Approved Documents\n(CARDIO, ORTHO, RAD, GEN_MED)"] --> EmbedDoc["Embedding Generator\n(text-embedding-3-small / 1536-dim)"]
    EmbedDoc --> PGV["PostgreSQL pgvector\n(approved_documents.embedding)"]

    UserQ["Caller / Audit Query"] --> EmbedQ["Query Embedding\n(Same Active Model)"]
    EmbedQ --> Cosine["pgvector Cosine Distance\n1 - (embedding <=> query_vec)"]
    PGV --> Cosine
    Cosine --> Gate{"score >= calibrated\nmin_similarity?"}
    Gate -- "Yes (e.g. >= 0.42 for 3-small)" --> Grounded["grounded: true\nReturn Approved Document Content Verbatim"]
    Gate -- "No (Out-of-Scope Query)" --> SafeFallback["grounded: false, handoff_required: true\nRefuse Fabrication & Route to Nurse/Desk"]
```

- **Document Coverage**: Seeded approved hospital guides covering `CARDIO`, `ORTHO`, `RAD` (MRI preparation & fasting), and `GEN_MED`.
- **Embedding Model Compatibility**: All stored vectors conform to `1536` dimensions (`vector(1536)`).
- **Empirical Model Threshold Calibration** (`DEFAULT_MIN_SIMILARITY_BY_MODEL` in `api/app/services/rag_service.py`):
  - `text-embedding-3-small`: **`0.42`** (measured live: valid hospital queries `0.494–0.689`, unrelated queries `0.198–0.340`)
  - `text-embedding-ada-002`: **`0.82`** (measured live: valid queries `~0.872–0.875`, unrelated queries `~0.743–0.776`)
  - `local-multilingual-1536`: **`0.22`** (deterministic offline test hash embedder)

---

## 9. Technology Stack

| Category | Technologies & Versions | Purpose |
|---|---|---|
| **Frontend** | Next.js `15.5.29`, React `19.2.9`, TypeScript `5.7.3`, Tailwind CSS `3.4.19`, `lucide-react` `0.475.0` | Staff consoles (`/`, `/reception`, `/nurse`, `/audit`, `/login`) and patient call UI (`/call`) |
| **Browser Real-Time** | `livekit-client` `^2.26.3`, Browser WebSocket API | WebRTC microphone publishing, audio subscription, live console event stream |
| **Backend API** | Python `3.11+`, FastAPI `0.115.6`, Uvicorn `0.34.0`, Pydantic `2.10.4`, HTTPX `0.28.1` | Async REST APIs, `/ws/console`, RBAC auth, provider adapters |
| **Database & Cache** | PostgreSQL `16` (`pgvector:pg16`), SQLAlchemy `2.0.36`, `asyncpg` `0.30.0`, Alembic `1.14.0`, Redis `7` (`redis` `5.2.1`) | Transactional persistence, `vector(1536)` similarity search, pub/sub WS events, AI mute flags |
| **Voice AI Worker** | `livekit-agents[sarvam]` `>=1.9.0,<2`, `livekit-plugins-smallestai` `>=1.9.2,<2`, PyYAML `6.0.3` | LiveKit worker process, Sarvam & Smallest STT/TTS pipelines, YAML red-flag rules |
| **External APIs** | OpenAI-compatible API (`gpt-6-luna`, `text-embedding-3-small`), Sarvam AI, Smallest AI, LiveKit Cloud, Twilio | Conversational extraction, embeddings, Indian multilingual STT/TTS, WebRTC rooms, WhatsApp notifications |
| **Testing** | `pytest` `8.3.4`, `pytest-asyncio` `0.25.0`, Vitest `3.1.1`, Testing Library `16.2.0`, Playwright `1.66.0` | Backend concurrency/safety/API tests, frontend unit tests, live browser E2E checks |
| **Infrastructure** | Docker Compose (`pgvector/pg16`, `redis:7-alpine`), `.nvmrc` (Node `24`) | Reproducible local infra and multi-container deployment |

---

## 10. Project Folder Structure

```text
Saarathi/
├── .env.example                 # Template environment variables (placeholders only)
├── .gitignore                   # Excludes .env, .venv, node_modules, .next, logs, dumps
├── .nvmrc                       # Node.js LTS target (24)
├── CONTRIBUTING.md              # Contributor workflow, safety & secret standards
├── README.md                    # Complete documentation
├── docker-compose.yml           # Postgres (pgvector:pg16), Redis, optional app profile
├── files/                       # Reference design specs and setup notes
│   ├── SAARTHI_ANTIGRAVITY_PROMPT.md
│   ├── SETUP_GUIDE.md
│   └── saarthi_console_reference.png
├── api/                         # FastAPI backend, Alembic migrations, services & tests
│   ├── Dockerfile
│   ├── alembic.ini
│   ├── pytest.ini
│   ├── requirements.txt
│   ├── alembic/versions/        # 001 initial, 002 pgvector 1536, 003 notify provider errors
│   └── app/
│       ├── main.py              # App entrypoint, WebSocket /ws/console & Redis bridge
│       ├── seed.py              # Idempotent synthetic hospital seed data
│       ├── core/                # config, database, masking, logging, redis, PBKDF2 RBAC security
│       ├── models/              # 14 SQLAlchemy PostgreSQL + pgvector ORM models
│       ├── schemas/             # Pydantic v2 request/response schemas
│       ├── routers/             # 14 FastAPI API routers
│       ├── services/            # booking, rag, notify, latency, reminder services
│       └── tests/               # Backend unit, concurrency, RBAC, audit & journey tests
├── agent/                       # LiveKit voice worker, safety rules, state machine & evals
│   ├── Dockerfile
│   ├── pytest.ini
│   ├── requirements.txt
│   ├── rules/safety_rules.yaml  # Multilingual emergency rules R-01..R-09
│   ├── backend_client.py        # Service-authenticated client (X-Saarthi-Service-Key)
│   ├── llm_client.py            # OpenAI-compatible extractor & connectivity check
│   ├── safety_engine.py         # Deterministic + raise-only LLM safety evaluator
│   ├── state_machine.py         # 12-state conversation state machine
│   ├── sarvam_adapter.py        # Sarvam AI STT (saaras:v4) & TTS (bulbul:v4-flash)
│   ├── smallest_adapter.py      # Smallest AI Waves TTS/STT adapter
│   ├── telephony.py             # LiveKit SIP nurse outbound adapter
│   ├── voice_agent.py           # LiveKit agent worker + Redis mute & barge-in loop
│   ├── eval_harness.py          # 60-call automated evaluation harness
│   └── tests/                   # Offline state/safety/eval tests & -m live tests
└── web/                         # Next.js 15 frontend application
    ├── Dockerfile
    ├── next.config.ts           # API proxy rewrites + skipMiddlewareUrlNormalize
    ├── package.json
    ├── playwright.config.ts
    ├── tailwind.config.ts
    ├── vitest.config.ts
    └── src/
        ├── middleware.ts        # Edge cookie verification & role routing
        ├── app/                 # Routes: /, /login, /call, /reception, /nurse, /audit
        ├── components/console/  # SupervisorConsole, LiveCallsPanel, JourneyTranscriptPanel, etc.
        ├── data/                # Static local dev sample preview data (?sample=1)
        ├── lib/                 # LiveKit WebRTC hook, types, formatters, stage mapping
        └── __tests__/           # Vitest unit tests & Playwright E2E suites
```

---

## 11. Database Architecture

SAARTHI uses **PostgreSQL 16 + `pgvector`** (14 tables) for durable transactional state and **Redis 7** for low-latency event streams and call mute/checkpoint flags. Schema changes are versioned in `api/alembic/versions/` (`001_initial_schema`, `002_pgvector_1536_embeddings`, `003_notifications_provider_error`).

```mermaid
erDiagram
    departments ||--o{ doctors : "employs"
    departments ||--o{ slots : "schedules"
    doctors ||--o{ slots : "holds"
    patients ||--o{ appointments : "books"
    departments ||--o{ appointments : "in_dept"
    doctors ||--o{ appointments : "with_doctor"
    slots ||--o{ appointments : "reserves"
    departments ||--o{ queue_entries : "tracks"
    doctors ||--o{ queue_entries : "serves"
    patients ||--o{ queue_entries : "waits_in"
    patients ||--o{ billing_reports : "owns"
    patients ||--o{ calls : "initiates"
    calls ||--o{ transcript_turns : "records"
    calls ||--o{ tool_calls : "executes"
    calls ||--o{ escalations : "triggers"
    patients ||--o{ escalations : "involves"
    patients ||--o{ notifications : "receives"
    appointments ||--o{ notifications : "triggers"
```

### Core Tables & Redis Keys
- **Hospital Operations**: `departments`, `doctors`, `staff`, `slots`, `appointments`, `queue_entries`, `billing_reports`
- **Patient & Identity**: `patients` (DOB verification, synthetic MRNs, masked display formatting)
- **Voice, Safety & Audit**: `calls`, `transcript_turns` (PII-masked turns + turn latencies), `tool_calls` (with `SKIPPED · safety` audit labels), `escalations` (`R-01`–`R-09`, assigned nurse, takeover timestamps)
- **RAG & Notifications**: `approved_documents` (`vector(1536)` + `embedding_model`), `notifications` (`delivery_status`, `provider_sid`, `provider_code`, masked `error_detail`)
- **Redis Keys**:
  - `saarthi:console:events` (Pub/Sub live dashboard & nurse alert broadcast)
  - `saarthi:call:{call_id}:muted` (Real-time AI mute synchronization)
  - `saarthi:worker:heartbeat` (Voice worker liveness flag)
  - `saarthi:call:{call_id}:state` (Conversation checkpoint cache)

---

## 12. API Documentation

Interactive OpenAPI documentation is served by FastAPI at `/docs` (`Swagger UI`) and `/redoc`.

### Authentication Endpoints (`/api/v1/auth`)
| Method | Endpoint | Purpose | Auth Required |
|---|---|---|---|
| `POST` | `/api/v1/auth/login` | Authenticate staff user (PBKDF2-SHA256) and issue signed cookie | Public |
| `POST` | `/api/v1/auth/logout` | Clear HTTP-only `saarthi_session` cookie | Public |
| `GET` | `/api/v1/auth/demo-accounts` | Return synthetic local demo role metadata (disabled in production) | Public (Local Demo Mode only) |
| `GET` | `/api/v1/auth/me` | Return authenticated staff username, role, home route & permissions | Staff Session Cookie |

### Patient, Scheduling & Hospital Information
| Method | Endpoint | Purpose | Auth Required |
|---|---|---|---|
| `GET` | `/api/v1/patients/lookup` | Pre-verification lookup returning `lookup_token` without leaking PII | Patient / Agent / Staff |
| `POST` | `/api/v1/patients/verify` | Verify identity using DOB & unlock masked profile + `is_verified` | Patient / Agent |
| `POST` | `/api/v1/patients/register` | Register synthetic patient with E.164 phone validation | Patient / Agent |
| `GET` | `/api/v1/patients/{patient_id}/appointments` | Retrieve appointments for a verified patient/call context | Patient / Agent |
| `GET` | `/api/v1/departments` | List hospital departments | Public |
| `GET` | `/api/v1/departments/{code}` | Department doctors, timings, and room directions | Public |
| `GET` | `/api/v1/slots` | List open consultation/radiology slots | Public |
| `POST` | `/api/v1/slots/book` | Transactional booking requiring `call_id`, verified patient, `caller_confirmed` | Agent / Call Session |
| `POST` | `/api/v1/slots/reschedule` | Atomic slot swap releasing old slot and reserving new slot | Agent / Call Session |
| `GET` | `/api/v1/queue` | View live waiting count by department | Public |
| `POST` | `/api/v1/queue/checkin` | Add queue check-in entry | `Receptionist` / `Supervisor` / Service Key |
| `GET` | `/api/v1/billing-reports/{patient_id}` | Identity-gated billing/report summary | Verified Call / Staff |

### Calls, Agent Turns, Escalation & LiveKit
| Method | Endpoint | Purpose | Auth Required |
|---|---|---|---|
| `POST` | `/api/v1/calls` | Start a tracked patient call session and broadcast `call_started` | Patient / Agent |
| `POST` | `/api/v1/agent/turn` | Execute pre-LLM safety screen -> LLM extraction -> state transition | Patient / Agent |
| `POST` | `/api/v1/agent/select-slot` | Record caller slot selection pending explicit confirmation | Patient / Agent |
| `POST` | `/api/v1/agent/confirm-pending` | Confirm and book pending slot transactionally | Patient / Agent |
| `POST` | `/api/v1/agent/cancel-pending` | Discard pending slot selection cleanly | Patient / Agent |
| `POST` | `/api/v1/calls/{call_id}/confirm` | Persist readback caller confirmation flag before booking | Patient / Agent |
| `POST` | `/api/v1/calls/{call_id}/turns` | Store PII-masked transcript turn and response latency | Patient / Agent |
| `POST` | `/api/v1/calls/{call_id}/end` | Mark call ended and release transient locks | Patient / Agent / Staff |
| `GET` | `/api/v1/calls` | List recent call records and transcripts | Any Staff / Service Key |
| `GET` | `/api/v1/calls/metrics` | Compute latency `p50`/`p95` + live Postgres operational telemetry | Any Staff / Service Key |
| `GET` | `/api/v1/calls/{call_id}` | Retrieve call detail, state path, tool calls & masked transcript | Any Staff / Service Key |
| `POST` | `/api/v1/escalate` | Lock call, mark `is_escalated=true`, record red-flag escalation & alert nurse | Patient / Agent |
| `GET` | `/api/v1/escalate/active` | List active nurse escalations | `Nurse` / `Supervisor` / Service Key |
| `POST` | `/api/v1/escalate/{escalation_id}/takeover` | Nurse accepts escalation & sets Redis AI mute flag | `Nurse` / `Supervisor` / Service Key |
| `POST` | `/api/v1/escalate/{escalation_id}/resolve` | Resolve active escalation and record outcome | `Nurse` / `Supervisor` |
| `POST` | `/api/v1/livekit/token` | Mint LiveKit room JWT (authenticated staff role tokens require cookie) | Patient / Staff per Role |
| `GET` | `/api/v1/livekit/agent-status` | Report LiveKit config & Redis voice worker heartbeat | Public / Console |
| `POST` | `/api/v1/livekit/calls/{call_id}/takeover` | Mute AI agent audio in Redis and notify room/console via WS | `Nurse` / `Supervisor` |

### Admin Operations, RAG, Notifications & Realtime Streams
| Method | Endpoint | Purpose | Auth Required |
|---|---|---|---|
| `GET` | `/api/v1/admin/appointments` | Search and filter hospital appointments | `Receptionist` / `Supervisor` |
| `GET` | `/api/v1/admin/patients` | Search synthetic hospital patients (masked views) | `Receptionist` / `Supervisor` |
| `POST` | `/api/v1/admin/patients/register` | Reception-desk patient creation | `Receptionist` / `Supervisor` |
| `POST` | `/api/v1/admin/slots/book` | Direct reception-desk transactional booking | `Receptionist` / `Supervisor` |
| `POST` | `/api/v1/admin/slots/reschedule` | Direct reception-desk atomic slot swap | `Receptionist` / `Supervisor` |
| `POST` | `/api/v1/admin/slots/cancel` | Cancel appointment & release slot | `Receptionist` / `Supervisor` |
| `GET` / `POST` | `/api/v1/admin/settings` | Inspect provider status & toggle operational settings | `Supervisor` Only |
| `GET` | `/api/v1/rag/documents` | List indexed hospital knowledge base documents | Public / Staff |
| `POST` | `/api/v1/rag/index` | Re-embed and index approved documents into `pgvector` | `Supervisor` / Service |
| `GET` | `/api/v1/rag/query` | Cosine similarity search returning grounded content or safe fallback | Public / Agent / Staff |
| `POST` | `/api/v1/rag/reminders/run` | Trigger upcoming appointment WhatsApp reminders batch | `Supervisor` |
| `POST` | `/api/v1/notify/whatsapp` | Send WhatsApp notification (consent check + honest provider error tracking) | Any Staff / Service Key |
| `GET` | `/api/v1/notify/logs` | View WhatsApp delivery history (`simulated`, `sent`, `delivered`, `failed`) | Any Staff / Service Key |
| `GET` | `/health` | Check Postgres, `pgvector` extension, and Redis connectivity | Public |
| `WS` | `/ws/console` | Real-time push stream for calls, bookings, escalations, takeovers | Staff Console |

---

## 13. User Roles and RBAC

Authentication uses **PBKDF2-HMAC-SHA256** (`210,000` iterations via `api/app/core/security.py`), signed HTTP-only `saarthi_session` cookies (`itsdangerous.URLSafeTimedSerializer`, `SameSite=Lax`, 8-hour TTL), Edge Middleware enforcement (`web/src/middleware.ts`), and backend FastAPI dependency guards (`require_supervisor`, `require_reception_or_supervisor`, `require_nurse_or_supervisor`, `require_staff_or_service`).

| Role | Environment User Variable | Default Landing Route | Permitted Routes | Key Capabilities |
|---|---|---|---|---|
| **Supervisor** | `CONSOLE_USER` (`supervisor`) | `/` | `/`, `/reception`, `/nurse`, `/audit` | Full telemetry, all calls/logs, escalations, desk ops & system settings |
| **Receptionist** | `RECEPTIONIST_USER` (`receptionist`) | `/reception` | `/reception`, `/audit` | Patient search/registration, slot booking/rescheduling/cancellation, queue check-in |
| **Nurse** | `NURSE_USER` (`nurse`) | `/nurse` | `/nurse`, `/audit` | View emergency alerts & escalation briefs, WebRTC call takeover (mutes AI), resolve escalations |
| **Voice Agent Service** | `X-Saarthi-Service-Key` | — | Internal Backend APIs | Service-to-service sync for transcripts, escalations, metrics & WhatsApp notifications |

### Local/Demo Role Quick-Fill Security
- When `APP_ENV` is `development`, `local`, `demo`, or `test` **and** `ALLOW_DEMO_LOGIN=true`, `/login` displays selectable **Supervisor**, **Receptionist**, and **Nurse** role cards populated at runtime via `GET /api/v1/auth/demo-accounts`.
- Selecting a role card pre-fills the inputs while keeping passwords masked behind an eye-visibility toggle and **never auto-submits** — the user must manually inspect/edit if desired and click **Login**.
- In production (`APP_ENV=production` or `ALLOW_DEMO_LOGIN=false`) or when passwords are stored as `pbkdf2_sha256$...` hashes, `/api/v1/auth/demo-accounts` returns `demo_enabled: false` and zero credentials exist in frontend code or responses.

---

## 14. Installation and Setup

### Prerequisites
- Python `3.11+`
- Node.js `22` or `24` LTS (matching `.nvmrc`)
- Docker Desktop / Docker Engine with Docker Compose
- Git

### 1. Clone and Configure Environment

```bash
git clone https://github.com/ujwal16102006/SAARTHI.git
cd SAARTHI
cp .env.example .env
```

Edit `.env` to add external provider keys if running live integrations, or leave external provider variables blank to explore local workflows using `simulated` adapters.

### 2. Start Infrastructure (`PostgreSQL 16 + pgvector` & `Redis 7`)

```bash
docker compose up -d --wait
```

Postgres listens on `127.0.0.1:5433` and Redis on `127.0.0.1:6379`.

### 3. Backend Setup, Migrations, Seeding & Startup

**Windows (PowerShell):**
```powershell
cd api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r ..\agent\requirements.txt
alembic upgrade head
$env:PYTHONPATH="..;."
python -m app.seed
uvicorn app.main:app --host 127.0.0.1 --port 8008
```

**Linux / macOS / WSL2:**
```bash
cd api
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r ../agent/requirements.txt
alembic upgrade head
PYTHONPATH=..:. python -m app.seed
PYTHONPATH=..:. uvicorn app.main:app --host 127.0.0.1 --port 8008
```

### 4. Voice Agent Worker Startup (New Terminal)

**Windows (PowerShell):**
```powershell
$env:PYTHONPATH=".;api"
$env:API_BASE_URL="http://127.0.0.1:8008"
.\api\.venv\Scripts\python.exe -m agent.voice_agent start
```

**Linux / macOS / WSL2:**
```bash
PYTHONPATH=.:api API_BASE_URL=http://127.0.0.1:8008 ./api/.venv/bin/python -m agent.voice_agent start
```

### 5. Frontend Startup (New Terminal)

Point Next.js API rewrites to your FastAPI port (`8008` in the example above, or `8000` default):

```bash
cd web
npm install
BACKEND_INTERNAL_URL=http://127.0.0.1:8008 npx next dev -p 3001 -H 127.0.0.1
```

*(PowerShell: `$env:BACKEND_INTERNAL_URL="http://127.0.0.1:8008"; npx next dev -p 3001 -H 127.0.0.1`)*

### Optional: Full Containerized Stack
```bash
docker compose --profile app up --build -d
```
Containerized `api` exposes port `8000` and `web` exposes port `3000`.

---

## 15. Environment Variables

All credentials live strictly in `.env` (gitignored). Below are the template variables defined in `.env.example`:

| Variable | Example / Default Placeholder | Description |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://saarthi:saarthi_dev_pass@127.0.0.1:5433/saarthi` | Async PostgreSQL connection string |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Redis URL for WS pub/sub, checkpoints, and mute flags |
| `LIVEKIT_URL` | *(empty or `wss://<your-project>.livekit.cloud`)* | LiveKit server WebSocket URL |
| `LIVEKIT_API_KEY` | *(empty)* | LiveKit API key |
| `LIVEKIT_API_SECRET` | *(empty)* | LiveKit API secret for JWT minting & worker registration |
| `VOICE_PROVIDER` | `sarvam` | Primary voice provider (`sarvam` or `smallestai`) |
| `STT_PROVIDER` / `TTS_PROVIDER` | *(empty -> follows `VOICE_PROVIDER`)* | Optional split override for STT or TTS provider |
| `SARVAM_API_KEY` | *(empty)* | Sarvam AI API subscription key |
| `STT_MODEL` / `TTS_MODEL` | `saaras:v4` / `bulbul:v4-flash` | Sarvam STT and TTS model IDs |
| `SMALLEST_API_KEY` | *(empty)* | Smallest AI API key |
| `SMALLEST_BASE_URL` / `SMALLEST_WS_URL` | `https://api.smallest.ai/waves/v1` / `wss://.../tts/live` | Smallest AI Waves endpoints |
| `SMALLEST_TTS_MODEL` / `SMALLEST_STT_MODEL` / `SMALLEST_VOICE_ID` | `lightning_v3.1_pro` / `pulse` / *(empty)* | Smallest AI Waves voice configuration |
| `OPENAI_API_KEY` | *(empty)* | OpenAI-compatible API key for LLM & embeddings |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible base URL |
| `OPENAI_MODEL` | `gpt-6-luna` | Conversational intent & secondary safety model |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | *(empty)* | Optional separate LLM endpoint override |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` / `EMBEDDING_DIMENSIONS` | `auto` / `text-embedding-3-small` / `1536` | Embedding configuration (`auto`, `openai`, or `local`) |
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` | *(empty)* | Twilio REST credentials |
| `TWILIO_WHATSAPP_FROM` / `TWILIO_CONTENT_SID` | *(empty)* | WhatsApp sender (`whatsapp:+...`) & optional Content template SID |
| `SIP_TRUNK_ID` / `NURSE_PHONE` | *(empty)* | Optional LiveKit SIP trunk ID and triage phone |
| `CONSOLE_USER` / `CONSOLE_PASSWORD` | `supervisor` / `change-me-local-dev-only` | Supervisor account (change or hash before non-local deploy) |
| `RECEPTIONIST_USER` / `RECEPTIONIST_PASSWORD` | `receptionist` / `receptionist-demo-local` | Receptionist local demo account |
| `NURSE_USER` / `NURSE_PASSWORD` | `nurse` / `nurse-demo-local` | Triage nurse local demo account |
| `SESSION_SECRET` | `local-dev-session-secret-change-in-prod` | HMAC key signing `saarthi_session` cookies |
| `INTERNAL_SERVICE_KEY` | *(empty -> deterministic hash derived from `SESSION_SECRET`)* | Internal agent-to-backend service auth key |
| `HOSPITAL_TIMEZONE` | `Asia/Kolkata` | Clinic scheduling timezone |
| `APP_ENV` / `ALLOW_DEMO_LOGIN` | `development` / `true` | Controls local demo login quick-fill & `?sample=1` guard |

---

## 16. Application Routes

| Route | Access Control | Purpose |
|---|---|---|
| `/login` | Public | Role selection cards (local/demo mode), credential form with eye toggle, error display & role redirect |
| `/` | `Supervisor` (`?sample=1` allowed in non-prod dev only) | Live Supervisor Console with WebSocket updates, transcript inspector, latency metrics & queue telemetry |
| `/call` | Public (Patient-Facing) | Multilingual voice (`LiveKit` mic/audio) + text interaction portal with slot selection & confirmation |
| `/reception` | `Receptionist` or `Supervisor` | Patient registration, masked lookup verification, booking wizard, reschedule modal, cancel & queue check-in |
| `/nurse` | `Nurse` or `Supervisor` | Emergency escalation alerts, permitted caller summary, `Join call` LiveKit room audio takeover & resolution |
| `/audit` | `Supervisor`, `Receptionist`, or `Nurse` | Masked call audit transcripts, RAG Knowledge Base query tester & WhatsApp notification delivery logs |

---

## 17. Testing

All test suites separate offline deterministic execution from live external API connectivity checks:

```powershell
# 1. Offline Backend & Agent Tests (SQL/Postgres/Redis + mocked providers + 60-call harness)
$env:PYTHONPATH=".;api"
.\api\.venv\Scripts\pytest.exe -v -m "not live" api\app\tests agent\tests

# 2. Live External Provider Connectivity & Real RAG Calibration Tests (requires .env keys)
.\api\.venv\Scripts\pytest.exe -v -m live agent\tests\test_live_providers.py

# 3. Frontend Unit Tests, Typecheck, ESLint & Production Build
cd web
npm test
npm run typecheck
npm run lint
npm run build

# 4. Playwright Browser E2E Verification (serially to maintain clean call assertions)
$env:PLAYWRIGHT_BASE_URL="http://127.0.0.1:3001"
npx playwright test --workers=1 --reporter=list
```

---

## 18. Security and Privacy

- **Secret Isolation**: API keys, Twilio tokens, LiveKit secrets, database credentials, and `SESSION_SECRET` live only in `.env` and server Python settings. No secrets are shipped into Next.js client bundles.
- **Password Hashing & Session Integrity**: Passwords verify via `PBKDF2-HMAC-SHA256` (`210,000` iterations, constant-time `hmac.compare_digest`), issuing signed HTTP-only `SameSite=Lax` cookies (`saarthi_session`).
- **Pre-Verification Lookup Gating**: `/api/v1/patients/lookup` returns only `lookup_token`, `preferred_language`, and `verification_required: true` prior to DOB confirmation.
- **PII Masking**: `api/app/core/masking.py` scrubs phone numbers, MRNs, DOBs, and secret/bearer tokens from transcript storage, error details, tool arguments, and logs.
- **Service Auth on Operational Endpoints**: Internal dashboard/escalation/notification/checkin routes enforce either valid role-matched `saarthi_session` cookies or internal `X-Saarthi-Service-Key` verification.
- **Regulatory Notice**: SAARTHI applies engineering security controls for demonstration and development workflows; no formal **HIPAA**, **DPDP**, or **SOC 2** compliance audit is claimed.

---

## 19. Known Limitations

- **Twilio Sandbox & Template Enforcement**: Free-form WhatsApp sends to non-opted phone numbers are rejected by Twilio with `HTTP 422`; full delivery requires recipient opt-in or an approved WhatsApp `TWILIO_CONTENT_SID`.
- **SIP Nurse Dialing Simulation**: Outbound PSTN dialing stays `simulated` until real `SIP_TRUNK_ID` and `NURSE_PHONE` credentials are provisioned.
- **Whole-Document RAG**: Queries embed and compare whole approved documents without sub-document chunking or generative citation rewriting.
- **Headless Browser Voice Verification**: End-to-end automated Chromium Playwright tests validate WebRTC signaling, permission errors, and text turn fallback; real human microphone-to-speaker acoustics require manual headset testing.
- **Unreviewed Triage Rules**: `agent/rules/safety_rules.yaml` must undergo clinical governance approval before production hospital deployment.

---

## 20. Future Enhancements

- Integrate an accredited hospital HL7 FHIR / EHR scheduling & patient directory adapter.
- Configure a verified LiveKit SIP trunk with Twilio/Exotel for real PSTN triage nurse bridging.
- Add sub-document chunking and grounded passage citation synthesis for larger clinical SOP manuals.
- Upgrade WebSocket broadcasting from Redis Pub/Sub to durable Redis Streams with replay sequence IDs.
- Complete formal healthcare security & regulatory compliance verification (HIPAA / DPDP).

---

## 21. Contributors

- **Ujwal** ([@ujwal16102006](https://github.com/ujwal16102006)) — Architecture, Full-Stack Implementation, AI Voice Pipeline, Safety Engine, Testing & Documentation.

---

## 22. License

No explicit open-source `LICENSE` file has been added to this repository at this time. All rights remain reserved by the repository owner unless a license is explicitly added later.
