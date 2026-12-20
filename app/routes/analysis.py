"""
Submitting a failed CI log: as JSON (Jenkins, curl, the dashboard's paste
box) or as an uploaded file. Both store a pending record and hand it to the
pipeline; the analysis itself runs in the background.
"""
import os

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dispatch import dispatch_analysis
from app.models import AnalyzeRequest, FailureRecord, FailureRecordResponse, Status

router = APIRouter()

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))


@router.post("/analyze-failure", response_model=FailureRecordResponse, status_code=202, tags=["analysis"])
async def analyze_failure(
    request: AnalyzeRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    Jenkins webhook endpoint. Accepts a failure payload, persists a pending
    FailureRecord, and dispatches analysis asynchronously (Celery or BackgroundTask).
    Returns 202 Accepted immediately.
    """
    record = FailureRecord(
        job_name=request.job_name,
        build_number=request.build_number,
        raw_log_url=request.log_url,
        source=request.source,
        status=Status.PENDING.value,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    dispatch_analysis(record.id, request.log_content or "", request.job_name,
                      request.build_number, request.log_url, background_tasks)
    return record


@router.post("/analyze-failure/upload", response_model=FailureRecordResponse, status_code=202, tags=["analysis"])
async def analyze_uploaded_log(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(..., description="A CI log as plain text (.log, .txt)"),
    job_name: str = Form(..., min_length=1, max_length=255),
    build_number: int = Form(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """Upload a failed CI log file; same pipeline as POST /analyze-failure."""
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"Log is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    if not data.strip():
        raise HTTPException(422, "The uploaded file is empty")
    if b"\x00" in data[:4096]:
        raise HTTPException(415, "That looks like a binary file; upload the plain-text log")
    log_content = data.decode("utf-8", errors="replace")

    record = FailureRecord(job_name=job_name, build_number=build_number, source="upload",
                           status=Status.PENDING.value)
    db.add(record)
    await db.commit()
    await db.refresh(record)
    dispatch_analysis(record.id, log_content, job_name, build_number, None, background_tasks)
    return record
