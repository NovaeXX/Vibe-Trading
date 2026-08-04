from datetime import date, datetime, timezone
from dataclasses import replace

import pytest

from novae_api.models.auction import (
    AuctionCandidate,
    AuctionFormalState,
    FinalAuctionSnapshot,
)
from novae_api.models.common import RiskGate
from novae_api.scoring.auction_board import AuctionScoreInput
from novae_api.services.auction_signal import AuctionSignalContext, AuctionSignalService
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.database import Database


def score_input() -> AuctionScoreInput:
    return AuctionScoreInput(
        candidate=AuctionCandidate(
            code="600000",
            exchange="SH",
            name="浦发银行",
            priority=0,
            sources=["previous_limit_up"],
            industry="银行",
            previous_limit_days=3,
            first_seal="09:35:00",
            seal_fund=50_000_000,
            break_times=0,
            amount=1_000_000_000,
            float_cap=2_000_000_000,
            turnover=5,
        ),
        final_auction=FinalAuctionSnapshot(
            trade_date=date(2026, 8, 3),
            source_timestamp=datetime(2026, 8, 3, 1, 25, tzinfo=timezone.utc),
            price=10.42,
            previous_close=10,
            limit_up=11,
            volume=8_000_000,
            amount=80_000_000,
            source="tencent",
        ),
        advancement_rate=55,
        break_rate=10,
        max_streak=5,
        limit_up_count=80,
        limit_down_count=4,
        sector_return_pct=4,
        market_median_pct=0.5,
        sector_main_net_ratio=5,
        theme_limit_count=6,
        sector_leader_rank=1,
        reason_strength=1,
        yesterday_amount=1_000_000_000,
        float_shares=400_000_000,
        sector_change_pct=3,
        hot_rank=5,
        hot_rank_change=10,
        recent_main_net_ratio=4,
        institutional_net=5_000_000,
    )


def service(tmp_path, *, now: datetime) -> AuctionSignalService:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    return AuctionSignalService(
        store=AuctionSignalStore(database),
        strategy_version="auction-board-v1.0.0",
        now=lambda: now,
        id_factory=lambda: "frozen-signal",
    )


def test_signal_service_refuses_to_freeze_before_final_auction(tmp_path) -> None:
    signals = service(
        tmp_path,
        now=datetime(2026, 8, 3, 1, 24, 59, tzinfo=timezone.utc),
    )

    with pytest.raises(ValueError, match="09:25"):
        signals.freeze_trade_date(
            date(2026, 8, 3),
            [AuctionSignalContext(score_input=score_input(), risk_gate=RiskGate.PASSED)],
        )


def test_signal_service_freezes_first_snapshot_and_does_not_overwrite(tmp_path) -> None:
    signals = service(
        tmp_path,
        now=datetime(2026, 8, 3, 1, 25, 1, tzinfo=timezone.utc),
    )
    first_input = score_input()
    lower_input = replace(first_input, advancement_rate=15, break_rate=55)

    first = signals.freeze_trade_date(
        date(2026, 8, 3),
        [AuctionSignalContext(score_input=first_input, risk_gate=RiskGate.PASSED)],
    )[0]
    second = signals.freeze_trade_date(
        date(2026, 8, 3),
        [AuctionSignalContext(score_input=lower_input, risk_gate=RiskGate.PASSED)],
    )[0]

    assert first.formal_state is AuctionFormalState.TRIGGERED
    assert second.id == first.id
    assert second.score == first.score
    assert second.breakdown.inputs == first.breakdown.inputs


def test_signal_service_persists_incomplete_candidate_without_fake_snapshot(tmp_path) -> None:
    signals = service(
        tmp_path,
        now=datetime(2026, 8, 3, 1, 25, 1, tzinfo=timezone.utc),
    )
    full_input = score_input()
    missing = replace(full_input, final_auction=None)

    frozen = signals.freeze_trade_date(
        date(2026, 8, 3),
        [AuctionSignalContext(score_input=missing, risk_gate=RiskGate.PASSED)],
    )[0]

    assert frozen.formal_state is AuctionFormalState.INCOMPLETE
    assert frozen.final_auction is None


def test_signal_service_preserves_valid_final_score_when_auxiliary_evidence_is_missing(
    tmp_path,
) -> None:
    signals = service(
        tmp_path,
        now=datetime(2026, 8, 3, 1, 25, 1, tzinfo=timezone.utc),
    )
    partial = replace(
        score_input(),
        sector_change_pct=None,
        hot_rank=None,
        hot_rank_change=None,
        recent_main_net_ratio=None,
        institutional_net=None,
    )

    frozen = signals.freeze_trade_date(
        date(2026, 8, 3),
        [AuctionSignalContext(score_input=partial, risk_gate=RiskGate.PASSED)],
    )[0]

    assert frozen.breakdown.final_auction is not None
    assert frozen.breakdown.coverage_pct < 100
    assert frozen.formal_state is not AuctionFormalState.INCOMPLETE
