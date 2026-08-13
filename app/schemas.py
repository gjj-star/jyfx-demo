from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    status: str
    version: str


class UploadedFileRead(BaseModel):
    id: str
    original_name: str
    size_bytes: int
    content_type: str | None

    model_config = ConfigDict(from_attributes=True)


class JobRead(BaseModel):
    id: str
    status: str
    stage: str
    progress: int
    error: str | None
    result_path: str | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    files: list[UploadedFileRead] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class JobListResponse(BaseModel):
    items: list[JobRead]
    total: int


class JobProgress(BaseModel):
    job_id: str
    status: str
    stage: str
    progress: int
    message: str | None = None
    error: str | None = None


class ReportItem(BaseModel):
    name: str
    relative_path: str
    size_bytes: int


class ReportListResponse(BaseModel):
    items: list[ReportItem]
