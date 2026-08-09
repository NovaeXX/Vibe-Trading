import re
from zoneinfo import ZoneInfo

from novae_api.models.news_report import (
    AnalysisStatus,
    DailyNewsReportContent,
    ImpactDirection,
    NewsCategory,
    NewsEventAnalysis,
)


SHANGHAI = ZoneInfo("Asia/Shanghai")

CATEGORY_LABELS = {
    NewsCategory.POLICY_MACRO: "政策与宏观",
    NewsCategory.INDUSTRY_TECH: "产业与科技",
    NewsCategory.COMPANY: "公司与个股",
    NewsCategory.CAPITAL_REGULATORY: "资本市场与监管",
    NewsCategory.COMMODITY: "大宗商品",
    NewsCategory.INDEX: "指数与跨市场",
}

DIRECTION_LABELS = {
    ImpactDirection.BULLISH: "看涨",
    ImpactDirection.BEARISH: "看跌",
    ImpactDirection.NEUTRAL: "中性",
    ImpactDirection.UNKNOWN: "无法判断",
}

STRENGTH_LABELS = {"low": "低", "medium": "中", "high": "高"}
HORIZON_LABELS = {
    "intraday": "盘中",
    "short": "短期",
    "medium": "中期",
    "long": "长期",
}
TARGET_KIND_LABELS = {
    "stock": "股票",
    "industry": "行业",
    "commodity": "商品",
    "index": "指数",
}


def _markdown_text(value: str) -> str:
    return (
        re.sub(r"\s+", " ", value)
        .replace("[", "【")
        .replace("]", "】")
        .strip()
    )


def _event_lines(event: NewsEventAnalysis, *, facts_only: bool) -> list[str]:
    local_time = event.published_at.astimezone(SHANGHAI)
    sources = "、".join(event.source_names)
    targets = "、".join(
        f"{TARGET_KIND_LABELS[target.kind]} · {target.name}"
        for target in event.targets
    )
    body = event.content or event.summary
    context: list[str] = []
    if event.strength:
        context.append(f"强度 {STRENGTH_LABELS[event.strength]}")
    if event.horizon:
        context.append(f"周期 {HORIZON_LABELS[event.horizon]}")
    lines = [
        "",
        f"### {_markdown_text(event.title)}",
        "",
        f"> {local_time:%m-%d %H:%M} · 来源：{_markdown_text(sources)}",
        "",
        f"- **新闻正文：**{_markdown_text(body)}",
        f"- **影响对象：**{_markdown_text(targets)}",
    ]
    if not facts_only:
        direction = DIRECTION_LABELS[event.direction]
        direction_line = f"- **影响方向：{direction}**"
        if context:
            direction_line += f"（{'；'.join(context)}）"
        lines.extend(
            (
                direction_line,
                f"- **影响解读：**{_markdown_text(event.summary)}",
            )
        )
    if not facts_only and event.caveat:
        lines.append(f"- **需要留意：**{_markdown_text(event.caveat)}")
    lines.append(
        f"- **证据事件：**{'、'.join(_markdown_text(value) for value in event.evidence_event_ids)}"
    )
    return lines


def render_news_report(report: DailyNewsReportContent) -> str:
    local_start = report.window_start.astimezone(SHANGHAI)
    local_end = report.window_end.astimezone(SHANGHAI)
    lines = [
        "# NOVAE A股新闻日报",
        "",
        f"> 新闻窗口：{local_start:%Y-%m-%d %H:%M} 至 {local_end:%Y-%m-%d %H:%M}（北京时间）",
        f"> 原始新闻 {report.source_news_count} 条，保留可投资映射事件 {report.retained_event_count} 条。",
    ]
    if report.status is AnalysisStatus.FACTS_ONLY:
        lines.extend(
            (
                "",
                "> 事实已收集，方向尚未完成分析。当前内容不包含模型推断。",
            )
        )
    if report.important_event_summaries:
        lines.extend(("", "## 重要事件总结", ""))
        lines.extend(
            f"- {_markdown_text(summary)}"
            for summary in report.important_event_summaries
        )
    if not report.events:
        lines.extend(
            (
                "",
                "当前窗口没有能映射到股票、行业、商品或指数的新闻事件。",
            )
        )

    for category in NewsCategory:
        category_events = [
            event for event in report.events if event.category is category
        ]
        if not category_events:
            continue
        lines.extend(("", f"## {CATEGORY_LABELS[category]}"))
        for event in category_events:
            lines.extend(_event_lines(event, facts_only=report.status is AnalysisStatus.FACTS_ONLY))

    warnings = list(dict.fromkeys(report.warnings))
    if warnings:
        lines.extend(("", "## 数据说明", ""))
        lines.extend(f"- {_markdown_text(warning)}。" for warning in warnings)
    lines.extend(
        (
            "",
            "---",
            "本报告只保留可追溯的新闻事实与受约束的影响判断，不构成投资建议。",
        )
    )
    return "\n".join(lines).strip()
