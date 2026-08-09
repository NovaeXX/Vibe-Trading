from datetime import date, datetime, timezone

from novae_api.models.auction import (
    AuctionCandidate,
    AuctionFormalState,
    FinalAuctionSnapshot,
)
from novae_api.models.market import BoardKind, BoardSnapshot, MarketSentiment
from novae_api.models.signals import DragonTigerSummary, SignalSnapshot
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderResult
from novae_api.scoring.risk_gate import RiskInputs
from novae_api.services.auction_pipeline import AuctionSignalPipeline
from novae_api.services.auction_signal import AuctionSignalService
from novae_api.services.radar_enrichment import RadarEnrichment
from novae_api.storage.auction_signals import AuctionSignalStore
from novae_api.storage.database import Database


NOW = datetime(2026, 8, 3, 1, 25, 2, tzinfo=timezone.utc)


class Universe:
    calls = 0

    def build(self, trade_date):
        self.calls += 1
        return ProviderResult(
            source="test-pools",
            as_of=NOW,
            data=[
                AuctionCandidate(
                    code="600000",
                    exchange="SH",
                    name="浦发银行",
                    priority=0,
                    sources=["previous_limit_up", "hot_reason"],
                    industry="银行",
                    reason="银行板块政策与资金共振",
                    hot_rank=5,
                    previous_limit_days=3,
                    first_seal="09:35:00",
                    seal_fund=50_000_000,
                    break_times=0,
                    amount=1_000_000_000,
                    float_cap=2_000_000_000,
                    turnover=5,
                )
            ],
        )


class ProviderThatMustNotRun:
    def build(self, trade_date):
        raise AssertionError("persisted observation candidates must bypass universe build")


class FinalQuotes:
    def fetch_final(self, symbols, trade_date):
        return ProviderResult(
            source="test-final",
            as_of=NOW,
            data={
                "600000.SH": FinalAuctionSnapshot(
                    trade_date=trade_date,
                    source_timestamp=datetime(2026, 8, 3, 1, 25, tzinfo=timezone.utc),
                    price=10.42,
                    previous_close=10,
                    limit_up=11,
                    volume=8_000_000,
                    amount=80_000_000,
                    source="test-final",
                )
            },
        )


class Market:
    def fetch_sentiment(self, trade_date):
        current = trade_date == date(2026, 7, 31)
        return ProviderResult(
            source="test-sentiment",
            as_of=NOW,
            data=MarketSentiment(
                trade_date=trade_date,
                limit_up_count=80 if current else 60,
                broken_limit_count=8,
                limit_down_count=4,
                break_rate=10,
                max_streak=5,
                streak_ladder={1: 47, 2: 20, 3: 8, 4: 4, 5: 1},
            ),
        )

    def fetch_boards(self, kind, *, limit):
        assert kind is BoardKind.INDUSTRY
        return ProviderResult(
            source="test-boards",
            as_of=NOW,
            data=[
                BoardSnapshot(
                    rank=1,
                    kind=BoardKind.INDUSTRY,
                    code="BK0475",
                    name="银行Ⅱ",
                    pct=4,
                    main_net_ratio=5,
                ),
                BoardSnapshot(
                    rank=2,
                    kind=BoardKind.INDUSTRY,
                    code="BK0002",
                    name="医药",
                    pct=0.5,
                    main_net_ratio=0,
                ),
            ],
        )


class Signals:
    def fetch(self, symbols):
        return ProviderResult(
            source="test-signals",
            as_of=NOW,
            data={
                "600000.SH": SignalSnapshot(
                    code="600000",
                    exchange="SH",
                    name="浦发银行",
                    industry="银行",
                    main_net_ratio=4,
                )
            },
        )


class Risks:
    def fetch(self, securities, *, trade_date):
        return ProviderResult(
            source="test-risk",
            as_of=NOW,
            data={
                "600000.SH": RadarEnrichment(
                    risk=RiskInputs(risk_data_complete=True),
                    dragon_tiger=DragonTigerSummary(
                        latest_date=date(2026, 7, 31),
                        appearances_20d=1,
                        net_buy=5_000_000,
                        institutional_net=5_000_000,
                    ),
                )
            },
        )


def test_pipeline_assembles_sources_and_freezes_triggered_signal(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = AuctionSignalStore(database)
    pipeline = AuctionSignalPipeline(
        store=store,
        universe=Universe(),
        final_quotes=FinalQuotes(),
        market=Market(),
        signals=Signals(),
        risks=Risks(),
        signal_service=AuctionSignalService(
            store=store,
            strategy_version="auction-board-v1.0.0",
            now=lambda: NOW,
            id_factory=lambda: "signal-1",
        ),
        strategy_version="auction-board-v1.0.0",
    )

    frozen = pipeline.freeze(
        trade_date=date(2026, 8, 3),
        previous_trade_date=date(2026, 7, 31),
        prior_trade_date=date(2026, 7, 30),
    )

    assert len(frozen) == 1
    assert frozen[0].formal_state is AuctionFormalState.TRIGGERED
    assert frozen[0].breakdown.total >= 72


def test_pipeline_reuses_frozen_signals_without_provider_calls(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = AuctionSignalStore(database)
    universe = Universe()
    pipeline = AuctionSignalPipeline(
        store=store,
        universe=universe,
        final_quotes=FinalQuotes(),
        market=Market(),
        signals=Signals(),
        risks=Risks(),
        signal_service=AuctionSignalService(
            store=store,
            strategy_version="auction-board-v1.0.0",
            now=lambda: NOW,
            id_factory=lambda: "signal-1",
        ),
        strategy_version="auction-board-v1.0.0",
    )
    pipeline.freeze(
        trade_date=date(2026, 8, 3),
        previous_trade_date=date(2026, 7, 31),
        prior_trade_date=date(2026, 7, 30),
    )

    pipeline.freeze(
        trade_date=date(2026, 8, 3),
        previous_trade_date=date(2026, 7, 31),
        prior_trade_date=date(2026, 7, 30),
    )

    assert universe.calls == 1


def test_pipeline_freezes_the_persisted_observation_universe(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = AuctionSignalStore(database)
    pipeline = AuctionSignalPipeline(
        store=store,
        universe=ProviderThatMustNotRun(),
        final_quotes=FinalQuotes(),
        market=Market(),
        signals=Signals(),
        risks=Risks(),
        signal_service=AuctionSignalService(
            store=store,
            strategy_version="auction-board-v1.1.0",
            now=lambda: NOW,
            id_factory=lambda: "observation-signal-1",
        ),
        strategy_version="auction-board-v1.1.0",
    )
    observed = [
        Universe()
        .build(date(2026, 7, 31))
        .data[0]
        .model_copy(update={"sources": ["observation_pool"]})
    ]

    signals = pipeline.freeze(
        trade_date=date(2026, 8, 3),
        previous_trade_date=date(2026, 7, 31),
        prior_trade_date=date(2026, 7, 30),
        candidates=observed,
    )

    assert [signal.code for signal in signals] == ["600000"]
    assert signals[0].breakdown.sector_strength is not None
    assert signals[0].final_auction is not None
    assert signals[0].breakdown.inputs["candidate"]["sources"] == [
        "observation_pool"
    ]


def test_pipeline_prefers_same_source_signal_industry_for_board_mapping(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = AuctionSignalStore(database)
    pipeline = AuctionSignalPipeline(
        store=store,
        universe=ProviderThatMustNotRun(),
        final_quotes=FinalQuotes(),
        market=Market(),
        signals=Signals(),
        risks=Risks(),
        signal_service=AuctionSignalService(
            store=store,
            strategy_version="auction-board-v1.1.0",
            now=lambda: NOW,
            id_factory=lambda: "same-source-signal",
        ),
        strategy_version="auction-board-v1.1.0",
    )
    candidate = Universe().build(date(2026, 7, 31)).data[0].model_copy(
        update={"industry": "不兼容的候选行业名"}
    )

    signals = pipeline.freeze(
        trade_date=date(2026, 8, 3),
        previous_trade_date=date(2026, 7, 31),
        prior_trade_date=date(2026, 7, 30),
        candidates=[candidate],
    )

    assert signals[0].breakdown.sector_strength is not None
