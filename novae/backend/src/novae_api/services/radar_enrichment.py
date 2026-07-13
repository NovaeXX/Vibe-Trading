import re
from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

import exchange_calendars as exchange_calendars

from novae_api.models.market import BoardKind, BoardSnapshot
from novae_api.models.signals import (
    DragonTigerSummary,
    SignalSnapshot,
    UnlockSummary,
)
from novae_api.models.universe import StockMaster
from novae_api.providers.astock.ths import HotReason
from novae_api.providers.base import ProviderError, ProviderResult, SourceUnavailable
from novae_api.scoring.risk_gate import RiskInputs


@dataclass(frozen=True, slots=True)
class RadarEnrichment:
    sector: str | None = None
    sector_strength: float | None = None
    fund_flow: float | None = None
    catalyst: float | None = None
    catalyst_labels: tuple[str, ...] = ()
    risk: RiskInputs = field(default_factory=RiskInputs)
    dragon_tiger: DragonTigerSummary | None = None
    unlock: UnlockSummary | None = None


class SignalSnapshotProvider(Protocol):
    def fetch(self) -> ProviderResult[dict[str, SignalSnapshot]]: ...


class BoardProvider(Protocol):
    def fetch_boards(
        self,
        kind: BoardKind,
        *,
        limit: int,
    ) -> ProviderResult[list[BoardSnapshot]]: ...


class HotReasonProvider(Protocol):
    def fetch_hot_reasons(
        self,
        trading_date: date,
    ) -> ProviderResult[list[HotReason]]: ...


class RiskSnapshotProvider(Protocol):
    def fetch_dragon_tiger(
        self,
        start_date: date,
        end_date: date,
    ) -> ProviderResult[dict[str, DragonTigerSummary]]: ...

    def fetch_unlocks(
        self,
        trade_date: date,
    ) -> ProviderResult[dict[str, UnlockSummary]]: ...


def percentile_scores(
    values: Mapping[str, float | None],
) -> dict[str, float | None]:
    ordered = sorted(value for value in values.values() if value is not None)
    if not ordered:
        return {key: None for key in values}
    if len(ordered) == 1:
        return {key: 50.0 if value is not None else None for key, value in values.items()}

    denominator = len(ordered) - 1
    scores: dict[str, float | None] = {}
    for key, value in values.items():
        if value is None:
            scores[key] = None
            continue
        low = bisect_left(ordered, value)
        high = bisect_right(ordered, value) - 1
        average_rank = (low + high) / 2
        scores[key] = round(average_rank / denominator * 100, 1)
    return scores


def sector_strength_scores(
    boards: Sequence[BoardSnapshot],
) -> dict[str, float | None]:
    pct_scores = percentile_scores({board.name: board.pct for board in boards})
    leader_scores = percentile_scores(
        {board.name: board.leader_pct for board in boards}
    )
    scores: dict[str, float | None] = {}
    for board in boards:
        total = (board.up_count or 0) + (board.down_count or 0)
        breadth = (
            round((board.up_count or 0) / total * 100, 1)
            if board.up_count is not None
            and board.down_count is not None
            and total > 0
            else None
        )
        pct = pct_scores[board.name]
        leader = leader_scores[board.name]
        scores[board.name] = (
            None
            if pct is None or breadth is None or leader is None
            else round(pct * 0.5 + breadth * 0.3 + leader * 0.2, 1)
        )
    return scores


def fund_flow_scores(
    rows: Mapping[str, SignalSnapshot],
) -> dict[str, float | None]:
    amount_scores = percentile_scores(
        {key: row.main_net_inflow for key, row in rows.items()}
    )
    ratio_scores = percentile_scores(
        {key: row.main_net_ratio for key, row in rows.items()}
    )
    return {
        key: (
            None
            if amount_scores[key] is None or ratio_scores[key] is None
            else round(amount_scores[key] * 0.6 + ratio_scores[key] * 0.4, 1)
        )
        for key in rows
    }


def _catalysts(
    hot_reasons: Sequence[HotReason],
) -> dict[str, tuple[float, tuple[str, ...]]]:
    rows: dict[str, tuple[float, tuple[str, ...]]] = {}
    for hot in hot_reasons:
        labels = tuple(
            dict.fromkeys(
                part.strip()
                for part in re.split(r"[+、,/|]", hot.reason or "")
                if part.strip()
            )
        )
        if not labels:
            continue
        rows[f"{hot.code}.{hot.exchange}"] = (
            min(85.0, 65.0 + max(0, len(labels) - 1) * 5.0),
            labels[:4],
        )
    return rows


def build_signal_enrichment(
    signals: Mapping[str, SignalSnapshot],
    boards: Sequence[BoardSnapshot],
    hot_reasons: Sequence[HotReason] = (),
) -> dict[str, RadarEnrichment]:
    sector_scores = sector_strength_scores(boards)
    flow_scores = fund_flow_scores(signals)
    catalysts = _catalysts(hot_reasons)
    rows: dict[str, RadarEnrichment] = {}
    for key, signal in signals.items():
        catalyst, labels = catalysts.get(key, (None, ()))
        rows[key] = RadarEnrichment(
            sector=signal.industry,
            sector_strength=(
                sector_scores.get(signal.industry) if signal.industry else None
            ),
            fund_flow=flow_scores[key],
            catalyst=catalyst,
            catalyst_labels=labels,
            risk=RiskInputs(risk_data_complete=False),
        )
    return rows


class AStockRadarEnrichmentProvider:
    def __init__(
        self,
        *,
        signals: SignalSnapshotProvider,
        market: BoardProvider,
        hot_reasons: HotReasonProvider,
    ) -> None:
        self._signals = signals
        self._market = market
        self._hot_reasons = hot_reasons

    def fetch(
        self,
        securities: Sequence[StockMaster],
        *,
        trade_date: date,
    ) -> ProviderResult[dict[str, RadarEnrichment]]:
        signal_result = self._signals.fetch()
        requested = {security.qualified for security in securities}
        signals = {
            key: row for key, row in signal_result.data.items() if key in requested
        }
        sources = [signal_result.source]
        as_of_values = [signal_result.as_of]
        warnings = list(signal_result.warnings)

        boards: list[BoardSnapshot] = []
        try:
            board_result = self._market.fetch_boards(BoardKind.INDUSTRY, limit=100)
            boards = board_result.data
            sources.append(board_result.source)
            as_of_values.append(board_result.as_of)
            warnings.extend(board_result.warnings)
        except ProviderError as error:
            warnings.append(f"板块数据不可用: {error}")

        hot_reasons: list[HotReason] = []
        try:
            hot_result = self._hot_reasons.fetch_hot_reasons(trade_date)
            hot_reasons = hot_result.data
            sources.append(hot_result.source)
            as_of_values.append(hot_result.as_of)
            warnings.extend(hot_result.warnings)
        except ProviderError as error:
            warnings.append(f"题材数据不可用: {error}")

        return ProviderResult(
            source="+".join(dict.fromkeys(sources)),
            as_of=max(as_of_values),
            data=build_signal_enrichment(signals, boards, hot_reasons),
            warnings=tuple(dict.fromkeys(warnings)),
        )


class AStockRadarRiskEnrichmentProvider:
    def __init__(
        self,
        *,
        snapshots: RiskSnapshotProvider,
        lookback_sessions: int = 20,
        calendar=None,
    ) -> None:
        if lookback_sessions < 1:
            raise ValueError("lookback_sessions must be positive")
        self._snapshots = snapshots
        self._lookback_sessions = lookback_sessions
        self._calendar = calendar or exchange_calendars.get_calendar("XSHG")

    def fetch(
        self,
        securities: Sequence[StockMaster],
        *,
        trade_date: date,
    ) -> ProviderResult[dict[str, RadarEnrichment]]:
        end_session = self._calendar.date_to_session(
            trade_date.isoformat(),
            direction="previous",
        )
        sessions = self._calendar.sessions_window(
            end_session,
            -self._lookback_sessions,
        )
        start_date = sessions[0].date()
        warnings: list[str] = []
        sources: list[str] = []
        as_of_values = []
        dragon_rows: dict[str, DragonTigerSummary] = {}
        unlock_rows: dict[str, UnlockSummary] = {}
        dragon_available = False
        unlock_available = False

        try:
            dragon_result = self._snapshots.fetch_dragon_tiger(
                start_date,
                trade_date,
            )
            dragon_rows = dragon_result.data
            dragon_available = True
            sources.append(dragon_result.source)
            as_of_values.append(dragon_result.as_of)
            warnings.extend(dragon_result.warnings)
        except ProviderError as error:
            warnings.append(f"龙虎榜数据不可用: {error}")

        try:
            unlock_result = self._snapshots.fetch_unlocks(trade_date)
            unlock_rows = unlock_result.data
            unlock_available = True
            sources.append(unlock_result.source)
            as_of_values.append(unlock_result.as_of)
            warnings.extend(unlock_result.warnings)
        except ProviderError as error:
            warnings.append(f"解禁数据不可用: {error}")

        if not as_of_values:
            raise SourceUnavailable("eastmoney risk snapshots are unavailable")

        rows: dict[str, RadarEnrichment] = {}
        for security in securities:
            key = security.qualified
            dragon = dragon_rows.get(key)
            unlock = unlock_rows.get(key)
            rows[key] = RadarEnrichment(
                risk=RiskInputs(
                    unlock_ratio=unlock.ratio if unlock else None,
                    dragon_tiger_anomaly=(
                        dragon.anomaly if dragon else False
                    )
                    if dragon_available
                    else None,
                    risk_data_complete=False,
                ),
                dragon_tiger=dragon,
                unlock=unlock,
            )

        if not dragon_available:
            warnings.append("龙虎榜风险维度未完整核验")
        if not unlock_available:
            warnings.append("解禁风险维度未完整核验")
        return ProviderResult(
            source="+".join(dict.fromkeys(sources)),
            as_of=max(as_of_values),
            data=rows,
            warnings=tuple(dict.fromkeys(warnings)),
        )


def merge_risk_enrichment(
    base: RadarEnrichment,
    risk: RadarEnrichment | None,
) -> RadarEnrichment:
    if risk is None:
        return base
    return RadarEnrichment(
        sector=base.sector,
        sector_strength=base.sector_strength,
        fund_flow=base.fund_flow,
        catalyst=base.catalyst,
        catalyst_labels=base.catalyst_labels,
        risk=risk.risk,
        dragon_tiger=risk.dragon_tiger,
        unlock=risk.unlock,
    )
