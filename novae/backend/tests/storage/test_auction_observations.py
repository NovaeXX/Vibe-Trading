from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from novae_api.models.auction import (
    AuctionCandidate,
    AuctionDragonTigerState,
    AuctionObservation,
    AuctionObservationBreakdown,
    AuctionObservationTier,
)
from novae_api.models.common import RiskGate
from novae_api.storage.auction_observations import AuctionObservationStore
from novae_api.storage.database import Database


def observation(
    *,
    code: str = "600000",
    score: float = 76,
    tier: AuctionObservationTier = AuctionObservationTier.CORE,
) -> AuctionObservation:
    return AuctionObservation(
        id=f"observation-{code}",
        target_trade_date=date(2026, 8, 5),
        source_trade_date=date(2026, 8, 4),
        strategy_version="auction-board-v1.1.0",
        candidate=AuctionCandidate(
            code=code,
            exchange="SH",
            name="SPDB",
            priority=1,
            sources=["limit_up"],
        ),
        score=score,
        tier=tier,
        breakdown=AuctionObservationBreakdown(
            board_acceptance=min(score, 25),
            sector_theme=min(max(score - 25, 0), 25),
            popularity_fund=min(max(score - 50, 0), 20),
            market_sentiment=min(max(score - 70, 0), 15),
            dragon_tiger_adjustment=0,
            total=score,
            coverage_pct=100,
        ),
        risk_gate=RiskGate.PASSED,
        risk_flags=[],
        dragon_tiger_state=AuctionDragonTigerState.VERIFIED_NOT_LISTED,
        evidence={"source": "test"},
        created_at=datetime(2026, 8, 4, 8, tzinfo=timezone.utc),
        updated_at=datetime(2026, 8, 4, 9, tzinfo=timezone.utc),
    )


def observation_store(tmp_path) -> AuctionObservationStore:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    return AuctionObservationStore(database)


def test_observation_round_trip_is_idempotent(tmp_path) -> None:
    store = observation_store(tmp_path)
    first = observation(score=76, tier=AuctionObservationTier.CORE)
    changed = first.model_copy(update={"score": 80})

    store.upsert_many([first])
    rows = store.upsert_many([changed])

    assert len(rows) == 1
    assert rows[0].score == 80
    assert store.list_for_date(
        target_trade_date=date(2026, 8, 5),
        strategy_version="auction-board-v1.1.0",
    ) == rows


def test_completed_empty_build_round_trip(tmp_path) -> None:
    store = observation_store(tmp_path)
    completed_at = datetime(2026, 8, 4, 9, tzinfo=timezone.utc)

    store.record_completed_build(
        target_trade_date=date(2026, 8, 5),
        source_trade_date=date(2026, 8, 4),
        strategy_version="auction-board-v1.1.0",
        result_count=0,
        evidence={"excluded_large_caps": ["600000.SH"]},
        completed_at=completed_at,
    )

    assert store.has_completed_build(
        date(2026, 8, 5), "auction-board-v1.1.0"
    ) is True
    assert store.get_build_evidence(
        date(2026, 8, 5), "auction-board-v1.1.0"
    ) == {"excluded_large_caps": ["600000.SH"]}


def test_list_for_date_orders_core_then_score_then_code(tmp_path) -> None:
    store = observation_store(tmp_path)

    store.upsert_many(
        [
            observation(code="600001", score=76),
            observation(code="600000", score=76),
            observation(code="600002", score=70, tier=AuctionObservationTier.RESERVE),
        ]
    )

    rows = store.list_for_date(
        target_trade_date=date(2026, 8, 5),
        strategy_version="auction-board-v1.1.0",
    )

    assert [row.candidate.code for row in rows] == ["600000", "600001", "600002"]


def test_find_latest_for_code_uses_newest_target_trade_date(tmp_path) -> None:
    store = observation_store(tmp_path)
    older = observation(code="600001")
    newest = older.model_copy(
        update={
            "id": "observation-600001-newest",
            "target_trade_date": date(2026, 8, 6),
            "updated_at": datetime(2026, 8, 5, 9, tzinfo=timezone.utc),
        }
    )
    store.upsert_many([older, newest])

    result = store.find_latest_for_code("600001", "auction-board-v1.1.0")

    assert result == newest


def test_upsert_updates_the_current_observation_fields(tmp_path) -> None:
    store = observation_store(tmp_path)
    first = observation()
    changed = observation(score=70, tier=AuctionObservationTier.RESERVE).model_copy(
        update={
            "evidence": {"source": "refresh"},
            "updated_at": datetime(2026, 8, 4, 10, tzinfo=timezone.utc),
        }
    )

    store.upsert_many([first])
    rows = store.upsert_many([changed])

    assert rows[0].tier is AuctionObservationTier.RESERVE
    assert rows[0].evidence == {"source": "refresh"}
    assert rows[0].updated_at == changed.updated_at


@pytest.mark.parametrize(
    "score,tier",
    [
        (71.99, AuctionObservationTier.CORE),
        (72, AuctionObservationTier.RESERVE),
        (53.99, AuctionObservationTier.RESERVE),
    ],
)
def test_observation_enforces_tier_score_ranges(score, tier) -> None:
    with pytest.raises(ValidationError, match="tier"):
        observation(score=score, tier=tier)


def test_observation_requires_timezone_aware_timestamps() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        observation().model_validate(
            {
                **observation().model_dump(),
                "created_at": datetime(2026, 8, 4, 8),
            }
        )


def test_observation_requires_score_to_match_breakdown_total() -> None:
    with pytest.raises(ValidationError, match="score"):
        observation().model_validate(
            {
                **observation().model_dump(),
                "score": 77,
            }
        )
