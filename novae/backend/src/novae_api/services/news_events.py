import hashlib
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Iterable

from novae_api.models.instruments import MarketCode
from novae_api.models.news_report import ImpactTarget, NewsCategory, NewsEvent
from novae_api.providers.news.base import NewsItem
from novae_api.services.industry_catalog import IndustryDefinition, load_industry_catalog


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


class _StockTrieNode:
    __slots__ = ("children", "stocks")

    def __init__(self) -> None:
        self.children: dict[str, _StockTrieNode] = {}
        self.stocks: list[StockEntity] = []


STOCK_CODE_PATTERN = re.compile(r"(?<!\d)\d{6}(?!\d)")
SHORT_CJK_STOCK_NAME_PATTERN = re.compile(r"[\u3400-\u9fff]{1,4}")
STOCK_CONTEXT_KEYWORDS = (
    "股价",
    "股票",
    "个股",
    "涨停",
    "跌停",
    "公司",
    "公告",
    "业绩",
    "市值",
    "董事会",
    "股份",
    "证券",
    "上市",
    "披露",
    "表示",
    "宣布",
    "签署",
    "中标",
    "收购",
    "投资",
    "回购",
    "减持",
    "增持",
    "分红",
    "发行",
    "停牌",
    "复牌",
    "上调",
    "下调",
)


class StockEntityMatcher:
    def __init__(self, stocks: Iterable[StockEntity]) -> None:
        self._stocks = tuple(stocks)
        self._by_code = {stock.code: stock for stock in self._stocks}
        self._root = _StockTrieNode()
        for stock in self._stocks:
            name = stock.name.casefold().strip()
            if not name:
                continue
            node = self._root
            for character in name:
                node = node.children.setdefault(character, _StockTrieNode())
            node.stocks.append(stock)

    def match(self, text: str) -> tuple[StockEntity, ...]:
        normalized = text.casefold()
        explicit_codes = {
            code
            for code in STOCK_CODE_PATTERN.findall(normalized)
            if code in self._by_code
        }
        matched_codes = set(explicit_codes)
        has_stock_context = any(
            keyword in normalized for keyword in STOCK_CONTEXT_KEYWORDS
        )
        for start in range(len(normalized)):
            node = self._root
            for character in normalized[start:]:
                child = node.children.get(character)
                if child is None:
                    break
                node = child
                matched_codes.update(
                    stock.code
                    for stock in node.stocks
                    if stock.code in explicit_codes
                    or not SHORT_CJK_STOCK_NAME_PATTERN.fullmatch(stock.name)
                    or has_stock_context
                )
        return tuple(stock for stock in self._stocks if stock.code in matched_codes)


@dataclass(frozen=True, slots=True)
class TargetRule:
    id: str
    name: str
    keywords: tuple[str, ...]
    market: MarketCode | None = None


INDUSTRY_RULES = (
    TargetRule("memory-hbm", "存储与HBM", ("hbm", "dram", "nand", "存储芯片", "存储器")),
    TargetRule(
        "cpo-optics",
        "CPO与光通信",
        (
            "cpo optical",
            "cpo optics",
            "co-packaged optics",
            "co packaged optics",
            "cpo光",
            "cpo概念",
            "cpo板块",
            "光模块",
            "光通信",
            "光纤",
        ),
    ),
    TargetRule("ai-compute", "AI算力", ("gpu", "ai server", "ai服务器", "算力", "人工智能芯片")),
    TargetRule("semiconductor", "半导体", ("semiconductor", "chip", "半导体", "芯片", "先进制程")),
    TargetRule("data-center", "数据中心", ("data center", "datacenter", "数据中心", "云计算")),
    TargetRule("robotics", "机器人", ("robot", "机器人", "工业自动化")),
    TargetRule("ev-battery", "新能源汽车与电池", ("electric vehicle", "battery", "新能源汽车", "锂电池", "储能")),
    TargetRule("pharma", "医药生物", ("biotech", "pharma", "创新药", "医药", "医疗")),
)

COMMODITY_RULES = (
    TargetRule("PALM_OIL", "棕榈油", ("palm oil", "crude palm oil", "棕榈油", "棕油")),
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

RULE_TO_CATALOG_ID = {
    "memory-hbm": "hbm",
    "cpo-optics": "cpo",
    "ai-compute": "ai-compute",
    "semiconductor": "semiconductor",
    "data-center": "data-center",
    "robotics": "robotics",
    "ev-battery": "lithium-battery",
    "pharma": "biopharma",
    "BRENT": "oil-gas",
    "WTI": "oil-gas",
    "CRUDE": "oil-gas",
    "NATGAS": "oil-gas",
    "COPPER": "nonferrous",
    "GOLD": "gold",
    "SILVER": "gold",
}

ATTRIBUTION_VERBS = (
    "表示",
    "认为",
    "指出",
    "称",
    "预计",
    "发布研报",
    "研报",
    "建议",
    "分析",
)
ATTRIBUTION_INSTITUTION_MARKERS = ("证券", "投顾", "研究院", "期货", "基金")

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


def _keyword_matches(text: str, keyword: str) -> bool:
    normalized = keyword.casefold()
    if normalized.isascii():
        return bool(
            re.search(
                rf"(?<![a-z0-9]){re.escape(normalized)}(?![a-z0-9])",
                text,
            )
        )
    return normalized in text


def _rule_matches(text: str, rules: Iterable[TargetRule]) -> tuple[TargetRule, ...]:
    return tuple(
        rule
        for rule in rules
        if any(_keyword_matches(text, keyword) for keyword in rule.keywords)
    )


@lru_cache(maxsize=1)
def _catalog_industries() -> dict[str, IndustryDefinition]:
    catalog = load_industry_catalog()
    industries = {industry.id: industry for industry in catalog.global_industries}
    for category in catalog.ai_categories:
        industries.update({industry.id: industry for industry in category.industries})
    return industries


def _leader_targets(rules: Iterable[TargetRule]) -> tuple[ImpactTarget, ...]:
    industries = _catalog_industries()
    leaders: list[ImpactTarget] = []
    seen: set[str] = set()
    for rule in rules:
        industry = industries.get(RULE_TO_CATALOG_ID.get(rule.id, ""))
        if industry is None:
            continue
        constituents = sorted(
            (
                item
                for item in industry.constituents
                if item.instrument.market is MarketCode.A
            ),
            key=lambda item: item.role != "core",
        )
        for item in constituents:
            if item.instrument.symbol in seen:
                continue
            seen.add(item.instrument.symbol)
            leaders.append(
                ImpactTarget(
                    kind="stock",
                    id=item.instrument.symbol,
                    name=item.name,
                    market=MarketCode.A,
                    relation="inferred",
                )
            )
            if len(leaders) >= 3:
                return tuple(leaders)
    return tuple(leaders)


def _is_attribution_only(stock: StockEntity, text: str) -> bool:
    is_information_intermediary = any(
        marker in stock.name or marker in (stock.sector or "")
        for marker in ATTRIBUTION_INSTITUTION_MARKERS
    )
    if not is_information_intermediary:
        return False
    verbs = "|".join(re.escape(verb) for verb in ATTRIBUTION_VERBS)
    return bool(re.search(rf"{re.escape(stock.name.casefold())}\s*(?:{verbs})", text))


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
    stocks: StockEntityMatcher,
) -> NewsEvent | None:
    text = _combined_text(item)
    matched_stocks = stocks.match(text)
    industries = _rule_matches(text, INDUSTRY_RULES)
    commodities = _rule_matches(text, COMMODITY_RULES)
    indices = _rule_matches(text, INDEX_RULES)
    has_thematic_target = bool(industries or commodities or indices)
    stock_targets = tuple(
        ImpactTarget(
            kind="stock",
            id=stock.code,
            name=stock.name,
            market=stock.market,
            relation="explicit",
        )
        for stock in matched_stocks
        if not (has_thematic_target and _is_attribution_only(stock, text))
    )
    if stock_targets:
        category = NewsCategory.COMPANY
        targets = stock_targets
    else:
        if industries:
            category = NewsCategory.INDUSTRY_TECH
            targets = (
                tuple(_target_from_rule(rule, "industry") for rule in industries[:3])
                + _leader_targets(industries[:3])
            )
        elif commodities:
            category = NewsCategory.COMMODITY
            targets = (
                tuple(_target_from_rule(rule, "commodity") for rule in commodities[:3])
                + _leader_targets(commodities[:3])
            )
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
        summary=SPACE_PATTERN.sub(" ", summary).strip(),
        category=category,
        published_at=item.published_at,
        important=item.important,
        source_names=(item.source,),
        evidence_news_ids=(item.id,),
        classifications=item.classifications,
        targets=targets,
        translated=item.has_localized_content,
    )


def _similarity_text(item: NewsItem) -> str:
    text = _combined_text(item)
    tokens = [
        token
        for token in TOKEN_PATTERN.findall(text)
        if token not in STOP_TOKENS and not token.isdigit()
    ]
    return " ".join(tokens[:80])


def _similarity(left: str, right: str) -> float:
    left_tokens = set(left.split())
    right_tokens = set(right.split())
    if not left_tokens or not right_tokens:
        return 0.0
    jaccard = len(left_tokens & right_tokens) / len(left_tokens | right_tokens)
    sequence = SequenceMatcher(
        None,
        left,
        right,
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
            "translated": event.translated,
        }
    )


def build_news_events(
    items: Iterable[NewsItem],
    *,
    stocks: Iterable[StockEntity] = (),
) -> tuple[NewsEvent, ...]:
    matcher = StockEntityMatcher(stocks)
    accepted: list[tuple[NewsItem, NewsEvent, str]] = []
    indices_by_target: dict[tuple[tuple[str, str], ...], list[int]] = {}
    for item in sorted(items, key=lambda row: row.published_at, reverse=True):
        candidate = _candidate(item, matcher)
        if candidate is None:
            continue
        similarity_text = _similarity_text(item)
        target_key = tuple(
            sorted((target.kind, target.id) for target in candidate.targets)
        )
        target_indices = indices_by_target.setdefault(target_key, [])
        merged = False
        for index in reversed(target_indices):
            representative, event, representative_text = accepted[index]
            elapsed = (
                representative.published_at - item.published_at
            ).total_seconds()
            if elapsed > 90 * 60:
                break
            if _similarity(representative_text, similarity_text) >= 0.68:
                accepted[index] = (
                    representative,
                    _merge(event, candidate),
                    representative_text,
                )
                merged = True
                break
        if not merged:
            accepted.append((item, candidate, similarity_text))
            target_indices.append(len(accepted) - 1)

    events = [event for _, event, _ in accepted]
    events.sort(key=lambda event: (event.important, event.published_at), reverse=True)
    return tuple(events)
