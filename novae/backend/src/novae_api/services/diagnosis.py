from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from threading import RLock
from typing import Protocol

from novae_api.models.common import MarketPhase
from novae_api.models.diagnosis import (
    DiagnosisDimension,
    DiagnosisDimensionCode,
    StockDiagnosis,
)
from novae_api.models.fundamentals import FundamentalProfile
from novae_api.models.market import KlineBar, Quote
from novae_api.models.radar import EntryPlan, EntryState, TechnicalSnapshot, TrendState
from novae_api.models.signals import DragonTigerSummary, SignalSnapshot, UnlockSummary
from novae_api.providers.astock.cninfo import Announcement
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import ProviderError
from novae_api.providers.news.base import NewsItem
from novae_api.scoring.risk_gate import RiskInputs, assess_risk
from novae_api.scoring.technical_strategy import (
    build_atr_trade_plan,
    score_technical_strategy,
)
from novae_api.services.technical_indicators import TechnicalIndicatorService
from novae_api.services.trading_calendar import ChinaTradingCalendar


DIMENSION_WEIGHTS = {
    DiagnosisDimensionCode.TECHNICAL: 0.30,
    DiagnosisDimensionCode.NEWS: 0.15,
    DiagnosisDimensionCode.FUND_FLOW: 0.20,
    DiagnosisDimensionCode.FINANCIAL: 0.20,
    DiagnosisDimensionCode.VALUATION: 0.15,
}
POSITIVE_NEWS = ("预增", "中标", "回购", "增持", "增长", "突破", "获批", "签约")
NEGATIVE_NEWS = ("预亏", "减持", "立案", "处罚", "诉讼", "下滑", "终止", "风险")
TREND_LABELS = {
    TrendState.BULL: "多头",
    TrendState.BEAR: "空头",
    TrendState.RANGE: "震荡",
}


@dataclass(slots=True)
class DiagnosisInputs:
    symbol: AStockSymbol
    name: str
    quote: Quote | None = None
    bars: list[KlineBar] = field(default_factory=list)
    completed_through: date | None = None
    fundamentals: FundamentalProfile | None = None
    signal: SignalSnapshot | None = None
    dragon_tiger: DragonTigerSummary | None = None
    unlock: UnlockSummary | None = None
    announcements: tuple[Announcement, ...] = ()
    announcement_texts: tuple[str, ...] = ()
    news: tuple[NewsItem, ...] = ()
    available: dict[str, bool] = field(default_factory=dict)
    as_of: dict[str, datetime] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)


class DiagnosisSource(Protocol):
    def load(self, symbol: AStockSymbol) -> DiagnosisInputs: ...


def _bounded(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 2)


def _metric_score(value: float | None, bands: tuple[tuple[float, float], ...]) -> float | None:
    if value is None:
        return None
    for threshold, score in bands:
        if value >= threshold:
            return score
    return bands[-1][1]


def _dimension(
    code: DiagnosisDimensionCode,
    name: str,
    *,
    score: float | None,
    conclusion: str,
    evidence: list[str],
    completeness: float,
    inputs: DiagnosisInputs,
    source_keys: tuple[str, ...],
    unavailable_reason: str | None = None,
) -> DiagnosisDimension:
    times = [inputs.as_of[key] for key in source_keys if key in inputs.as_of]
    return DiagnosisDimension(
        code=code,
        name=name,
        score=_bounded(score) if score is not None else None,
        conclusion=conclusion,
        evidence=evidence[:3],
        as_of=max(times) if times else None,
        completeness_pct=round(completeness, 1),
        sources=list(
            dict.fromkeys(
                inputs.sources[key]
                for key in source_keys
                if key in inputs.sources
            )
        ),
        unavailable_reason=unavailable_reason,
    )


class DiagnosisService:
    def __init__(
        self,
        *,
        source: DiagnosisSource,
        indicators: TechnicalIndicatorService | None = None,
        ttl_seconds: int = 300,
        now=None,
    ) -> None:
        self._source = source
        self._indicators = indicators or TechnicalIndicatorService()
        self._ttl = timedelta(seconds=ttl_seconds)
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._cache: dict[str, tuple[datetime, StockDiagnosis]] = {}
        self._lock = RLock()

    def diagnose(self, code: str, *, force_refresh: bool = False) -> StockDiagnosis:
        symbol = self._normalize(code)
        with self._lock:
            cached = self._cache.get(symbol.qualified)
            if (
                not force_refresh
                and cached is not None
                and self._now() - cached[0] <= self._ttl
            ):
                return cached[1].model_copy(update={"cached": True})

        inputs = self._source.load(symbol)
        result = self._build(inputs)
        with self._lock:
            self._cache[symbol.qualified] = (self._now(), result)
        return result

    @staticmethod
    def _normalize(code: str) -> AStockSymbol:
        from novae_api.providers.astock.symbols import (
            Exchange,
            InstrumentKind,
            normalize_symbol,
        )

        symbol = normalize_symbol(code)
        if (
            symbol.exchange not in {Exchange.SHANGHAI, Exchange.SHENZHEN}
            or symbol.kind is not InstrumentKind.EQUITY
        ):
            raise ValueError("当前诊股仅支持沪深 A 股")
        return symbol

    def _build(self, inputs: DiagnosisInputs) -> StockDiagnosis:
        technical = self._technical(inputs)
        risk = assess_risk(
            RiskInputs(
                major_reduction=(
                    any("减持" in item.title for item in inputs.announcements)
                    if inputs.available.get("announcements")
                    else None
                ),
                unlock_ratio=inputs.unlock.ratio if inputs.unlock else None,
                regulatory_severe=(
                    any(
                        keyword in item.title
                        for item in inputs.announcements
                        for keyword in ("立案", "处罚")
                    )
                    if inputs.available.get("announcements")
                    else None
                ),
                dragon_tiger_anomaly=(
                    inputs.dragon_tiger.anomaly
                    if inputs.dragon_tiger is not None
                    else None
                ),
                extreme_volatility=bool(
                    inputs.quote
                    and inputs.quote.pct is not None
                    and abs(inputs.quote.pct) >= 15
                ),
                at_limit_up=bool(
                    inputs.quote
                    and inputs.quote.price is not None
                    and inputs.quote.limit_up is not None
                    and inputs.quote.price >= inputs.quote.limit_up
                ),
                risk_data_complete=all(
                    inputs.available.get(key, False)
                    for key in ("dragon_tiger", "unlock", "announcements")
                ),
            )
        )
        entry_plan = (
            build_atr_trade_plan(technical, inputs.bars, inputs.quote, risk)
            if inputs.quote is not None
            else EntryPlan(
                state=EntryState.NOT_PARTICIPATING,
                trigger="等待下一次有效行情确认",
                rationale="实时价格不可用，暂不生成交易计划。",
                missing_conditions=["实时价格"],
            )
        )
        dimensions = [
            self._technical_dimension(inputs, technical),
            self._news_dimension(inputs),
            self._fund_flow_dimension(inputs),
            self._financial_dimension(inputs),
            self._valuation_dimension(inputs),
        ]
        available_scores = [
            (dimension.score, DIMENSION_WEIGHTS[dimension.code])
            for dimension in dimensions
            if dimension.score is not None
        ]
        weight = sum(item[1] for item in available_scores)
        overall = (
            round(sum(score * item_weight for score, item_weight in available_scores) / weight, 2)
            if weight
            else None
        )
        conclusion = self._conclusion(overall, entry_plan)
        timestamps = list(inputs.as_of.values())
        now = self._now()
        return StockDiagnosis(
            code=inputs.symbol.code,
            exchange=inputs.symbol.exchange.value,
            name=inputs.name or inputs.symbol.code,
            current_price=inputs.quote.price if inputs.quote else None,
            generated_at=now,
            data_as_of=max(timestamps) if timestamps else now,
            overall_score=overall,
            conclusion=conclusion,
            dimensions=dimensions,
            technical=technical,
            entry_plan=entry_plan,
            warnings=list(dict.fromkeys(inputs.warnings)),
        )

    def _technical(self, inputs: DiagnosisInputs) -> TechnicalSnapshot | None:
        if (
            len(inputs.bars) < 60
            or inputs.completed_through is None
            or not inputs.available.get("history", False)
        ):
            return None
        try:
            return self._indicators.calculate(
                inputs.symbol.qualified,
                inputs.bars,
                completed_through=inputs.completed_through,
            )
        except (ValueError, IndexError, KeyError):
            return None

    def _technical_dimension(
        self,
        inputs: DiagnosisInputs,
        technical: TechnicalSnapshot | None,
    ) -> DiagnosisDimension:
        if technical is None or inputs.quote is None or inputs.quote.price is None:
            return _dimension(
                DiagnosisDimensionCode.TECHNICAL,
                "技术面",
                score=None,
                conclusion="日 K 或实时价格不足，技术判断暂不可用。",
                evidence=[],
                completeness=0,
                inputs=inputs,
                source_keys=("history", "quote"),
                unavailable_reason="至少需要 60 根完整日 K 和有效现价",
            )
        score = score_technical_strategy(technical, close=inputs.quote.price)
        return _dimension(
            DiagnosisDimensionCode.TECHNICAL,
            "技术面",
            score=score.score,
            conclusion=(
                "趋势与位置具备研究价值。"
                if score.setup_eligible
                else "技术形态仍有阻断条件。"
            ),
            evidence=[
                f"趋势状态：{TREND_LABELS.get(technical.trend_state, '未知')}",
                f"RSI(14)：{technical.rsi14:.2f}" if technical.rsi14 is not None else "RSI(14) 不可用",
                f"ATR(14)：{technical.atr14:.2f}，波动率 {technical.atr_percent:.2f}%"
                if technical.atr_percent is not None
                else f"ATR(14)：{technical.atr14:.2f}",
            ],
            completeness=100,
            inputs=inputs,
            source_keys=("history", "quote"),
        )

    @staticmethod
    def _news_dimension(inputs: DiagnosisInputs) -> DiagnosisDimension:
        available_count = sum(
            inputs.available.get(key, False) for key in ("announcements", "news")
        )
        if available_count == 0:
            return _dimension(
                DiagnosisDimensionCode.NEWS,
                "消息面",
                score=None,
                conclusion="公告与新闻来源均暂不可用。",
                evidence=[],
                completeness=0,
                inputs=inputs,
                source_keys=("announcements", "news"),
                unavailable_reason="公告与新闻抓取失败",
            )
        texts = [item.title for item in inputs.announcements] + [
            item.headline for item in inputs.news
        ]
        analysis_texts = [*texts, *inputs.announcement_texts]
        positive = sum(
            any(keyword in text for keyword in POSITIVE_NEWS)
            for text in analysis_texts
        )
        negative = sum(
            any(keyword in text for keyword in NEGATIVE_NEWS)
            for text in analysis_texts
        )
        score = _bounded(50 + min(24, positive * 8) - min(30, negative * 10))
        evidence = texts[:3] or ["近三日未识别到与该股直接相关的重要事件"]
        conclusion = (
            "近期事件整体偏正面。"
            if score >= 60
            else "近期存在需要优先核验的负面事件。"
            if score < 45
            else "近期消息影响整体中性。"
        )
        return _dimension(
            DiagnosisDimensionCode.NEWS,
            "消息面",
            score=score,
            conclusion=conclusion,
            evidence=evidence,
            completeness=available_count / 2 * 100,
            inputs=inputs,
            source_keys=("announcements", "news"),
        )

    @staticmethod
    def _fund_flow_dimension(inputs: DiagnosisInputs) -> DiagnosisDimension:
        available = [
            inputs.available.get("signals", False),
            inputs.available.get("dragon_tiger", False),
            inputs.available.get("unlock", False),
        ]
        if not any(available):
            return _dimension(
                DiagnosisDimensionCode.FUND_FLOW,
                "资金面",
                score=None,
                conclusion="资金流、龙虎榜与解禁数据暂不可用。",
                evidence=[],
                completeness=0,
                inputs=inputs,
                source_keys=("signals", "dragon_tiger", "unlock"),
                unavailable_reason="资金数据来源均失败",
            )
        score = 50.0
        evidence: list[str] = []
        if inputs.signal is not None:
            ratio = inputs.signal.main_net_ratio
            if ratio is not None:
                score += max(-25, min(25, ratio * 2.5))
                evidence.append(f"主力净流入占比：{ratio:.2f}%")
            if inputs.signal.main_net_inflow is not None:
                evidence.append(f"主力净流入：{inputs.signal.main_net_inflow / 100_000_000:.2f} 亿元")
        if inputs.dragon_tiger is not None:
            score += 8 if inputs.dragon_tiger.net_buy > 0 else -8
            if inputs.dragon_tiger.anomaly:
                score -= 12
            evidence.append(
                f"近20日龙虎榜 {inputs.dragon_tiger.appearances_20d} 次，净买入 "
                f"{inputs.dragon_tiger.net_buy / 100_000_000:.2f} 亿元"
            )
        if inputs.unlock is not None:
            score -= min(20, inputs.unlock.ratio)
            evidence.append(
                f"下一次解禁比例 {inputs.unlock.ratio:.2f}%（{inputs.unlock.next_date.isoformat()}）"
            )
        score = _bounded(score)
        conclusion = (
            "资金行为偏积极。"
            if score >= 60
            else "资金行为偏弱或存在供给压力。"
            if score < 45
            else "资金行为暂未形成一致方向。"
        )
        return _dimension(
            DiagnosisDimensionCode.FUND_FLOW,
            "资金面",
            score=score,
            conclusion=conclusion,
            evidence=evidence,
            completeness=sum(available) / 3 * 100,
            inputs=inputs,
            source_keys=("signals", "dragon_tiger", "unlock"),
        )

    @staticmethod
    def _financial_dimension(inputs: DiagnosisInputs) -> DiagnosisDimension:
        profile = inputs.fundamentals
        if profile is None:
            return _dimension(
                DiagnosisDimensionCode.FINANCIAL,
                "财务",
                score=None,
                conclusion="财务报表暂不可用。",
                evidence=[],
                completeness=0,
                inputs=inputs,
                source_keys=("fundamentals",),
                unavailable_reason="财务来源获取失败",
            )
        values = {
            "营收同比": _metric_score(profile.revenue_yoy, ((20, 90), (0, 68), (-10, 45), (-999, 20))),
            "净利润同比": _metric_score(
                profile.net_profit_yoy,
                ((30, 92), (0, 70), (-10, 45), (-999, 18)),
            ),
            "ROE": _metric_score(profile.roe, ((15, 90), (8, 70), (0, 48), (-999, 20))),
            "现金流/利润": _metric_score(
                profile.ocf_to_profit,
                ((100, 90), (50, 68), (0, 45), (-999, 20)),
            ),
            "资产负债率": (
                88
                if profile.debt_ratio < 40
                else 68
                if profile.debt_ratio < 60
                else 45
                if profile.debt_ratio < 75
                else 22
            ) if profile.debt_ratio is not None else None,
        }
        present = [value for value in values.values() if value is not None]
        score = sum(present) / len(present) if present else None
        evidence = [
            text
            for text in (
                f"营收同比 {profile.revenue_yoy:.2f}%" if profile.revenue_yoy is not None else None,
                (
                    f"净利润同比 {profile.net_profit_yoy:.2f}%"
                    if profile.net_profit_yoy is not None
                    else None
                ),
                f"ROE {profile.roe:.2f}%" if profile.roe is not None else None,
            )
            if text is not None
        ]
        return _dimension(
            DiagnosisDimensionCode.FINANCIAL,
            "财务",
            score=score,
            conclusion=(
                "盈利质量与成长性较好。"
                if score is not None and score >= 70
                else "财务质量中性，需结合后续报告期确认。"
                if score is not None and score >= 45
                else "财务质量偏弱或有效字段不足。"
            ),
            evidence=evidence,
            completeness=len(present) / 5 * 100,
            inputs=inputs,
            source_keys=("fundamentals",),
        )

    @staticmethod
    def _valuation_dimension(inputs: DiagnosisInputs) -> DiagnosisDimension:
        profile = inputs.fundamentals
        quote = inputs.quote
        pe = (
            profile.pe_ttm
            if profile and profile.pe_ttm is not None
            else quote.pe_ttm
            if quote
            else None
        )
        pb = profile.pb if profile and profile.pb is not None else quote.pb if quote else None
        scores: list[float] = []
        evidence: list[str] = []
        if pe is not None:
            scores.append(
                20
                if pe <= 0
                else 88
                if pe <= 20
                else 70
                if pe <= 35
                else 48
                if pe <= 60
                else 28
            )
            evidence.append(f"PE(TTM)：{pe:.2f}")
        if pb is not None:
            scores.append(82 if 0 < pb <= 2 else 66 if pb <= 5 else 44 if pb <= 10 else 25)
            evidence.append(f"PB：{pb:.2f}")
        score = sum(scores) / len(scores) if scores else None
        return _dimension(
            DiagnosisDimensionCode.VALUATION,
            "估值",
            score=score,
            conclusion=(
                "当前静态估值相对克制。"
                if score is not None and score >= 70
                else "当前估值处于中性区间。"
                if score is not None and score >= 45
                else "估值偏高或盈利为负，需谨慎。"
                if score is not None
                else "PE 与 PB 均暂不可用。"
            ),
            evidence=evidence,
            completeness=len(scores) / 4 * 100,
            inputs=inputs,
            source_keys=("quote", "fundamentals"),
            unavailable_reason="PE 与 PB 均不可用" if score is None else None,
        )

    @staticmethod
    def _conclusion(overall: float | None, entry_plan: EntryPlan) -> str:
        if entry_plan.state is EntryState.READY:
            return "入场条件已满足；请严格按计划买入区与止损位执行风险控制。"
        if overall is None:
            return "可用数据不足，暂不形成综合判断。"
        if overall >= 75:
            return "综合质量较强，但当前是否参与仍以交易计划状态为准。"
        if overall >= 60:
            return "具备进一步研究价值，等待价格进入计划区间。"
        if overall >= 45:
            return "多空证据分化，暂以观察和核验缺失数据为主。"
        return "综合证据偏弱，当前不宜主动参与。"


class AStockDiagnosisSource:
    def __init__(
        self,
        *,
        quotes,
        history,
        fundamentals,
        signals,
        risks,
        announcements,
        news,
        calendar: ChinaTradingCalendar | None = None,
        now=None,
    ) -> None:
        self._quotes = quotes
        self._history = history
        self._fundamentals = fundamentals
        self._signals = signals
        self._risks = risks
        self._announcements = announcements
        self._news = news
        self._calendar = calendar or ChinaTradingCalendar()
        self._now = now or (lambda: datetime.now(timezone.utc))

    def load(self, symbol: AStockSymbol) -> DiagnosisInputs:
        now = self._now()
        moment = self._calendar.inspect(now)
        completed_through = (
            moment.previous_trade_date
            if moment.phase in {
                MarketPhase.PRE_MARKET,
                MarketPhase.INTRADAY,
                MarketPhase.LUNCH_BREAK,
            }
            else moment.trade_date
        )
        inputs = DiagnosisInputs(
            symbol=symbol,
            name=symbol.code,
            completed_through=completed_through,
        )
        self._load_quote(inputs)
        self._load_history(inputs)
        self._load_fundamentals(inputs)
        self._load_signals(inputs)
        self._load_risks(inputs, moment.trade_date)
        self._load_messages(inputs, now)
        return inputs

    @staticmethod
    def _failure(inputs: DiagnosisInputs, key: str, label: str, error: Exception) -> None:
        inputs.available[key] = False
        inputs.warnings.append(f"{label}暂不可用")

    def _load_quote(self, inputs: DiagnosisInputs) -> None:
        try:
            result = self._quotes.fetch_quotes([inputs.symbol])
            quote = result.data.get(inputs.symbol.qualified)
            if quote is None:
                raise LookupError("missing quote")
            inputs.quote = quote
            inputs.name = quote.name
            self._record(inputs, "quote", result.source, quote.timestamp or result.as_of)
        except (ProviderError, LookupError, RuntimeError, ValueError) as error:
            self._failure(inputs, "quote", "实时行情", error)

    def _load_history(self, inputs: DiagnosisInputs) -> None:
        try:
            result = self._history.fetch_daily(inputs.symbol, limit=260)
            inputs.bars = result.data
            self._record(inputs, "history", result.source, result.as_of)
        except (ProviderError, RuntimeError, ValueError) as error:
            self._failure(inputs, "history", "日 K", error)

    def _load_fundamentals(self, inputs: DiagnosisInputs) -> None:
        if inputs.quote is None:
            inputs.available["fundamentals"] = False
            inputs.warnings.append("缺少实时行情，财务与估值未计算")
            return
        try:
            result = self._fundamentals.deep(inputs.symbol, inputs.quote)
            inputs.fundamentals = result.data
            self._record(inputs, "fundamentals", result.source, result.as_of)
            inputs.warnings.extend(result.warnings)
        except (ProviderError, RuntimeError, ValueError) as error:
            self._failure(inputs, "fundamentals", "财务数据", error)

    def _load_signals(self, inputs: DiagnosisInputs) -> None:
        try:
            result = self._signals.fetch([inputs.symbol])
            inputs.signal = result.data.get(inputs.symbol.qualified)
            self._record(inputs, "signals", result.source, result.as_of)
            inputs.warnings.extend(result.warnings)
        except (ProviderError, RuntimeError, ValueError) as error:
            self._failure(inputs, "signals", "资金流", error)

    def _load_risks(self, inputs: DiagnosisInputs, trade_date: date) -> None:
        try:
            result = self._risks.fetch_dragon_tiger(
                trade_date - timedelta(days=30),
                trade_date,
            )
            inputs.dragon_tiger = result.data.get(inputs.symbol.qualified)
            self._record(inputs, "dragon_tiger", result.source, result.as_of)
        except (ProviderError, RuntimeError, ValueError) as error:
            self._failure(inputs, "dragon_tiger", "龙虎榜", error)
        try:
            result = self._risks.fetch_unlocks(trade_date)
            inputs.unlock = result.data.get(inputs.symbol.qualified)
            self._record(inputs, "unlock", result.source, result.as_of)
        except (ProviderError, RuntimeError, ValueError) as error:
            self._failure(inputs, "unlock", "解禁数据", error)

    def _load_messages(self, inputs: DiagnosisInputs, now: datetime) -> None:
        try:
            result = self._announcements.list_for_stock(inputs.symbol, page_size=20)
            inputs.announcements = tuple(result.data)
            texts: list[str] = []
            for announcement in result.data[:3]:
                try:
                    content = self._announcements.read(announcement.id)
                except (KeyError, RuntimeError, ValueError):
                    continue
                if content.status == "ready" and content.text:
                    texts.append(content.text[:2_000])
            inputs.announcement_texts = tuple(texts)
            self._record(inputs, "announcements", result.source, result.as_of)
            inputs.warnings.extend(result.warnings)
        except (ProviderError, RuntimeError, ValueError) as error:
            self._failure(inputs, "announcements", "公告", error)
        try:
            result = self._news.fetch_window(now - timedelta(days=3), now)
            related = [
                item
                for item in result.data
                if inputs.symbol.code
                in (item.title + item.content + item.title_cn + item.content_cn)
                or (inputs.name != inputs.symbol.code and inputs.name in item.text)
            ]
            inputs.news = tuple(related[:20])
            self._record(inputs, "news", result.source, result.as_of)
            inputs.warnings.extend(result.warnings)
        except (ProviderError, RuntimeError, ValueError) as error:
            self._failure(inputs, "news", "个股新闻", error)

    @staticmethod
    def _record(inputs: DiagnosisInputs, key: str, source: str, as_of: datetime) -> None:
        inputs.available[key] = True
        inputs.sources[key] = source
        inputs.as_of[key] = as_of
