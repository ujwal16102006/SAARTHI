"""Bundle shared pure-Python agent engine modules into api/agent for standalone FastAPI builds."""

from __future__ import annotations

import shutil
from pathlib import Path

SHARED_FILES = (
    "__init__.py",
    "llm_client.py",
    "safety_engine.py",
    "state_machine.py",
)


def bundle_shared_agent(api_dir: Path | None = None) -> Path:
    """Copy non-LiveKit shared agent modules and safety rules into api/agent."""
    resolved_api = api_dir or Path(__file__).resolve().parents[1]
    source_agent = resolved_api.parent / "agent"
    target_agent = resolved_api / "agent"

    if not source_agent.is_dir():
        if (target_agent / "state_machine.py").is_file():
            return target_agent
        raise FileNotFoundError(f"Shared agent source directory not found: {source_agent}")

    if target_agent.exists():
        shutil.rmtree(target_agent)
    target_agent.mkdir(parents=True, exist_ok=True)

    for rel_name in SHARED_FILES:
        src = source_agent / rel_name
        if not src.is_file():
            raise FileNotFoundError(f"Missing shared agent file: {src}")
        shutil.copy2(src, target_agent / rel_name)

    src_rules = source_agent / "rules"
    if not src_rules.is_dir():
        raise FileNotFoundError(f"Missing shared safety rules directory: {src_rules}")
    shutil.copytree(
        src_rules,
        target_agent / "rules",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    return target_agent


if __name__ == "__main__":
    dest = bundle_shared_agent()
    print(f"Bundled shared agent modules into {dest}")
