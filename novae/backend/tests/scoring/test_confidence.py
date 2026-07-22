from novae_api.scoring.confidence import (
    SignalOutcome,
    confidence_score,
    history_dimension_score,
    summarize_history,
)
from novae_api.scoring.radar import RadarSignals


def aligned_signals(value: float) -> RadarSignals:
    return RadarSignals(
        momentum=value,
        sector_strength=value,
        fund_flow=value,
        trend_structure=value,
        historical_performance=value,
        catalyst=value,
        liquidity=value,
    )


def test_win_rates_are_null_when_signal_samples_are_below_10() -> None:
    outcomes = [SignalOutcome(return_1d=1, return_3d=2, return_5d=3) for _ in range(9)]

    summary = summarize_history(outcomes)

    assert summary.sample_count == 9
    assert summary.win_rate_1d is None
    assert summary.win_rate_3d is None
    assert summary.win_rate_5d is None
    assert summary.reliability == "insufficient"
    assert summary.minimum_required == 30
    assert summary.note == "样本不足"


def test_win_rates_are_provisional_between_10_and_29_samples() -> None:
    outcomes = [SignalOutcome(return_1d=1, return_3d=2, return_5d=3) for _ in range(29)]

    summary = summarize_history(outcomes)

    assert summary.sample_count == 29
    assert summary.win_rate_1d == 100
    assert summary.win_rate_3d == 100
    assert summary.win_rate_5d == 100
    assert summary.reliability == "provisional"
    assert summary.note == "试算样本"
    assert history_dimension_score(summary) is None


def test_win_rates_are_available_at_30_samples() -> None:
    outcomes = [SignalOutcome(return_1d=1, return_3d=-1, return_5d=2) for _ in range(30)]

    summary = summarize_history(outcomes)

    assert summary.win_rate_1d == 100
    assert summary.win_rate_3d == 0
    assert summary.win_rate_5d == 100
    assert summary.reliability == "reliable"
    assert summary.note == "可用"


def test_confidence_does_not_duplicate_composite_score() -> None:
    high_score_evidence = confidence_score(aligned_signals(80), sample_count=60)
    low_score_evidence = confidence_score(aligned_signals(20), sample_count=60)

    assert high_score_evidence == low_score_evidence
    assert high_score_evidence == 100


def test_confidence_falls_when_data_is_missing_or_evidence_conflicts() -> None:
    complete = confidence_score(aligned_signals(80), sample_count=60)
    partial = confidence_score(RadarSignals(momentum=80, liquidity=80), sample_count=0)
    conflicting = confidence_score(
        RadarSignals(
            momentum=80,
            sector_strength=20,
            fund_flow=80,
            trend_structure=20,
            historical_performance=80,
            catalyst=20,
            liquidity=80,
        ),
        sample_count=60,
    )

    assert partial < complete
    assert conflicting < complete

