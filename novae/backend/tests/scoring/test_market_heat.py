import pytest

from novae_api.scoring.market_heat import (
    MARKET_HEAT_WEIGHTS,
    MarketHeatInputs,
    MarketHeatState,
    score_market_heat,
)


def test_market_heat_uses_confirmed_four_component_weights() -> None:
    result = score_market_heat(
        MarketHeatInputs(
            up_count=3200,
            down_count=1600,
            median_pct=1.2,
            limit_up_count=68,
            limit_down_count=7,
            broken_limit_count=12,
            turnover_amount=1_150_000_000_000,
            average_turnover_20d=950_000_000_000,
            quote_coverage_pct=96,
        )
    )

    assert MARKET_HEAT_WEIGHTS == {
        "breadth": 35,
        "median_return": 25,
        "limit_strength": 20,
        "turnover_relative": 20,
    }
    assert result.score is not None
    assert result.coverage_pct == 100
    assert result.state in {MarketHeatState.ACTIVE, MarketHeatState.HOT}
    assert result.degraded is False


def test_market_heat_renormalizes_available_dimensions() -> None:
    complete = score_market_heat(
        MarketHeatInputs(
            up_count=3000,
            down_count=2000,
            median_pct=0.5,
            limit_up_count=50,
            limit_down_count=10,
            broken_limit_count=10,
            turnover_amount=None,
            average_turnover_20d=None,
            quote_coverage_pct=90,
        )
    )

    expected = sum(complete.contributions.values()) / 80 * 100
    assert complete.score == pytest.approx(round(expected, 2))
    assert complete.coverage_pct == 80
    assert complete.degraded is False


def test_market_heat_is_unavailable_below_seventy_percent_quote_coverage() -> None:
    result = score_market_heat(
        MarketHeatInputs(
            up_count=2000,
            down_count=2500,
            median_pct=-0.4,
            limit_up_count=25,
            limit_down_count=18,
            broken_limit_count=20,
            turnover_amount=800_000_000_000,
            average_turnover_20d=900_000_000_000,
            quote_coverage_pct=69.9,
        )
    )

    assert result.score is None
    assert result.state is MarketHeatState.UNAVAILABLE
    assert result.degraded is True
    assert result.reason == "全市场有效报价覆盖不足 70%"
