from __future__ import annotations

import hashlib
import logging
import math
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx
import numpy as np
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models import ApprovedDocument

logger = logging.getLogger("saarthi.rag")

EMBEDDING_DIM = 1536
LOCAL_EMBEDDING_MODEL_ID = "local-multilingual-1536"
SUPPORTED_OPENAI_EMBEDDING_MODELS: dict[str, int] = {
    "text-embedding-3-small": 1536,
    "text-embedding-ada-002": 1536,
}

# Empirically calibrated cosine thresholds per embedding space:
# - local-multilingual-1536 (sparse hashing): in-domain >= 0.25, out-of-scope < 0.20 -> 0.22
# - text-embedding-3-small (dense 1536d): English in-domain 0.62-0.69, Telugu 0.49, unrelated 0.20-0.34 -> 0.42
# - text-embedding-ada-002 (dense 1536d): in-domain 0.87+, unrelated 0.74-0.78 -> 0.82
DEFAULT_MIN_SIMILARITY_BY_MODEL: dict[str, float] = {
    LOCAL_EMBEDDING_MODEL_ID: 0.22,
    "text-embedding-3-small": 0.42,
    "text-embedding-ada-002": 0.82,
}


def default_min_similarity_for_model(model: str) -> float:
    return DEFAULT_MIN_SIMILARITY_BY_MODEL.get(model, 0.42)

# Cross-lingual canonical anchors so English, Hinglish, Hindi, and Telugu queries align in vector space
_SYNONYM_MAP: dict[str, tuple[str, ...]] = {
    "mri": ("mri", "scan", "imaging", "radiology", "ఎంఆర్ఐ", "ఎమ్ఆర్ఐ", "स्कैन", "एमआरआई"),
    "fasting": ("fast", "fasting", "eat", "food", "water", "hungry", "ఫాస్టింగ్", "ఉపవాసం", "ఆహారం", "తినొచ్చా", "खाली पेट", "खाना", "khana", "bhukhe"),
    "metal": ("metal", "jewelry", "jewellery", "watch", "pacemaker", "implant", "లోహం", "నగలు", "धातु", "गहने"),
    "directions": ("direction", "directions", "where", "floor", "wing", "reach", "location", "మార్గం", "ఎక్కడ", "kahan", "rasta", "कहाँ", "रास्ता"),
    "ortho": ("ortho", "orthopedic", "orthopedics", "knee", "bone", "joint", "ఎముక", "మోకాలు", "हड्डी", "घुटने"),
    "cardio": ("cardio", "cardiology", "ecg", "echo", "heart", "గుండె", "दिल"),
    "prep": ("prep", "preparation", "instruction", "instructions", "before", "తయారీ", "సూచనలు", "तैयारी", "निर्देश"),
}


def compute_multilingual_embedding(text_input: str, *, dim: int = EMBEDDING_DIM) -> list[float]:
    """
    Deterministic zero-key local multilingual embedding (default 1536 dims to match pgvector schema).
    Combines word tokens, cross-lingual canonical medical anchors, and Unicode character trigrams.
    """
    vec = np.zeros(dim, dtype=np.float32)
    cleaned = re.sub(r"\s+", " ", (text_input or "").strip().lower())
    if not cleaned:
        return vec.tolist()

    tokens = re.findall(r"[\w\u0900-\u097F\u0C00-\u0C7F]+", cleaned)
    features: list[tuple[str, float]] = []

    for tok in tokens:
        features.append((f"w:{tok}", 1.5))
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                features.append((f"tri:{tok[i:i+3]}", 0.5))

    for canonical, variants in _SYNONYM_MAP.items():
        if any(v in cleaned for v in variants):
            features.append((f"canon:{canonical}", 3.5))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = float(np.linalg.norm(vec))
    if norm > 0.0 and not math.isnan(norm):
        vec = vec / norm
    return vec.tolist()


@dataclass(frozen=True)
class EmbeddingConfig:
    provider: str  # openai | local
    model: str
    dimensions: int
    base_url: str
    api_key: str


def resolve_embedding_config(settings: Settings | None = None) -> EmbeddingConfig:
    cfg = settings or get_settings()
    target_dim = int(cfg.EMBEDDING_DIMENSIONS or EMBEDDING_DIM)
    if target_dim != EMBEDDING_DIM:
        raise ValueError(
            f"EMBEDDING_DIMENSIONS={target_dim} is incompatible with database vector({EMBEDDING_DIM}) column."
        )

    requested_model = (cfg.EMBEDDING_MODEL or "text-embedding-3-small").strip()
    if requested_model not in SUPPORTED_OPENAI_EMBEDDING_MODELS:
        raise ValueError(
            f"Unsupported EMBEDDING_MODEL '{requested_model}'. Supported: {', '.join(SUPPORTED_OPENAI_EMBEDDING_MODELS)}"
        )

    provider_pref = (cfg.EMBEDDING_PROVIDER or "auto").strip().lower()
    api_key = cfg.effective_embedding_api_key
    base_url = cfg.effective_embedding_base_url

    if provider_pref == "local" or (provider_pref == "auto" and not api_key):
        return EmbeddingConfig(
            provider="local",
            model=LOCAL_EMBEDDING_MODEL_ID,
            dimensions=EMBEDDING_DIM,
            base_url=base_url,
            api_key="",
        )

    return EmbeddingConfig(
        provider="openai",
        model=requested_model,
        dimensions=EMBEDDING_DIM,
        base_url=base_url,
        api_key=api_key,
    )


async def generate_embedding(
    text_input: str,
    *,
    settings: Settings | None = None,
    strict_live: bool = False,
) -> tuple[list[float], str]:
    """
    Generate a 1536-dim embedding vector using OpenAI-compatible `/embeddings`
    (`text-embedding-3-small` or `text-embedding-ada-002`) when configured, or fall back
    deterministically to local multilingual hashing when unconfigured.
    """
    cfg = resolve_embedding_config(settings)
    if cfg.provider == "local":
        if strict_live:
            raise RuntimeError("OPENAI_API_KEY is required for live OpenAI embeddings check")
        return compute_multilingual_embedding(text_input, dim=EMBEDDING_DIM), LOCAL_EMBEDDING_MODEL_ID

    payload: dict[str, Any] = {"model": cfg.model, "input": text_input}
    if cfg.model == "text-embedding-3-small":
        payload["dimensions"] = EMBEDDING_DIM

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                f"{cfg.base_url}/embeddings",
                headers={"Authorization": f"Bearer {cfg.api_key}"},
                json=payload,
            )
        if resp.status_code != 200:
            raise RuntimeError(f"Embeddings endpoint returned HTTP {resp.status_code}")

        vec = resp.json()["data"][0]["embedding"]
        if not isinstance(vec, list) or len(vec) != EMBEDDING_DIM:
            raise ValueError(
                f"Expected {EMBEDDING_DIM}-dim embedding from {cfg.model}, received {len(vec) if isinstance(vec, list) else type(vec).__name__}"
            )
        return [float(x) for x in vec], cfg.model
    except Exception as exc:
        if strict_live:
            raise
        logger.warning(
            "OpenAI embeddings call failed (%s); falling back to %s",
            type(exc).__name__,
            LOCAL_EMBEDDING_MODEL_ID,
        )
        return compute_multilingual_embedding(text_input, dim=EMBEDDING_DIM), LOCAL_EMBEDDING_MODEL_ID


async def check_openai_embeddings_connectivity(
    *,
    model: str = "text-embedding-3-small",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Direct live connectivity verification helper for OpenAI-compatible `/embeddings`."""
    cfg = settings or get_settings()
    api_key = cfg.effective_embedding_api_key
    base_url = cfg.effective_embedding_base_url
    if not api_key:
        return {
            "provider": "openai_compatible_embeddings",
            "configured": False,
            "ok": False,
            "model": model,
            "base_url": base_url,
            "error": "OPENAI_API_KEY / LLM_API_KEY is not configured in environment or .env",
        }

    t0 = time.perf_counter()
    try:
        override = cfg.model_copy(
            update={"EMBEDDING_PROVIDER": "openai", "EMBEDDING_MODEL": model, "EMBEDDING_DIMENSIONS": EMBEDDING_DIM}
        )
        vec, used_model = await generate_embedding(
            "MRI contrast scan 4 hour fasting guidelines",
            settings=override,
            strict_live=True,
        )
        return {
            "provider": "openai_compatible_embeddings",
            "configured": True,
            "ok": True,
            "model": used_model,
            "dimensions": len(vec),
            "base_url": base_url,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
    except Exception as exc:
        return {
            "provider": "openai_compatible_embeddings",
            "configured": True,
            "ok": False,
            "model": model,
            "base_url": base_url,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "error": str(exc) if "Bearer" not in str(exc) else type(exc).__name__,
        }


APPROVED_DOC_SEEDS: list[dict[str, str]] = [
    {
        "title": "MRI Scan Preparation & Fasting Guidelines",
        "department_code": "RAD",
        "language": "en",
        "approved_by": "Dr. A. Menon (Head of Radiology)",
        "content": (
            "MRI Prep Instructions: Fast with no solid food for 4 hours before a contrast MRI scan; "
            "plain water is permitted. Remove all metal objects including watches, jewelry, belts, keys, and hairpins "
            "before entering the MRI suite. Inform the radiology technician immediately if you have a pacemaker, "
            "cochlear implant, metallic stent, or may be pregnant. Arrive 20 minutes early at Basement Diagnostics Block B-1."
        ),
    },
    {
        "title": "Orthopedics OPD Directions & Visit Checklist",
        "department_code": "ORTHO",
        "language": "en",
        "approved_by": "Dr. K. Verma (Head of Orthopedics)",
        "content": (
            "Orthopedics OPD is located on the 1st Floor, Wing B (take Lift Bank 2 to Level 1 and turn right). "
            "Please bring previous X-rays, MRI films, or discharge summaries and arrive 15 minutes before your slot time."
        ),
    },
    {
        "title": "Cardiology OPD Directions & Pre-Visit Instructions",
        "department_code": "CARDIO",
        "language": "en",
        "approved_by": "Dr. S. Rao (Chief of Cardiology)",
        "content": (
            "Cardiology OPD is on the Ground Floor, Wing A (follow the red cardiology floor markers past main reception). "
            "Continue routine prescribed blood pressure medications with a small sip of water unless instructed otherwise "
            "by your doctor, and bring recent ECG or Echo reports."
        ),
    },
    {
        "title": "General Medicine OPD & Report Release Policy",
        "department_code": "GEN_MED",
        "language": "en",
        "approved_by": "Dr. M. Iyer (Medical Superintendent)",
        "content": (
            "General Medicine OPD is on the Ground Floor, Wing C (left corridor after the registration desk). "
            "Standard OPD consultation registration fee is INR 500. Lab and imaging reports are disclosed only after "
            "identity verification."
        ),
    },
]


async def ensure_approved_documents_indexed(
    db: AsyncSession,
    *,
    settings: Settings | None = None,
) -> int:
    cfg = resolve_embedding_config(settings)
    count = 0
    for spec in APPROVED_DOC_SEEDS:
        existing = (
            await db.execute(select(ApprovedDocument).where(ApprovedDocument.title == spec["title"]))
        ).scalar_one_or_none()
        if existing is None:
            emb, used_model = await generate_embedding(
                f"{spec['title']} {spec['department_code']} {spec['content']}",
                settings=settings,
            )
            db.add(
                ApprovedDocument(
                    title=spec["title"],
                    department_code=spec["department_code"],
                    language=spec["language"],
                    content=spec["content"],
                    embedding=emb,
                    embedding_model=used_model,
                    embedding_dim=len(emb),
                    approved_by=spec["approved_by"],
                )
            )
            count += 1
        elif (
            existing.embedding is None
            or existing.embedding_dim != EMBEDDING_DIM
            or existing.embedding_model != cfg.model
        ):
            emb, used_model = await generate_embedding(
                f"{existing.title} {existing.department_code} {existing.content}",
                settings=settings,
            )
            existing.embedding = emb
            existing.embedding_model = used_model
            existing.embedding_dim = len(emb)
    await db.commit()
    return count


@dataclass
class RagAnswer:
    grounded: bool
    handoff_required: bool
    score: float
    document_id: str | None = None
    title: str | None = None
    department_code: str | None = None
    approved_by: str | None = None
    answer: str | None = None
    embedding_model: str = LOCAL_EMBEDDING_MODEL_ID


async def query_approved_documents(
    db: AsyncSession,
    *,
    query: str,
    department_code: str | None = None,
    min_similarity: float | None = None,
    settings: Settings | None = None,
) -> RagAnswer:
    """
    Search pgvector(1536) over approved_documents strictly within matching embedding space.
    Uses provider-calibrated min_similarity thresholds so unrelated queries reject safely
    while genuine multilingual queries match approved hospital documents.
    """
    q_emb, q_model = await generate_embedding(query, settings=settings)
    threshold = min_similarity if min_similarity is not None else default_min_similarity_for_model(q_model)
    q_vec_str = "[" + ",".join(f"{x:.6f}" for x in q_emb) + "]"

    dept_filter = "AND department_code = :dept" if department_code else ""
    sql = text(
        f"""
        SELECT id, title, department_code, approved_by, content, embedding_model,
               1.0 - (embedding <=> CAST(:qvec AS vector)) AS similarity
        FROM approved_documents
        WHERE embedding IS NOT NULL AND embedding_model = :emodel {dept_filter}
        ORDER BY embedding <=> CAST(:qvec AS vector) ASC
        LIMIT 1
        """
    )
    params: dict[str, Any] = {"qvec": q_vec_str, "emodel": q_model}
    if department_code:
        params["dept"] = department_code.strip().upper()

    row = (await db.execute(sql, params)).first()
    score_val = round(float(row.similarity), 4) if row and row.similarity is not None else 0.0
    if row is None or score_val < threshold:
        return RagAnswer(
            grounded=False,
            handoff_required=True,
            score=score_val,
            answer=None,
            embedding_model=q_model,
        )

    return RagAnswer(
        grounded=True,
        handoff_required=False,
        score=round(float(row.similarity), 4),
        document_id=str(row.id),
        title=row.title,
        department_code=row.department_code,
        approved_by=row.approved_by,
        answer=row.content,
        embedding_model=q_model,
    )
