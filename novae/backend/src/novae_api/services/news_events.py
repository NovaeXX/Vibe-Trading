import hashlib
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Iterable

from novae_api.models.instruments import MarketCode
from novae_api.models.news_report import ImpactTarget, NewsCategory, NewsEvent
from novae_api.providers.news.base import NewsItem
from novae_api.services.news_analysis import CJK_PATTERN


TOKEN_PATTERN = re.compile(r"[\w\u3400-\u9fff]+", re.UNICODE)
SPACE_PATTERN = re.compile(r"\s+")
STOP_TOKENS = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "by",
    "for",
    "from",
    "in",
    "index",
    "of",
    "on",
    "percent",
    "the",
    "to",
}


@dataclass(frozen=True, slots=True)
class StockEntity:
    code: str
    name: str
    market: MarketCode = MarketCode.A
    sector: str | None = None


@dataclass(frozen=True, slots=True)
class TargetRule:
    id: str
    name: str
    keywords: tuple[str, ...]
    market: MarketCode | None = None


INDUSTRY_RULES = (
    TargetRule("memory-hbm", "存储与HBM", ("hbm", "dram", "nand", "存储芯片", "存储器")),
    TargetRule("cpo-optics", "CPO与光通信", ("cpo", "co-packaged optics", "光模块", "光通信", "光纤")),
    TargetRule("ai-compute", "AI算力", ("gpu", "ai server", "ai服务器", "算力", "人工智能芯片")),
    TargetRule("semiconductor", "半导体", ("semiconductor", "chip", "半导体", "芯片", "先进制程")),
    TargetRule("data-center", "数据中心", ("data center", "datacenter", "数据中心", "云计算")),
    TargetRule("robotics", "机器人", ("robot", "机器人", "工业自动化")),
    TargetRule("ev-battery", "新能源汽车与电池", ("electric vehicle", "battery", "新能源汽车", "锂电池", "储能")),
    TargetRule("pharma", "医药生物", ("biotech", "pharma", "创新药", "医药", "医疗")),
)

COMMODITY_RULES = (
    TargetRule("BRENT", "布伦特原油", ("brent", "布伦特原油", "布油")),
    TargetRule("WTI", "WTI原油", ("wti", "west texas", "纽约原油")),
    TargetRule("CRUDE", "原油", ("crude oil", "oil price", "原油", "opec")),
    TargetRule("GOLD", "黄金", ("gold", "黄金", "伦敦金", "沪金")),
    TargetRule("SILVER", "白银", ("silver", "白银")),
    TargetRule("COPPER", "铜", ("copper", "铜价", "伦铜", "沪铜")),
    TargetRule("NATGAS", "天然气", ("natural gas", "天然气")),
    TargetRule("COAL", "煤炭", ("thermal coal", "coking coal", "煤炭", "动力煤", "焦煤")),
)

INDEX_RULES = (
    TargetRule("KOSPI", "韩国综合指数", ("kospi", "韩国综合指数"), MarketCode.KR),
    TargetRule("NIKKEI225", "日经225", ("nikkei", "日经225", "日经指数"), MarketCode.JP),
    TargetRule("NASDAQ100", "纳斯达克100", ("nasdaq 100", "nasdaq", "纳斯达克"), MarketCode.US),
    TargetRule("SPX", "标普500", ("s&p 500", "s&p500", "标普500"), MarketCode.US),
    TargetRule("DJI", "道琼斯工业指数", ("dow jones", "道琼斯"), MarketCode.US),
    TargetRule("CSI300", "沪深300", ("csi 300", "csi300", "沪深300"), MarketCode.A),
    TargetRule("SSE", "上证指数", ("shanghai composite", "上证指数", "上证综指"), MarketCode.A),
    TargetRule("HSI", "恒生指数", ("hang seng", "恒生指数"), None),
    TargetRule("VIX", "恐慌指数", ("vix", "fear index", "恐慌指数"), MarketCode.US),
    TargetRule("DXY", "美元指数", ("dollar index", "dxy", "美元指数"), MarketCode.US),
)

CAPITAL_REGULATORY_KEYWORDS = (
    "证监会",
    "交易所监管",
    "融资融券",
    "做空规则",
    "stock loan",
    "short-selling",
    "short selling",
    "financial supervisory",
)

POLICY_MACRO_KEYWORDS = (
    "央行",
    "美联储",
    "降息",
    "加息",
    "通胀",
    "利率",
    "fed",
    "fomc",
    "inflation",
    "interest rate",
    "tariff",
    "关税",
)


def _combined_text(item: NewsItem) -> str:
    return " ".join(
        value for value in (item.title_cn, item.content_cn, item.title, item.content) if value
    ).casefold()


def _compact(value: str, *, limit: int) -> str:
    value = SPACE_PATTERN.sub(" ", value).strip()
    return value if len(value) <= limit else value[:limit].rstrip() + "..."


def _target_from_rule(rule: TargetRule, kind: str) -> ImpactTarget:
    return ImpactTarget(
        kind=kind,
        id=rule.id,
        name=rule.name,
        market=rule.market,
        relation="inferred",
    )


def _rule_matches(text: str, rules: Iterable[TargetRule]) -> tuple[TargetRule, ...]:
    return tuple(
        rule
        for rule in rules
        if any(keyword.casefold() in text for keyword in rule.keywords)
    )


def _macro_index(text: str) -> TargetRule:
    if any(token in text for token in ("korea", "韩国")):
        return INDEX_RULES[0]
    if any(token in text for token in ("japan", "日本", "日元")):
        return INDEX_RULES[1]
    if any(token in text for token in ("fed", "fomc", "美联储", "美国")):
        return INDEX_RULES[3]
    return INDEX_RULES[5]


def _candidate(
    item: NewsItem,
    stocks: tuple[StockEntity, ...],
) -> NewsEvent | None:
    text = _combined_text(item)
    stock_targets = tuple(
        ImpactTarget(
            kind="stock",
            id=stock.code,
            name=stock.name,
            market=stock.market,
            relation="explicit",
        )
        for stock in stocks
        if stock.name.casefold() in text
        or re.search(rf"(?<!\d){re.escape(stock.code)}(?!\d)", text)
    )
    if stock_targets:
        category = NewsCategory.COMPANY
        targets = stock_targets
    else:
        industries = _rule_matches(text, INDUSTRY_RULES)
        commodities = _rule_matches(text, COMMODITY_RULES)
        indices = _rule_matches(text, INDEX_RULES)
        if industries:
            category = NewsCategory.INDUSTRY_TECH
            targets = tuple(_target_from_rule(rule, "industry") for rule in industries[:3])
        elif commodities:
            category = NewsCategory.COMMODITY
            targets = tuple(_target_from_rule(rule, "commodity") for rule in commodities[:3])
        elif indices:
            category = NewsCategory.INDEX
            targets = tuple(_target_from_rule(rule, "index") for rule in indices[:3])
        elif any(keyword in text for keyword in CAPITAL_REGULATORY_KEYWORDS):
            category = NewsCategory.CAPITAL_REGULATORY
            targets = (_target_from_rule(_macro_index(text), "index"),)
        elif any(keyword in text for keyword in POLICY_MACRO_KEYWORDS):
            category = NewsCategory.POLICY_MACRO
            targets = (_target_from_rule(_macro_index(text), "index"),)
        else:
            return None

    title = item.headline
    summary = item.text or title
    digest = hashlib.sha256(_similarity_text(item).encode("utf-8")).hexdigest()[:20]
    return NewsEvent(
        event_id=f"evt-{digest}",
        title=_compact(title, limit=500),
        summary=_compact(summary, limit=2_000),
        category=category,
        published_at=item.published_at,
        important=item.important,
        source_names=(item.source,),
        evidence_news_ids=(item.id,),
        classifications=item.classifications,
        targets=targets,
        translated=bool(CJK_PATTERN.search(" ".join((item.title_cn, item.content_cn)))),
    )


def _similarity_text(item: NewsItem) -> str:
    text = _combined_text(item)
    tokens = [
        token
        for token in TOKEN_PATTERN.findall(text)
        if token not in STOP_TOKENS and not token.isdigit()
    ]
    return " ".join(tokens[:80])


def _similarity(left: NewsItem, right: NewsItem) -> float:
    left_tokens = set(_similarity_text(left).split())
    right_tokens = set(_similarity_text(right).split())
    if not left_tokens or not right_tokens:
        return 0.0
    jaccard = len(left_tokens & right_tokens) / len(left_tokens | right_tokens)
    sequence = SequenceMatcher(
        None,
        _similarity_text(left),
        _similarity_text(right),
    ).ratio()
    return max(jaccard, sequence)


def _merge(event: NewsEvent, incoming: NewsEvent) -> NewsEvent:
    return event.model_copy(
        update={
            "published_at": max(event.published_at, incoming.published_at),
            "important": event.important or incoming.important,
            "source_names": tuple(sorted(set(event.source_names + incoming.source_names))),
            "evidence_news_ids": tuple(
                sorted(set(event.evidence_news_ids + incoming.evidence_news_ids))
            ),
            "classifications": tuple(
                dict.fromkeys(event.classifications + incoming.classifications)
            ),
            "translated": event.translated or incoming.translated,
        }
    )


def build_news_events(
    items: Iterable[NewsItem],
    *,
    stocks: Iterable[StockEntity] = (),
) -> tuple[NewsEvent, ...]:
    references = tuple(stocks)
    accepted: list[tuple[NewsItem, NewsEvent]] = []
    for item in sorted(items, key=lambda row: row.published_at, reverse=True):
        candidate = _candidate(item, references)
        if candidate is None:
            continue
        merged = False
        for index, (representative, event) in enumerate(accepted):
            same_target = {
                (target.kind, target.id) for target in event.targets
            } == {(target.kind, target.id) for target in candidate.targets}
            close_in_time = abs(
                (representative.published_at - item.published_at).total_seconds()
            ) <= 90 * 60
            if same_target and close_in_time and _similarity(representative, item) >= 0.68:
                accepted[index] = (representative, _merge(event, candidate))
                merged = True
                break
        if not merged:
            accepted.append((item, candidate))

    events = [event for _, event in accepted]
    events.sort(key=lambda event: (event.important, event.published_at), reverse=True)
    return tuple(events)
