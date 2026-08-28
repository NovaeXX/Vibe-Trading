from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from novae_api.models.common import ContractModel, require_timezone


class CollectorDataset(str, Enum):
    SECURITY_MASTER = "security_master"
    QUOTE = "quote"
    CANDLE = "candle"
    WENCAI = "wencai"
    AUCTION = "auction"
    REALTIME = "realtime"
    LEVEL2 = "level2"
    CLASSIFICATION = "classification"
    RANKING = "ranking"
    NEWS = "news"


class CollectorCodeGroup(ContractModel):
    name: Literal[
        "pending_exits",
        "positions",
        "buy_intents",
        "candidates",
        "watchlist",
        "auction_focus",
        "shortline_focus",
    ]
    priority: int = Field(ge=1, le=7)
    codes: list[str] = Field(max_length=100)


class CollectorSubscriptionPlan(ContractModel):
    max_codes: int = Field(default=100, alias="maxCodes", ge=1, le=100)
    codes: list[str] = Field(max_length=100)
    groups: list[CollectorCodeGroup] = Field(max_length=7)
    dropped_codes: list[str] = Field(default_factory=list, alias="droppedCodes")


class CollectorLevel2Plan(CollectorSubscriptionPlan):
    capabilities: tuple[Literal["orders", "cancels", "trades"], ...] = (
        "orders",
        "cancels",
        "trades",
    )
    fallback_allowed: Literal[False] = Field(default=False, alias="fallbackAllowed")


class CollectorPlan(ContractModel):
    schema_version: Literal[1] = Field(default=1, alias="schemaVersion")
    strategy_version: str = Field(alias="strategyVersion", min_length=1, max_length=64)
    generated_at: datetime = Field(alias="generatedAt")
    catalog_due: bool = Field(alias="catalogDue")
    close_snapshot_codes: list[str] = Field(alias="closeSnapshotCodes")
    candle_codes: list[str] = Field(alias="candleCodes")
    candle_mode: Literal["backfill70", "incremental2"] = Field(alias="candleMode")
    minute_candle_codes: list[str] = Field(
        default_factory=list, alias="minuteCandleCodes", max_length=100
    )
    classification_codes: list[str] = Field(
        default_factory=list, alias="classificationCodes"
    )
    rankings_due: bool = Field(default=True, alias="rankingsDue")
    news_keywords: list[str] = Field(
        default_factory=list, alias="newsKeywords", max_length=20
    )
    auction_codes: list[str] = Field(alias="auctionCodes", max_length=100)
    realtime: CollectorSubscriptionPlan
    level2: CollectorLevel2Plan

    _validate_generated_at = field_validator("generated_at")(require_timezone)


class SourceProvenance(ContractModel):
    source: Literal["tonghuasun_plugin", "fallback"]
    source_timestamp: datetime = Field(alias="sourceTimestamp")
    received_at: datetime = Field(alias="receivedAt")
    freshness: Literal["fresh", "stale", "unknown"]
    fallback_used: bool = Field(default=False, alias="fallbackUsed")
    trace_id: str = Field(alias="traceId", min_length=1, max_length=128)

    _validate_timestamps = field_validator("source_timestamp", "received_at")(
        require_timezone
    )


class CollectorBatch(ContractModel):
    schema_version: Literal[1] = Field(default=1, alias="schemaVersion")
    batch_id: str = Field(
        alias="batchId", pattern=r"^[a-f0-9-]{16,64}$"
    )
    collector_id: str = Field(alias="collectorId", min_length=3, max_length=64)
    dataset: CollectorDataset
    captured_at: datetime = Field(alias="capturedAt")
    plugin_version: str = Field(alias="pluginVersion", min_length=1, max_length=32)
    group_id: str | None = Field(
        default=None,
        alias="groupId",
        pattern=r"^[a-f0-9-]{16,64}$",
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
        if self.dataset is CollectorDataset.SECURITY_MASTER and (
            self.group_id is None
            or self.partition is None
            or self.content_sha256 is None
            or self.partition_report is None
        ):
            raise ValueError(
                "security_master batches require groupId, partition, contentSha256 and partitionReport"
            )
        return self
