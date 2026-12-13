"""Tests for Vercel multi-service configuration, standalone bundling, CORS, and serverless DB pooling."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings
from app.core.database import _build_engine, prepare_async_database_config

ROOT_DIR = Path(__file__).resolve().parents[3]
API_DIR = ROOT_DIR / "api"


def test_vercel_json_multi_service_structure_and_security():
    vercel_path = ROOT_DIR / "vercel.json"
    assert vercel_path.is_file()
    cfg = json.loads(vercel_path.read_text(encoding="utf-8"))

    services = cfg.get("services", {})
    assert set(services.keys()) == {"web", "api"}
    assert "agent" not in services  # Continuous LiveKit worker runs externally, never stateless serverless

    assert services["web"]["root"] == "web"
    assert services["web"]["framework"] == "nextjs"
    assert services["web"]["bindings"] == [
        {
            "type": "service",
            "service": "api",
            "format": "url",
            "env": "BACKEND_INTERNAL_URL",
        }
    ]

    assert services["api"]["root"] == "api"
    assert services["api"]["framework"] == "fastapi"
    assert services["api"]["entrypoint"] == "app/main.py"
    assert "bundle_agent.py" in services["api"]["buildCommand"]

    rewrites = cfg.get("rewrites", [])
    assert [r["source"] for r in rewrites] == ["/api/(.*)", "/health", "/ws/console", "/(.*)"]
    assert rewrites[0]["destination"] == {"service": "api"}
    assert rewrites[-1]["destination"] == {"service": "web"}

    raw_text = vercel_path.read_text(encoding="utf-8")
    assert "sk-" not in raw_text
    assert "DATABASE_URL" not in raw_text

    # Vercel Services forbids Edge Runtime / Edge Middleware outputs inside a service tree
    assert not (ROOT_DIR / "web" / "src" / "middleware.ts").exists()
    assert not (ROOT_DIR / "web" / "middleware.ts").exists()


def test_bundle_agent_creates_self_contained_lambda_package(tmp_path: Path):
    bundle_script = API_DIR / "scripts" / "bundle_agent.py"
    spec = importlib.util.spec_from_file_location("bundle_agent_test", bundle_script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # Mirror repo layout inside tmp_path: tmp_path/agent (existing) -> fake api dir inside tmp_path/api_out
    isolated_root = tmp_path / "repo"
    (isolated_root / "agent" / "rules").mkdir(parents=True)
    for rel in ("__init__.py", "llm_client.py", "safety_engine.py", "state_machine.py"):
        (isolated_root / "agent" / rel).write_text((ROOT_DIR / "agent" / rel).read_text(encoding="utf-8"), encoding="utf-8")
    (isolated_root / "agent" / "rules" / "safety_rules.yaml").write_text(
        (ROOT_DIR / "agent" / "rules" / "safety_rules.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    isolated_api = isolated_root / "api"
    isolated_api.mkdir()
    bundled_dir = mod.bundle_shared_agent(api_dir=isolated_api)

    assert (bundled_dir / "state_machine.py").is_file()
    assert (bundled_dir / "safety_engine.py").is_file()
    assert (bundled_dir / "llm_client.py").is_file()
    assert (bundled_dir / "rules" / "safety_rules.yaml").is_file()

    # Delete original sibling agent/ directory so only isolated_api/agent/ remains
    shutil.rmtree(isolated_root / "agent")

    clean_env = {k: v for k, v in os.environ.items() if k.upper() != "PYTHONPATH"}
    clean_env["PYTHONPATH"] = str(isolated_api)

    # Verify bundled modules import standalone when ONLY isolated_api is on sys.path
    res = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from agent.safety_engine import RedFlagSafetyEngine; "
                "from agent.state_machine import CallSessionState; "
                "from agent.llm_client import OpenAICompatibleLLMExtractor; "
                "eng = RedFlagSafetyEngine(); "
                "ev = eng.evaluate_utterance('Severe chest pain and sweating', language='en'); "
                "assert ev.triggered and ev.rule_id == 'R-01'; "
                "s = CallSessionState(call_id='c1'); "
                "assert s.call_id == 'c1'"
            ),
        ],
        cwd=str(isolated_api),
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr


def test_vercel_production_disables_demo_login_and_expands_cors():
    s = Settings(
        APP_ENV="development",
        ALLOW_DEMO_LOGIN=True,
        VERCEL_ENV="production",
        VERCEL_URL="saarthi-preview-123.vercel.app",
        VERCEL_PROJECT_PRODUCTION_URL="saarthi.vercel.app",
        CORS_ORIGINS="https://custom.saarthi.org/, https://custom.saarthi.org",
    )
    assert s.is_production is True
    assert s.is_demo_login_enabled is False
    cors = s.allowed_cors_origins
    assert "https://saarthi-preview-123.vercel.app" in cors
    assert "https://saarthi.vercel.app" in cors
    assert "https://custom.saarthi.org" in cors
    assert cors.count("https://custom.saarthi.org") == 1


def test_database_url_normalization_and_vercel_nullpool(monkeypatch):
    db_url, connect_args = prepare_async_database_config(
        "postgres://user:pass@ep-cool-host.us-east-2.aws.neon.tech/saarthi?sslmode=require&channel_binding=require&application_name=saarthi"
    )
    assert db_url == (
        "postgresql+asyncpg://user:pass@ep-cool-host.us-east-2.aws.neon.tech/saarthi"
        "?application_name=saarthi"
    )
    assert connect_args == {"ssl": "require"}

    monkeypatch.setenv("VERCEL", "1")
    get_settings.cache_clear()
    try:
        eng = _build_engine()
        assert isinstance(eng.pool, NullPool)
    finally:
        monkeypatch.delenv("VERCEL", raising=False)
        get_settings.cache_clear()
