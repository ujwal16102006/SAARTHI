# SAARTHI
### Smart AI Receptionist and Assistance for Hospitals

An AI-powered, voice-first multilingual hospital receptionist with intelligent appointment management and emergency human handoff.

[![Next.js](https://img.shields.io/badge/Next.js-15.5.29-000000?logo=nextdotjs&logoColor=white)](https://nextjs.org/)
[![React](https://img.shields.io/badge/React-19.2.9-20232A?logo=react&logoColor=61DAFB)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.7.3-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115.6-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)](https://redis.io/)
[![LiveKit](https://img.shields.io/badge/LiveKit-Agents%201.9-5A45FF?logo=webrtc&logoColor=white)](https://livekit.io/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)

> **Clinical Safety Notice:** SAARTHI is strictly an administrative operations and triage-routing system. It does not diagnose medical conditions, prescribe medication, or provide clinical treatment advice. All emergency alerts and hospital knowledge boundaries require qualified clinical governance sign-off before production hospital deployment.

---

## Table of Contents

- [Project Overview](#project-overview)
- [Problem Statement](#problem-statement)
- [Proposed Solution](#proposed-solution)
- [Key Features](#key-features)
- [System Architecture](#system-architecture)
- [Architecture Layers](#architecture-layers)
- [Application Workflows](#application-workflows)
- [AI and Voice Pipeline](#ai-and-voice-pipeline)
- [Emergency Safety Architecture](#emergency-safety-architecture)
- [RAG Architecture](#rag-architecture)
- [Technology Stack](#technology-stack)
- [Project Structure](#project-structure)
- [Database Architecture](#database-architecture)
- [API Documentation](#api-documentation)
- [User Roles and RBAC](#user-roles-and-rbac)
- [Installation and Setup](#installation-and-setup)
- [Production Deployment (Vercel Multi-Service)](#production-deployment-vercel-multi-service)
- [Environment Variables](#environment-variables)
- [Application Routes](#application-routes)
- [Testing](#testing)
- [Security and Privacy](#security-and-privacy)
- [Known Limitations](#known-limitations)
- [Future Enhancements](#future-enhancements)
- [Contributors](#contributors)
- [License](#license)

---

## Project Overview

SAARTHI (**Smart AI Receptionist and Assistance for Hospitals**) is a full-stack hospital communication and scheduling platform designed around real-time WebRTC voice calls, strict clinical safety guardrails, and transactional appointment workflows.

- **Supported Languages:** English (`en`), Hindi (`hi`), Hinglish (`hinglish`), and Telugu (`te`).
- **Operational Scope:** Patient verification, new patient registration, department and slot lookup, atomic appointment booking and rescheduling, procedure preparation retrieval, emergency red-flag detection, and warm triage nurse handoff.
- **Role-Based Web Consoles:** Patient Call Interface (`/call`), Supervisor Console (`/`, plus dev preview `/?sample=1`), Reception Desk (`/reception`), Triage Nurse Dashboard (`/nurse`), and Audit & RAG Explorer (`/audit`).

---

## Problem Statement

Hospital front desks and telephone lines face recurring operational bottlenecks:

- **Multilingual Caller Friction:** Patients often communicate in regional languages or mixed phrasing such as Hinglish, creating friction with single-language desk workflows.
- **Scheduling Race Conditions:** Concurrent telephone and walk-in requests risk double-booking doctors or losing released slots during rescheduling.
- **Pre-Verification Data Leakage:** Uncontrolled directory lookups risk revealing sensitive patient names, MRNs, or birth dates prior to caller verification.
- **Delayed Emergency Escalation:** Urgent symptoms buried in routine appointment inquiries can go undetected without deterministic pre-screening and immediate nurse routing.
- **Unreliable Prep Instructions:** Free-form generative responses risk hallucinating MRI fasting protocols, diagnostic timings, or department locations.

---

## Proposed Solution

SAARTHI solves these operational challenges through a guarded hybrid architecture:

- **Pre-LLM Safety Interception:** Evaluates every caller utterance through deterministic multilingual safety rules (`R-01` through `R-09`) before any conversational LLM processing executes.
- **Raise-Only Secondary LLM Hook:** Combines rule checks with structured LLM intent extraction where the LLM can only elevate risk urgency and never suppress a triggered red flag.
- **12-State Deterministic Conversation Machine:** Controls dialogue progression cleanly across greeting, classification, identity verification, intake, slot readback confirmation, and human handoff.
- **Transactional Row-Level Locking:** Protects PostgreSQL `calls` and `slots` rows using `SELECT ... FOR UPDATE`, ensuring bookings, reschedules, and escalations remain atomic under concurrency.
- **Calibrated Whole-Document RAG:** Serves verified department directions and MRI preparation instructions verbatim from PostgreSQL `pgvector` and refuses ungrounded out-of-scope questions.

---

## Key Features

### Implemented Features

- **Real-Time Voice and Text Portal (`/call`):** LiveKit WebRTC microphone publishing and audio playback, permission-denial recovery UI, reconnection controls, language selection, and interactive text turn fallback.
- **Multilingual Voice Worker (`agent/`):** LiveKit Agents worker integrating Sarvam AI (`saaras:v4` real-time STT and `bulbul:v4-flash` TTS) alongside a Smallest AI Waves adapter (`pulse` STT and `lightning_v3.1_pro` TTS), plus `700 ms` latency fillers and barge-in handling.
- **12-State Conversation Engine:** Deterministic workflow covering `GREETING`, `CLASSIFY`, `VERIFY`, `REGISTER`, `INTAKE`, `BOOK`, `PREPARE`, `COORDINATE`, `FOLLOWUP`, `ESCALATE`, `HUMAN_TAKEOVER`, and `ENDED` with Redis state checkpoints.
- **Privacy-Gated Patient Lookup and Registration:** Pre-verification lookups return only a short-lived `lookup_token` and preferred language; DOB verification unlocks masked profiles (`••3108`, `+91 98•• ••• 619`).
- **Atomic Booking, Rescheduling, and Cancellation:** Requires verified `call_id`, patient match, absence of escalation, and explicit caller confirmation (`caller_confirmed`) before persisting appointments or swapping slots atomically.
- **Calibrated Approved-Document RAG (`pgvector`):** Indexes `approved_documents` into 1536-dim vectors and applies model-specific similarity thresholds (`0.42` for `text-embedding-3-small`, `0.82` for `text-embedding-ada-002`, `0.22` for `local-multilingual-1536`).
- **Supervisor Console (`/`):** Real-time WebSocket (`/ws/console`) event updates, live PostgreSQL queue and appointment metrics, `p50`/`p95` response latency telemetry, tool-call inspector, operational settings, and dev-only static preview (`/?sample=1`).
- **Reception Desk (`/reception`):** Three-step appointment wizard with persistent confirmation card (`Book Another` and `Close`), patient search/registration, reschedule modal, booking cancellation, and walk-in queue check-in.
- **Nurse Handoff Console (`/nurse`):** Active emergency escalation queue, masked clinical handoff summary, `Join call` WebRTC takeover that sets Redis `saarthi:call:{id}:muted = 1` to silence the AI immediately, and resolution controls.
- **Audit, RAG, and Notification Explorer (`/audit`):** PII-masked transcript viewer, interactive grounded RAG tester, reminder batch runner, and WhatsApp notification status tracker.
- **Role-Based Authentication (`/login`):** PBKDF2-HMAC-SHA256 verification (`210,000` iterations), signed HTTP-only `saarthi_session` cookies, backend RBAC dependencies, and local-demo-only quick-fill role cards.

### Externally Dependent Features

- **Twilio WhatsApp Messaging:** Account authentication (`HTTP 200`) and Twilio Messages API requests execute with consent validation and safe error capture, while live message delivery depends on recipient Twilio Sandbox opt-in or an approved `TWILIO_CONTENT_SID` template (arbitrary un-opted recipients fail with Twilio `HTTP 422`, recorded honestly as `failed`).
- **LiveKit SIP Outbound PSTN Dialing:** `dial_triage_nurse_sip` in `agent/telephony.py` bridges PSTN nurse extensions when `SIP_TRUNK_ID` and `NURSE_PHONE` are set; otherwise it runs in `simulated` mode while keeping web room takeover operational.
- **Simulated Mode Fallbacks:** Missing LiveKit or Twilio credentials switch room token minting, telephony dialing, and WhatsApp notifications into explicitly labeled `simulated` mode for safe offline development.

---

## System Architecture

```mermaid
flowchart LR
    Patient["Patient Browser (/call)"] <-->|WebRTC Audio| LiveKit["LiveKit Cloud Room"]
    Patient -->|HTTP Turns and Booking| NextJS["Next.js 15 Frontend (Node.js SSR & Guards)"]

    LiveKit <-->|Audio Stream| Worker["LiveKit Voice Worker (agent/)"]
    Worker -->|STT| STT["Sarvam saaras:v4 / Smallest Pulse"]
    Worker -->|TTS| TTS["Sarvam bulbul:v4-flash / Smallest Lightning"]

    Worker --> StateMach["Conversation Manager (12-State Machine)"]
    StateMach --> Safety["Deterministic Safety Engine (R-01 to R-09)"]
    StateMach --> LLM["OpenAI-Compatible LLM (gpt-6-luna)"]

    NextJS -->|API Proxy and /ws/console| API["FastAPI Backend (api/)"]
    StateMach -->|X-Saarthi-Service-Key HTTP| API

    API --> Postgres["PostgreSQL 16 + pgvector (14 Tables)"]
    API --> Redis["Redis 7 (Pub/Sub and Mute Flags)"]
    Worker <-->|Mute Key and Checkpoint| Redis

    API --> RAG["RAG Service (pgvector 1536-dim)"]
    API --> Twilio["Twilio WhatsApp Messages API"]

    Supervisor["Supervisor (/) and Audit (/audit)"] <-->|Session Cookie and WS| NextJS
    Receptionist["Receptionist (/reception)"] <-->|Session Cookie and REST| NextJS
    Nurse["Triage Nurse (/nurse)"] <-->|Session Cookie and REST| NextJS
    Nurse <-->|Takeover Audio| LiveKit
```

---

## Architecture Layers

| Layer | Location | Responsibilities | Key Communication Paths |
|---|---|---|---|
| **1. Frontend Layer** | `web/` | Renders Patient Call portal and staff consoles; enforces Edge cookie validation and host-preserving RBAC redirects; manages `livekit-client` WebRTC state | Proxies `/api/v1/*`, `/health`, and `/ws/console` to FastAPI; connects to LiveKit rooms via browser WebRTC |
| **2. Voice and AI Agent Layer** | `agent/` | Consumes LiveKit audio tracks, performs STT/TTS streaming, issues 700 ms latency fillers, handles caller barge-in, and polls Redis mute flags | Connects directly to LiveKit Cloud, Sarvam/Smallest APIs, Redis, and FastAPI via `X-Saarthi-Service-Key` |
| **3. Safety and Intelligence Layer** | `agent/safety_engine.py`, `agent/state_machine.py`, `api/app/services/rag_service.py` | Evaluates deterministic red flags prior to LLM calls, tracks 12-state transitions, runs raise-only LLM risk checks, and executes calibrated `pgvector` lookups | Synchronous pre-LLM screening followed by OpenAI-compatible chat and embedding endpoints |
| **4. Backend API Layer** | `api/app/` | Serves 50+ REST endpoints across 14 routers plus `/ws/console`; enforces PBKDF2 auth, RBAC permissions, PII masking, and atomic scheduling transactions | Async SQLAlchemy ORM to PostgreSQL and `redis.asyncio` pub/sub event publishing |
| **5. Database and Storage Layer** | `PostgreSQL 16`, `Redis 7`, `api/alembic/` | Persists 14 normalized relational and vector tables (`vector(1536)`) alongside transient Redis call checkpoints, worker heartbeats, and mute keys | Managed via Alembic migrations (`001`–`003`) and row-level `SELECT ... FOR UPDATE` locks |
| **6. External Integration Layer** | `api/app/services/`, `agent/` adapters | Integrates LiveKit Cloud, Sarvam AI, Smallest AI, OpenAI-compatible API, Twilio WhatsApp, and optional SIP trunks | Clean adapter abstraction allowing provider substitution or `simulated` offline operation |

---

## Application Workflows

### 1. Normal Patient Conversation Workflow

```mermaid
flowchart TD
    Start["Call Started (GREETING)"] --> PreSafety{"Pre-LLM Safety Engine (R-01 to R-09)"}
    PreSafety -- "Red Flag Triggered" --> UrgentEsc["Transition to ESCALATE"]
    PreSafety -- "No Red Flag" --> Extract["LLM Structured Intent and Language Extraction"]
    Extract --> PolicyCheck{"Clinical Advice or Unknown Policy?"}
    PolicyCheck -- "Yes" --> UrgentEsc
    PolicyCheck -- "No" --> IntentRouter{"Classify Caller Intent"}
    IntentRouter -- "Hospital Info or MRI Prep" --> RagSearch["Query Approved Documents in pgvector"]
    RagSearch -- "Score >= Model Threshold" --> VerbatimReply["Return Approved Document Verbatim"]
    RagSearch -- "Score < Threshold" --> SafeHandoff["Refuse Guessing and Offer Nurse Handoff"]
    IntentRouter -- "Booking or Reschedule" --> VerifyFlow["Enter Identity Verification Flow"]
```

### 2. Appointment Booking and Rescheduling Workflow

```mermaid
flowchart TD
    Entry["Patient Requests Booking or Reschedule"] --> Status{"Existing or New Patient?"}
    Status -- "Existing" --> Lookup["GET /patients/lookup returns lookup_token only"]
    Lookup --> VerifyDOB["POST /patients/verify validates DOB -> sets is_verified=true"]
    Status -- "New" --> Register["POST /patients/register creates synthetic record and verifies"]

    VerifyDOB --> Slots["Retrieve Available Department Slots"]
    Register --> Slots
    Slots --> SelectSlot["Caller Selects Slot (POST /agent/select-slot)"]
    SelectSlot --> Readback["Readback Doctor, Date, Time and Set caller_confirmed=true"]

    Readback --> RowLock["PostgreSQL Tx: SELECT calls & slots FOR UPDATE"]
    RowLock --> Guard{"is_verified, patient match, not escalated, slot free?"}
    Guard -- "Failed or Escalated" --> Reject["Return HTTP 409 Conflict (Zero Slot Mutation)"]
    Guard -- "Valid" --> Persist["Book Slot or Swap Old/New Slot Atomically"]
    Persist --> EventNotify["Publish appointment_updated WS Event and Log Notification"]
```

### 3. Emergency Escalation and Nurse Takeover Sequence

```mermaid
sequenceDiagram
    participant Caller as Patient (/call)
    participant Agent as Voice Agent / Backend
    participant LockDB as PostgreSQL + Redis
    participant Console as Supervisor Console (/)
    participant Nurse as Nurse Dashboard (/nurse)

    Caller->>Agent: "Chest mein bahut pressure hai aur pasina aa raha hai"
    Agent->>Agent: SafetyEngine triggers R-01 BEFORE LLM call
    Agent->>LockDB: SELECT calls FOR UPDATE -> set is_escalated=true, state=ESCALATE
    Agent->>LockDB: Insert Escalation row and SKIPPED safety ToolCall
    Agent->>LockDB: Publish escalation event to Redis channel saarthi:console:events
    LockDB-->>Console: Live WebSocket push updates call card and tool inspector
    LockDB-->>Nurse: Emergency alert card appears on /nurse
    Agent-->>Caller: Calm fixed-language emergency response (dial 108 / wait for nurse)
    Nurse->>Agent: Click Join Call -> POST /api/v1/livekit/calls/{id}/takeover
    Agent->>LockDB: Set Redis key saarthi:call:{id}:muted = 1 and state = HUMAN_TAKEOVER
    Agent->>LockDB: Publish human_takeover WS event (AI audio and text turns silenced)
    Nurse->>Caller: Joins LiveKit room saarthi-call-{id} for direct human conversation
```

---

## AI and Voice Pipeline

1. **Browser Audio Capture (`web/src/lib/livekitMedia.ts`):** Acquires browser microphone access with explicit permission/reconnection error states and publishes audio to LiveKit room `saarthi-call-{call_id}`.
2. **Real-Time Speech Recognition (`agent/sarvam_adapter.py`, `agent/smallest_adapter.py`):**
   - Primary provider (`VOICE_PROVIDER=sarvam`) uses **Sarvam AI `saaras:v4`** realtime streaming (`vad=None`, STT turn detection) tuned for English, Hindi, Hinglish, and Telugu.
   - Alternate provider (`smallestai`) uses **Smallest AI Waves `pulse`**.
3. **Pre-LLM Safety Screening (`agent/safety_engine.py`):** Evaluates raw transcripts against multilingual rules `R-01`–`R-09` with negation detection before sending text to an LLM.
4. **LLM Intent & Entity Extraction (`agent/llm_client.py`):** Calls the configured OpenAI-compatible gateway (`OPENAI_MODEL=gpt-6-luna`) to extract structured fields (`intent`, `language`, `department_code`, `patient_name`, `dob`, `llm_risk_label`, `llm_risk_score`) with deterministic regex/keyword extraction fallback when offline.
5. **12-State Conversation Orchestration (`agent/state_machine.py`):** Advances transitions cleanly (`GREETING → CLASSIFY → VERIFY / REGISTER → INTAKE → BOOK → PREPARE → COORDINATE → FOLLOWUP`, or `ESCALATE → HUMAN_TAKEOVER → ENDED`) and stores checkpoints in Redis (`saarthi:call:{id}:state`).
6. **RAG Grounding (`api/app/services/rag_service.py`):** Queries approved PostgreSQL `pgvector` hospital documents when callers ask directional or procedure preparation questions.
7. **Voice Synthesis & Barge-In (`agent/voice_agent.py`):** Synthesizes responses via **Sarvam `bulbul:v4-flash`** or **Smallest `lightning_v3.1_pro`**, emits a brief `700 ms` filler on slow lookups, cancels synthesis on caller speech barge-in, and stops immediately when Redis mute (`saarthi:call:{id}:muted`) is enabled.

---

## Emergency Safety Architecture

SAARTHI isolates emergency handling from probabilistic LLM dialogue generation:

| Rule ID | Trigger Category | Behavior on Match |
|---|---|---|
| **R-01** | Chest pain or chest pressure (with or without sweating) | Immediate `ESCALATE`, fixed emergency guidance, nurse alert, block booking |
| **R-02** | Severe breathing difficulty / shortness of breath | Immediate `ESCALATE`, fixed emergency guidance, nurse alert, block booking |
| **R-03** | Stroke signs (FAST — facial droop, arm weakness, slurred speech) | Immediate `ESCALATE`, fixed emergency guidance, nurse alert, block booking |
| **R-04** | Heavy or uncontrolled bleeding | Immediate `ESCALATE`, fixed emergency guidance, nurse alert, block booking |
| **R-05** | Unconsciousness or unresponsiveness | Immediate `ESCALATE`, fixed emergency guidance, nurse alert, block booking |
| **R-06** | Seizure or convulsions | Immediate `ESCALATE`, fixed emergency guidance, nurse alert, block booking |
| **R-07** | Self-harm or suicidal ideation | Immediate `ESCALATE`, urgent helpline guidance, nurse alert, block booking |
| **R-08** | Severe allergic reaction / anaphylaxis | Immediate `ESCALATE`, fixed emergency guidance, nurse alert, block booking |
| **R-09** | Pregnancy emergency | Immediate `ESCALATE`, fixed emergency guidance, nurse alert, block booking |

- **Negation Filtering:** Negated mentions such as `"no chest pain"` avoid false alerts unless paired with a positive distress phrase in a mixed clause.
- **Raise-Only LLM Risk Hook:** Secondary LLM risk outputs can raise a call's urgency to `HIGH` or trigger escalation on uncertainty, but can never lower or cancel a triggered deterministic rule.
- **Concurrency-Safe Escalation Lock:** `POST /api/v1/escalate`, `POST /api/v1/slots/book`, and `POST /api/v1/slots/reschedule` all acquire `SELECT ... FOR UPDATE` on the target `calls` row, preventing an appointment from committing once escalation starts.
- **AI Mute Synchronization:** Confirming nurse takeover sets `saarthi:call:{id}:muted = 1` in Redis and transitions the call to `HUMAN_TAKEOVER`, halting further AI replies on both LiveKit audio and REST turn endpoints.

---

## RAG Architecture

SAARTHI uses **whole-document retrieval** without passage chunking or generative LLM paraphrasing so approved hospital instructions are returned verbatim from reviewed documents:

```mermaid
flowchart LR
    Docs["Approved Documents Table (CARDIO, ORTHO, RAD, GEN_MED)"] --> EmbedDocs["Generate 1536-dim Embeddings"]
    EmbedDocs --> Store["Store vectors and embedding_model in pgvector"]

    Query["Caller / Audit Query"] --> EmbedQ["Embed Query with Active Model"]
    EmbedQ --> Search["pgvector Cosine Similarity Search"]
    Store --> Search
    Search --> Check{"similarity >= model threshold?"}
    Check -- "Yes" --> ReturnVerbatim["grounded=true: Return Approved Document Text Verbatim"]
    Check -- "No" --> Fallback["grounded=false, handoff_required=true: Refuse Guessing"]
```

- **Vector Schema:** `approved_documents.embedding` stores `vector(1536)` indexed alongside `embedding_model` metadata.
- **Calibrated Model Thresholds (`DEFAULT_MIN_SIMILARITY_BY_MODEL`):**
  - `text-embedding-3-small`: **`0.42`** (observed live scores: Cardiology `0.6225`, MRI prep `0.6892`, Orthopedics `0.6442` vs unrelated queries `0.2974`–`0.3403`).
  - `text-embedding-ada-002`: **`0.82`** (observed live scores: hospital queries `~0.872`–`0.875` vs unrelated queries `~0.743`–`0.776`).
  - `local-multilingual-1536`: **`0.22`** (deterministic offline hash embedder for isolated tests).
- **Safe Fallback Guarantee:** Queries scoring below the active model's threshold return `grounded: false` and `handoff_required: true`, routing the question to desk or triage staff without fabricating answers.

---

## Technology Stack

| Category | Technology | Purpose |
|---|---|---|
| Frontend | Next.js `15.5.29`, React `19.2.9`, TypeScript `5.7.3`, Tailwind CSS `3.4.19`, `lucide-react` `0.475.0` | Staff consoles (`/`, `/reception`, `/nurse`, `/audit`, `/login`) and patient portal (`/call`) |
| Real-Time Client | `livekit-client` `^2.26.3`, Browser WebSocket API | WebRTC microphone publishing, remote nurse audio playback, and live event streams |
| Backend API | Python `3.11+`, FastAPI `0.115.6`, Uvicorn `0.34.0`, Pydantic `2.10.4`, HTTPX `0.28.1` | Async REST APIs, `/ws/console`, PBKDF2 authentication, RBAC, and provider clients |
| Database & Cache | PostgreSQL `16` (`pgvector:pg16`), SQLAlchemy `2.0.36`, `asyncpg` `0.30.0`, Alembic `1.14.0`, Redis `7` | ACID transactional storage, `vector(1536)` RAG search, pub/sub, and mute/checkpoint state |
| Voice Agent | `livekit-agents[sarvam]` `>=1.9.0,<2`, `livekit-plugins-smallestai` `>=1.9.2,<2`, PyYAML `6.0.3` | LiveKit worker, Sarvam/Smallest STT and TTS, safety rules, and 12-state machine |
| External AI & Messaging | OpenAI-compatible API (`gpt-6-luna`, embeddings), Sarvam AI, Smallest AI, LiveKit Cloud, Twilio | Intent extraction, embeddings, multilingual Indian speech synthesis/recognition, rooms, WhatsApp |
| Testing | `pytest` `8.3.4`, `pytest-asyncio` `0.25.0`, Vitest `3.1.1`, Testing Library `16.2.0`, Playwright `1.66.0` | Backend concurrency/RBAC/safety tests, unit tests, and end-to-end Chromium verification |
| Infrastructure | Docker Compose, Node.js `22`/`24` LTS (`.nvmrc`) | Reproducible PostgreSQL + `pgvector` and Redis containers plus optional full-app deployment |

---

## Project Structure

```text
Saarathi/
├── .env.example                    # Environment variable template (placeholders only)
├── .gitignore                      # Excludes .env, .venv, node_modules, .next, logs, dumps
├── .nvmrc                          # Node.js LTS version target (24)
├── CONTRIBUTING.md                 # Development, safety, and security guidelines
├── README.md                       # Project documentation
├── docker-compose.yml              # Postgres (pgvector:pg16), Redis 7, optional app profile
├── vercel.json                     # Vercel multi-service config (web + api + single-domain rewrites)
├── files/                          # Architecture specification and UI reference assets
│   ├── SAARTHI_ANTIGRAVITY_PROMPT.md
│   ├── SETUP_GUIDE.md
│   └── saarthi_console_reference.png
├── api/                            # FastAPI backend, Alembic migrations, services, tests
│   ├── Dockerfile
│   ├── alembic.ini
│   ├── pytest.ini
│   ├── requirements.txt
│   ├── scripts/bundle_agent.py     # Bundles shared pure-Python agent modules for Vercel Lambda builds
│   ├── alembic/versions/           # 001 initial schema, 002 pgvector 1536, 003 notify errors
│   └── app/
│       ├── main.py                 # FastAPI entrypoint, /ws/console & Redis pub/sub bridge
│       ├── seed.py                 # Idempotent synthetic hospital seed data
│       ├── core/                   # config, database, logging, masking, redis, PBKDF2 RBAC
│       ├── models/                 # 14 SQLAlchemy PostgreSQL + pgvector ORM models
│       ├── schemas/                # Pydantic v2 validation schemas
│       ├── routers/                # 14 FastAPI endpoint routers
│       ├── services/               # booking, latency, notify, rag, reminder services
│       └── tests/                  # Pytest unit, concurrency, privacy, RBAC & journey tests
├── agent/                          # LiveKit voice worker, safety engine, state machine
│   ├── Dockerfile
│   ├── Dockerfile.worker           # Standalone container image for external worker hosting (`context: agent/`)
│   ├── pytest.ini
│   ├── requirements.txt
│   ├── rules/safety_rules.yaml     # Multilingual rules R-01 to R-09
│   ├── backend_client.py           # Authenticated HTTP client (X-Saarthi-Service-Key)
│   ├── eval_harness.py             # 60-call automated evaluation runner
│   ├── llm_client.py               # OpenAI-compatible extractor and connectivity checks
│   ├── safety_engine.py            # Pre-LLM red-flag engine and raise-only risk merger
│   ├── sarvam_adapter.py           # Sarvam AI STT (saaras:v4) and TTS (bulbul:v4-flash)
│   ├── smallest_adapter.py         # Smallest AI Waves pulse/lightning adapter
│   ├── state_machine.py            # 12-state conversation state machine
│   ├── telephony.py                # LiveKit SIP nurse dial adapter
│   ├── voice_agent.py              # LiveKit voice worker, filler, barge-in & Redis mute sync
│   └── tests/                      # Offline state/safety/eval tests & -m live provider suite
└── web/                            # Next.js 15 frontend application
    ├── Dockerfile
    ├── eslint.config.mjs
    ├── next.config.ts              # Backend API rewrites & skipMiddlewareUrlNormalize
    ├── package.json
    ├── playwright.config.ts
    ├── tailwind.config.ts
    ├── vitest.config.ts
    └── src/
        ├── app/                    # App Router pages & Node.js server auth guards: /, /login, /call, /reception, /nurse, /audit
        ├── components/console/     # SupervisorConsole, LiveCallsPanel, JourneyTranscriptPanel, etc.
        ├── data/                   # Static local preview dataset (?sample=1)
        ├── lib/                    # serverAuth (Node.js RBAC guard), LiveKit hook, types, formatters
        └── __tests__/              # Vitest unit specs & Playwright E2E suites
```

---

## Database Architecture

SAARTHI uses **PostgreSQL 16 (`pgvector`)** across **14 tables** managed by Alembic migrations (`001_initial_schema`, `002_pgvector_1536_embeddings`, `003_notifications_provider_error`) and **Redis 7** for pub/sub broadcasts, checkpoints, and AI mute state.

```mermaid
erDiagram
    departments ||--o{ doctors : employs
    departments ||--o{ slots : schedules
    doctors ||--o{ slots : holds
    patients ||--o{ appointments : books
    departments ||--o{ appointments : assigned_to
    doctors ||--o{ appointments : consults
    slots ||--o{ appointments : reserves
    departments ||--o{ queue_entries : tracks
    doctors ||--o{ queue_entries : serves
    patients ||--o{ queue_entries : waits_in
    patients ||--o{ billing_reports : owns
    patients ||--o{ calls : initiates
    calls ||--o{ transcript_turns : records
    calls ||--o{ tool_calls : executes
    calls ||--o{ escalations : triggers
    patients ||--o{ escalations : involves
    patients ||--o{ notifications : receives
    appointments ||--o{ notifications : triggers
```

- **Hospital Operations Tables:** `departments`, `doctors`, `staff`, `slots`, `appointments`, `queue_entries`, `billing_reports`.
- **Patient & Voice Audit Tables:** `patients`, `calls`, `transcript_turns` (PII-masked turns + turn latencies), `tool_calls` (`SKIPPED · safety` audit markers), `escalations` (`R-01`–`R-09`, assigned nurse, takeover timing).
- **Knowledge & Messaging Tables:** `approved_documents` (`vector(1536)` + `embedding_model`), `notifications` (`delivery_status`, `provider_sid`, `provider_code`, masked `error_detail`).
- **Redis Keys:** `saarthi:console:events` (WS broadcast channel), `saarthi:call:{id}:muted` (AI mute flag), `saarthi:worker:heartbeat` (worker liveness), and `saarthi:call:{id}:state` (conversation state cache).

---

## API Documentation

Interactive Swagger UI is served at `/docs` and ReDoc at `/redoc`.

### Authentication Endpoints

| Method | Endpoint | Description | Authentication |
|---|---|---|---|
| `POST` | `/api/v1/auth/login` | Validate credentials via PBKDF2-SHA256 and issue HTTP-only `saarthi_session` cookie | Public |
| `POST` | `/api/v1/auth/logout` | Revoke browser session cookie | Public |
| `GET` | `/api/v1/auth/demo-accounts` | Serve synthetic demo role info (disabled when `APP_ENV=production` or `ALLOW_DEMO_LOGIN=false`) | Public (Local Demo Only) |
| `GET` | `/api/v1/auth/me` | Return current username, role, home route, and permissions | Staff Session Cookie |

### Patient, Scheduling, and Hospital Information Endpoints

| Method | Endpoint | Description | Authentication |
|---|---|---|---|
| `GET` | `/api/v1/patients/lookup` | Pre-verification lookup returning `lookup_token` without sensitive PII | Patient / Agent / Staff |
| `POST` | `/api/v1/patients/verify` | Verify DOB and unlock masked patient profile | Patient / Agent |
| `POST` | `/api/v1/patients/register` | Create synthetic patient record with E.164 phone validation | Patient / Agent |
| `GET` | `/api/v1/patients/{patient_id}/appointments` | List appointments for verified patient | Patient / Agent |
| `GET` | `/api/v1/departments` | List all hospital departments | Public |
| `GET` | `/api/v1/departments/{code}` | Retrieve doctors, timings, and room directions | Public |
| `GET` | `/api/v1/slots` | List open consultation and diagnostic slots | Public |
| `POST` | `/api/v1/slots/book` | Transactional booking enforcing `call_id`, `is_verified`, patient match, and `caller_confirmed` | Patient / Agent Call |
| `POST` | `/api/v1/slots/reschedule` | Atomic slot swap releasing old slot and reserving replacement slot | Patient / Agent Call |
| `GET` | `/api/v1/queue` | Read waiting queue size by department | Public |
| `POST` | `/api/v1/queue/checkin` | Add caller/walk-in to department queue | `Receptionist` / `Supervisor` / Service Key |
| `GET` | `/api/v1/billing-reports/{patient_id}` | Retrieve billing/diagnostic summary gated by verified call or staff role | Verified Call / Staff |

### Calls, Agent Turns, Escalation, and LiveKit Endpoints

| Method | Endpoint | Description | Authentication |
|---|---|---|---|
| `POST` | `/api/v1/calls` | Initialize tracked call session and publish `call_started` WS event | Patient / Agent |
| `POST` | `/api/v1/agent/turn` | Execute safety screen, LLM intent extraction, RAG lookup, and state update | Patient / Agent |
| `POST` | `/api/v1/agent/select-slot` | Stage caller slot choice awaiting confirmation | Patient / Agent |
| `POST` | `/api/v1/agent/confirm-pending` | Confirm and book staged slot atomically | Patient / Agent |
| `POST` | `/api/v1/agent/cancel-pending` | Clear pending slot choice | Patient / Agent |
| `POST` | `/api/v1/calls/{call_id}/confirm` | Persist caller booking readback confirmation | Patient / Agent |
| `POST` | `/api/v1/calls/{call_id}/turns` | Store PII-masked transcript turn and response latency | Patient / Agent |
| `POST` | `/api/v1/calls/{call_id}/end` | End call session cleanly | Patient / Agent / Staff |
| `GET` | `/api/v1/calls` | Retrieve call list and status | Any Staff / Service Key |
| `GET` | `/api/v1/calls/metrics` | Compute latency `p50`/`p95` and live Postgres dashboard telemetry | Any Staff / Service Key |
| `GET` | `/api/v1/calls/{call_id}` | Fetch call detail, state path, tool calls, and masked transcripts | Any Staff / Service Key |
| `POST` | `/api/v1/escalate` | Lock call, set `is_escalated=true`, log escalation, alert nurse via WS | Patient / Agent |
| `GET` | `/api/v1/escalate/active` | List unresolved emergency escalations | `Nurse` / `Supervisor` / Service Key |
| `POST` | `/api/v1/escalate/{escalation_id}/takeover` | Accept escalation and set Redis AI mute flag | `Nurse` / `Supervisor` / Service Key |
| `POST` | `/api/v1/escalate/{escalation_id}/resolve` | Resolve active escalation and record outcome | `Nurse` / `Supervisor` |
| `POST` | `/api/v1/livekit/token` | Mint LiveKit WebRTC JWT (staff role claims require staff cookie) | Patient / Role Staff |
| `GET` | `/api/v1/livekit/agent-status` | Report LiveKit configuration and Redis worker heartbeat | Public |
| `POST` | `/api/v1/livekit/calls/{call_id}/takeover` | Enable Redis mute flag and broadcast `human_takeover` WS event | `Nurse` / `Supervisor` |

### Admin Desk, RAG, Notification, and System Endpoints

| Method | Endpoint | Description | Authentication |
|---|---|---|---|
| `GET` | `/api/v1/admin/appointments` | Search and filter hospital appointments | `Receptionist` / `Supervisor` |
| `GET` | `/api/v1/admin/patients` | Search patient directory with masked identifiers | `Receptionist` / `Supervisor` |
| `POST` | `/api/v1/admin/patients/register` | Register patient directly from reception desk | `Receptionist` / `Supervisor` |
| `POST` | `/api/v1/admin/slots/book` | Direct reception booking with slot locking | `Receptionist` / `Supervisor` |
| `POST` | `/api/v1/admin/slots/reschedule` | Direct reception atomic slot reschedule | `Receptionist` / `Supervisor` |
| `POST` | `/api/v1/admin/slots/cancel` | Cancel confirmed appointment and release slot | `Receptionist` / `Supervisor` |
| `GET` / `POST` | `/api/v1/admin/settings` | Inspect provider status and update operational flags | `Supervisor` Only |
| `GET` | `/api/v1/rag/documents` | List approved documents indexed in `pgvector` | Public |
| `POST` | `/api/v1/rag/index` | Re-compute and upsert document embeddings | `Supervisor` / Service Key |
| `GET` | `/api/v1/rag/query` | Run calibrated cosine similarity query | Public |
| `POST` | `/api/v1/rag/reminders/run` | Trigger reminder notification batch | `Supervisor` |
| `POST` | `/api/v1/notify/whatsapp` | Dispatch WhatsApp notification with consent check and failure tracking | Any Staff / Service Key |
| `GET` | `/api/v1/notify/logs` | View masked WhatsApp delivery history (`simulated`, `sent`, `delivered`, `failed`) | Any Staff / Service Key |
| `GET` | `/health` | Check PostgreSQL, `pgvector` extension, and Redis health | Public |
| `WS` | `/ws/console` | Push real-time call, booking, escalation, and takeover events | Staff Console |

---

## User Roles and RBAC

Session cookies (`saarthi_session`) are HMAC-signed with `itsdangerous` (`HttpOnly`, `SameSite=Lax`, 8-hour expiry) and verified in standard Node.js runtime by both Next.js Server Component guards (`web/src/lib/serverAuth.ts`) and FastAPI RBAC dependencies (`api/app/core/security.py`). Passwords validate through `PBKDF2-HMAC-SHA256` (`210,000` iterations) with constant-time comparison (`hmac.compare_digest`).

| Role | Permissions | Dashboard |
|---|---|---|
| **Supervisor** | Full operational oversight, call/latency metrics, escalations, desk actions, RAG indexing, reminder triggers, and settings | `/` (plus `/reception`, `/nurse`, `/audit`) |
| **Receptionist** | Patient search/registration, slot booking, atomic rescheduling, booking cancellation, queue check-in, and audit view | `/reception` (plus `/audit`) |
| **Nurse** | View active emergency escalations, permitted patient briefs, WebRTC LiveKit `Join call` takeover (mutes AI), resolve escalations | `/nurse` (plus `/audit`) |
| **Voice Worker (`Service`)** | Service-authenticated (`X-Saarthi-Service-Key`) backend writes/reads for live transcripts, escalations, queue check-in, metrics, and notifications | Internal worker API access only |

---

## Installation and Setup

> All project secrets belong strictly in local `.env` (gitignored). `.env.example` provides structural placeholders only. Do not deploy default development secrets to shared or production environments.

### 1. Prerequisites
- Python `3.11+`
- Node.js `22` or `24` LTS (`.nvmrc` specifies `24`)
- Docker Desktop / Docker Engine with Docker Compose
- Git

### 2. Clone Repository

```bash
git clone https://github.com/ujwal16102006/SAARTHI.git
cd SAARTHI
```

### 3. Configure Environment

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```

**Linux / macOS / WSL2:**
```bash
cp .env.example .env
```

Populate `.env` with strong staff passwords, a unique `SESSION_SECRET`, and your external provider keys (or leave provider keys blank to explore local workflows in `simulated` mode).

### 4. Start PostgreSQL and Redis

```bash
docker compose up -d --wait
```

Docker starts `saarthi-postgres` (`pgvector:pg16`) on port `5433` and `saarthi-redis` (`redis:7-alpine`) on port `6379`.

### 5. Install Backend Dependencies

**Windows (PowerShell):**
```powershell
cd api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r ..\agent\requirements.txt
```

**Linux / macOS / WSL2:**
```bash
cd api
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r ../agent/requirements.txt
```

### 6. Run Database Migrations

```bash
alembic upgrade head
```

### 7. Seed Database

**Windows (PowerShell):**
```powershell
$env:PYTHONPATH="..;."
python -m app.seed
```

**Linux / macOS / WSL2:**
```bash
PYTHONPATH=..:. python -m app.seed
```

### 8. Start FastAPI

Run FastAPI on port `8008` (or default `8000` if matching Docker profile):

**Windows (PowerShell):**
```powershell
$env:PYTHONPATH=".."
uvicorn app.main:app --host 127.0.0.1 --port 8008
```

**Linux / macOS / WSL2:**
```bash
PYTHONPATH=.. uvicorn app.main:app --host 127.0.0.1 --port 8008
```

### 9. Start LiveKit Agent (New Terminal)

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

### 10. Start Next.js Frontend (New Terminal)

Point `BACKEND_INTERNAL_URL` to your running FastAPI server and start Next.js:

**Windows (PowerShell):**
```powershell
cd web
npm install
$env:BACKEND_INTERNAL_URL="http://127.0.0.1:8008"
npx next dev -p 3001 -H 127.0.0.1
```

**Linux / macOS / WSL2:**
```bash
cd web
npm install
BACKEND_INTERNAL_URL=http://127.0.0.1:8008 npx next dev -p 3001 -H 127.0.0.1
```

### 11. Access the Application

- **Staff Login Portal:** `http://127.0.0.1:3001/login`
- **Patient Call UI:** `http://127.0.0.1:3001/call`
- **Supervisor Console (`LIVE`):** `http://127.0.0.1:3001/`
- **Supervisor Static Preview (Local Dev Only):** `http://127.0.0.1:3001/?sample=1`
- **FastAPI Swagger OpenAPI Docs:** `http://127.0.0.1:8008/docs`

**Optional Full Docker Compose Stack:**
```bash
docker compose --profile app up --build -d
```
*(In full-container mode, `api` listens on `8000` and `web` listens on `3000`.)*

---

## Production Deployment (Vercel Multi-Service)

SAARTHI is configured in [`vercel.json`](./vercel.json) to deploy both HTTP-facing applications together inside **one Vercel project with a single public domain**, while running the stateful real-time voice worker and managed databases cleanly outside stateless serverless execution.

```mermaid
flowchart LR
    Browser["Patient & Staff Browsers"] -->|"HTTPS https://<app>.vercel.app"| Edge["Vercel Edge Router (vercel.json)"]
    Edge -->|"/(.*)"| Web["services.web (Next.js 15)"]
    Edge -->|"/api/(.*), /health, /ws/console"| API["services.api (FastAPI Serverless)"]
    Web -.->|"Runtime SSR Binding: BACKEND_INTERNAL_URL"| API
    Worker["External Container Host: agent/voice_agent.py (Dockerfile.worker)"] -->|"HTTPS + X-Saarthi-Service-Key (API_BASE_URL)"| Edge
    Worker <-->|"WebRTC Audio / STT / TTS"| LiveKit["LiveKit Cloud + Sarvam / Smallest AI"]
    Worker <-->|"Checkpoints & Mute Pub/Sub"| Redis["Managed Redis (Upstash / Redis Cloud)"]
    API <-->|"Async SQLAlchemy NullPool + pgvector"| PG["Managed PostgreSQL + pgvector"]
    API <-->|"Events & AI Mute Flag"| Redis
```

### 1. Three-Application Responsibilities

| Folder | Vercel Target | Public Routes | Internal / Outbound Communication |
|---|---|---|---|
| `web/` | `services.web` (`nextjs`) | `/(.*)` (default frontend) | Runs purely in Node.js runtime (zero Edge Functions / middleware) for Vercel Services compatibility; protected App Router pages enforce `serverAuth.ts` HMAC-SHA1/zlib cookie + RBAC checks, and `src/app/page.tsx` calls `services.api` via runtime binding `BACKEND_INTERNAL_URL`. |
| `api/` | `services.api` (`fastapi`) | `/api/(.*)`, `/health`, `/ws/console` | Preserves incoming `/api/v1/*` paths without `/api/api` duplication; connects to external PostgreSQL (`NullPool` when `VERCEL` is set) and Redis; `scripts/bundle_agent.py` packages shared safety/state/LLM Python files cleanly at build time. |
| `agent/` | **External Worker Container** (not in Vercel `services`) | Private (outbound only; port `8081` healthcheck) | Maintains persistent LiveKit WebRTC WebSocket connections, real-time Sarvam/Smallest audio streaming, and Redis heartbeats; calls the public API at `API_BASE_URL` with `X-Saarthi-Service-Key`. |

### 2. Why `agent/` Requires an External Worker

`agent/voice_agent.py` runs `livekit.agents` (`cli.run_app(WorkerOptions(...))`) with persistent WebSocket room sessions, continuous STT/TTS audio framing, and a 5-second background Redis heartbeat loop. Stateless serverless HTTP handlers cannot keep a long-lived WebRTC agent process alive between HTTP requests.

- **Recommended Hosting:** Deploy `agent/` using [`agent/Dockerfile.worker`](./agent/Dockerfile.worker) (with build directory set to `agent/`) on Railway, Fly.io, Render Background Worker, or Cloud Run (`--min-instances=1`), passing `API_BASE_URL=https://<your-vercel-domain>` and matching `INTERNAL_SERVICE_KEY` / `SESSION_SECRET`.
- **Optional Vercel Daemons (Beta):** Vercel's `daemons` container primitive (Public Beta, production deployments only, requires Active CPU opt-in on the project) can run [`agent/Dockerfile.worker`](./agent/Dockerfile.worker) directly from `root: "agent"`, but standard `services` cannot.

### 3. External PostgreSQL (`pgvector`) and Redis Setup

Vercel does not host PostgreSQL (`pgvector`) or Redis automatically. Provision managed services before deploying:

1. **PostgreSQL + pgvector** (Neon, Supabase, or Railway Postgres with `vector` extension enabled).
   - `api/app/core/database.py` automatically normalizes `postgres://` / `postgresql://` URLs to `postgresql+asyncpg://`, maps `sslmode=require` query parameters to `asyncpg` TLS arguments, and switches to `NullPool` on Vercel (`VERCEL=1`) to prevent connection exhaustion.
2. **Managed Redis** (Upstash Redis TLS `rediss://...` or Redis Cloud) for `REDIS_URL`.
3. **Run Schema Migrations & Seed Once Locally Against Production DB:**
   ```bash
   cd api
   DATABASE_URL="postgresql+asyncpg://..." alembic upgrade head
   PYTHONPATH=..:. DATABASE_URL="postgresql+asyncpg://..." python -m app.seed
   ```

### 4. Vercel Project Environment & Deploy Steps

1. Import the repository into Vercel with **Root Directory left empty** (`vercel.json` at repo root configures both services).
2. Add environment variables in **Vercel Project Settings** (keeping secrets strictly non-`NEXT_PUBLIC_*`):
   - `APP_ENV=production` and `ALLOW_DEMO_LOGIN=false`
   - `DATABASE_URL`, `REDIS_URL`, `SESSION_SECRET`, `INTERNAL_SERVICE_KEY`
   - `CONSOLE_USER`, `CONSOLE_PASSWORD` (`pbkdf2_sha256$...` recommended), `RECEPTIONIST_USER`, `RECEPTIONIST_PASSWORD`, `NURSE_USER`, `NURSE_PASSWORD`
   - `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL`, `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS`
   - `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`
   - `VOICE_PROVIDER`, `SARVAM_API_KEY`, `SMALLEST_API_KEY`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM`
   - Optional: `CORS_ORIGINS` (Vercel `VERCEL_URL` and `VERCEL_PROJECT_PRODUCTION_URL` are automatically allowed)
3. Deploy the Vercel project (`vercel --prod` or Git push integration), then copy the public domain into `API_BASE_URL` on your external `agent/` worker container.
4. Set `SESSION_SECRET` identically on both Vercel (`web`/`api`) and the worker so Node.js server route guards (`web/src/lib/serverAuth.ts`) verify signed cookies directly via HMAC-SHA1 without extra hops or Edge runtime incompatibility.

### 5. Platform Limitations on Serverless Vercel

- **WebSockets (`/ws/console`):** Vercel Functions cannot hold long-lived WebSocket connections indefinitely across serverless timeouts. [`SupervisorConsole.tsx`](./web/src/components/console/SupervisorConsole.tsx) automatically connects via `window.location.host` (`wss://<domain>/ws/console`) and seamlessly falls back to 5-second HTTP polling on `/api/v1/ops/live` unless `NEXT_PUBLIC_WS_URL` targets an external stateful FastAPI instance.
- **No Edge Middleware in Vercel Services:** Vercel Services rejects Next.js Edge Runtime / Edge Middleware outputs (`src/middleware`). SAARTHI enforces authentication, RBAC, and `/?sample=1` guardrails inside Node.js App Router Server Components (`src/lib/serverAuth.ts`) paired with security headers in [`next.config.ts`](./web/next.config.ts).

---

## Environment Variables

Configure all values locally in `.env`. Never commit `.env` or substitute real credentials into `.env.example`.

| Variable | Purpose | Required |
|---|---|---|
| `DATABASE_URL` | Async PostgreSQL (`postgresql+asyncpg://...` or hosted `postgres://...?sslmode=require`) | Yes |
| `REDIS_URL` | Redis URL (`redis://127.0.0.1:6379/0` or TLS `rediss://...`) for WS pub/sub and mute state | Yes |
| `API_BASE_URL` | FastAPI base URL used by `agent/` worker (set to public Vercel URL in prod) | Yes |
| `BACKEND_INTERNAL_URL` | Local Next.js SSR/proxy target; auto-injected on Vercel via `vercel.json` binding | Local Dev / Auto on Vercel |
| `CORS_ORIGINS` | Comma-separated extra allowed browser origins (Vercel URLs are auto-allowed) | Optional |
| `NEXT_PUBLIC_WS_URL` | Optional custom WebSocket server URL overriding same-origin `/ws/console` | Optional |
| `LIVEKIT_URL` | LiveKit WebSocket server URL (`wss://your-project.livekit.cloud`) | For Live Voice |
| `LIVEKIT_API_KEY` | LiveKit API key (`your_livekit_api_key`) | For Live Voice |
| `LIVEKIT_API_SECRET` | LiveKit API secret (`your_livekit_api_secret`) for JWT minting | For Live Voice |
| `VOICE_PROVIDER` | Primary STT/TTS adapter selector (`sarvam` or `smallestai`) | Yes (`sarvam`) |
| `STT_PROVIDER` | Optional override for STT provider independently of `VOICE_PROVIDER` | Optional |
| `TTS_PROVIDER` | Optional override for TTS provider independently of `VOICE_PROVIDER` | Optional |
| `SARVAM_API_KEY` | Sarvam AI key (`your_sarvam_api_key`) | For Sarvam Voice |
| `STT_MODEL` | Sarvam STT model (`saaras:v4`) | With Sarvam |
| `TTS_MODEL` | Sarvam TTS model (`bulbul:v4-flash`) | With Sarvam |
| `SMALLEST_API_KEY` | Smallest AI key (`your_smallest_api_key`) | For Smallest AI |
| `SMALLEST_BASE_URL` | Smallest AI REST endpoint (`https://api.smallest.ai/waves/v1`) | With Smallest AI |
| `SMALLEST_WS_URL` | Smallest AI streaming TTS URL (`wss://api.smallest.ai/waves/v1/tts/live`) | With Smallest AI |
| `SMALLEST_TTS_MODEL` | Smallest TTS model (`lightning_v3.1_pro`) | With Smallest AI |
| `SMALLEST_STT_MODEL` | Smallest STT model (`pulse`) | With Smallest AI |
| `SMALLEST_VOICE_ID` | Optional custom Smallest Waves voice ID | Optional |
| `OPENAI_API_KEY` | OpenAI-compatible API key (`your_openai_api_key`) | For Live LLM & RAG |
| `OPENAI_BASE_URL` | OpenAI-compatible base URL (`https://api.openai.com/v1`) | For Live LLM & RAG |
| `OPENAI_MODEL` | Conversational extraction model (`gpt-6-luna`) | For Live LLM |
| `LLM_BASE_URL` | Optional separate LLM endpoint override | Optional |
| `LLM_API_KEY` | Optional separate LLM API key (`your_llm_api_key`) | Optional |
| `LLM_MODEL` | Optional separate LLM model override | Optional |
| `EMBEDDING_PROVIDER` | Embedding engine mode (`auto`, `openai`, or `local`) | Yes (`auto`) |
| `EMBEDDING_MODEL` | Embedding model (`text-embedding-3-small` or `text-embedding-ada-002`) | Yes |
| `EMBEDDING_DIMENSIONS` | `pgvector` dimension width (`1536`) | Yes (`1536`) |
| `TWILIO_ACCOUNT_SID` | Twilio Account SID (`your_twilio_account_sid`) | For WhatsApp |
| `TWILIO_AUTH_TOKEN` | Twilio Auth Token (`your_twilio_auth_token`) | For WhatsApp |
| `TWILIO_WHATSAPP_FROM` | Twilio WhatsApp sender (`whatsapp:+1...`) | For WhatsApp |
| `TWILIO_CONTENT_SID` | Approved Twilio WhatsApp Content template SID | Recommended for Prod |
| `SIP_TRUNK_ID` | LiveKit SIP trunk identifier | For PSTN Nurse Dial |
| `NURSE_PHONE` | Triage nurse phone destination (`+91...`) | For PSTN Nurse Dial |
| `CONSOLE_USER` | Supervisor login username (`supervisor`) | Yes |
| `CONSOLE_PASSWORD` | Supervisor password or `pbkdf2_sha256$` hash (`your_supervisor_password`) | Yes |
| `RECEPTIONIST_USER` | Receptionist login username (`receptionist`) | Yes |
| `RECEPTIONIST_PASSWORD` | Receptionist password or `pbkdf2_sha256$` hash (`your_receptionist_password`) | Yes |
| `NURSE_USER` | Nurse login username (`nurse`) | Yes |
| `NURSE_PASSWORD` | Nurse password or `pbkdf2_sha256$` hash (`your_nurse_password`) | Yes |
| `SESSION_SECRET` | HMAC secret (`your_session_secret`) signing session cookies | Yes |
| `INTERNAL_SERVICE_KEY` | Shared secret (`your_internal_service_key`) for voice worker HTTP calls | Optional |
| `HOSPITAL_TIMEZONE` | Scheduling timezone (`Asia/Kolkata`) | Yes |
| `APP_ENV` | Environment mode (`development`, `local`, `demo`, `test`, or `production`) | Yes |
| `ALLOW_DEMO_LOGIN` | Enable `/login` role demo autofill in non-production (`true` or `false`) | Optional (`true`) |

---

## Application Routes

| Route | Access Requirement | Capabilities |
|---|---|---|
| `/login` | Public | Role cards (non-production demo mode), credential inputs with mask toggle, invalid-login error banner, role redirect |
| `/` | `Supervisor` (`?sample=1` allowed in dev only) | Live WebSocket supervisor console, KPI telemetry, department queues, latency charts, call inspector, operational settings |
| `/call` | Public | Multilingual LiveKit WebRTC call portal with microphone recovery, text turn fallback, slot selector, and confirmation |
| `/reception` | `Receptionist` or `Supervisor` | Patient registration, masked lookup verification, booking wizard with persistent banner, reschedule modal, cancel, walk-in queue |
| `/nurse` | `Nurse` or `Supervisor` | Active red-flag escalations, clinical handoff summaries, `Join call` LiveKit room audio takeover (`AI muted`), resolution action |
| `/audit` | Any Authenticated Staff | PII-masked call/transcript history, calibrated RAG tester, reminder batch trigger, and WhatsApp status explorer |

---

## Testing

All test commands separate offline deterministic suites from tests requiring live external provider credentials:

### Backend & Agent Suites

```powershell
# Offline backend + agent suite (Postgres, Redis, concurrency, safety, RBAC, RAG calibration, 60-call eval)
$env:PYTHONPATH=".;api"
.\api\.venv\Scripts\pytest.exe -v -m "not live" api\app\tests agent\tests

# Live external provider & pgvector calibration suite (requires active .env keys)
.\api\.venv\Scripts\pytest.exe -v -m live agent\tests\test_live_providers.py
```

### Frontend & End-to-End Browser Suites

```powershell
cd web
npm test
npm run typecheck
npm run lint
npm run build

# End-to-end Playwright verification against running local servers (serial worker)
$env:PLAYWRIGHT_BASE_URL="http://127.0.0.1:3001"
npx playwright test --workers=1 --reporter=list
```

*(Linux/macOS: replace PowerShell `$env:VAR="..."` syntax with `VAR="..." <command>` inline.)*

---

## Security and Privacy

- **Zero Client-Side Secrets:** All API keys, Twilio tokens, LiveKit secrets, database URLs, and `SESSION_SECRET` remain strictly server-side; `.env` is ignored by Git and verified absent from `web/.next` production client bundles.
- **PBKDF2 Password Hashing & Signed Sessions:** Staff passwords verify via `PBKDF2-HMAC-SHA256` (`210,000` iterations, constant-time `hmac.compare_digest`) into signed HTTP-only `SameSite=Lax` cookies (`saarthi_session`).
- **Pre-Verification Lookup Gate:** Unverified `/api/v1/patients/lookup` responses withhold patient names, MRNs, phones, and birth dates behind DOB-verified `lookup_token` challenges.
- **PII Scrubbing (`api/app/core/masking.py`):** Masks phone numbers, MRNs, birth dates, bearer tokens, and error inputs across database transcripts, tool calls, notification errors, and logs.
- **Demo Mode Guardrails:** Quick-fill demo login (`/api/v1/auth/demo-accounts`) and `/?sample=1` static previews automatically disable when `APP_ENV=production`.
- **Compliance Boundary:** Engineering privacy and safety safeguards are implemented for development and demonstration use; formal **HIPAA**, **DPDP**, or **SOC 2** certification has not been conducted.

---

## Known Limitations

- **Twilio Sandbox & Template Constraint:** Outbound WhatsApp delivery to un-opted phone numbers returns Twilio `HTTP 422` until the recipient joins the sandbox or an approved `TWILIO_CONTENT_SID` template is configured.
- **Simulated PSTN SIP Dialing:** Outbound phone dialing (`dial_triage_nurse_sip`) operates in `simulated` mode unless `SIP_TRUNK_ID` and `NURSE_PHONE` are provided.
- **Whole-Document RAG Scope:** `rag_service.py` retrieves full approved documents without sub-document chunking or generative answer synthesis.
- **Headless Browser Audio Scope:** Automated Playwright checks verify LiveKit room signaling, microphone permission denial recovery, and text fallback rather than physical headset acoustic round-trips.
- **Clinical Governance Review:** Emergency rules in `agent/rules/safety_rules.yaml` require medical-board validation before clinical deployment.

---

## Future Enhancements

- Connect an accredited HL7 FHIR / EHR scheduling and patient identity provider.
- Provision a production LiveKit SIP trunk (Twilio or Exotel) for direct PSTN nurse handoff bridging.
- Add passage-level document chunking and grounded citation extraction for multi-page clinical SOP manuals.
- Migrate live console fan-out from Redis Pub/Sub to durable Redis Streams for reconnect replay guarantees.
- Conduct formal regulatory security and clinical compliance audits (HIPAA / DPDP).

---

## Contributors

- **Ujwal** ([@ujwal16102006](https://github.com/ujwal16102006)) — System Architecture, Full-Stack Implementation, AI Voice Pipeline, Safety Engine, Automated Testing & Documentation.

---

## License

No explicit open-source `LICENSE` file has been added to this repository at this time. All rights remain reserved by the repository owner unless a license is explicitly added later.
