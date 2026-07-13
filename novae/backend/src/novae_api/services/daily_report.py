import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

from novae_api.models.common import MarketPhase, RiskGate
from novae_api.models.market import MarketOverview
from novae_api.models.radar import RadarRanking
from novae_api.models.report import ReportVersion
from novae_api.services.announcement_content import AnnouncementContent
from novae_api.services.news_analysis import (
    CJK_PATTERN,
    NewsAnalysis,
    StockReference,
    analyze_news,
)
from novae_api.services.news_window import (
    NewsFreshness,
    NewsWindowService,
    NewsWindowSnapshot,
)
from novae_api.storage.reports import ReportStore


SHANGHAI = ZoneInfo("Asia/Shanghai")


class DailyReportUnavailable(RuntimeError):
    pass


class NewsWindowLoader(Protocol):
    def load(self, *, as_of: datetime | None = None) -> NewsWindowSnapshot: ...


AnnouncementLoader = Callable[[str, str], AnnouncementContent | None]


@dataclass(frozen=True, slots=True)
class AnnouncementExcerpt:
    announcement_id: str
    text: str


def _phase_label(phase: MarketPhase | None) -> str:
    return {
        MarketPhase.PRE_MARKET: "盘前",
        MarketPhase.INTRADAY: "盘中",
        MarketPhase.LUNCH_BREAK: "午间休市",
        MarketPhase.AFTER_CLOSE: "收盘后",
        MarketPhase.HOLIDAY: "非交易日",
    }.get(phase, "未知")


def _format_pct(value: float | None) -> str:
    return "--" if value is None else f"{value:+.2f}%"


def _format_price(value: float | None) -> str:
    return "--" if value is None else f"{value:.2f}"


def _format_amount(value: float | None) -> str:
    if value is None:
        return "--"
    absolute = abs(value)
    if absolute >= 100_000_000:
        return f"{value / 100_000_000:+.2f}亿元"
    if absolute >= 10_000:
        return f"{value / 10_000:+.2f}万元"
    return f"{value:+.0f}元"


def _markdown_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).replace("[", "【").replace("]", "】").strip()


def _excerpt(value: str, limit: int = 260) -> str:
    compact = re.sub(r"\s+", " ", value).strip()
    return compact if len(compact) <= limit else compact[:limit].rstrip() + "..."


class DailyReportService:
    report_type = "daily"

    def __init__(
        self,
        *,
        news: NewsWindowLoader,
        reports: ReportStore,
        market_loader: Callable[[], MarketOverview | None],
        radar_loader: Callable[[], RadarRanking | None],
        announcement_loader: AnnouncementLoader | None = None,
        max_announcement_full_text: int = 5,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if max_announcement_full_text < 0:
            raise ValueError("max announcement full text must be non-negative")
        self._news = news
        self._reports = reports
        self._market_loader = market_loader
        self._radar_loader = radar_loader
        self._announcement_loader = announcement_loader
        self._max_announcement_full_text = max_announcement_full_text
        self._now = now or (lambda: datetime.now(timezone.utc))

    def latest(self, owner_id: str) -> ReportVersion | None:
        return self._reports.latest(owner_id, report_type=self.report_type)

    def get(self, owner_id: str, report_id: str) -> ReportVersion | None:
        return self._reports.get(owner_id, report_id)

    def history(
        self,
        owner_id: str,
        *,
        limit: int = 50,
        query: str | None = None,
    ) -> list[ReportVersion]:
        return self._reports.history(
            owner_id,
            report_type=self.report_type,
            limit=limit,
            query=query,
        )

    def generate(self, owner_id: str) -> ReportVersion:
        generated_at = self._now()
        if generated_at.tzinfo is None or generated_at.utcoffset() is None:
            raise ValueError("daily report clock must include timezone")
        window = self._news.load(as_of=generated_at)
        if window.freshness is not NewsFreshness.FRESH:
            raise DailyReportUnavailable(
                "新闻数据不是最新状态，已保留上一份报告，请先恢复新闻采集"
            )

        warnings = list(window.warnings)
        market = self._load_optional(self._market_loader, "市场概览", warnings)
        radar = self._load_optional(self._radar_loader, "实时雷达", warnings)
        references = self._stock_references(radar)
        analysis = analyze_news(window.items, stocks=references)
        excerpts = self._announcement_excerpts(radar, warnings)
        content_hash = self._content_hash(window, market, radar, excerpts)
        markdown = self._render_markdown(
            window=window,
            market=market,
            radar=radar,
            analysis=analysis,
            excerpts=excerpts,
            warnings=warnings,
        )
        data_times = [window.latest_at]
        if market is not None:
            data_times.append(market.meta.as_of)
        if radar is not None:
            data_times.append(radar.meta.as_of)
        data_as_of = max(value for value in data_times if value is not None)
        phase = market.meta.market_phase if market is not None else None
        metadata = {
            "window_start": window.start.isoformat(),
            "window_end": window.end.isoformat(),
            "news_latest_at": window.latest_at.isoformat() if window.latest_at else None,
            "news_freshness": window.freshness.value,
            "news_count": analysis.total_count,
            "important_news_count": analysis.important_count,
            "untranslated_news_count": analysis.untranslated_count,
            "market_phase": phase.value if phase is not None else "unknown",
            "market_phase_label": _phase_label(phase),
            "sectors": list(analysis.sector_counts)[:12],
            "stocks": [
                row.code
                for row in (*analysis.explicit_stocks, *analysis.sector_candidates)
            ][:20],
            "announcement_full_text_count": len(excerpts),
            "ai_status": "not_requested",
            "sources": list(
                dict.fromkeys(
                    source
                    for source in (
                        window.source,
                        market.meta.source if market is not None else None,
                        radar.meta.source if radar is not None else None,
                    )
                    if source
                )
            ),
            "warnings": list(dict.fromkeys(warnings)),
        }
        return self._reports.save_succeeded(
            owner_id,
            report_type=self.report_type,
            content_hash=content_hash,
            content_markdown=markdown,
            data_as_of=data_as_of,
            metadata=metadata,
            created_at=generated_at,
        )

    @staticmethod
    def _load_optional(loader, label: str, warnings: list[str]):
        try:
            return loader()
        except Exception as error:
            message = str(error).strip() or error.__class__.__name__
            warnings.append(f"{label}暂时不可用: {message[:160]}")
            return None

    @staticmethod
    def _stock_references(radar: RadarRanking | None) -> tuple[StockReference, ...]:
        if radar is None:
            return ()
        return tuple(
            StockReference(
                code=row.code,
                name=row.name,
                sector=row.sector,
                score=row.score,
                confidence=row.confidence,
                risk_gate=row.risk_gate.value,
            )
            for row in radar.rows
        )

    def _announcement_excerpts(
        self,
        radar: RadarRanking | None,
        warnings: list[str],
    ) -> dict[str, AnnouncementExcerpt]:
        if (
            radar is None
            or self._announcement_loader is None
            or self._max_announcement_full_text == 0
        ):
            return {}
        result: dict[str, AnnouncementExcerpt] = {}
        for row in radar.rows:
            for announcement in row.announcements:
                if announcement.risk_level == "info" or announcement.id in result:
                    continue
                try:
                    content = self._announcement_loader(row.code, announcement.id)
                except Exception as error:
                    warnings.append(
                        f"公告全文读取失败 {announcement.id}: {error.__class__.__name__}"
                    )
                    continue
                if content is not None and content.status == "ready" and content.text:
                    result[announcement.id] = AnnouncementExcerpt(
                        announcement_id=announcement.id,
                        text=_excerpt(content.text),
                    )
                if len(result) >= self._max_announcement_full_text:
                    return result
        return result

    @staticmethod
    def _content_hash(
        window: NewsWindowSnapshot,
        market: MarketOverview | None,
        radar: RadarRanking | None,
        excerpts: dict[str, AnnouncementExcerpt],
    ) -> str:
        payload = {
            "window": {
                "start": window.start.isoformat(),
                "news": [
                    {
                        "id": item.id,
                        "published_at": item.published_at.isoformat(),
                        "fingerprint": item.fingerprint,
                        "important": item.important,
                        "classifications": item.classifications,
                    }
                    for item in window.items
                ],
            },
            "market": market.model_dump(mode="json") if market is not None else None,
            "radar": radar.model_dump(mode="json") if radar is not None else None,
            "announcement_excerpts": {
                key: value.text for key, value in sorted(excerpts.items())
            },
        }
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _render_markdown(
        self,
        *,
        window: NewsWindowSnapshot,
        market: MarketOverview | None,
        radar: RadarRanking | None,
        analysis: NewsAnalysis,
        excerpts: dict[str, AnnouncementExcerpt],
        warnings: list[str],
    ) -> str:
        local_start = window.start.astimezone(SHANGHAI)
        local_end = window.end.astimezone(SHANGHAI)
        local_latest = window.latest_at.astimezone(SHANGHAI) if window.latest_at else None
        phase = market.meta.market_phase if market is not None else None
        lines = [
            "# NOVAE A股每日日报",
            "",
            f"> 观察窗口：{local_start:%Y-%m-%d %H:%M} 至 {local_end:%Y-%m-%d %H:%M}（北京时间）",
            f"> 新闻截止：{local_latest:%Y-%m-%d %H:%M:%S}" if local_latest else "> 新闻截止：暂无",
            f"> 市场阶段：{_phase_label(phase)}",
            "",
            "## 今日先看",
            "",
            f"- 新闻总量：{analysis.total_count} 条；重要新闻：{analysis.important_count} 条。",
            f"- 新闻主题：{self._summary_labels(analysis.theme_counts)}。",
            f"- A股关联板块：{self._summary_labels(analysis.sector_counts)}。",
            f"- 直接提及股票：{len(analysis.explicit_stocks)} 只；板块关联观察：{len(analysis.sector_candidates)} 只。",
        ]
        if market is not None:
            lines.extend(self._market_section(market))
        else:
            lines.extend(("", "## 市场概览", "", "- 本次未取得市场概览，新闻事实仍已保留。"))
        lines.extend(self._news_section(analysis))
        lines.extend(self._mapping_section(analysis))
        lines.extend(self._risk_section(radar, excerpts))
        lines.extend(self._attention_section(radar))

        limitations = list(dict.fromkeys(warnings))
        if analysis.untranslated_count:
            limitations.append(
                f"{analysis.untranslated_count} 条新闻暂无中文翻译，正文保留原文并单独标记"
            )
        if radar is None:
            limitations.append("实时雷达尚无成功缓存，相关股票与风险证据未纳入本版")
        elif any(not row.risk_data_complete for row in radar.rows):
            incomplete = sum(not row.risk_data_complete for row in radar.rows)
            limitations.append(f"实时雷达中 {incomplete} 只股票的风险证据未完整核验")
        lines.extend(("", "## 数据说明", ""))
        lines.extend(
            f"- {item}。" for item in limitations
        )
        if not limitations:
            lines.append("- 本版所需核心数据均已取得。")
        lines.extend(
            (
                "",
                "---",
                "本报告仅整理可追溯的市场事实与观察线索，不构成投资建议。板块关联股票不是新闻直接点名，需结合公告、价格和风险闸门继续核验。",
            )
        )
        return "\n".join(lines).strip()

    @staticmethod
    def _summary_labels(counts: dict[str, int], limit: int = 5) -> str:
        if not counts:
            return "暂无明确聚类"
        return "、".join(
            f"{label}（{count}）" for label, count in list(counts.items())[:limit]
        )

    @staticmethod
    def _market_section(market: MarketOverview) -> list[str]:
        lines = ["", "## 市场概览", ""]
        if market.indices:
            lines.append("### 主要指数")
            lines.append("")
            for quote in market.indices:
                lines.append(
                    f"- {quote.name}：{_format_price(quote.price)}，{_format_pct(quote.pct)}。"
                )
        if market.industries:
            lines.extend(("", "### 领涨行业", ""))
            for board in market.industries[:5]:
                leader = f"，领涨股 {board.leader}" if board.leader else ""
                lines.append(f"- {board.name}：{_format_pct(board.pct)}{leader}。")
        if market.concepts:
            lines.extend(("", "### 活跃概念", ""))
            for board in market.concepts[:5]:
                lines.append(f"- {board.name}：{_format_pct(board.pct)}。")
        if market.sentiment is not None:
            sentiment = market.sentiment
            lines.extend(
                (
                    "",
                    "### 交易情绪",
                    "",
                    f"- 涨停 {sentiment.limit_up_count if sentiment.limit_up_count is not None else '--'} 家；跌停 {sentiment.limit_down_count if sentiment.limit_down_count is not None else '--'} 家；炸板率 {_format_pct(sentiment.break_rate)}。",
                )
            )
        return lines

    @staticmethod
    def _news_section(analysis: NewsAnalysis) -> list[str]:
        lines = ["", "## 新闻主题与A股映射", ""]
        for cluster in analysis.clusters[:8]:
            lines.append(
                f"- {cluster.label}：{cluster.news_count} 条，其中重要 {cluster.important_count} 条。"
            )
        lines.extend(("", "### 代表性新闻", ""))
        for index, item in enumerate(analysis.important_news[:12], start=1):
            local_time = item.published_at.astimezone(SHANGHAI)
            untranslated = "（原文未翻译）" if not CJK_PATTERN.search(
                " ".join((item.title_cn, item.content_cn, item.title, item.content))
            ) else ""
            importance = "（重要）" if item.important else ""
            lines.append(
                f"- N{index} · {local_time:%m-%d %H:%M}：{_markdown_text(item.headline)}{importance}{untranslated}。"
            )
        if not analysis.important_news:
            lines.append("- 当前窗口没有可用新闻。")
        return lines

    @staticmethod
    def _mapping_section(analysis: NewsAnalysis) -> list[str]:
        lines = ["", "### 相关股票", ""]
        if analysis.explicit_stocks:
            lines.append("新闻直接提及：")
            lines.append("")
            for row in analysis.explicit_stocks[:10]:
                lines.append(
                    f"- {row.name}（{row.code}）：出现 {row.evidence_count} 次，雷达分 {row.score:.1f}，确信度 {row.confidence:.1f}。"
                )
        else:
            lines.append("- 未发现与当前雷达股票名称或代码完全匹配的直接提及。")
        if analysis.sector_candidates:
            lines.extend(("", "板块关联观察（不是新闻直接点名）：", ""))
            for row in analysis.sector_candidates[:10]:
                lines.append(
                    f"- {row.name}（{row.code}）· {row.sector or '板块未知'}：雷达分 {row.score:.1f}，风险状态 {row.risk_gate}。"
                )
        return lines

    @staticmethod
    def _risk_section(
        radar: RadarRanking | None,
        excerpts: dict[str, AnnouncementExcerpt],
    ) -> list[str]:
        lines = ["", "## 风险闸门", ""]
        if radar is None:
            return [*lines, "- 实时雷达不可用，本版没有股票级风险证据。"]
        risk_rows = [
            row
            for row in radar.rows
            if row.risk_gate is not RiskGate.PASSED
            or row.announcements
            or (row.dragon_tiger is not None and row.dragon_tiger.anomaly)
            or row.unlock is not None
        ][:12]
        if not risk_rows:
            return [*lines, "- 当前雷达候选未发现需要单列的风险事件。"]
        for row in risk_rows:
            flags = "、".join(row.risk_flags) or "暂无明确风险标签"
            lines.append(
                f"- {row.name}（{row.code}）· {row.risk_gate.value}：{flags}。"
            )
            if row.dragon_tiger is not None:
                dragon = row.dragon_tiger
                lines.append(
                    f"  - 龙虎榜：20日上榜 {dragon.appearances_20d} 次，净买入 {_format_amount(dragon.net_buy)}，机构净额 {_format_amount(dragon.institutional_net)}。"
                )
            if row.unlock is not None:
                lines.append(
                    f"  - 解禁：{row.unlock.next_date.isoformat()}，比例 {row.unlock.ratio:.2f}%。"
                )
            for announcement in row.announcements[:3]:
                lines.append(
                    f"  - 公告：[{_markdown_text(announcement.title)}]({announcement.url})，风险级别 {announcement.risk_level}。"
                )
                excerpt = excerpts.get(announcement.id)
                if excerpt is not None:
                    lines.append(f"    - 全文摘录：{_markdown_text(excerpt.text)}")
        return lines

    @staticmethod
    def _attention_section(radar: RadarRanking | None) -> list[str]:
        lines = ["", "## 今日关注清单", ""]
        if radar is None or not radar.rows:
            return [*lines, "- 当前没有可用的实时雷达候选。"]
        for row in radar.rows[:10]:
            entry = row.entry_plan.state.value
            sector = row.sector or "板块未知"
            lines.append(
                f"- {row.name}（{row.code}）· {sector}：雷达分 {row.score:.1f}，确信度 {row.confidence:.1f}，入场状态 {entry}，风险 {row.risk_gate.value}。"
            )
        return lines
