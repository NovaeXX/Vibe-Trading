import asyncio
from datetime import datetime, timezone
from typing import Any

from novae_api.models.instruments import MarketCode
from novae_api.models.news_report import (
    AnalysisStatus,
    ImpactDirection,
    ImpactTarget,
    NewsCategory,
    NewsEvent,
)
from novae_api.services.news_ai_analysis import NewsImpactAnalyzer


NOW = datetime(2026, 7, 15, 3, 30, tzinfo=timezone.utc)


class FakeModel:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.payloads: list[dict[str, Any]] = []

    async def generate_json(
        self,
        *,
        system: str,
        payload: dict[str, Any],
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        del system, schema
        self.payloads.append(payload)
        return self.responses.pop(0)


def event(event_id: str = "evt-1") -> NewsEvent:
    return NewsEvent(
        event_id=event_id,
        title="中芯国际披露先进制程进展",
        summary="公司披露先进制程研发和客户验证进展。",
        category=NewsCategory.COMPANY,
        published_at=NOW,
        important=True,
        source_names=("novae-news",),
        evidence_news_ids=("n1",),
        targets=(
            ImpactTarget(
                kind="stock",
                id="688981",
                name="中芯国际",
                market=MarketCode.A,
                relation="explicit",
            ),
        ),
        translated=True,
    )


def response_for(
    source: NewsEvent,
    *,
    target_id: str = "688981",
    direction: str = "bullish",
) -> dict[str, Any]:
    return {
        "events": [
            {
                "event_id": source.event_id,
                "title": source.title,
                "category": source.category.value,
                "published_at": source.published_at.isoformat(),
                "source_names": list(source.source_names),
                "summary": "先进制程验证进展改善中期订单预期。",
                "targets": [
                    {
                        "kind": "stock",
                        "id": target_id,
                        "name": "中芯国际" if target_id == "688981" else "虚构公司",
                        "market": "A",
                        "relation": "explicit",
                    }
                ],
                "direction": direction,
                "strength": "medium",
                "horizon": "medium",
                "evidence_event_ids": [source.event_id],
                "caveat": "仍需跟踪量产节奏。",
            }
        ]
    }


def test_valid_model_result_is_preserved_as_completed_analysis() -> None:
    source = event()
    model = FakeModel([response_for(source)])

    result = asyncio.run(NewsImpactAnalyzer(model).analyze((source,)))

    assert result.status is AnalysisStatus.COMPLETED
    assert result.events[0].direction is ImpactDirection.BULLISH
    assert result.events[0].targets[0].id == "688981"
    assert result.warnings == ()


def test_invalid_target_is_rejected_and_model_gets_one_corrective_retry() -> None:
    source = event()
    model = FakeModel(
        [
            response_for(source, target_id="999999"),
            response_for(source),
        ]
    )

    result = asyncio.run(NewsImpactAnalyzer(model).analyze((source,)))

    assert result.status is AnalysisStatus.COMPLETED
    assert len(model.payloads) == 2
    assert "validation_errors" in model.payloads[1]
    assert "999999" not in result.model_dump_json()


def test_two_invalid_responses_fall_back_to_facts_without_fake_direction() -> None:
    source = event()
    model = FakeModel(
        [
            response_for(source, target_id="999999"),
            response_for(source, target_id="999999"),
        ]
    )

    result = asyncio.run(NewsImpactAnalyzer(model).analyze((source,)))

    assert result.status is AnalysisStatus.FACTS_ONLY
    assert result.events[0].direction is ImpactDirection.UNKNOWN
    assert result.events[0].strength is None
    assert result.events[0].horizon is None
    assert result.events[0].targets[0].id == "688981"
    assert result.warnings == ("AI 分析未通过证据校验，已回退到事实版",)


def test_model_cannot_omit_an_input_event() -> None:
    first = event("evt-1")
    second = event("evt-2")
    model = FakeModel([response_for(first), response_for(first)])

    result = asyncio.run(NewsImpactAnalyzer(model).analyze((first, second)))

    assert result.status is AnalysisStatus.FACTS_ONLY
    assert {row.event_id for row in result.events} == {"evt-1", "evt-2"}


def test_missing_model_returns_facts_only_without_calling_ai() -> None:
    source = event()

    result = asyncio.run(NewsImpactAnalyzer(None).analyze((source,)))

    assert result.status is AnalysisStatus.FACTS_ONLY
    assert result.events[0].summary == source.summary
    assert result.events[0].direction is ImpactDirection.UNKNOWN
