from dataclasses import dataclass
import math

from novae_api.models.market import KlineBar
from novae_api.models.quant_strategy import QuantCandidate


def _unit(value: float) -> float:
    return min(1.0, max(0.0, float(value)))


def _points(value: float, maximum: float) -> float:
    return round(_unit(value) * maximum, 4)


def _bonus(value: float) -> float:
    return min(10.0, max(0.0, float(value))) if math.isfinite(value) else 0.0


@dataclass(frozen=True, slots=True)
class RsiSignalInputs:
    rsi_recovery: float
    trend: float
    liquidity: float
    sector: float
    wencai_bonus: float = 0


@dataclass(frozen=True, slots=True)
class MarketStabilizationInputs:
    market_regime: float
    individual_trend: float
    liquidity: float
    sector: float
    wencai_bonus: float = 0


@dataclass(frozen=True, slots=True)
class Composite69Inputs:
    atr_structure: float
    rsi: float
    trend: float
    fibonacci_proximity: float
    liquidity: float
    auction_bonus: float = 0
    sector_bonus: float = 0
    wencai_bonus: float = 0


@dataclass(frozen=True, slots=True)
class QuantScore:
    eligible: bool
    total: float
    base: float
    components: dict[str, float]
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DerivedSignalFactors:
    atr: float
    rsi_recovery: float
    rsi_position: float
    trend: float
    atr_structure: float
    fibonacci_proximity: float


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _rsi14(closes: list[float]) -> float | None:
    if len(closes) < 15:
        return None
    changes = [right - left for left, right in zip(closes[-15:-1], closes[-14:])]
    gains = sum(max(change, 0) for change in changes) / 14
    losses = sum(max(-change, 0) for change in changes) / 14
    if losses == 0:
        return 100.0
    return 100 - 100 / (1 + gains / losses)


def _rsi_position(rsi: float) -> float:
    if 40 <= rsi <= 65:
        return 1.0
    return _unit(1 - min(abs(rsi - 52.5), 52.5) / 52.5)


def derive_signal_factors(bars: list[KlineBar]) -> DerivedSignalFactors | None:
    ordered = sorted(bars, key=lambda bar: bar.timestamp)
    if len(ordered) < 20:
        return None
    closes = [bar.close for bar in ordered]
    ranges = [
        max(
            current.high - current.low,
            abs(current.high - previous.close),
            abs(current.low - previous.close),
        )
        for previous, current in zip(ordered[-15:-1], ordered[-14:])
    ]
    atr = _mean(ranges)
    rsi = _rsi14(closes)
    if atr <= 0 or rsi is None or not math.isfinite(atr + rsi):
        return None
    previous_rsi = _rsi14(closes[:-1]) if len(closes) >= 16 else rsi
    previous_rsi = rsi if previous_rsi is None else previous_rsi
    recovery = round(
        _rsi_position(rsi) * 0.65
        + _unit((rsi - previous_rsi + 2) / 12) * 0.35,
        6,
    )
    ma20 = _mean(closes[-20:])
    ma60 = _mean(closes[-60:]) if len(closes) >= 60 else _mean(closes)
    slope = ma20 / _mean(closes[-20:-10]) - 1
    trend = _unit(
        (0.4 if closes[-1] >= ma20 else 0)
        + (0.35 if ma20 >= ma60 else 0)
        + 0.25 * _unit((slope + 0.01) / 0.04)
    )
    atr_percent = atr / closes[-1] * 100
    if 1.5 <= atr_percent <= 5:
        atr_structure = 1.0
    elif atr_percent < 1.5:
        atr_structure = _unit(1 - (1.5 - atr_percent) / 1.5)
    else:
        atr_structure = _unit(1 - (atr_percent - 5) / 5)
    recent = ordered[-60:]
    low = min(bar.low for bar in recent)
    high = max(bar.high for bar in recent)
    span = high - low
    if span <= 0:
        fibonacci = 0.0
    else:
        targets = (
            high - span * 0.382,
            high - span * 0.5,
            high - span * 0.618,
        )
        distance = min(abs(closes[-1] - target) for target in targets) / span
        fibonacci = _unit(1 - distance / 0.236)
    return DerivedSignalFactors(
        atr=atr,
        rsi_recovery=recovery,
        rsi_position=_rsi_position(rsi),
        trend=trend,
        atr_structure=atr_structure,
        fibonacci_proximity=fibonacci,
    )


_LABELS = {
    "rsi_recovery": "RSI 弱势恢复",
    "rsi": "RSI 位置",
    "trend": "趋势结构",
    "individual_trend": "个股趋势",
    "market_regime": "市场稳定度",
    "liquidity": "流动性",
    "sector": "板块强度",
    "atr_structure": "ATR 波动结构",
    "fibonacci_proximity": "斐波那契位置",
    "wencai": "问财增强",
    "plugin_enhancement": "插件增强",
}


def _score(components: dict[str, float], enhancement_key: str) -> QuantScore:
    base = round(sum(
        value for key, value in components.items() if key != enhancement_key
    ), 4)
    total = round(sum(components.values()), 2)
    reasons = tuple(
        f"{_LABELS[key]} +{round(value, 2)}"
        for key, value in components.items()
        if value > 0
    )
    return QuantScore(
        eligible=base >= 60 and total >= 70,
        total=total,
        base=base,
        components=components,
        reasons=reasons,
    )


def score_rsi(inputs: RsiSignalInputs) -> QuantScore:
    return _score({
        "rsi_recovery": _points(inputs.rsi_recovery, 35),
        "trend": _points(inputs.trend, 25),
        "liquidity": _points(inputs.liquidity, 20),
        "sector": _points(inputs.sector, 10),
        "wencai": _bonus(inputs.wencai_bonus),
    }, "wencai")


def score_market_stabilization(
    inputs: MarketStabilizationInputs,
) -> QuantScore:
    return _score({
        "market_regime": _points(inputs.market_regime, 35),
        "individual_trend": _points(inputs.individual_trend, 25),
        "liquidity": _points(inputs.liquidity, 20),
        "sector": _points(inputs.sector, 10),
        "wencai": _bonus(inputs.wencai_bonus),
    }, "wencai")


def score_composite_69(inputs: Composite69Inputs) -> QuantScore:
    plugin_enhancement = _bonus(
        inputs.auction_bonus + inputs.sector_bonus + inputs.wencai_bonus
    )
    return _score({
        "atr_structure": _points(inputs.atr_structure, 25),
        "rsi": _points(inputs.rsi, 20),
        "trend": _points(inputs.trend, 20),
        "fibonacci_proximity": _points(inputs.fibonacci_proximity, 15),
        "liquidity": _points(inputs.liquidity, 10),
        "plugin_enhancement": plugin_enhancement,
    }, "plugin_enhancement")


def rank_candidates(candidates: list[QuantCandidate]) -> list[QuantCandidate]:
    return sorted(
        candidates,
        key=lambda row: (-row.score, -row.amount, row.full_code, row.account.value),
    )
