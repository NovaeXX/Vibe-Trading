from datetime import date, datetime, timezone

from novae_api.models.quant_strategy import QuantCandidate, StrategyAccountKind
from novae_api.scoring.quant_strategy import (
    RsiSignalInputs,
    rank_candidates,
    score_rsi,
)


def test_rsi_score_requires_strong_base_before_wencai_bonus() -> None:
    weak = score_rsi(RsiSignalInputs(
        rsi_recovery=0.5,
        trend=0.6,
        liquidity=0.5,
        sector=0.5,
        wencai_bonus=10,
    ))
    strong = score_rsi(RsiSignalInputs(
        rsi_recovery=1,
        trend=1,
        liquidity=1,
        sector=0,
        wencai_bonus=10,
    ))

    assert weak.eligible is False
    assert weak.components["wencai"] == 10
    assert strong.base == 80
    assert strong.total == 90
    assert strong.eligible is True


def test_wencai_and_composite_plugin_bonuses_are_point_values() -> None:
    from novae_api.scoring.quant_strategy import (
        Composite69Inputs,
        score_composite_69,
    )

    rsi = score_rsi(RsiSignalInputs(
        rsi_recovery=1,
        trend=1,
        liquidity=1,
        sector=0,
        wencai_bonus=5,
    ))
    composite = score_composite_69(Composite69Inputs(
        atr_structure=1,
        rsi=1,
        trend=1,
        fibonacci_proximity=1,
        liquidity=1,
        auction_bonus=4,
        sector_bonus=3,
        wencai_bonus=5,
    ))

    assert rsi.components["wencai"] == 5
    assert composite.components["plugin_enhancement"] == 10


def test_equal_scores_sort_by_amount_then_full_code() -> None:
    def row(code: str, amount: float) -> QuantCandidate:
        return QuantCandidate(
            id=f"candidate-{code}",
            account=StrategyAccountKind.RSI,
            signal_date=date(2026, 8, 25),
            full_code=code,
            name=code,
            score=80,
            amount=amount,
            signal_atr=0.5,
            reasons=["test"],
            input_snapshot_id="run-1",
            created_at=datetime(2026, 8, 25, 8, tzinfo=timezone.utc),
        )

    rows = rank_candidates([
        row("000002.SZ", 200_000_000),
        row("600000.SH", 300_000_000),
        row("000001.SZ", 200_000_000),
    ])

    assert [item.full_code for item in rows] == [
        "600000.SH", "000001.SZ", "000002.SZ"
    ]
