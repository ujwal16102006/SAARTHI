# Contributing to SAARTHI

Thank you for contributing to **SAARTHI** (*Smart AI Receptionist and Assistance for Hospitals*). Please review these guidelines before opening a pull request.

## Development Setup

1. **Prerequisites**: Python 3.11+, Node.js 22/24 LTS (see `.nvmrc`), Docker Desktop / Docker Engine, and Git.
2. **Environment Configuration**:
   ```bash
   cp .env.example .env
   ```
   Leave real provider keys out of version control. Local PostgreSQL, Redis, authentication, and `simulated` fallback adapters run without external API keys.
3. **Infrastructure & Database**:
   ```bash
   docker compose up -d --wait
   cd api
   python -m venv .venv
   # Windows: .\.venv\Scripts\Activate.ps1 | Linux/WSL: source .venv/bin/activate
   pip install -r requirements.txt
   alembic upgrade head
   python -m app.seed
   ```
4. **Frontend Setup**:
   ```bash
   cd web
   npm install
   ```

## Branching Strategy

- `main`: Protected integration branch matching verified code, migrations, tests, and documentation.
- Feature / fix branches: Use descriptive branch names such as `feat/<scope>`, `fix/<scope>`, `docs/<scope>`, or `security/<scope>`.
- Never commit `.env`, virtual environments, `.next/`, `node_modules/`, build caches (`*.tsbuildinfo`), database dumps, or real patient records.

## Coding Standards

- **Clinical & Safety Boundary**: SAARTHI is an operational hospital receptionist and escalation layer — never implement diagnostic advice or treatment recommendations. Deterministic safety rules (`agent/rules/safety_rules.yaml`) MUST evaluate before normal LLM turn generation, and LLM risk scoring may only raise (never lower) urgency.
- **Transactional Integrity**: Booking, rescheduling, and escalation state checks must hold `SELECT ... FOR UPDATE` locks cleanly and never race.
- **Privacy & Secret Hygiene**:
  - Never log raw patient phones, MRNs, dates of birth, API keys, passwords, or session tokens. Always mask via `api/app/core/masking.py`.
  - Never embed secrets or private API credentials inside `web/` source files, client bundles, or `.env.example`.
- **TypeScript & Python Quality**: Keep backend code typed with Pydantic v2 / SQLAlchemy 2.0 async models and keep frontend TypeScript strict (`tsc --noEmit` + `next lint`).

## Testing Requirements

Run all checks locally before opening a pull request:

```powershell
# Backend & Agent unit/integration suite
$env:PYTHONPATH=".;api"
.\api\.venv\Scripts\pytest.exe -v -m "not live" api\app\tests agent\tests

# Frontend unit, type, lint, and production build checks
cd web
npm test
npm run typecheck
npm run lint
npm run build
```

When modifying UI workflows, middleware, or live voice/RAG pipelines, also verify with Playwright (`npx playwright test --workers=1`). Explicitly mark any external integration test requiring credentials (`-m live`) separately from offline deterministic runs.

## Pull Request Process

1. Ensure all automated tests pass cleanly without skipping or weakening safety/RBAC assertions.
2. Scan staged diffs (`git diff --cached`) to confirm no API keys, `.env` values, or sensitive data appear.
3. Document any schema changes via new Alembic revisions (`api/alembic/versions/`), configuration variables in `.env.example`, and architectural changes in `README.md`.
4. Provide clear test evidence in the PR description distinguishing offline deterministic checks, browser checks, and external provider checks.
