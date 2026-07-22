from dataclasses import dataclass

from novae_api.models.market import KlineBar
from novae_api.models.radar import HistoricalPerformance, HistoricalReliability
from novae_api.scoring.radar import RADAR_WEIGHTS, RadarSignals, clamp


@dataclass(frozen=True, slots=True)
class SignalOutcome:
    return_1d: float | None
    return_3d: float | None
    return_5d: float | None


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _win_rate(values: list[float]) -> float | None:
    return sum(value > 0 for value in values) / len(values) * 100 if values else None


def summarize_history(
    outcomes: list[SignalOutcome],
    *,
    minimum_samples: int = 30,
) -> HistoricalPerformance:
    one_day = [value.return_1d for value in outcomes if value.return_1d is not None]
    three_day = [value.return_3d for value in outcomes if value.return_3d is not None]
    five_day = [value.return_5d for value in outcomes if value.return_5d is not None]
    sample_count = min(len(one_day), len(three_day), len(five_day))
    displayable = sample_count >= min(10, minimum_samples)
    if sample_count >= minimum_samples:
        reliability = HistoricalReliability.RELIABLE
        note = "可用"
    elif displayable:
        reliability = HistoricalReliability.PROVISIONAL
        note = "试算样本"
    else:
        reliability = HistoricalReliability.INSUFFICIENT
        note = "样本不足"
    return HistoricalPerformance(
        sample_count=sample_count,
        reliability=reliability,
        minimum_required=minimum_samples,
        win_rate_1d=round(_win_rate(one_day), 1) if displayable else None,
        win_rate_3d=round(_win_rate(three_day), 1) if displayable else None,
        win_rate_5d=round(_win_rate(five_day), 1) if displayable else None,
        avg_return_1d=round(_mean(one_day), 3) if displayable else None,
        avg_return_3d=round(_mean(three_day), 3) if displayable else None,
        avg_return_5d=round(_mean(five_day), 3) if displayable else None,
        note=note,
    )

def _evidence_consistency(signals: RadarSignals) -> float:
    values = [value for value in signals.as_dict().values() if value is not None]
    if not values:
        return 0
    if len(values) == 1:
        return 50
    buckets = {"positive": 0, "neutral": 0, "negative": 0}
    for value in values:
        if value >= 55:
            buckets["positive"] += 1
        elif value <= 45:
            buckets["negative"] += 1
        else:
            buckets["neutral"] += 1
    return max(buckets.values()) / len(values) * 100


def confidence_score(signals: RadarSignals, *, sample_count: int) -> float:
    values = signals.as_dict()
    completeness = sum(
        weight
        for dimension, weight in RADAR_WEIGHTS.items()
        if values[dimension.value] is not None
    )
    sample_score = min(100, max(0, sample_count) / 60 * 100)
    consistency = _evidence_consistency(signals)
    return round(completeness * 0.6 + sample_score * 0.2 + consistency * 0.2, 1)


def detect_signal_outcomes(bars: list[KlineBar]) -> list[SignalOutcome]:
    ordered = sorted(bars, key=lambda bar: bar.timestamp)
    outcomes: list[SignalOutcome] = []
    if len(ordered) < 26:
        return outcomes
    closes = [bar.close for bar in ordered]
    for index in detect_signal_indices(ordered):
        outcomes.append(
            SignalOutcome(
                return_1d=(closes[index + 1] / closes[index] - 1) * 100,
                return_3d=(closes[index + 3] / closes[index] - 1) * 100,
                return_5d=(closes[index + 5] / closes[index] - 1) * 100,
            )
        )
    return outcomes


def detect_signal_indices(bars: list[KlineBar]) -> list[int]:
    """Return legacy signal positions using data available at each position."""
    ordered = sorted(bars, key=lambda bar: bar.timestamp)
    if len(ordered) < 26:
        return []
    closes = [bar.close for bar in ordered]
    indices: list[int] = []
    for index in range(20, len(ordered) - 5):
        ma5 = sum(closes[index - 4 : index + 1]) / 5
        ma10 = sum(closes[index - 9 : index + 1]) / 10
        ma20 = sum(closes[index - 19 : index + 1]) / 20
        previous_close = closes[index - 1]
        day_return = (closes[index] / previous_close - 1) * 100
        prior_volumes = [bar.volume for bar in ordered[index - 5 : index]]
        average_volume = sum(prior_volumes) / 5
        is_signal = (
            ma5 > ma10 > ma20
            and closes[index] >= ma5
            and 0 < day_return < 8
            and ordered[index].volume >= average_volume * 1.03
        )
        if not is_signal:
            continue
        indices.append(index)
    return indices


def history_dimension_score(history: HistoricalPerformance) -> float | None:
    if history.reliability != HistoricalReliability.RELIABLE:
        return None
    if history.win_rate_5d is None or history.avg_return_5d is None:
        return None
    score = 50 + (history.win_rate_5d - 50) * 0.6 + history.avg_return_5d * 5
    if history.win_rate_1d is not None:
        score += (history.win_rate_1d - 50) * 0.1
    if history.win_rate_3d is not None:
        score += (history.win_rate_3d - 50) * 0.1
    return round(clamp(score), 2)
