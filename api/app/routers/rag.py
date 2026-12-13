from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import require_staff
from app.models import ApprovedDocument
from app.services.rag_service import (
    ensure_approved_documents_indexed,
    query_approved_documents,
    resolve_embedding_config,
)
from app.services.reminder_service import run_due_t24_reminders

router = APIRouter(prefix="/api/v1/rag", tags=["rag"])


class ApprovedDocumentOut(BaseModel):
    id: str
    title: str
    department_code: str
    approved_by: str
    content: str
    embedding_model: str
    embedding_dim: int


class RagQueryOut(BaseModel):
    grounded: bool
    handoff_required: bool
    score: float
    document_id: str | None = None
    title: str | None = None
    department_code: str | None = None
    approved_by: str | None = None
    answer: str | None = None
    embedding_model: str | None = None


@router.get("/documents", response_model=list[ApprovedDocumentOut])
async def list_approved_documents(
    user: dict = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    await ensure_approved_documents_indexed(db)
    rows = (
        await db.execute(select(ApprovedDocument).order_by(ApprovedDocument.department_code.asc()))
    ).scalars().all()
    return [
        ApprovedDocumentOut(
            id=str(doc.id),
            title=doc.title,
            department_code=doc.department_code,
            approved_by=doc.approved_by,
            content=doc.content,
            embedding_model=doc.embedding_model,
            embedding_dim=doc.embedding_dim,
        )
        for doc in rows
    ]


@router.post("/index")
async def index_documents(db: AsyncSession = Depends(get_db)):
    added = await ensure_approved_documents_indexed(db)
    cfg = resolve_embedding_config()
    return {"indexed_new": added, "embedding_model": cfg.model, "embedding_dim": cfg.dimensions}


@router.get("/query", response_model=RagQueryOut)
async def rag_query(
    q: str = Query(min_length=2),
    department: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    await ensure_approved_documents_indexed(db)
    ans = await query_approved_documents(db, query=q, department_code=department)
    return RagQueryOut(
        grounded=ans.grounded,
        handoff_required=ans.handoff_required,
        score=ans.score,
        document_id=ans.document_id,
        title=ans.title,
        department_code=ans.department_code,
        approved_by=ans.approved_by,
        answer=ans.answer,
        embedding_model=ans.embedding_model,
    )


@router.post("/reminders/run")
async def trigger_t24_reminders(db: AsyncSession = Depends(get_db)):
    sent = await run_due_t24_reminders(db)
    return {
        "dispatched": len(sent),
        "statuses": [n.delivery_status for n in sent],
    }
