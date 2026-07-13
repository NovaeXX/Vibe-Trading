import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterable

from novae_api.providers.news.base import NewsItem


CJK_PATTERN = re.compile(r"[\u3400-\u9fff]")


@dataclass(frozen=True, slots=True)
class StockReference:
    code: str
    name: str
    sector: str | None
    score: float
    confidence: float
    risk_gate: str


@dataclass(frozen=True, slots=True)
class RelatedStock:
    code: str
    name: str
    sector: str | None
    score: float
    confidence: float
    risk_gate: str
    evidence_count: int
    relation: str


@dataclass(frozen=True, slots=True)
class NewsCluster:
    label: str
    news_count: int
    important_count: int
    representative_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NewsAnalysis:
    total_count: int
    important_count: int
    untranslated_count: int
    theme_counts: dict[str, int]
    sector_counts: dict[str, int]
    clusters: tuple[NewsCluster, ...]
    explicit_stocks: tuple[RelatedStock, ...]
    sector_candidates: tuple[RelatedStock, ...]
    important_news: tuple[NewsItem, ...]


@dataclass(frozen=True, slots=True)
class ThemeRule:
    label: str
    keywords: tuple[str, ...]
    sectors: tuple[str, ...]


THEME_RULES = (
    ThemeRule(
        "半导体与人工智能",
        ("半导体", "芯片", "人工智能", "ai ", " ai", "chip", "semiconductor", "gpu"),
        ("半导体", "电子", "计算机"),
    ),
    ThemeRule(
        "新能源与电力设备",
        ("锂电", "储能", "光伏", "新能源车", "electric vehicle", "battery", "solar"),
        ("电力设备", "汽车", "公用事业"),
    ),
    ThemeRule(
        "能源与地缘风险",
        ("原油", "天然气", "伊朗", "俄罗斯", "中东", "oil", "brent", "iran", "russia", "opec"),
        ("石油石化", "煤炭", "国防军工"),
    ),
    ThemeRule(
        "有色金属与贵金属",
        ("黄金", "铜", "铝", "稀土", "gold", "copper", "metal"),
        ("有色金属",),
    ),
    ThemeRule(
        "医药与医疗",
        ("医药", "医疗", "创新药", "pharma", "biotech", "drug"),
        ("医药生物",),
    ),
    ThemeRule(
        "地产与金融",
        ("房地产", "地产", "银行", "券商", "证券", "property", "banking"),
        ("房地产", "银行", "非银金融"),
    ),
    ThemeRule(
        "消费与品牌",
        ("消费", "食品", "白酒", "零售", "consumer", "retail"),
        ("食品饮料", "商贸零售"),
    ),
    ThemeRule(
        "机器人与高端制造",
        ("机器人", "工业母机", "自动化", "robot", "automation"),
        ("机械设备",),
    ),
    ThemeRule(
        "贸易与出口链",
        ("关税", "出口", "贸易", "tariff", "export", "trade"),
        ("家用电器", "汽车", "电子"),
    ),
    ThemeRule(
        "宏观与利率",
        ("央行", "利率", "降息", "加息", "通胀", "fed", "fomc", "interest rate", "inflation", "cpi"),
        ("银行", "非银金融"),
    ),
)


def _combined_text(item: NewsItem) -> str:
    return " ".join(
        value for value in (item.title_cn, item.content_cn, item.title, item.content) if value
    ).casefold()


def _matching_rules(text: str) -> tuple[ThemeRule, ...]:
    return tuple(
        rule
        for rule in THEME_RULES
        if any(keyword.casefold() in text for keyword in rule.keywords)
    )


def _stock_matches_sector(stock: StockReference, sectors: Iterable[str]) -> bool:
    if not stock.sector:
        return False
    normalized = stock.sector.replace(" ", "")
    return any(
        sector.replace(" ", "") in normalized
        or normalized in sector.replace(" ", "")
        for sector in sectors
    )


def analyze_news(
    items: Iterable[NewsItem],
    *,
    stocks: Iterable[StockReference] = (),
) -> NewsAnalysis:
    news = tuple(items)
    references = tuple(stocks)
    theme_counts: Counter[str] = Counter()
    sector_counts: Counter[str] = Counter()
    cluster_items: dict[str, list[NewsItem]] = defaultdict(list)
    explicit_evidence: Counter[str] = Counter()

    for item in news:
        text = _combined_text(item)
        rules = _matching_rules(text)
        primary_label = rules[0].label if rules else "其他市场信息"
        cluster_items[primary_label].append(item)
        for rule in rules:
            theme_counts[rule.label] += 1
            sector_counts.update(rule.sectors)
        for stock in references:
            if stock.code in text or stock.name.casefold() in text:
                explicit_evidence[stock.code] += 1

    clusters = [
        NewsCluster(
            label=label,
            news_count=len(rows),
            important_count=sum(1 for row in rows if row.important),
            representative_ids=tuple(
                row.id
                for row in sorted(
                    rows,
                    key=lambda row: (row.important, row.published_at),
                    reverse=True,
                )[:3]
            ),
        )
        for label, rows in cluster_items.items()
    ]
    clusters.sort(
        key=lambda cluster: (
            cluster.news_count,
            cluster.important_count,
            cluster.label,
        ),
        reverse=True,
    )

    by_code = {stock.code: stock for stock in references}
    explicit = [
        RelatedStock(
            code=stock.code,
            name=stock.name,
            sector=stock.sector,
            score=stock.score,
            confidence=stock.confidence,
            risk_gate=stock.risk_gate,
            evidence_count=count,
            relation="新闻直接提及",
        )
        for code, count in explicit_evidence.items()
        if (stock := by_code.get(code)) is not None
    ]
    explicit.sort(key=lambda row: (row.evidence_count, row.score), reverse=True)
    explicit_codes = {row.code for row in explicit}

    affected_sectors = tuple(sector_counts)
    inferred = [
        RelatedStock(
            code=stock.code,
            name=stock.name,
            sector=stock.sector,
            score=stock.score,
            confidence=stock.confidence,
            risk_gate=stock.risk_gate,
            evidence_count=max(
                (
                    count
                    for sector, count in sector_counts.items()
                    if _stock_matches_sector(stock, (sector,))
                ),
                default=0,
            ),
            relation="板块关联",
        )
        for stock in references
        if stock.code not in explicit_codes
        and _stock_matches_sector(stock, affected_sectors)
    ]
    inferred.sort(key=lambda row: (row.evidence_count, row.score), reverse=True)

    important_news = sorted(
        news,
        key=lambda row: (
            row.important,
            len(_matching_rules(_combined_text(row))),
            row.published_at,
        ),
        reverse=True,
    )[:20]
    return NewsAnalysis(
        total_count=len(news),
        important_count=sum(1 for item in news if item.important),
        untranslated_count=sum(
            1 for item in news if not CJK_PATTERN.search(_combined_text(item))
        ),
        theme_counts=dict(theme_counts.most_common()),
        sector_counts=dict(sector_counts.most_common()),
        clusters=tuple(clusters),
        explicit_stocks=tuple(explicit[:20]),
        sector_candidates=tuple(inferred[:20]),
        important_news=tuple(important_news),
    )
