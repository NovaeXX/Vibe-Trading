from datetime import date, datetime, timezone

import pytest

from novae_api.models.market import BoardKind, BoardSnapshot
from novae_api.models.signals import SignalSnapshot
from novae_api.models.universe import StockMaster
from novae_api.providers.astock.ths import HotReason
from novae_api.providers.astock.cninfo import Announcement
from novae_api.providers.base import ProviderResult, SourceUnavailable
from novae_api.scoring.risk_gate import RiskInputs
from novae_api.services.announcement_content import AnnouncementContent
from novae_api.services.radar_enrichment import (
    AStockAnnouncementRiskEnrichmentProvider,
    AStockRadarRiskEnrichmentProvider,
    AStockRadarEnrichmentProvider,
    RadarEnrichment,
    build_signal_enrichment,
    classify_announcement,
)

NOW = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)


def signal(
    code: str,
    exchange: str,
    *,
    industry: str | None,
    main_net_inflow: float | None,
    main_net_ratio: float | None,
) -> SignalSnapshot:
    return SignalSnapshot(
        code=code,
        exchange=exchange,
        name=code,
        industry=industry,
        price=10,
        pct=1,
        main_net_inflow=main_net_inflow,
        main_net_ratio=main_net_ratio,
    )


def board(
    rank: int,
    name: str,
    *,
    pct: float,
    up_count: int,
    down_count: int,
    leader_pct: float,
) -> BoardSnapshot:
    return BoardSnapshot(
        rank=rank,
        kind=BoardKind.INDUSTRY,
        code=f"BK{rank:04d}",
        name=name,
        pct=pct,
        up_count=up_count,
        down_count=down_count,
        leader=f"领涨{rank}",
        leader_pct=leader_pct,
    )


def test_signal_enrichment_scores_sector_and_fund_flow_without_fabrication() -> None:
    signals = {
        "600000.SH": signal(
            "600000",
            "SH",
            industry="银行Ⅱ",
            main_net_inflow=120_000_000,
            main_net_ratio=6,
        ),
        "000001.SZ": signal(
            "000001",
            "SZ",
            industry="软件开发",
            main_net_inflow=30_000_000,
            main_net_ratio=2,
        ),
        "300750.SZ": signal(
            "300750",
            "SZ",
            industry="电池",
            main_net_inflow=-20_000_000,
            main_net_ratio=-1,
        ),
        "600519.SH": signal(
            "600519",
            "SH",
            industry=None,
            main_net_inflow=None,
            main_net_ratio=None,
        ),
    }
    boards = [
        board(1, "银行", pct=2, up_count=8, down_count=2, leader_pct=5),
        board(2, "软件开发", pct=0, up_count=5, down_count=5, leader_pct=2),
        board(3, "电池", pct=-2, up_count=2, down_count=8, leader_pct=-1),
    ]

    rows = build_signal_enrichment(signals, boards)

    assert rows["600000.SH"].sector == "银行Ⅱ"
    assert rows["600000.SH"].sector_strength == 94.0
    assert rows["000001.SZ"].sector_strength == 50.0
    assert rows["300750.SZ"].sector_strength == 6.0
    assert rows["600000.SH"].fund_flow == 100.0
    assert rows["000001.SZ"].fund_flow == 50.0
    assert rows["300750.SZ"].fund_flow == 0.0
    assert rows["600519.SH"].sector_strength is None
    assert rows["600519.SH"].fund_flow is None


def test_signal_enrichment_resolves_unique_abbreviated_industry() -> None:
    signals = {
        "600000.SH": signal(
            "600000",
            "SH",
            industry="互联网电",
            main_net_inflow=100,
            main_net_ratio=5,
        )
    }
    boards = [
        board(
            1,
            "互联网电商",
            pct=1,
            up_count=7,
            down_count=3,
            leader_pct=2,
        )
    ]

    row = build_signal_enrichment(signals, boards)["600000.SH"]

    assert row.sector_strength == 56.0


def test_sector_strength_renormalizes_when_sina_has_no_breadth_counts() -> None:
    signals = {
        "600000.SH": signal(
            "600000",
            "SH",
            industry="银行",
            main_net_inflow=100,
            main_net_ratio=5,
        )
    }
    boards = [
        BoardSnapshot(
            rank=1,
            kind=BoardKind.INDUSTRY,
            code="hangye_ZJ66",
            name="银行",
            pct=1.4,
            leader="浦发银行",
            leader_pct=1.4,
        )
    ]

    row = build_signal_enrichment(signals, boards)["600000.SH"]

    assert row.sector_strength == 50.0


def test_signal_enrichment_merges_ths_catalyst_without_replacing_industry() -> None:
    signals = {
        "600000.SH": signal(
            "600000",
            "SH",
            industry="银行",
            main_net_inflow=100,
            main_net_ratio=5,
        )
    }
    boards = [board(1, "银行", pct=1, up_count=7, down_count=3, leader_pct=2)]
    hot_reasons = [
        HotReason(
            code="600000",
            exchange="SH",
            name="浦发银行",
            reason="金融科技+国企改革",
        )
    ]

    row = build_signal_enrichment(signals, boards, hot_reasons)["600000.SH"]

    assert row.sector == "银行"
    assert row.catalyst == 70.0
    assert row.catalyst_labels == ("金融科技", "国企改革")


class StaticSignals:
    def __init__(self, rows: dict[str, SignalSnapshot]) -> None:
        self.rows = rows

    def fetch(self, symbols):
        assert {symbol.qualified for symbol in symbols} <= set(self.rows)
        return ProviderResult(source="eastmoney-push2", as_of=NOW, data=self.rows)


class StaticBoards:
    def fetch_boards(self, kind: BoardKind, *, limit: int):
        assert kind is BoardKind.INDUSTRY
        assert limit == 100
        return ProviderResult(
            source="eastmoney",
            as_of=NOW,
            data=[board(1, "银行", pct=1, up_count=7, down_count=3, leader_pct=2)],
        )


class UnavailableHotReasons:
    def fetch_hot_reasons(self, trade_date: date):
        raise SourceUnavailable("ths unavailable")


def test_provider_filters_requested_stocks_and_keeps_core_data_when_ths_fails() -> None:
    signals = {
        "600000.SH": signal(
            "600000",
            "SH",
            industry="银行",
            main_net_inflow=100,
            main_net_ratio=5,
        ),
        "000001.SZ": signal(
            "000001",
            "SZ",
            industry="银行",
            main_net_inflow=50,
            main_net_ratio=2,
        ),
    }
    provider = AStockRadarEnrichmentProvider(
        signals=StaticSignals(signals),
        market=StaticBoards(),
        hot_reasons=UnavailableHotReasons(),
    )

    result = provider.fetch(
        [
            StockMaster(
                code="600000",
                exchange="SH",
                name="浦发银行",
                board="main",
                kind="equity",
            )
        ],
        trade_date=date(2026, 7, 10),
    )

    assert set(result.data) == {"600000.SH"}
    assert result.data["600000.SH"].fund_flow == 50.0
    assert result.data["600000.SH"].sector_strength is not None
    assert result.data["600000.SH"].catalyst is None
    assert result.source == "eastmoney-push2+eastmoney"
    assert result.warnings == ("题材数据不可用: ths unavailable",)


class StaticRiskSnapshots:
    def fetch_dragon_tiger(self, start_date: date, end_date: date):
        from novae_api.models.signals import DragonTigerSummary

        return ProviderResult(
            source="eastmoney-datacenter",
            as_of=NOW,
            data={
                "600000.SH": DragonTigerSummary(
                    latest_date=end_date,
                    appearances_20d=3,
                    net_buy=-80_000_000,
                    turnover=12,
                    reasons=["连续上榜"],
                    anomaly=True,
                )
            },
        )

    def fetch_unlocks(self, trade_date: date):
        from novae_api.models.signals import UnlockSummary

        return ProviderResult(
            source="eastmoney-datacenter",
            as_of=NOW,
            data={
                "600000.SH": UnlockSummary(
                    next_date=date(2026, 7, 20),
                    ratio=22,
                    max_ratio_date=date(2026, 8, 1),
                    shares=30_000_000,
                    stock_type="首发原股东限售股份",
                )
            },
        )


def test_risk_provider_maps_dragon_tiger_and_unlock_into_gate_inputs() -> None:
    provider = AStockRadarRiskEnrichmentProvider(snapshots=StaticRiskSnapshots())
    result = provider.fetch(
        [
            StockMaster(
                code="600000",
                exchange="SH",
                name="浦发银行",
                board="main",
                kind="equity",
            )
        ],
        trade_date=date(2026, 7, 10),
    )

    row = result.data["600000.SH"]
    assert row.dragon_tiger is not None
    assert row.dragon_tiger.anomaly is True
    assert row.unlock is not None
    assert row.risk.dragon_tiger_anomaly is True
    assert row.risk.unlock_ratio == 22
    assert row.risk.risk_data_complete is False


class UnavailableRiskSnapshots:
    def fetch_dragon_tiger(self, start_date: date, end_date: date):
        raise SourceUnavailable("dragon unavailable")

    def fetch_unlocks(self, trade_date: date):
        raise SourceUnavailable("unlock unavailable")


def test_risk_provider_reports_expected_provider_error_when_all_sources_fail() -> None:
    provider = AStockRadarRiskEnrichmentProvider(
        snapshots=UnavailableRiskSnapshots()
    )

    with pytest.raises(SourceUnavailable, match="risk snapshots are unavailable"):
        provider.fetch([], trade_date=date(2026, 7, 10))


def risk_announcement(title: str = "股东减持计划公告") -> Announcement:
    return Announcement(
        id="risk-1",
        code="600000",
        title=title,
        published_at=NOW,
        url="https://www.cninfo.com.cn/new/disclosure/detail?annoId=risk-1",
        pdf_url="https://static.cninfo.com.cn/finalpage/risk-1.PDF",
    )


def test_announcement_title_keyword_is_caution_without_blocking_evidence() -> None:
    classification = classify_announcement(risk_announcement(), content=None)

    assert classification.summary.risk_level == "caution"
    assert classification.summary.parse_status == "metadata"
    assert classification.major_reduction is None
    assert classification.regulatory_severe is None
    assert classification.complete is False


def test_announcement_full_text_can_confirm_major_reduction() -> None:
    content = AnnouncementContent(
        announcement_id="risk-1",
        status="ready",
        text="本次拟减持股份数量不超过公司总股本的12.5%。",
        source_url="https://static.cninfo.com.cn/finalpage/risk-1.PDF",
        parsed_at=NOW,
    )

    classification = classify_announcement(risk_announcement(), content=content)

    assert classification.summary.risk_level == "blocked"
    assert classification.summary.parse_status == "ready"
    assert classification.major_reduction is True
    assert classification.regulatory_severe is False
    assert classification.complete is True


class StaticAnnouncementService:
    def list_risks(self, symbols, *, start_date: date, end_date: date):
        assert [symbol.qualified for symbol in symbols] == ["600000.SH"]
        return ProviderResult(
            source="cninfo",
            as_of=NOW,
            data={"600000.SH": [risk_announcement()]},
        )

    def read(self, announcement_id: str):
        assert announcement_id == "risk-1"
        return AnnouncementContent(
            announcement_id="risk-1",
            status="ready",
            text="本次拟减持股份数量不超过公司总股本的12.5%。",
            source_url="https://static.cninfo.com.cn/finalpage/risk-1.PDF",
            parsed_at=NOW,
        )


def test_announcement_risk_provider_only_blocks_after_full_text_confirmation() -> None:
    provider = AStockAnnouncementRiskEnrichmentProvider(
        announcements=StaticAnnouncementService(),
        lookback_days=10,
        max_full_text=10,
    )

    result = provider.fetch(
        [
            StockMaster(
                code="600000",
                exchange="SH",
                name="浦发银行",
                board="main",
                kind="equity",
            )
        ],
        trade_date=date(2026, 7, 10),
    )

    row = result.data["600000.SH"]
    assert row.risk.major_reduction is True
    assert row.risk.regulatory_severe is False
    assert row.risk.risk_data_complete is True
    assert row.announcements[0].risk_level == "blocked"


class StaticAnnouncementEnrichment:
    def fetch(self, securities, *, trade_date: date):
        classification = classify_announcement(
            risk_announcement("关于日常经营事项的公告"),
            content=AnnouncementContent(
                announcement_id="risk-1",
                status="ready",
                text="本公告不涉及减持、立案或行政处罚事项。",
                source_url="https://static.cninfo.com.cn/finalpage/risk-1.PDF",
                parsed_at=NOW,
            ),
        )
        return ProviderResult(
            source="cninfo",
            as_of=NOW,
            data={
                security.qualified: RadarEnrichment(
                    risk=RiskInputs(
                        major_reduction=False,
                        regulatory_severe=False,
                        risk_data_complete=True,
                    ),
                    announcements=(classification.summary,),
                )
                for security in securities
            },
        )


class StaticCandidateSignalEnrichment:
    def fetch(self, securities, *, trade_date: date):
        return ProviderResult(
            source="eastmoney-push2+eastmoney",
            as_of=NOW,
            data={
                security.qualified: RadarEnrichment(
                    sector="银行",
                    sector_strength=82,
                    fund_flow=76,
                )
                for security in securities
            },
        )


def test_combined_risk_is_complete_only_when_announcement_check_succeeds() -> None:
    provider = AStockRadarRiskEnrichmentProvider(
        snapshots=StaticRiskSnapshots(),
        announcements=StaticAnnouncementEnrichment(),
        signals=StaticCandidateSignalEnrichment(),
    )

    result = provider.fetch(
        [
            StockMaster(
                code="600000",
                exchange="SH",
                name="浦发银行",
                board="main",
                kind="equity",
            )
        ],
        trade_date=date(2026, 7, 10),
    )

    row = result.data["600000.SH"]
    assert row.risk.unlock_ratio == 22
    assert row.risk.dragon_tiger_anomaly is True
    assert row.risk.major_reduction is False
    assert row.risk.risk_data_complete is True
    assert row.sector == "银行"
    assert row.sector_strength == 82
    assert row.fund_flow == 76
    assert len(row.announcements) == 1
