from datetime import date, datetime, timezone

import pytest

from novae_api.models.market import BoardKind, BoardSnapshot
from novae_api.models.signals import SignalSnapshot
from novae_api.models.universe import StockMaster
from novae_api.providers.astock.ths import HotReason
from novae_api.providers.base import ProviderResult, SourceUnavailable
from novae_api.services.radar_enrichment import (
    AStockRadarRiskEnrichmentProvider,
    AStockRadarEnrichmentProvider,
    build_signal_enrichment,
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
            industry="银行",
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

    assert rows["600000.SH"].sector == "银行"
    assert rows["600000.SH"].sector_strength == 94.0
    assert rows["000001.SZ"].sector_strength == 50.0
    assert rows["300750.SZ"].sector_strength == 6.0
    assert rows["600000.SH"].fund_flow == 100.0
    assert rows["000001.SZ"].fund_flow == 50.0
    assert rows["300750.SZ"].fund_flow == 0.0
    assert rows["600519.SH"].sector_strength is None
    assert rows["600519.SH"].fund_flow is None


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

    def fetch(self):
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
