from datetime import date, datetime, timedelta, timezone

from novae_api.models.fundamentals import FundamentalProfile
from novae_api.models.market import KlineBar, Quote
from novae_api.models.signals import DragonTigerSummary, SignalSnapshot, UnlockSummary
from novae_api.providers.astock.cninfo import Announcement
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.news.base import NewsItem
from novae_api.services.diagnosis import DiagnosisInputs, DiagnosisService


NOW = datetime(2026, 7, 19, 2, 0, tzinfo=timezone.utc)


def bars(count: int = 260) -> list[KlineBar]:
    start = NOW - timedelta(days=count)
    rows: list[KlineBar] = []
    for index in range(count):
        close = 10 + index * 0.03
        rows.append(
            KlineBar(
                timestamp=start + timedelta(days=index),
                open=close - 0.05,
                high=close + 0.15,
                low=close - 0.15,
                close=close,
                volume=1_000_000 + index * 1_000,
            )
        )
    return rows


class StaticSource:
    def __init__(self, inputs: DiagnosisInputs) -> None:
        self.inputs = inputs
        self.calls = 0

    def load(self, symbol) -> DiagnosisInputs:
        self.calls += 1
        return self.inputs


def complete_inputs() -> DiagnosisInputs:
    symbol = normalize_symbol("600000")
    return DiagnosisInputs(
        symbol=symbol,
        name="浦发银行",
        quote=Quote(
            code="600000",
            exchange="SH",
            name="浦发银行",
            price=17.75,
            pct=1.2,
            pe_ttm=8.5,
            pb=0.7,
            volume_ratio=1.2,
            timestamp=NOW,
        ),
        bars=bars(),
        completed_through=date(2026, 7, 18),
        fundamentals=FundamentalProfile(
            report_period=date(2026, 3, 31),
            financial_periods=8,
            revenue_yoy=12,
            net_profit_yoy=18,
            debt_ratio=55,
            ocf_to_profit=110,
            roe=11,
            pe_ttm=8.5,
            pb=0.7,
        ),
        signal=SignalSnapshot(
            code="600000",
            exchange="SH",
            name="浦发银行",
            main_net_inflow=230_000_000,
            main_net_ratio=4.2,
        ),
        dragon_tiger=DragonTigerSummary(
            latest_date=date(2026, 7, 16),
            appearances_20d=1,
            net_buy=30_000_000,
            reasons=["日涨幅偏离值达到7%"],
        ),
        unlock=UnlockSummary(
            next_date=date(2026, 8, 1),
            ratio=1.2,
            max_ratio_date=date(2026, 8, 1),
        ),
        announcements=(
            Announcement(
                id="announcement-1",
                code="600000",
                title="2026年半年度业绩预增公告",
                published_at=NOW - timedelta(hours=4),
                category="业绩预告",
                url="https://example.com/announcement-1",
            ),
        ),
        news=(
            NewsItem(
                id="news-1",
                title="浦发银行数字金融业务增长",
                content="浦发银行披露数字金融业务收入增长。",
                published_at=NOW - timedelta(hours=2),
                important=True,
            ),
        ),
        available={
            "quote": True,
            "history": True,
            "fundamentals": True,
            "signals": True,
            "dragon_tiger": True,
            "unlock": True,
            "announcements": True,
            "news": True,
        },
        as_of={
            "quote": NOW,
            "history": NOW - timedelta(days=1),
            "fundamentals": NOW - timedelta(hours=1),
            "signals": NOW,
            "dragon_tiger": NOW,
            "unlock": NOW,
            "announcements": NOW,
            "news": NOW,
        },
    )


def test_diagnosis_returns_five_explainable_dimensions() -> None:
    source = StaticSource(complete_inputs())
    result = DiagnosisService(source=source, now=lambda: NOW).diagnose("600000")

    assert result.code == "600000"
    assert result.overall_score is not None
    assert [dimension.code.value for dimension in result.dimensions] == [
        "technical",
        "news",
        "fund_flow",
        "financial",
        "valuation",
    ]
    assert all(len(dimension.evidence) <= 3 for dimension in result.dimensions)
    assert result.technical is not None
    assert result.entry_plan is not None
    assert result.cached is False
    technical = next(
        dimension for dimension in result.dimensions if dimension.code.value == "technical"
    )
    assert technical.evidence[0] in {
        "趋势状态：多头",
        "趋势状态：空头",
        "趋势状态：震荡",
        "趋势状态：未知",
    }


def test_diagnosis_caches_recent_success_and_supports_manual_refresh() -> None:
    source = StaticSource(complete_inputs())
    service = DiagnosisService(source=source, now=lambda: NOW)

    first = service.diagnose("600000")
    cached = service.diagnose("600000")
    refreshed = service.diagnose("600000", force_refresh=True)

    assert first.cached is False
    assert cached.cached is True
    assert refreshed.cached is False
    assert source.calls == 2


def test_diagnosis_degrades_only_missing_dimensions() -> None:
    inputs = complete_inputs()
    inputs.fundamentals = None
    inputs.signal = None
    inputs.dragon_tiger = None
    inputs.unlock = None
    inputs.announcements = ()
    inputs.news = ()
    inputs.available.update(
        {
            "fundamentals": False,
            "signals": False,
            "dragon_tiger": False,
            "unlock": False,
            "announcements": False,
            "news": False,
        }
    )
    inputs.warnings.extend(["财务数据暂不可用", "消息数据暂不可用"])

    result = DiagnosisService(
        source=StaticSource(inputs),
        now=lambda: NOW,
    ).diagnose("600000")
    dimensions = {dimension.code.value: dimension for dimension in result.dimensions}

    assert dimensions["technical"].score is not None
    assert dimensions["news"].score is None
    assert dimensions["fund_flow"].score is None
    assert dimensions["financial"].score is None
    assert dimensions["valuation"].score is not None
    assert dimensions["news"].completeness_pct == 0
    assert result.warnings == ["财务数据暂不可用", "消息数据暂不可用"]
