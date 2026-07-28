from datetime import datetime, timedelta, timezone

import pytest

from novae_api.models.common import RiskGate
from novae_api.models.market import KlineBar, Quote
from novae_api.models.radar import (
    EntryState,
    RsiState,
    TechnicalSnapshot,
    TradeSetup,
    TrendState,
)
from novae_api.scoring.risk_gate import RiskAssessment
from novae_api.scoring.technical_strategy import (
    TECHNICAL_WEIGHTS,
    build_atr_trade_plan,
    score_technical_strategy,
)


def make_bars(count: int = 80) -> list[KlineBar]:
    start = datetime(2026, 1, 2, 7, 0, tzinfo=timezone.utc)
    bars: list[KlineBar] = []
    for index in range(count):
        close = 20 + index * 0.05
        bars.append(
            KlineBar(
                timestamp=start + timedelta(days=index),
                open=close - 0.08,
                high=close + 0.25,
                low=close - 0.30,
                close=close,
                volume=1_000_000,
            )
        )
    return bars


def technical(**changes: object) -> TechnicalSnapshot:
    values = {
        "ma5": 23.9,
        "ma10": 23.8,
        "ma20": 23.7,
        "ma60": 22.8,
        "atr14": 0.6,
        "atr_percent": 2.5,
        "atr_lower": 22.8,
        "atr_upper": 24.6,
        "rsi14": 48.0,
        "rsi_state": RsiState.PULLBACK,
        "trend_state": TrendState.BULL,
        "support": 22.9,
        "resistance": 25.5,
        "trend_score": 80.0,
        "fibonacci_score": 100.0,
    }
    values.update(changes)
    return TechnicalSnapshot(**values)


def quote(**changes: object) -> Quote:
    values = {
        "code": "600519",
        "exchange": "SH",
        "name": "测试股票",
        "price": 23.7,
        "pct": 0.8,
        "volume_ratio": 1.1,
    }
    values.update(changes)
    return Quote(**values)


def passed_risk() -> RiskAssessment:
    return RiskAssessment(gate=RiskGate.PASSED, flags=[], data_complete=True)


def test_technical_score_uses_fibonacci_as_a_fifteen_percent_component() -> None:
    result = score_technical_strategy(technical(), close=23.7)

    assert TECHNICAL_WEIGHTS == {
        "trend": 40,
        "rsi": 20,
        "atr_position": 15,
        "volatility_quality": 10,
        "fibonacci": 15,
    }
    assert sum(result.contributions.values()) == pytest.approx(result.score)
    assert result.contributions["trend"] == pytest.approx(
        result.components["trend"] * 0.40
    )
    assert result.contributions["fibonacci"] == pytest.approx(15)
    assert result.setup_eligible is True


def test_fibonacci_position_changes_short_term_opportunity_score() -> None:
    golden = score_technical_strategy(
        technical(fibonacci_score=100),
        close=23.7,
    )
    invalidated = score_technical_strategy(
        technical(fibonacci_score=15),
        close=23.7,
    )

    assert golden.score - invalidated.score == pytest.approx(12.75)


def test_bear_trend_with_oversold_rsi_is_not_an_entry_opportunity() -> None:
    result = score_technical_strategy(
        technical(
            trend_state=TrendState.BEAR,
            rsi_state=RsiState.EXTREME_OVERSOLD,
            rsi14=26,
        ),
        close=22.7,
    )

    assert result.setup_eligible is False
    assert "空头趋势中的超卖仅作反弹观察" in result.blockers


def test_pullback_plan_uses_atr_zone_stop_target_and_break_even_rate() -> None:
    bars = make_bars()
    snapshot = technical(ma20=23.7, support=23.0, resistance=26.0)
    plan = build_atr_trade_plan(snapshot, bars, quote(price=23.75), passed_risk())

    recent_low = min(bar.low for bar in bars[-10:])
    expected_low = max(recent_low, snapshot.ma20 - snapshot.atr14 * 0.5)
    expected_high = snapshot.ma20 + snapshot.atr14 * 0.5
    expected_mid = (expected_low + expected_high) / 2
    expected_stop = min(
        recent_low - snapshot.atr14 * 0.2,
        expected_mid - snapshot.atr14 * 1.5,
    )

    assert plan.setup is TradeSetup.TREND_PULLBACK
    assert plan.state is EntryState.NEAR_ENTRY
    assert plan.entry_low == pytest.approx(round(expected_low, 2))
    assert plan.entry_high == pytest.approx(round(expected_high, 2))
    assert plan.stop_loss == pytest.approx(round(expected_stop, 2))
    assert plan.target_low is not None
    assert plan.risk_reward_ratio is not None
    assert plan.risk_reward_ratio >= 1.5
    assert plan.break_even_win_rate == pytest.approx(
        100 / (1 + plan.risk_reward_ratio),
        abs=0.1,
    )


def test_breakout_plan_uses_prior_structure_high_and_rejects_chasing() -> None:
    bars = make_bars()
    structure_high = max(bar.high for bar in bars[-20:])
    snapshot = technical(
        rsi_state=RsiState.STRONG,
        rsi14=62,
        resistance=structure_high,
    )

    ready = build_atr_trade_plan(
        snapshot,
        bars,
        quote(price=structure_high + 0.1, volume_ratio=1.8),
        passed_risk(),
    )
    chasing = build_atr_trade_plan(
        snapshot,
        bars,
        quote(price=structure_high + snapshot.atr14 * 0.8, volume_ratio=1.8),
        passed_risk(),
    )

    assert ready.setup is TradeSetup.VOLUME_BREAKOUT
    assert ready.entry_low == pytest.approx(round(structure_high, 2))
    assert ready.entry_high == pytest.approx(round(structure_high + 0.42, 2))
    assert ready.state is EntryState.NEAR_ENTRY
    assert chasing.state is EntryState.WAIT_PULLBACK


def test_bullish_strong_rsi_generates_a_trade_plan() -> None:
    bars = make_bars()
    snapshot = technical(
        rsi_state=RsiState.STRONG,
        rsi14=62,
    )

    plan = build_atr_trade_plan(
        snapshot,
        bars,
        quote(price=snapshot.ma20, volume_ratio=0.9),
        passed_risk(),
    )

    assert plan.setup is TradeSetup.TREND_PULLBACK
    assert plan.entry_low is not None
    assert plan.entry_high is not None
    assert plan.state in {EntryState.NEAR_ENTRY, EntryState.WAIT_CONFIRMATION}


def test_price_near_structure_high_generates_a_breakout_watch_plan() -> None:
    bars = make_bars()
    structure_high = max(bar.high for bar in bars[-20:])
    snapshot = technical(
        rsi_state=RsiState.STRONG,
        rsi14=62,
        resistance=structure_high,
    )

    plan = build_atr_trade_plan(
        snapshot,
        bars,
        quote(
            price=structure_high - snapshot.atr14 * 0.2,
            volume_ratio=0.8,
        ),
        passed_risk(),
    )

    assert plan.setup is TradeSetup.VOLUME_BREAKOUT
    assert plan.entry_low is not None
    assert plan.entry_low < structure_high
    assert plan.state in {EntryState.NEAR_ENTRY, EntryState.WAIT_CONFIRMATION}
    assert "突破量能" in plan.missing_conditions


def test_range_golden_retracement_generates_a_stabilization_plan() -> None:
    bars = make_bars()
    snapshot = technical(
        trend_state=TrendState.RANGE,
        trend_score=50,
        fibonacci_state="golden_pullback",
        fibonacci_38_2=24.2,
        fibonacci_61_8=23.2,
        fibonacci_score=78,
    )

    plan = build_atr_trade_plan(
        snapshot,
        bars,
        quote(price=23.7, volume_ratio=1.0),
        passed_risk(),
    )

    assert plan.setup is TradeSetup.RANGE_STABILIZATION
    assert plan.entry_low is not None
    assert plan.entry_high is not None
    assert plan.entry_low <= 23.7 <= plan.entry_high
    assert plan.state is EntryState.WAIT_CONFIRMATION
    assert "趋势确认" in plan.missing_conditions


def test_range_reclaiming_ma20_generates_a_stabilization_plan() -> None:
    bars = make_bars()
    snapshot = technical(
        trend_state=TrendState.RANGE,
        trend_score=52,
        ma20=24.0,
        fibonacci_state="shallow_pullback",
        fibonacci_38_2=23.4,
        fibonacci_61_8=22.8,
        fibonacci_score=68,
    )

    plan = build_atr_trade_plan(
        snapshot,
        bars,
        quote(price=24.1, volume_ratio=1.0),
        passed_risk(),
    )

    assert bars[-1].close < snapshot.ma20
    assert plan.setup is TradeSetup.RANGE_STABILIZATION
    assert plan.entry_low is not None
    assert plan.entry_high is not None
    assert plan.entry_low <= 24.1 <= plan.entry_high
    assert plan.state is EntryState.WAIT_CONFIRMATION
    assert "趋势确认" in plan.missing_conditions


def test_daily_plan_builder_never_confirms_live_entry_by_itself() -> None:
    plan = build_atr_trade_plan(
        technical(),
        make_bars(),
        quote(price=23.7, volume_ratio=1.8),
        passed_risk(),
    )

    assert plan.state is EntryState.NEAR_ENTRY
    assert "盘中" in plan.rationale


def test_overheated_rsi_does_not_generate_a_trade_plan() -> None:
    plan = build_atr_trade_plan(
        technical(rsi_state=RsiState.OVERHEATED, rsi14=74),
        make_bars(),
        quote(),
        passed_risk(),
    )

    assert plan.state is EntryState.NOT_PARTICIPATING
    assert plan.entry_low is None
    assert "RSI 过热" in plan.missing_conditions


def test_risk_distance_above_eight_percent_blocks_entry() -> None:
    bars = make_bars()
    snapshot = technical(atr14=2.5, support=18.0)

    plan = build_atr_trade_plan(snapshot, bars, quote(price=23.7), passed_risk())

    assert plan.state is EntryState.BLOCKED
    assert "风险距离超过 8%" in plan.rationale
