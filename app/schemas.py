from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class VideoJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    original_filename: str
    stored_filename: str
    mime_type: str
    file_size: int
    status: str
    output_path: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class ProcessingLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: str | None
    source: str
    level: str
    message: str
    created_at: datetime


class DownloadRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: str
    original_filename: str
    output_filename: str
    downloaded_at: datetime


class ProcessRequest(BaseModel):
    model: str = "small"
    language: str = "Portuguese"


class FrontendLogIn(BaseModel):
    job_id: str | None = None
    level: str = "INFO"
    message: str
