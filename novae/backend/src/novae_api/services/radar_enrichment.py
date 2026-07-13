import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Protocol

import exchange_calendars as exchange_calendars

from novae_api.models.market import BoardKind, BoardSnapshot
from novae_api.models.signals import (
    AnnouncementRiskSummary,
    DragonTigerSummary,
    SignalSnapshot,
    UnlockSummary,
)
from novae_api.models.universe import StockMaster
from novae_api.providers.astock.ths import HotReason
from novae_api.providers.astock.cninfo import Announcement
from novae_api.providers.astock.symbols import AStockSymbol, normalize_symbol
from novae_api.providers.base import ProviderError, ProviderResult, SourceUnavailable
from novae_api.services.announcement_content import AnnouncementContent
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
    announcements: tuple[AnnouncementRiskSummary, ...] = ()


@dataclass(frozen=True, slots=True)
class AnnouncementClassification:
    summary: AnnouncementRiskSummary
    major_reduction: bool | None
    regulatory_severe: bool | None
    complete: bool


RISK_TITLE_KEYWORDS = ("减持", "立案", "处罚", "监管", "财务更正", "更正")
SEVERE_REGULATORY_PHRASES = (
    "行政处罚决定书",
    "立案告知书",
    "涉嫌信息披露违法违规",
    "重大违法强制退市",
)
REDUCTION_PATTERNS = (
    re.compile(r"减持[^。；\n]{0,80}?(\d+(?:\.\d+)?)\s*%"),
    re.compile(r"占公司总股本[^。；\n]{0,40}?(\d+(?:\.\d+)?)\s*%"),
    re.compile(r"不超过[^。；\n]{0,40}?(\d+(?:\.\d+)?)\s*%"),
)


def classify_announcement(
    announcement: Announcement,
    *,
    content: AnnouncementContent | None,
) -> AnnouncementClassification:
    title_risk = any(keyword in announcement.title for keyword in RISK_TITLE_KEYWORDS)
    complete = bool(content is not None and content.status == "ready" and content.text)
    major_reduction: bool | None = None
    regulatory_severe: bool | None = None
    blocked = False
    if complete:
        text = content.text or ""
        ratios = [
            float(match.group(1))
            for pattern in REDUCTION_PATTERNS
            for match in pattern.finditer(text)
        ]
        major_reduction = "减持" in (announcement.title + text) and any(
            ratio >= 5 for ratio in ratios
        )
        regulatory_severe = any(
            phrase in text for phrase in SEVERE_REGULATORY_PHRASES
        )
        blocked = major_reduction or regulatory_severe

    parse_status = content.status if content is not None else "metadata"
    risk_level = "blocked" if blocked else "caution" if title_risk else "info"
    return AnnouncementClassification(
        summary=AnnouncementRiskSummary(
            id=announcement.id,
            title=announcement.title,
            published_at=announcement.published_at,
            category=announcement.category,
            url=announcement.url,
            pdf_url=announcement.pdf_url,
            risk_level=risk_level,
            parse_status=parse_status,
        ),
        major_reduction=major_reduction,
        regulatory_severe=regulatory_severe,
        complete=complete,
    )


class SignalSnapshotProvider(Protocol):
    def fetch(
        self,
        symbols: list[AStockSymbol],
    ) -> ProviderResult[dict[str, SignalSnapshot]]: ...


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


class AnnouncementRiskService(Protocol):
    def list_risks(
        self,
        symbols: list[AStockSymbol],
        *,
        start_date: date,
        end_date: date,
    ) -> ProviderResult[dict[str, list[Announcement]]]: ...

    def read(self, announcement_id: str) -> AnnouncementContent: ...


class RiskEnrichmentProvider(Protocol):
    def fetch(
        self,
        securities: Sequence[StockMaster],
        *,
        trade_date: date,
    ) -> ProviderResult[dict[str, RadarEnrichment]]: ...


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
        components = [
            (pct, 0.5),
            (breadth, 0.3),
            (leader, 0.2),
        ]
        available = [
            (value, weight)
            for value, weight in components
            if value is not None
        ]
        total_weight = sum(weight for _, weight in available)
        scores[board.name] = (
            round(
                sum(value * weight for value, weight in available)
                / total_weight,
                1,
            )
            if total_weight
            else None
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


def _sector_key(name: str) -> str:
    normalized = unicodedata.normalize("NFKC", name)
    compact = re.sub(r"\s+", "", normalized)
    return re.sub(r"(?:IV|III|II|I)$", "", compact, flags=re.IGNORECASE)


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
    normalized_sector_scores = {
        _sector_key(name): score for name, score in sector_scores.items()
    }
    flow_scores = fund_flow_scores(signals)
    catalysts = _catalysts(hot_reasons)
    rows: dict[str, RadarEnrichment] = {}
    for key, signal in signals.items():
        catalyst, labels = catalysts.get(key, (None, ()))
        rows[key] = RadarEnrichment(
            sector=signal.industry,
            sector_strength=(
                (
                    sector_scores.get(signal.industry)
                    if signal.industry in sector_scores
                    else normalized_sector_scores.get(_sector_key(signal.industry))
                )
                if signal.industry
                else None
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
        hot_reasons: HotReasonProvider | None,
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
        symbols = [normalize_symbol(security.qualified) for security in securities]
        signal_result = self._signals.fetch(symbols)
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
        if self._hot_reasons is not None:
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
        announcements: RiskEnrichmentProvider | None = None,
        signals: RiskEnrichmentProvider | None = None,
        lookback_sessions: int = 20,
        calendar=None,
    ) -> None:
        if lookback_sessions < 1:
            raise ValueError("lookback_sessions must be positive")
        self._snapshots = snapshots
        self._announcements = announcements
        self._signals = signals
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
        announcement_rows: Mapping[str, RadarEnrichment] = {}
        signal_rows: Mapping[str, RadarEnrichment] = {}
        dragon_available = False
        unlock_available = False
        announcement_available = False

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

        if self._announcements is not None:
            try:
                announcement_result = self._announcements.fetch(
                    securities,
                    trade_date=trade_date,
                )
                announcement_rows = announcement_result.data
                announcement_available = True
                sources.append(announcement_result.source)
                as_of_values.append(announcement_result.as_of)
                warnings.extend(announcement_result.warnings)
            except ProviderError as error:
                warnings.append(f"公告风险数据不可用: {error}")

        if self._signals is not None:
            try:
                signal_result = self._signals.fetch(
                    securities,
                    trade_date=trade_date,
                )
                signal_rows = signal_result.data
                sources.append(signal_result.source)
                as_of_values.append(signal_result.as_of)
                warnings.extend(signal_result.warnings)
            except ProviderError as error:
                warnings.append(f"候选信号数据不可用: {error}")

        if not as_of_values:
            raise SourceUnavailable("eastmoney risk snapshots are unavailable")

        rows: dict[str, RadarEnrichment] = {}
        for security in securities:
            key = security.qualified
            dragon = dragon_rows.get(key)
            unlock = unlock_rows.get(key)
            announcement = announcement_rows.get(key)
            signal = signal_rows.get(key)
            announcement_complete = bool(
                announcement is not None
                and announcement.risk.risk_data_complete
            )
            rows[key] = RadarEnrichment(
                sector=signal.sector if signal is not None else None,
                sector_strength=(
                    signal.sector_strength if signal is not None else None
                ),
                fund_flow=signal.fund_flow if signal is not None else None,
                catalyst=signal.catalyst if signal is not None else None,
                catalyst_labels=(
                    signal.catalyst_labels if signal is not None else ()
                ),
                risk=RiskInputs(
                    major_reduction=(
                        announcement.risk.major_reduction
                        if announcement is not None
                        else False if announcement_available else None
                    ),
                    unlock_ratio=unlock.ratio if unlock else None,
                    regulatory_severe=(
                        announcement.risk.regulatory_severe
                        if announcement is not None
                        else False if announcement_available else None
                    ),
                    dragon_tiger_anomaly=(
                        dragon.anomaly if dragon else False
                    )
                    if dragon_available
                    else None,
                    risk_data_complete=(
                        dragon_available
                        and unlock_available
                        and announcement_available
                        and announcement_complete
                    ),
                ),
                dragon_tiger=dragon,
                unlock=unlock,
                announcements=(
                    announcement.announcements if announcement is not None else ()
                ),
            )

        if not dragon_available:
            warnings.append("龙虎榜风险维度未完整核验")
        if not unlock_available:
            warnings.append("解禁风险维度未完整核验")
        if not announcement_available:
            warnings.append("公告风险维度未完整核验")
        return ProviderResult(
            source="+".join(dict.fromkeys(sources)),
            as_of=max(as_of_values),
            data=rows,
            warnings=tuple(dict.fromkeys(warnings)),
        )


class AStockAnnouncementRiskEnrichmentProvider:
    def __init__(
        self,
        *,
        announcements: AnnouncementRiskService,
        lookback_days: int = 10,
        max_full_text: int = 30,
    ) -> None:
        if lookback_days < 1:
            raise ValueError("lookback_days must be positive")
        if max_full_text < 0:
            raise ValueError("max_full_text cannot be negative")
        self._announcements = announcements
        self._lookback_days = lookback_days
        self._max_full_text = max_full_text

    def fetch(
        self,
        securities: Sequence[StockMaster],
        *,
        trade_date: date,
    ) -> ProviderResult[dict[str, RadarEnrichment]]:
        symbols = [normalize_symbol(security.qualified) for security in securities]
        result = self._announcements.list_risks(
            symbols,
            start_date=trade_date - timedelta(days=self._lookback_days),
            end_date=trade_date,
        )
        remaining_full_text = self._max_full_text
        rows: dict[str, RadarEnrichment] = {}
        for security in securities:
            key = security.qualified
            classifications: list[AnnouncementClassification] = []
            for announcement in result.data.get(key, []):
                content = None
                if remaining_full_text > 0:
                    content = self._announcements.read(announcement.id)
                    remaining_full_text -= 1
                classifications.append(
                    classify_announcement(announcement, content=content)
                )

            complete = all(item.complete for item in classifications)
            major_reduction = (
                True
                if any(item.major_reduction is True for item in classifications)
                else False if complete else None
            )
            regulatory_severe = (
                True
                if any(item.regulatory_severe is True for item in classifications)
                else False if complete else None
            )
            rows[key] = RadarEnrichment(
                risk=RiskInputs(
                    major_reduction=major_reduction,
                    regulatory_severe=regulatory_severe,
                    risk_data_complete=complete,
                ),
                announcements=tuple(item.summary for item in classifications),
            )

        return ProviderResult(
            source=result.source,
            as_of=result.as_of,
            data=rows,
            warnings=result.warnings,
        )


def merge_risk_enrichment(
    base: RadarEnrichment,
    risk: RadarEnrichment | None,
) -> RadarEnrichment:
    if risk is None:
        return base
    return RadarEnrichment(
        sector=risk.sector or base.sector,
        sector_strength=(
            risk.sector_strength
            if risk.sector_strength is not None
            else base.sector_strength
        ),
        fund_flow=risk.fund_flow if risk.fund_flow is not None else base.fund_flow,
        catalyst=risk.catalyst if risk.catalyst is not None else base.catalyst,
        catalyst_labels=tuple(
            dict.fromkeys((*base.catalyst_labels, *risk.catalyst_labels))
        ),
        risk=risk.risk,
        dragon_tiger=risk.dragon_tiger,
        unlock=risk.unlock,
        announcements=risk.announcements,
    )
