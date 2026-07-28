import pytest

from novae_api.models.common import RiskGate
from novae_api.models.market import Quote
from novae_api.models.radar import (
    EntryPlan,
    EntryState,
    TechnicalSnapshot,
    TradeSetup,
)
from novae_api.scoring.radar_timing import (
    _price_location_score,
    combine_opportunity_scores,
    evaluate_intraday_timing,
    score_intraday_opportunity,
)


def plan(**changes: object) -> EntryPlan:
    values = {
        "state": EntryState.WAIT_CONFIRMATION,
        "entry_low": 10.0,
        "entry_high": 10.5,
        "stop_loss": 9.0,
        "target_low": 12.0,
        "target_high": 12.5,
        "risk_reward_ratio": 2.0,
        "trigger": "进入观察区后评估",
        "rationale": "等待盘中条件确认。",
    }
    values.update(changes)
    return EntryPlan(**values)


def technical(**changes: object) -> TechnicalSnapshot:
    values = {
        "ma5": 10.2,
        "ma10": 10.1,
        "ma20": 10.0,
        "atr14": 1.0,
        "support": 9.5,
        "resistance": 12.0,
        "trend_score": 75.0,
    }
    values.update(changes)
    return TechnicalSnapshot(**values)


def quote(**changes: object) -> Quote:
    values = {
        "code": "600519",
        "exchange": "SH",
        "name": "测试股票",
        "price": 10.2,
        "pct": 1.2,
        "amount": 800_000_000,
        "turnover": 4.0,
        "open": 10.0,
        "high": 10.4,
        "low": 9.9,
        "volume_ratio": 1.8,
    }
    values.update(changes)
    return Quote(**values)


def limit_quote() -> Quote:
    return quote(pct=8.5, price=10.4)


def test_volume_ratio_near_old_threshold_changes_smoothly() -> None:
    low = evaluate_intraday_timing(plan(), technical(), quote(volume_ratio=1.19), RiskGate.PASSED)
    high = evaluate_intraday_timing(plan(), technical(), quote(volume_ratio=1.21), RiskGate.PASSED)

    assert low.timing_score is not None
    assert high.timing_score is not None
    assert 0 < high.timing_score - low.timing_score < 2


def test_price_above_entry_zone_decays_faster_than_price_below() -> None:
    below = _price_location_score(9.0, plan(), 1.0)
    above = _price_location_score(11.5, plan(), 1.0)

    assert above < below


def test_limit_up_and_blocked_risk_are_immediate_states() -> None:
    assert (
        evaluate_intraday_timing(plan(), technical(), limit_quote(), RiskGate.PASSED).candidate_state
        is EntryState.DO_NOT_CHASE
    )
    assert (
        evaluate_intraday_timing(plan(), technical(), quote(), RiskGate.BLOCKED).candidate_state
        is EntryState.BLOCKED
    )


@pytest.mark.parametrize(
    ("live_quote", "expected_state"),
    [
        (quote(pct=8.5, amount=None), EntryState.DO_NOT_CHASE),
        (
            quote(
                price=10.95,
                pct=None,
                high=11.0,
                limit_up=11.0,
                volume_ratio=None,
            ),
            EntryState.DO_NOT_CHASE,
        ),
    ],
)
def test_urgent_price_state_keeps_partial_intraday_score(
    live_quote: Quote, expected_state: EntryState
) -> None:
    result = evaluate_intraday_timing(plan(), technical(), live_quote, RiskGate.PASSED)

    assert result.timing_score is not None
    assert result.candidate_state is expected_state


def test_rapid_gain_without_price_is_do_not_chase() -> None:
    result = evaluate_intraday_timing(
        plan(), technical(), quote(price=None, pct=8.5), RiskGate.PASSED
    )

    assert result.timing_score is None
    assert result.candidate_state is EntryState.DO_NOT_CHASE


def test_blocked_risk_precedes_urgent_price_state() -> None:
    result = evaluate_intraday_timing(
        plan(), technical(), quote(pct=8.5, amount=None), RiskGate.BLOCKED
    )

    assert result.candidate_state is EntryState.BLOCKED


def test_complete_blocked_quote_keeps_same_raw_score_as_passed_quote() -> None:
    passed = evaluate_intraday_timing(plan(), technical(), quote(), RiskGate.PASSED)
    blocked = evaluate_intraday_timing(plan(), technical(), quote(), RiskGate.BLOCKED)

    assert passed.timing_score is not None
    assert blocked.timing_score == passed.timing_score
    assert blocked.candidate_state is EntryState.BLOCKED


def test_complete_do_not_chase_quote_keeps_raw_score() -> None:
    ordinary_quote = quote(pct=1.2)
    urgent_quote = ordinary_quote.model_copy(update={"pct": 8.5})
    ordinary = evaluate_intraday_timing(plan(), technical(), ordinary_quote, RiskGate.PASSED)
    urgent = evaluate_intraday_timing(plan(), technical(), urgent_quote, RiskGate.PASSED)

    assert ordinary.timing_score is not None
    assert urgent.timing_score == ordinary.timing_score
    assert urgent.candidate_state is EntryState.DO_NOT_CHASE


def test_ready_requires_all_intraday_conditions() -> None:
    result = evaluate_intraday_timing(plan(), technical(), quote(), RiskGate.PASSED)

    assert result.timing_score is not None
    assert result.timing_score >= 70
    assert result.candidate_state is EntryState.READY


def test_ready_accepts_a_sixty_five_point_timing_score_and_fifty_five_point_trend() -> None:
    result = evaluate_intraday_timing(
        plan(),
        technical(trend_score=55),
        quote(
            volume_ratio=0.2,
            open=None,
            high=None,
            low=None,
            amount=None,
            turnover=None,
        ),
        RiskGate.PASSED,
    )

    assert result.timing_score is not None
    assert 65 <= result.timing_score < 70
    assert result.candidate_state is EntryState.READY


@pytest.mark.parametrize(
    "quote_changes",
    [
        {"price": 10.39, "volume_ratio": 1.8},
        {"price": 10.4, "volume_ratio": 1.19},
        {"price": 10.4, "volume_ratio": None},
    ],
)
def test_breakout_requires_structured_price_and_volume_confirmation(
    quote_changes: dict[str, object],
) -> None:
    result = evaluate_intraday_timing(
        plan(
            setup=TradeSetup.VOLUME_BREAKOUT,
            confirmation_price=10.4,
            minimum_volume_ratio=1.2,
        ),
        technical(),
        quote(**quote_changes),
        RiskGate.PASSED,
    )

    assert result.candidate_state is EntryState.WAIT_CONFIRMATION


def test_ready_still_rejects_a_trend_below_fifty_five() -> None:
    result = evaluate_intraday_timing(
        plan(),
        technical(trend_score=54.9),
        quote(
            volume_ratio=0.2,
            open=None,
            high=None,
            low=None,
            amount=None,
            turnover=None,
        ),
        RiskGate.PASSED,
    )

    assert result.timing_score is not None
    assert result.timing_score >= 65
    assert result.candidate_state is EntryState.WAIT_CONFIRMATION


@pytest.mark.parametrize(
    ("plan_changes", "technical_changes", "quote_changes"),
    [
        ({}, {}, {"price": None}),
        ({"entry_low": None}, {}, {}),
        ({"entry_high": None}, {}, {}),
        ({"risk_reward_ratio": None}, {}, {}),
    ],
)
def test_missing_required_data_returns_insufficient_data(
    plan_changes: dict[str, object],
    technical_changes: dict[str, object],
    quote_changes: dict[str, object],
) -> None:
    result = evaluate_intraday_timing(
        plan(**plan_changes), technical(**technical_changes), quote(**quote_changes), RiskGate.PASSED
    )

    assert result.timing_score is None
    assert result.candidate_state is EntryState.INSUFFICIENT_DATA


@pytest.mark.parametrize(
    "quote_changes",
    [
        {"open": None},
        {"high": None},
        {"low": None},
        {"amount": None},
        {"turnover": None},
        {"volume_ratio": None},
    ],
)
def test_missing_optional_intraday_data_keeps_an_actionable_state(
    quote_changes: dict[str, object],
) -> None:
    result = evaluate_intraday_timing(
        plan(), technical(), quote(**quote_changes), RiskGate.PASSED
    )

    assert result.timing_score is not None
    assert result.candidate_state is not EntryState.INSUFFICIENT_DATA


def test_missing_quote_returns_insufficient_data() -> None:
    result = evaluate_intraday_timing(plan(), technical(), None, RiskGate.PASSED)

    assert result.timing_score is None
    assert result.candidate_state is EntryState.INSUFFICIENT_DATA


@pytest.mark.parametrize(
    ("plan_changes", "technical_changes", "quote_changes", "expected_state"),
    [
        ({}, {}, {"volume_ratio": 0.0}, EntryState.WAIT_CONFIRMATION),
        ({}, {"trend_score": 54.9}, {}, EntryState.WAIT_CONFIRMATION),
        ({"risk_reward_ratio": 1.49}, {}, {}, EntryState.WAIT_CONFIRMATION),
        ({}, {}, {"price": 9.8, "low": 9.0}, EntryState.WAIT_CONFIRMATION),
    ],
)
def test_ready_requires_each_independent_condition(
    plan_changes: dict[str, object],
    technical_changes: dict[str, object],
    quote_changes: dict[str, object],
    expected_state: EntryState,
) -> None:
    result = evaluate_intraday_timing(
        plan(**plan_changes), technical(**technical_changes), quote(**quote_changes), RiskGate.PASSED
    )

    assert result.candidate_state is expected_state


def test_caution_risk_cannot_return_ready() -> None:
    result = evaluate_intraday_timing(plan(), technical(), quote(), RiskGate.CAUTION)

    assert result.candidate_state is EntryState.WAIT_CONFIRMATION


def test_extreme_turnover_reduces_timing_score_continuously() -> None:
    normal = evaluate_intraday_timing(plan(), technical(), quote(turnover=15.0), RiskGate.PASSED)
    elevated = evaluate_intraday_timing(plan(), technical(), quote(turnover=15.2), RiskGate.PASSED)

    assert normal.timing_score is not None
    assert elevated.timing_score is not None
    assert 0 < normal.timing_score - elevated.timing_score < 2


def test_price_above_entry_zone_waits_for_pullback() -> None:
    result = evaluate_intraday_timing(
        plan(), technical(), quote(price=10.7, high=10.8), RiskGate.PASSED
    )

    assert result.candidate_state is EntryState.WAIT_PULLBACK


@pytest.mark.parametrize(
    ("base_score", "intraday_score", "expected_current", "expected_adjustment"),
    [
        (60.0, 100.0, 68.0, 8.0),
        (70.0, 0.0, 62.0, -8.0),
        (70.0, 74.0, 71.0, 1.0),
        (70.0, None, 70.0, 0.0),
    ],
)
def test_current_opportunity_score_uses_75_25_mix_with_eight_point_cap(
    base_score: float,
    intraday_score: float | None,
    expected_current: float,
    expected_adjustment: float,
) -> None:
    result = combine_opportunity_scores(base_score, intraday_score)

    assert result.current_score == expected_current
    assert result.adjustment == expected_adjustment


def test_intraday_opportunity_uses_35_25_20_20_and_renormalizes() -> None:
    result = score_intraday_opportunity(
        plan(),
        technical(),
        quote(),
        relative_strength_score=80,
        fund_flow_score=70,
    )

    assert result.score is not None
    assert result.coverage_pct == 100
    assert result.weights == {
        "price_location": 35,
        "relative_strength": 25,
        "volume_quality": 20,
        "fund_flow": 20,
    }

    partial = score_intraday_opportunity(
        plan(),
        technical(),
        quote(),
        relative_strength_score=80,
        fund_flow_score=None,
    )
    assert partial.score is not None
    assert partial.coverage_pct == 80


def test_intraday_opportunity_freezes_below_sixty_percent_coverage() -> None:
    result = score_intraday_opportunity(
        plan(),
        technical(),
        quote(volume_ratio=None),
        relative_strength_score=None,
        fund_flow_score=None,
    )

    assert result.score is None
    assert result.coverage_pct == 35
