# Saarthi setup: step by step

## 1. AI Grants India
1. https://aigrants.in/form?ref=bmsit open cheyandi.
2. WhatsApp number, name, email, project details ivvandi. GPT-5 key kavali ante GitHub username kuda add cheyandi.
3. Project details ki ee text paste cheyandi:
   "Saarthi is a voice-first AI hospital receptionist for Indian languages (CODERED'26, Track 2). It books and reschedules appointments by voice and hands urgent cases to a nurse. We need LLM and speech (STT/TTS) credits for a working prototype."
4. Submit chesi WhatsApp lo continue avvandi.
5. Keys vachaka veetini adagandi: (a) base URL enti? (b) model name enti? (c) speech credits ye provider vi, Sarvam key ha? (d) limits, expiry entha?

## 2. Accounts, keys
| Service | Enduku | Ekkada | .env |
|---|---|---|---|
| LiveKit Cloud | voice/web call | cloud.livekit.io, new project, Settings > Keys | LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET |
| Sarvam | STT, TTS | indus.sarvam.ai/key-management | SARVAM_API_KEY |
| AI Grants | LLM | WhatsApp lo vacchina key | LLM_BASE_URL, LLM_API_KEY, LLM_MODEL |
| Twilio | WhatsApp sandbox | twilio.com console | TWILIO_* |
| Exotel/Twilio SIP | phone number (optional, last) | provider console | SIP_TRUNK_ID |

WhatsApp sandbox lo message ravali ante, aa phone nunchi mundu "join <code>" pampali.

## 3. Laptop lo install
Antigravity, Python 3.11, Node.js LTS, Git, Docker Desktop, LiveKit CLI (lk).

## 4. Antigravity lo
1. `saarthi` ane empty folder create cheyandi.
2. Andulo SAARTHI_ANTIGRAVITY_PROMPT.md, saarthi_console_reference.png pettandi.
3. Antigravity lo aa folder ni project ga open cheyandi.
4. Ee first message pampandi (planning mode / `/plan`):
   "Read SAARTHI_ANTIGRAVITY_PROMPT.md and look at saarthi_console_reference.png. Give me a plan for Phase 1 and 2 only. Do not write code until I approve."
5. Plan approve chesaka, prathi phase ki: "Build Phase N. Run it, test it, show me proof, then stop."
6. Error vasthe: "Here is the error: <paste>. Find the root cause, fix it, rerun the test."
7. UI match kakapothe: "Screenshot the console at 1600x740 and fix every difference from the reference image."
8. Prathi phase taruvatha git commit cheyandi.

Docker start ayyaka agent `.env.example` isthundi; daanni `.env` ga copy chesi keys pettandi. Keys ni chat lo leda GitHub lo pettakandi.

## 5. Connections ela
Patient (browser /call, taruvatha phone)
  -> LiveKit room
  -> Agent: Sarvam STT -> red-flag rules -> state machine + LLM -> FastAPI tools -> Sarvam TTS
  -> Postgres / Redis lo save
  -> WebSocket -> Supervisor console
Red flag -> nurse page (/nurse) -> ade room lo join.

## 6. Timeline (finale Dec 28-29)
- Dec 12-14: keys, Phase 1-2
- Dec 15-19: Phase 3-5
- Dec 20-23: Phase 6-7
- Dec 24-26: Phase 8, numbers PPT lo fill cheyandi
- Dec 27: rehearsal, backup demo video
Phone number KYC ki time paduthundi, kabatti ippude apply cheyandi. Raakapothe web call tho demo cheyandi.

## 7. Demo script
- A: "Hello, mujhe knee pain ke liye ortho appointment chahiye."
- B: "నా MRI appointment వేరే రోజుకి మార్చాలి."
- C: "Cardiology appointment chahiye kal." ... "Actually chest mein pressure hai aur pasina aa raha hai."

## 8. PPT check
- Slide 3, 4 lo "implemented / done" ani unnavi nijamga run ayyaka matrame claim cheyandi.
- Slide 4 lo Saaras v3, Bulbul v3 ni v4 / v4 Flash ga marchandi.
- Slide 2 lo Telugu "next" ani undi, slide 3 lo Telugu demo undi. Telugu work ayyaka slide 2 update cheyandi.
- Slide 3 lo demo number, web link, console link fill cheyandi.
