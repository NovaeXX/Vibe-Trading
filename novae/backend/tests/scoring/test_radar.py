from datetime import datetime, timedelta, timezone

import pytest

from novae_api.models.common import RiskGate
from novae_api.models.market import KlineBar, Quote
from novae_api.scoring.radar import (
    RADAR_WEIGHTS,
    EntryState,
    RadarDimension,
    RadarSignals,
    build_entry_plan,
    calculate_technical,
    score_radar,
)
from novae_api.scoring.risk_gate import RiskAssessment


def make_bars(count: int = 40) -> list[KlineBar]:
    start = datetime(2026, 5, 1, 7, 0, tzinfo=timezone.utc)
    bars = []
    for index in range(count):
        close = 10 + index * 0.1
        bars.append(
            KlineBar(
                timestamp=start + timedelta(days=index),
                open=close - 0.05,
                high=close + 0.5,
                low=close - 0.5,
                close=close,
                volume=1_000_000 + index * 50_000,
                amount=100_000_000 + index * 5_000_000,
            )
        )
    return bars


def test_radar_weights_cover_seven_dimensions_and_sum_to_100() -> None:
    assert set(RADAR_WEIGHTS) == set(RadarDimension)
    assert len(RADAR_WEIGHTS) == 7
    assert sum(RADAR_WEIGHTS.values()) == 100


def test_missing_dimension_is_zero_contribution_without_weight_redistribution() -> None:
    signals = RadarSignals(
        momentum=100,
        sector_strength=None,
        fund_flow=100,
        trend_structure=100,
        historical_performance=100,
        catalyst=100,
        liquidity=100,
    )

    result = score_radar(signals)

    assert result.score == 85
    assert result.contributions[RadarDimension.SECTOR_STRENGTH.value] == 0
    assert result.missing_dimensions == [RadarDimension.SECTOR_STRENGTH.value]


def test_radar_signal_rejects_fake_out_of_range_score() -> None:
    with pytest.raises(ValueError, match="0 and 100"):
        RadarSignals(momentum=101)


def test_technical_snapshot_and_entry_plan_use_atr_and_moving_averages() -> None:
    bars = make_bars()
    technical = calculate_technical(bars)
    quote = Quote(
        code="600519",
        exchange="SH",
        name="贵州茅台",
        price=bars[-1].close,
        pct=1.2,
        volume_ratio=1.5,
        timestamp=bars[-1].timestamp,
    )
    risk = RiskAssessment(gate=RiskGate.PASSED, flags=[], data_complete=True)

    plan = build_entry_plan(technical, bars, quote, risk)

    assert technical.ma5 == pytest.approx(sum(bar.close for bar in bars[-5:]) / 5)
    assert technical.ma10 == pytest.approx(sum(bar.close for bar in bars[-10:]) / 10)
    assert technical.ma20 == pytest.approx(sum(bar.close for bar in bars[-20:]) / 20)
    assert technical.atr14 > 0
    assert plan.state in {EntryState.READY, EntryState.WAIT_CONFIRMATION, EntryState.WAIT_PULLBACK}
    assert plan.entry_low is not None
    assert plan.entry_high is not None
    assert plan.entry_low >= technical.support
    assert plan.stop_loss == pytest.approx(
        round(max(0.01, technical.support - technical.atr14 * 0.5), 2)
    )

