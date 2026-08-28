from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def require_timezone(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timezone-aware datetime is required")
    return value


class CollectorModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        populate_by_name=True,
    )


class SourceProvenance(CollectorModel):
    source: Literal["tonghuasun_plugin", "fallback"]
    source_timestamp: datetime = Field(alias="sourceTimestamp")
    received_at: datetime = Field(alias="receivedAt")
    freshness: Literal["fresh", "stale", "unknown"]
    fallback_used: bool = Field(default=False, alias="fallbackUsed")
    trace_id: str = Field(alias="traceId", min_length=1, max_length=128)

    _validate_timestamps = field_validator("source_timestamp", "received_at")(
        require_timezone
    )


class CollectorBatch(CollectorModel):
    schema_version: Literal[1] = Field(default=1, alias="schemaVersion")
    batch_id: str = Field(alias="batchId", pattern=r"^[a-f0-9-]{16,64}$")
    collector_id: str = Field(alias="collectorId", min_length=3, max_length=64)
    dataset: Literal[
        "security_master", "quote", "candle", "wencai", "auction", "realtime",
        "level2", "classification", "ranking", "news",
    ]
    captured_at: datetime = Field(alias="capturedAt")
    plugin_version: str = Field(alias="pluginVersion", min_length=1, max_length=32)
    group_id: str | None = Field(
        default=None, alias="groupId", pattern=r"^[a-f0-9-]{16,64}$"
    )
    partition: str | None = Field(default=None, max_length=32)
    part_index: int = Field(default=0, alias="partIndex", ge=0)
    part_count: int = Field(default=1, alias="partCount", ge=1, le=100)
    content_sha256: str | None = Field(
        default=None, alias="contentSha256", pattern=r"^[a-f0-9]{64}$"
    )
    partition_report: dict[str, Any] | None = Field(
        default=None, alias="partitionReport"
    )
    provenance: SourceProvenance
    items: list[dict[str, Any]] = Field(max_length=5000)

    _validate_captured_at = field_validator("captured_at")(require_timezone)

    @model_validator(mode="after")
    def validate_parts(self) -> "CollectorBatch":
        if self.part_index >= self.part_count:
            raise ValueError("partIndex must be less than partCount")
        if self.dataset == "security_master" and (
            self.group_id is None
            or self.partition is None
            or self.content_sha256 is None
            or self.partition_report is None
        ):
            raise ValueError(
                "security_master requires groupId, partition, contentSha256 and partitionReport"
            )
        return self
