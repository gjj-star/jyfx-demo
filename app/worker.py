from __future__ import annotations

import asyncio
import json
import traceback
from pathlib import Path

from app.core.database import async_session_factory
from app.models import JobStatus
from app.services import (
    _job_dir,
    _outputs_dir,
    claim_next_pending,
    finish_job,
    recover_stale_jobs,
    update_job_progress,
)


class AnalysisWorker:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        async with async_session_factory() as db:
            await recover_stale_jobs(db)
        self._task = asyncio.create_task(self._run(), name="analysis-worker")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        from app.core.config import get_settings

        settings = get_settings()
        while not self._stop.is_set():
            async with async_session_factory() as db:
                job = await claim_next_pending(db)

            if job is None:
                try:
                    await asyncio.wait_for(
                        self._stop.wait(), timeout=settings.worker_poll_seconds
                    )
                except asyncio.TimeoutError:
                    pass
                continue

            try:
                await asyncio.to_thread(self._execute_job, job.id, job.request_json)
                async with async_session_factory() as db:
                    await finish_job(db, job.id, status=JobStatus.completed)
            except Exception:
                async with async_session_factory() as db:
                    await finish_job(
                        db,
                        job.id,
                        status=JobStatus.failed,
                        error=traceback.format_exc(limit=2)[-1900:],
                    )

    def _execute_job(self, job_id: str, request: dict) -> None:
        from agent.pipeline import run_pipeline

        job_dir = _job_dir(job_id)
        upload_dir = job_dir / "uploads"
        output_dir = _outputs_dir(job_id)

        def progress_cb(phase: str, pct: int, msg: str) -> None:
            progress_path = job_dir / "progress.json"
            tmp_path = progress_path.with_suffix(".tmp")
            tmp_path.write_text(
                json.dumps(
                    {
                        "job_id": job_id,
                        "stage": phase,
                        "progress": max(0, min(int(pct), 100)),
                        "message": msg,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            tmp_path.replace(progress_path)

        try:
            run_pipeline(
                upload_dir,
                output_dir,
                progress=progress_cb,
                run_llm=bool(request.get("run_llm")),
                bu_name=str(request.get("bu_name") or ""),
            )
        except Exception as exc:
            progress_cb("failed", 100, str(exc))
            raise
