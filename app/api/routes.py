from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.models import AnalysisJob, JobStatus
from app.schemas import (
    HealthResponse,
    JobListResponse,
    JobProgress,
    JobRead,
    ReportListResponse,
    ReportItem,
)
from app.services import (
    cancel_job,
    create_job,
    get_job,
    list_jobs,
    list_reports,
    read_progress_file,
    resolve_output_file,
)


settings = get_settings()
router = APIRouter()


@router.get("/health", response_model=HealthResponse, tags=["system"])
async def health() -> HealthResponse:
    return HealthResponse(status="ok", version=settings.app_version)


@router.post("/jobs", response_model=JobRead, status_code=201, tags=["jobs"])
async def create_analysis_job(
    files: list[UploadFile] = File(...),
    run_llm: bool = Form(False),
    bu_name: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
) -> JobRead:
    job = await create_job(db, files, run_llm, bu_name)
    return JobRead.model_validate(job)


@router.get("/jobs", response_model=JobListResponse, tags=["jobs"])
async def get_jobs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> JobListResponse:
    jobs, total = await list_jobs(db, limit, offset)
    return JobListResponse(
        items=[JobRead.model_validate(job) for job in jobs],
        total=total,
    )


@router.get("/jobs/{job_id}", response_model=JobProgress, tags=["jobs"])
async def get_analysis_job(
    job_id: str,
    db: AsyncSession = Depends(get_db),
) -> JobProgress:
    job = await get_job(db, job_id)
    progress = read_progress_file(job_id)
    return JobProgress(
        job_id=job.id,
        status=job.status.value,
        stage=progress.get("stage") or job.stage,
        progress=progress.get("progress", job.progress),
        message=progress.get("message"),
        error=job.error,
    )


@router.post("/jobs/{job_id}/cancel", response_model=JobRead, tags=["jobs"])
async def cancel_analysis_job(
    job_id: str,
    db: AsyncSession = Depends(get_db),
) -> JobRead:
    job = await cancel_job(db, job_id)
    return JobRead.model_validate(job)


@router.get("/jobs/{job_id}/files", tags=["jobs"])
async def get_job_files(
    job_id: str,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    job = await get_job(db, job_id)
    return JSONResponse(
        content=[
            {
                "id": f.id,
                "original_name": f.original_name,
                "stored_name": f.stored_name,
                "size_bytes": f.size_bytes,
                "content_type": f.content_type,
            }
            for f in job.files
        ]
    )


@router.get("/jobs/{job_id}/facts", tags=["jobs"])
async def get_job_facts(
    job_id: str,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    await get_job(db, job_id)
    facts_path = resolve_output_file(job_id, "facts.json")
    try:
        content = json.loads(facts_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="facts.json 格式错误")
    return JSONResponse(content=content)


@router.get(
    "/jobs/{job_id}/reports",
    response_model=ReportListResponse,
    tags=["jobs"],
)
async def get_job_reports(
    job_id: str,
    db: AsyncSession = Depends(get_db),
) -> ReportListResponse:
    await get_job(db, job_id)
    items = [ReportItem(**item) for item in list_reports(job_id)]
    return ReportListResponse(items=items)


@router.get("/jobs/{job_id}/outputs/{relative_path:path}", tags=["jobs"])
async def download_output(
    job_id: str,
    relative_path: str,
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    await get_job(db, job_id)
    path = resolve_output_file(job_id, relative_path)
    return FileResponse(path)
