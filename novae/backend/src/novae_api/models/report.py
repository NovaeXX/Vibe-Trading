from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import Field, field_validator

from novae_api.models.common import ContractModel, JobState, require_timezone
from novae_api.models.news_report import DailyNewsReportContent


class ReportStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ReportVersion(ContractModel):
    id: str = Field(min_length=1)
    owner_id: str = Field(min_length=1)
    report_type: str = Field(min_length=1)
    content_hash: str = Field(min_length=1)
    status: ReportStatus
    content_markdown: str | None = None
    content: DailyNewsReportContent | None = None
    data_as_of: datetime
    created_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)

    _validate_times = field_validator("data_as_of", "created_at")(require_timezone)


class DailyReportReadResponse(ContractModel):
    report: ReportVersion | None = None
    refresh_job: JobState | None = None
    message: str | None = None


class ReportHistoryResponse(ContractModel):
    reports: list[ReportVersion]
