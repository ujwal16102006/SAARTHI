from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

_ROOT_DIR = Path(__file__).resolve().parents[2]
_API_DIR = _ROOT_DIR / "api"
for p in (str(_ROOT_DIR), str(_API_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from agent.llm_client import check_openai_chat_connectivity
from agent.smallest_adapter import check_smallest_connectivity
from app.core.config import get_settings
from app.services.rag_service import check_openai_embeddings_connectivity


async def check_sarvam_presence() -> dict[str, Any]:
    cfg = get_settings()
    if not cfg.SARVAM_API_KEY.strip():
        return {"provider": "sarvam", "configured": False, "ok": False}
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                "https://api.sarvam.ai/text-to-speech",
                headers={"api-subscription-key": cfg.SARVAM_API_KEY.strip(), "Content-Type": "application/json"},
                json={
                    "inputs": ["Hello"],
                    "target_language_code": "en-IN",
                    "speaker": "simran_en_customer",
                    "model": "bulbul:v4-flash",
                },
            )
        return {
            "provider": "sarvam",
            "configured": True,
            "ok": resp.status_code == 200,
            "http_status": resp.status_code,
        }
    except Exception as exc:
        return {"provider": "sarvam", "configured": True, "ok": False, "error": type(exc).__name__}


async def main() -> None:
    cfg = get_settings()
    chat_res = await check_openai_chat_connectivity(model="gpt-6-luna")
    emb_small = await check_openai_embeddings_connectivity(model="text-embedding-3-small", settings=cfg)
    emb_ada = await check_openai_embeddings_connectivity(model="text-embedding-ada-002", settings=cfg)
    smallest_res = await check_smallest_connectivity()
    sarvam_res = await check_sarvam_presence()

    report = {
        "env_file_path": str(_ROOT_DIR / ".env"),
        "livekit_configured": bool(cfg.LIVEKIT_URL and cfg.LIVEKIT_API_KEY and cfg.LIVEKIT_API_SECRET),
        "openai_chat": chat_res,
        "openai_embedding_3_small": emb_small,
        "openai_embedding_ada_002": emb_ada,
        "smallestai_waves": smallest_res,
        "sarvam_ai": sarvam_res,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
