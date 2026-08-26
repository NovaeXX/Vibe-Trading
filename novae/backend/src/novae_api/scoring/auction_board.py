from dataclasses import dataclass
from datetime import datetime
from math import log10
import re

from novae_api.models.auction import (
    AuctionCandidate,
    AuctionFormalState,
    AuctionScoreBreakdown,
    FinalAuctionSnapshot,
)
from novae_api.models.common import RiskGate
from novae_api.scoring.numeric import clamp as _clamp
from novae_api.scoring.numeric import scale as _scale


@dataclass(frozen=True, slots=True)
class AuctionScoreInput:
    candidate: AuctionCandidate
    final_auction: FinalAuctionSnapshot | None
    advancement_rate: float | None
    break_rate: float | None
    max_streak: int | None
    limit_up_count: int | None
    limit_down_count: int | None
    sector_return_pct: float | None
    market_median_pct: float | None
    sector_main_net_ratio: float | None
    theme_limit_count: int | None
    sector_leader_rank: int | None
    reason_strength: float | None
    yesterday_amount: float | None
    float_shares: float | None
    sector_change_pct: float | None
    hot_rank: int | None
    hot_rank_change: int | None
    recent_main_net_ratio: float | None
    institutional_net: float | None
    popularity_rank: int | None = None
    popularity_heat: float | None = None
    popularity_rank_change: int | None = None
    popularity_tag: str | None = None


def _first_seal_score(value: str) -> float:
    try:
        moment = datetime.strptime(value, "%H:%M:%S").time()
    except ValueError:
        return 0
    if moment <= datetime.strptime("09:35:00", "%H:%M:%S").time():
        return 5
    if moment <= datetime.strptime("10:00:00", "%H:%M:%S").time():
        return 4
    if moment <= datetime.strptime("11:30:00", "%H:%M:%S").time():
        return 3
    if moment <= datetime.strptime("14:00:00", "%H:%M:%S").time():
        return 2
    return 1


def _auction_change_score(value: float) -> float:
    if value <= 0:
        return 0
    if value < 2:
        return 3 + value
    if value <= 5:
        return 8
    if value <= 7:
        return 8 - (value - 5)
    if value < 9.8:
        return max(1, 6 - (value - 7) * 1.5)
    return 0


def _market_score(value: AuctionScoreInput) -> tuple[float | None, str | None]:
    required = (
        value.advancement_rate,
        value.break_rate,
        value.max_streak,
        value.limit_up_count,
        value.limit_down_count,
    )
    if any(item is None for item in required):
        return None, "市场情绪字段不完整"
    balance_total = value.limit_up_count + value.limit_down_count
    balance = value.limit_up_count / balance_total if balance_total else 0
    score = (
        _scale(value.advancement_rate, 10, 50, 6)
        + (1 - _clamp(value.break_rate / 60, 0, 1)) * 6
        + _scale(value.max_streak, 1, 5, 4)
        + balance * 4
    )
    return round(score, 4), None


def _sector_score(value: AuctionScoreInput) -> tuple[float | None, str | None]:
    components: list[tuple[float, float]] = []
    if value.sector_return_pct is not None and value.market_median_pct is not None:
        relative = value.sector_return_pct - value.market_median_pct
        components.append((_scale(relative, 0, 5, 6), 6))
    if value.sector_main_net_ratio is not None:
        components.append((_scale(value.sector_main_net_ratio, -2, 5, 6), 6))
    if value.theme_limit_count is not None:
        components.append((_scale(value.theme_limit_count, 0, 5, 5), 5))
    if value.sector_leader_rank is not None:
        components.append(
            ({1: 3, 2: 2, 3: 1}.get(value.sector_leader_rank, 0), 3)
        )
    if not components:
        return None, "板块强度字段不完整"
    score = sum(points for points, _ in components) * 20 / sum(
        maximum for _, maximum in components
    )
    return round(score, 4), None


def _previous_board_score(value: AuctionScoreInput) -> tuple[float | None, str | None]:
    candidate = value.candidate
    required = (
        candidate.previous_limit_days,
        candidate.first_seal,
        candidate.seal_fund,
        candidate.break_times,
        candidate.float_cap,
        value.reason_strength,
    )
    if any(item is None for item in required) or candidate.float_cap == 0:
        return None, "昨日板型字段不完整"
    seal_ratio = candidate.seal_fund / candidate.float_cap
    score = (
        _scale(candidate.previous_limit_days, 0, 5, 6)
        + _first_seal_score(candidate.first_seal)
        + (1 - _clamp(candidate.break_times / 4, 0, 1)) * 5
        + _scale(seal_ratio, 0, 0.05, 5)
        + _clamp(value.reason_strength, 0, 1) * 4
    )
    return round(score, 4), None


def _final_auction_components(
    value: AuctionScoreInput,
) -> tuple[list[tuple[float, float]], str | None]:
    snapshot = value.final_auction
    if snapshot is None:
        return [], "缺少最终竞价快照"
    if snapshot.previous_close <= 0:
        return [], "最终竞价昨收无效"
    change_pct = (snapshot.price / snapshot.previous_close - 1) * 100
    components = [(_auction_change_score(change_pct), 8.0)]
    if (
        snapshot.amount is not None
        and value.yesterday_amount is not None
        and value.yesterday_amount > 0
    ):
        amount_ratio = snapshot.amount / value.yesterday_amount
        components.append((_scale(amount_ratio, 0, 0.1, 7), 7.0))
    if (
        snapshot.volume is not None
        and value.float_shares is not None
        and value.float_shares > 0
    ):
        volume_ratio = snapshot.volume / value.float_shares
        components.append((_scale(volume_ratio, 0, 0.02, 5), 5.0))
    if value.sector_change_pct is not None:
        components.append(
            (_scale(change_pct - value.sector_change_pct, -1, 3, 5), 5.0)
        )
    return components, None


def _final_auction_score(value: AuctionScoreInput) -> tuple[float | None, str | None]:
    components, error = _final_auction_components(value)
    if error is not None:
        return None, error
    score = sum(points for points, _ in components)
    return round(score, 4), None


def _popularity_score(value: AuctionScoreInput) -> tuple[float | None, str | None]:
    components: list[tuple[float, float]] = []
    if value.popularity_rank is not None:
        components.append((_scale(101 - value.popularity_rank, 1, 100, 2), 2))
    if value.popularity_heat is not None:
        components.append((_scale(log10(value.popularity_heat + 1), 4, 7, 1), 1))
    if value.popularity_rank_change is not None:
        components.append((_scale(value.popularity_rank_change, -20, 20, 0.5), 0.5))
    if value.popularity_tag:
        match = re.search(r"(\d+)天(\d+)板", value.popularity_tag)
        tag_score = 0.75
        if match:
            days, boards = (int(part) for part in match.groups())
            tag_score = _clamp(boards / max(days, 1), 0, 1) * 1.5
        components.append((tag_score, 1.5))
    if value.recent_main_net_ratio is not None:
        components.append((_scale(value.recent_main_net_ratio, -2, 5, 3), 3))
    if value.institutional_net is not None:
        components.append(
            (
                2
                if value.institutional_net > 0
                else 1 if value.institutional_net == 0 else 0,
                2,
            )
        )
    if not components:
        return None, "人气与资金字段不完整"
    score = min(10, sum(points for points, _ in components))
    return round(score, 4), None


def score_auction_candidate(value: AuctionScoreInput) -> AuctionScoreBreakdown:
    dimensions = {
        "market_sentiment": _market_score(value),
        "sector_strength": _sector_score(value),
        "previous_board": _previous_board_score(value),
        "final_auction": _final_auction_score(value),
        "popularity_fund": _popularity_score(value),
    }
    scores = {name: result[0] for name, result in dimensions.items()}
    critical_missing = {
        name: result[1]
        for name, result in dimensions.items()
        if name == "final_auction" and result[0] is None and result[1] is not None
    }
    auxiliary_missing = {
        name: result[1]
        for name, result in dimensions.items()
        if name != "final_auction" and result[0] is None and result[1] is not None
    }
    if value.sector_change_pct is None and scores["final_auction"] is not None:
        auxiliary_missing["final_auction_relative"] = "缺少板块竞价涨幅"
    if value.final_auction is not None:
        if value.final_auction.amount is None:
            auxiliary_missing["final_auction_amount"] = "缺少最终竞价成交额"
        if value.final_auction.volume is None:
            auxiliary_missing["final_auction_volume"] = "缺少最终竞价成交量"
        if (
            value.final_auction.amount is not None
            and (value.yesterday_amount is None or value.yesterday_amount <= 0)
        ):
            auxiliary_missing["final_auction_amount_ratio"] = "缺少昨日成交额，无法计算竞价金额比"
        if (
            value.final_auction.volume is not None
            and (value.float_shares is None or value.float_shares <= 0)
        ):
            auxiliary_missing["final_auction_volume_ratio"] = "缺少流通股本，无法计算竞价量比"

    coverage = sum(
        weight
        for name, weight in (
            ("market_sentiment", 20),
            ("sector_strength", 20),
            ("previous_board", 25),
            ("popularity_fund", 10),
        )
        if scores[name] is not None
    )
    if scores["final_auction"] is not None and value.final_auction is not None:
        final_components, _ = _final_auction_components(value)
        coverage += sum(maximum for _, maximum in final_components)
    missing = {**critical_missing, **auxiliary_missing}
    return AuctionScoreBreakdown(
        **scores,
        total=round(sum(score or 0 for score in scores.values()), 4),
        inputs={
            "candidate": value.candidate.model_dump(mode="json"),
            "final_auction": (
                value.final_auction.model_dump(mode="json")
                if value.final_auction is not None
                else None
            ),
            "advancement_rate": value.advancement_rate,
            "break_rate": value.break_rate,
            "max_streak": value.max_streak,
            "limit_up_count": value.limit_up_count,
            "limit_down_count": value.limit_down_count,
            "sector_return_pct": value.sector_return_pct,
            "market_median_pct": value.market_median_pct,
            "sector_main_net_ratio": value.sector_main_net_ratio,
            "theme_limit_count": value.theme_limit_count,
            "sector_leader_rank": value.sector_leader_rank,
            "reason_strength": value.reason_strength,
            "yesterday_amount": value.yesterday_amount,
            "float_shares": value.float_shares,
            "sector_change_pct": value.sector_change_pct,
            "hot_rank": value.hot_rank,
            "hot_rank_change": value.hot_rank_change,
            "recent_main_net_ratio": value.recent_main_net_ratio,
            "institutional_net": value.institutional_net,
            "popularity_rank": value.popularity_rank,
            "popularity_heat": value.popularity_heat,
            "popularity_rank_change": value.popularity_rank_change,
            "popularity_tag": value.popularity_tag,
        },
        missing_reasons=missing,
        coverage_pct=float(coverage),
        critical_missing_reasons=critical_missing,
        auxiliary_missing_reasons=auxiliary_missing,
    )


def classify_formal_state(
    breakdown: AuctionScoreBreakdown,
    *,
    risk_gate: RiskGate,
    complete: bool,
    tradeable: bool = True,
) -> AuctionFormalState:
    if risk_gate is RiskGate.BLOCKED:
        return AuctionFormalState.BLOCKED
    if not tradeable:
        return AuctionFormalState.UNTRADEABLE
    if (
        not complete
        or breakdown.final_auction is None
        or breakdown.critical_missing_reasons
    ):
        return AuctionFormalState.INCOMPLETE
    if (
        risk_gate is RiskGate.PASSED
        and breakdown.total >= 58
        and breakdown.final_auction is not None
        and breakdown.final_auction >= 17
        and breakdown.market_sentiment is not None
        and breakdown.market_sentiment >= 10
        and breakdown.sector_strength is not None
        and breakdown.sector_strength >= 8
    ):
        return AuctionFormalState.TRIGGERED
    if breakdown.total >= 52 and breakdown.final_auction >= 14:
        return AuctionFormalState.CONFIRM_OPEN
    return AuctionFormalState.WEAK
