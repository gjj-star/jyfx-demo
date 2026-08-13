from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.models import AnalysisJob, JobStatus, UploadedFile, new_id, utcnow


settings = get_settings()


def _safe_upload_name(filename: str | None) -> str:
    if not filename:
        raise HTTPException(status_code=400, detail="缺少文件名")
    normalized = filename.replace("\\", "/")
    name = Path(normalized).name
    name = "".join("_" if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in name)
    if not name or name in {".", ".."}:
        raise HTTPException(status_code=400, detail="文件名不合法")
    if not name.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 文件")
    return name


def _job_dir(job_id: str) -> Path:
    return settings.jobs_dir / job_id


def _uploads_dir(job_id: str) -> Path:
    return _job_dir(job_id) / "uploads"


def _outputs_dir(job_id: str) -> Path:
    return _job_dir(job_id) / "outputs"


async def _save_upload(upload: UploadFile, destination: Path) -> int:
    size = 0
    try:
        with destination.open("wb") as out:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > settings.upload_limit_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"文件超过 {settings.upload_max_mb}MB 限制",
                    )
                out.write(chunk)
    except Exception:
        if destination.exists():
            destination.unlink(missing_ok=True)
        raise
    return size


async def create_job(
    db: AsyncSession,
    files: list[UploadFile],
    run_llm: bool,
    bu_name: str | None,
) -> AnalysisJob:
    if not files:
        raise HTTPException(status_code=400, detail="至少上传一个 Excel 文件")

    job_id = new_id()
    upload_dir = _uploads_dir(job_id)
    output_dir = _outputs_dir(job_id)
    upload_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    job = AnalysisJob(
        id=job_id,
        status=JobStatus.pending,
        stage="queued",
        progress=0,
        request_json={
            "run_llm": run_llm,
            "bu_name": bu_name or "",
        },
        result_path=str(output_dir),
    )
    db.add(job)

    try:
        for upload in files:
            safe_name = _safe_upload_name(upload.filename)
            stored_path = upload_dir / safe_name
            if stored_path.exists():
                raise HTTPException(
                    status_code=409,
                    detail=f"文件已存在: {safe_name}",
                )
            size = await _save_upload(upload, stored_path)
            db.add(
                UploadedFile(
                    job_id=job_id,
                    original_name=upload.filename,
                    stored_name=safe_name,
                    size_bytes=size,
                    content_type=upload.content_type,
                )
            )
    except Exception:
        await db.rollback()
        remove_job_directory(job_id)
        raise

    await db.commit()
    return await _get_job_with_files(db, job_id)


async def list_jobs(
    db: AsyncSession,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AnalysisJob], int]:
    total = await db.scalar(select(func.count(AnalysisJob.id))) or 0
    result = await db.execute(
        select(AnalysisJob)
        .options(selectinload(AnalysisJob.files))
        .order_by(AnalysisJob.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().all()), total


async def get_job(db: AsyncSession, job_id: str) -> AnalysisJob:
    return await _get_job_with_files(db, job_id)


async def _get_job_with_files(db: AsyncSession, job_id: str) -> AnalysisJob:
    result = await db.execute(
        select(AnalysisJob)
        .options(selectinload(AnalysisJob.files))
        .where(AnalysisJob.id == job_id)
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job


async def claim_next_pending(db: AsyncSession) -> AnalysisJob | None:
    result = await db.execute(
        select(AnalysisJob)
        .where(AnalysisJob.status == JobStatus.pending)
        .order_by(AnalysisJob.created_at.asc())
        .limit(1)
    )
    job = result.scalar_one_or_none()
    if not job:
        return None
    job.status = JobStatus.running
    job.stage = "starting"
    job.started_at = utcnow()
    job.progress = 1
    await db.commit()
    await db.refresh(job)
    return job


async def update_job_progress(
    db: AsyncSession,
    job_id: str,
    *,
    stage: str | None = None,
    progress: int | None = None,
    error: str | None = None,
) -> None:
    values: dict = {}
    if stage is not None:
        values["stage"] = stage
    if progress is not None:
        values["progress"] = progress
    if error is not None:
        values["error"] = error
    values["updated_at"] = utcnow()
    await db.execute(
        update(AnalysisJob).where(AnalysisJob.id == job_id).values(**values)
    )
    await db.commit()


async def finish_job(
    db: AsyncSession,
    job_id: str,
    *,
    status: JobStatus,
    error: str | None = None,
) -> None:
    values: dict = {
        "status": status,
        "finished_at": utcnow(),
        "updated_at": utcnow(),
        "error": error,
    }
    if status == JobStatus.completed:
        values["progress"] = 100
        values["stage"] = "completed"
    await db.execute(
        update(AnalysisJob).where(AnalysisJob.id == job_id).values(**values)
    )
    await db.commit()


async def cancel_job(db: AsyncSession, job_id: str) -> AnalysisJob:
    job = await get_job(db, job_id)
    if job.status == JobStatus.pending:
        job.status = JobStatus.cancelled
        job.stage = "cancelled"
        job.finished_at = utcnow()
        await db.commit()
        await db.refresh(job)
        return job
    if job.status == JobStatus.running:
        raise HTTPException(status_code=409, detail="运行中的任务暂不支持取消")
    return job


async def recover_stale_jobs(db: AsyncSession) -> None:
    await db.execute(
        update(AnalysisJob)
        .where(AnalysisJob.status == JobStatus.running)
        .values(
            status=JobStatus.failed,
            stage="recovered",
            error="Worker 重启，任务被标记为失败",
            finished_at=utcnow(),
        )
    )
    await db.commit()


def read_progress_file(job_id: str) -> dict:
    path = _job_dir(job_id) / "progress.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def list_reports(job_id: str) -> list[dict]:
    output_dir = _outputs_dir(job_id)
    if not output_dir.exists():
        return []
    items: list[dict] = []
    for path in sorted(output_dir.rglob("*")):
        if path.is_file():
            items.append(
                {
                    "name": path.name,
                    "relative_path": path.relative_to(output_dir).as_posix(),
                    "size_bytes": path.stat().st_size,
                }
            )
    return items


def resolve_output_file(job_id: str, relative_path: str) -> Path:
    output_dir = _outputs_dir(job_id).resolve()
    candidate = (output_dir / relative_path).resolve()
    if output_dir not in candidate.parents and candidate != output_dir:
        raise HTTPException(status_code=400, detail="非法输出路径")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="输出文件不存在")
    return candidate


def remove_job_directory(job_id: str) -> None:
    job_dir = _job_dir(job_id)
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
