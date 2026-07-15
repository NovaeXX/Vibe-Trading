from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from novae_api.models.instruments import MarketCode
from novae_api.models.news_report import (
    ImpactDirection,
    ImpactTarget,
    NewsCategory,
    NewsEventAnalysis,
)


NOW = datetime(2026, 7, 15, 3, 30, tzinfo=timezone.utc)


def test_news_event_analysis_keeps_evidence_and_typed_targets() -> None:
    result = NewsEventAnalysis(
        event_id="evt-1",
        title="长鑫存储引入战略投资者",
        category=NewsCategory.COMPANY,
        published_at=NOW,
        source_names=["novae-news"],
        summary="战略合作涉及车规级存储产品。",
        targets=[
            ImpactTarget(
                kind="stock",
                id="9866",
                name="蔚来",
                market=MarketCode.US,
                relation="explicit",
            )
        ],
        direction=ImpactDirection.BULLISH,
        strength="medium",
        horizon="medium",
        evidence_event_ids=["evt-1"],
    )

    assert result.targets[0].kind == "stock"
    assert result.targets[0].market is MarketCode.US
    assert result.evidence_event_ids == ["evt-1"]


def test_unknown_direction_cannot_claim_strength_or_horizon() -> None:
    with pytest.raises(ValidationError):
        NewsEventAnalysis(
            event_id="evt-2",
            title="信息不足",
            category=NewsCategory.POLICY_MACRO,
            published_at=NOW,
            source_names=["novae-news"],
            summary="事实已收集，方向尚无法判断。",
            targets=[
                ImpactTarget(
                    kind="index",
                    id="CSI300",
                    name="沪深300",
                    market=MarketCode.A,
                    relation="inferred",
                )
            ],
            direction=ImpactDirection.UNKNOWN,
            strength="high",
            horizon="short",
            evidence_event_ids=["evt-2"],
        )
