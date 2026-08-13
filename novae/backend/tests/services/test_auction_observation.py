from datetime import date, datetime, timezone

from novae_api.models.auction import AuctionCandidate
from novae_api.models.market import BoardKind, BoardSnapshot, MarketSentiment, Quote
from novae_api.models.signals import DragonTigerSummary, SignalSnapshot
from novae_api.models.universe import StockMaster
from novae_api.providers.base import ProviderError, ProviderResult
from novae_api.scoring.risk_gate import RiskInputs
from novae_api.services.auction_observation import AuctionObservationService
from novae_api.services.radar_enrichment import RadarEnrichment
from novae_api.storage.auction_observations import AuctionObservationStore
from novae_api.storage.database import Database


NOW = datetime(2026, 8, 4, 8, tzinfo=timezone.utc)
TARGET = date(2026, 8, 5)
SOURCE = date(2026, 8, 4)


class Universe:
    def __init__(self, count: int = 35) -> None:
        self.calls = 0
        self.count = count

    def build(self, trade_date):
        self.calls += 1
        return ProviderResult(
            source="universe",
            as_of=NOW,
            warnings=("universe warning",),
            data=[
                AuctionCandidate(
                    code=f"600{i:03d}",
                    exchange="SH",
                    name=f"Stock {i}",
                    priority=i,
                    sources=["limit_up"],
                    industry="Industry I",
                    reason="A sufficiently detailed catalyst reason",
                    hot_rank=min(i + 1, 100),
                    previous_limit_days=5,
                    first_seal="09:31:00",
                    seal_fund=80_000_000,
                    break_times=0,
                    float_cap=1_000_000_000,
                    turnover=10,
                )
                for i in range(self.count)
            ],
        )


class Market:
    def fetch_sentiment(self, trade_date):
        return ProviderResult(
            source="market",
            as_of=NOW,
            data=MarketSentiment(
                trade_date=trade_date,
                limit_up_count=80,
                limit_down_count=4,
                break_rate=10,
                max_streak=5,
                streak_ladder={1: 30, 2: 20, 3: 10},
            ),
        )

    def fetch_boards(self, kind, *, limit):
        assert kind is BoardKind.INDUSTRY
        return ProviderResult(
            source="boards",
            as_of=NOW,
            data=[
                BoardSnapshot(
                    rank=1,
                    kind=BoardKind.INDUSTRY,
                    code="BK1",
                    name="Industry II",
                    pct=5,
                    main_net_ratio=5,
                )
            ],
        )


class Quotes:
    def __init__(self, caps: dict[str, float | None] | None = None) -> None:
        self.caps = caps or {}
        self.calls = 0

    def fetch_quotes(self, symbols):
        self.calls += 1
        return ProviderResult(
            source="quotes",
            as_of=NOW,
            data={
                symbol.qualified: Quote(
                    code=symbol.code,
                    exchange=symbol.exchange.value,
                    name=f"Stock {index}",
                    price=10,
                    float_market_cap=self.caps.get(symbol.qualified),
                    timestamp=NOW,
                )
                for index, symbol in enumerate(symbols)
            },
        )


class Signals:
    def fetch(self, symbols):
        return ProviderResult(
            source="signals",
            as_of=NOW,
            data={
                symbol.qualified: SignalSnapshot(
                    code=symbol.code,
                    exchange=symbol.exchange.value,
                    name=f"Stock {index}",
                    main_net_ratio=5,
                )
                for index, symbol in enumerate(symbols)
            },
        )


class Risks:
    def __init__(
        self,
        *,
        unavailable=False,
        blocked=False,
        dragon_tiger_available=True,
    ) -> None:
        self.unavailable = unavailable
        self.blocked = blocked
        self.dragon_tiger_available = dragon_tiger_available

    def fetch(self, securities: list[StockMaster], *, trade_date):
        if self.unavailable:
            raise ProviderError("risk source unavailable")
        return ProviderResult(
            source="risk",
            as_of=NOW,
            warnings=("risk warning",),
            data={
                f"{security.code}.{security.exchange}": RadarEnrichment(
                    risk=RiskInputs(
                        risk_data_complete=True,
                        major_reduction=True if self.blocked else None,
                        dragon_tiger_anomaly=(
                            False if self.dragon_tiger_available else None
                        ),
                    ),
                    dragon_tiger=(
                        DragonTigerSummary(
                            latest_date=SOURCE,
                            appearances_20d=1,
                            net_buy=3_000_000,
                            institutional_net=3_000_000,
                        )
                        if security.code != "600001"
                        else None
                    ),
                )
                for security in securities
            },
        )


def observation_service(
    tmp_path,
    *,
    universe=None,
    market=None,
    quotes=None,
    signals=None,
    risks=None,
):
    database = Database(tmp_path / "novae.db")
    database.initialize()
    universe = universe or Universe()
    return (
        AuctionObservationService(
            store=AuctionObservationStore(database),
            universe=universe,
            market=market or Market(),
            quotes=quotes or Quotes(),
            signals=signals or Signals(),
            risks=risks or Risks(),
            strategy_version="auction-board-v1.1.0",
            now=lambda: NOW,
            id_factory=lambda candidate: f"observation-{candidate.code}",
        ),
        universe,
    )


def test_ensure_caps_tiers_persists_warnings_and_reuses_existing_rows(tmp_path) -> None:
    service, universe = observation_service(tmp_path)

    rows = service.ensure(TARGET, SOURCE)
    repeated = service.ensure(TARGET, SOURCE)

    assert len([row for row in rows if row.tier.value == "core"]) <= 20
    assert len([row for row in rows if row.tier.value == "reserve"]) <= 50
    assert len(rows) <= 70
    assert repeated == rows
    assert universe.calls == 1
    assert "universe warning" in rows[0].evidence["providers"]["universe"]["warnings"]
    assert "risk warning" in rows[0].evidence["providers"]["risks"]["warnings"]
    assert rows[0].evidence["scoring_inputs"]["board_pct"] == 5
    assert any(row.dragon_tiger_state.value == "verified_not_listed" for row in rows)


def test_reserve_pool_can_expand_to_fifty_rows(tmp_path) -> None:
    service, _ = observation_service(
        tmp_path,
        universe=Universe(80),
        risks=Risks(unavailable=True),
    )

    rows = service.ensure(TARGET, SOURCE)

    assert len(rows) == 50
    assert all(row.tier.value == "reserve" for row in rows)


def test_large_float_cap_is_excluded_and_missing_cap_cannot_enter_core(tmp_path) -> None:
    candidates = Universe().build(SOURCE).data[:3]
    candidates = [
        candidates[0].model_copy(update={"float_cap": 50_000_000_001}),
        candidates[1].model_copy(update={"float_cap": None}),
        candidates[2].model_copy(update={"float_cap": None}),
    ]

    class CapUniverse:
        def build(self, trade_date):
            return ProviderResult(source="universe", as_of=NOW, data=candidates)

    quotes = Quotes(
        {
            candidates[1].qualified_symbol: 20_000_000_000,
            candidates[2].qualified_symbol: None,
        }
    )
    service, _ = observation_service(
        tmp_path,
        universe=CapUniverse(),
        quotes=quotes,
    )

    rows = service.ensure(TARGET, SOURCE)

    assert {row.candidate.code for row in rows} == {
        candidates[1].code,
        candidates[2].code,
    }
    enriched = next(row for row in rows if row.candidate.code == candidates[1].code)
    unknown = next(row for row in rows if row.candidate.code == candidates[2].code)
    assert enriched.candidate.float_cap == 20_000_000_000
    assert enriched.evidence["float_cap"]["known"] is True
    assert unknown.tier.value == "reserve"
    assert unknown.evidence["float_cap"]["known"] is False
    assert quotes.calls == 1


def test_all_large_caps_persist_an_empty_build_and_do_not_rebuild(tmp_path) -> None:
    candidate = Universe().build(SOURCE).data[0].model_copy(
        update={"float_cap": 50_000_000_001}
    )

    class LargeCapUniverse:
        def __init__(self):
            self.calls = 0

        def build(self, trade_date):
            self.calls += 1
            return ProviderResult(source="universe", as_of=NOW, data=[candidate])

    universe = LargeCapUniverse()
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = AuctionObservationStore(database)
    service = AuctionObservationService(
        store=store,
        universe=universe,
        market=Market(),
        quotes=Quotes(),
        signals=Signals(),
        risks=Risks(),
        strategy_version="auction-board-v1.1.0",
        now=lambda: NOW,
    )

    assert service.ensure(TARGET, SOURCE) == []
    assert service.ensure(TARGET, SOURCE) == []
    assert universe.calls == 1
    assert store.get_build_evidence(TARGET, "auction-board-v1.1.0")[
        "excluded_large_caps"
    ] == [candidate.qualified_symbol]


def test_unavailable_risk_source_keeps_eligible_rows_out_of_core(tmp_path) -> None:
    service, _ = observation_service(tmp_path, risks=Risks(unavailable=True))

    rows = service.ensure(TARGET, SOURCE)

    assert rows
    assert all(row.tier.value == "reserve" for row in rows)
    assert all(row.dragon_tiger_state.value == "unverified" for row in rows)


def test_partial_risk_success_with_unavailable_lhb_is_unverified(tmp_path) -> None:
    service, _ = observation_service(
        tmp_path,
        risks=Risks(dragon_tiger_available=False),
    )

    rows = service.ensure(TARGET, SOURCE)

    assert rows
    assert all(row.dragon_tiger_state.value == "unverified" for row in rows)
    assert all("dragon_tiger" in row.breakdown.missing_reasons for row in rows)
    assert all(row.evidence["dragon_tiger_source_available"] is False for row in rows)


def test_blocked_risk_remains_visible_as_reserve_not_core(tmp_path) -> None:
    service, _ = observation_service(tmp_path, risks=Risks(blocked=True))

    rows = service.ensure(TARGET, SOURCE)

    assert rows
    assert all(row.tier.value == "reserve" for row in rows)
    assert all(row.risk_gate.value == "blocked" for row in rows)
    assert all(row.evidence["raw_score"] >= 72 for row in rows)


def test_abbreviated_industries_group_by_resolved_board_code(tmp_path) -> None:
    candidates = Universe().build(SOURCE).data[:2]
    candidates = [
        candidates[0].model_copy(update={"industry": "Industry I"}),
        candidates[1].model_copy(update={"industry": "Industry II"}),
    ]

    class EquivalentUniverse:
        def build(self, trade_date):
            return ProviderResult(source="universe", as_of=NOW, data=candidates)

    service, _ = observation_service(tmp_path, universe=EquivalentUniverse())
    rows = service.ensure(TARGET, SOURCE)

    assert len(rows) == 2
    assert {row.evidence["sector"]["code"] for row in rows} == {"BK1"}
    assert {row.evidence["scoring_inputs"]["theme_limit_count"] for row in rows} == {2}
    assert {row.evidence["scoring_inputs"]["sector_leader_rank"] for row in rows} == {1, 2}


def test_ambiguous_industry_does_not_fabricate_board_grouping(tmp_path) -> None:
    candidates = [
        candidate.model_copy(update={"industry": "Industry"})
        for candidate in Universe().build(SOURCE).data[:2]
    ]

    class AmbiguousUniverse:
        def build(self, trade_date):
            return ProviderResult(source="universe", as_of=NOW, data=candidates)

    class AmbiguousMarket(Market):
        def fetch_boards(self, kind, *, limit):
            return ProviderResult(
                source="boards",
                as_of=NOW,
                data=[
                    BoardSnapshot(
                        rank=1,
                        kind=BoardKind.INDUSTRY,
                        code="BK1",
                        name="Industry Alpha",
                        pct=5,
                        main_net_ratio=5,
                    ),
                    BoardSnapshot(
                        rank=2,
                        kind=BoardKind.INDUSTRY,
                        code="BK2",
                        name="Industry Beta",
                        pct=4,
                        main_net_ratio=4,
                    ),
                ],
            )

    service, _ = observation_service(
        tmp_path,
        universe=AmbiguousUniverse(),
        market=AmbiguousMarket(),
    )
    rows = service.ensure(TARGET, SOURCE)

    assert len(rows) == 2
    assert all(row.evidence["sector"]["code"] is None for row in rows)
    assert all(row.evidence["scoring_inputs"]["theme_limit_count"] is None for row in rows)
    assert all(row.evidence["scoring_inputs"]["sector_leader_rank"] is None for row in rows)


def test_exact_candidate_industry_supplies_theme_evidence_when_board_mapping_fails(
    tmp_path,
) -> None:
    candidates = [
        candidate.model_copy(update={"industry": "化学制药"})
        for candidate in Universe().build(SOURCE).data[:2]
    ]

    class CandidateIndustryUniverse:
        def build(self, trade_date):
            return ProviderResult(source="universe", as_of=NOW, data=candidates)

    service, _ = observation_service(
        tmp_path,
        universe=CandidateIndustryUniverse(),
    )

    rows = service.ensure(TARGET, SOURCE)

    assert len(rows) == 2
    assert all(row.evidence["sector"]["code"] is None for row in rows)
    assert {row.evidence["scoring_inputs"]["theme_limit_count"] for row in rows} == {2}
    assert {row.evidence["scoring_inputs"]["sector_leader_rank"] for row in rows} == {1, 2}
    assert all(row.breakdown.sector_theme is not None for row in rows)


def test_observation_prefers_same_source_signal_industry(tmp_path) -> None:
    candidate = Universe().build(SOURCE).data[0].model_copy(
        update={"industry": "不兼容的候选行业名"}
    )

    class OneCandidateUniverse:
        def build(self, trade_date):
            return ProviderResult(source="universe", as_of=NOW, data=[candidate])

    class SameSourceSignals(Signals):
        def fetch(self, symbols):
            result = super().fetch(symbols)
            return ProviderResult(
                source=result.source,
                as_of=result.as_of,
                data={
                    key: value.model_copy(update={"industry": "Industry I"})
                    for key, value in result.data.items()
                },
                warnings=result.warnings,
            )

    service, _ = observation_service(
        tmp_path,
        universe=OneCandidateUniverse(),
        signals=SameSourceSignals(),
    )

    rows = service.ensure(TARGET, SOURCE)

    assert rows[0].evidence["sector"]["code"] == "BK1"
    assert rows[0].breakdown.sector_theme is not None
