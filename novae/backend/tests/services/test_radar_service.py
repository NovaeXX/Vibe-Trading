from datetime import date, datetime, timedelta, timezone

from novae_api.models.market import KlineBar, Quote
from novae_api.models.universe import (
    LiquidityBasis,
    LiquidityMetric,
    StockMaster,
    UniverseMember,
    UniverseSnapshot,
)
from novae_api.providers.astock.ths import HotReason
from novae_api.providers.base import ProviderResult
from novae_api.scoring.risk_gate import RiskInputs
from novae_api.services.radar_service import (
    RadarEnrichment,
    RadarService,
    ThsRadarEnrichmentProvider,
)


NOW = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)


def bars() -> list[KlineBar]:
    return [
        KlineBar(
            timestamp=NOW - timedelta(days=90 - index),
            open=10 + index * 0.05,
            high=10.3 + index * 0.05,
            low=9.8 + index * 0.05,
            close=10.1 + index * 0.05,
            volume=1_000_000 + index * 20_000,
            amount=100_000_000 + index * 2_000_000,
        )
        for index in range(90)
    ]


class StaticUniverse:
    def get_snapshot(self, *, force_refresh: bool = False) -> UniverseSnapshot:
        members = []
        for index in range(5):
            code = f"60000{index}"
            quote = Quote(
                code=code,
                exchange="SH",
                name=f"样本{index}",
                price=15 - index * 0.2,
                pct=5 - index,
                amount=1_000_000_000 - index * 100_000_000,
                turnover=3,
                volume_ratio=1.5,
                limit_up=20,
                timestamp=NOW,
            )
            members.append(
                UniverseMember(
                    security=StockMaster(
                        code=code,
                        exchange="SH",
                        name=f"样本{index}",
                        board="main",
                        kind="equity",
                        list_date=date(2020, 1, 1),
                    ),
                    quote=quote,
                    liquidity=LiquidityMetric(
                        amount=quote.amount,
                        basis=LiquidityBasis.CURRENT_SESSION,
                    ),
                    eligible=True,
                )
            )
        return UniverseSnapshot(
            source="cninfo+tencent",
            as_of=NOW,
            total_count=5,
            eligible_count=5,
            members=members,
        )


class RecordingHistory:
    def __init__(self) -> None:
        self.calls = []

    def fetch_daily(self, symbol, *, limit: int):
        self.calls.append(symbol.qualified)
        return ProviderResult(source="mootdx", as_of=NOW, data=bars())


class StaticEnrichment:
    def fetch(self, securities, *, trade_date: date):
        return ProviderResult(
            source="ths",
            as_of=NOW,
            data={
                security.qualified: RadarEnrichment(
                    catalyst=70,
                    catalyst_labels=("题材催化",),
                    risk=RiskInputs(
                        major_reduction=security.code == "600000",
                        risk_data_complete=True,
                    ),
                )
                for security in securities
            },
        )


class RecordingRiskEnrichment:
    def __init__(self) -> None:
        self.codes: list[str] = []

    def fetch(self, securities, *, trade_date: date):
        self.codes = [security.qualified for security in securities]
        return ProviderResult(
            source="risk-snapshot",
            as_of=NOW,
            data={
                security.qualified: RadarEnrichment(
                    risk=RiskInputs(risk_data_complete=True)
                )
                for security in securities
            },
        )


def test_radar_pipeline_only_enriches_light_candidates_and_excludes_blocked() -> None:
    history = RecordingHistory()
    service = RadarService(
        universe=StaticUniverse(),
        history=history,
        enrichment=StaticEnrichment(),
        candidate_limit=3,
        top_n=2,
        now=lambda: NOW,
    )

    ranking = service.generate(previous_ranks={"600001": 5})

    assert history.calls == ["600000.SH", "600001.SH", "600002.SH"]
    assert ranking.universe_count == 5
    assert ranking.candidate_count == 3
    assert ranking.blocked_count == 1
    assert [row.code for row in ranking.rows] == ["600001", "600002"]
    assert ranking.rows[0].rank_change == 4
    assert all(row.timing_score is None for row in ranking.rows)
    assert all(row.opportunity is not None for row in ranking.rows)
    assert all(
        row.opportunity.current_opportunity_score
        == row.opportunity.base_value_score
        for row in ranking.rows
        if row.opportunity is not None
    )
    assert all(row.technical is not None for row in ranking.rows)
    assert all(row.technical.rsi14 is not None for row in ranking.rows if row.technical)
    assert ranking.market_heat is not None
    assert ranking.market_heat.score is not None
    assert ranking.score_version == "radar-v2.1.0"
    assert ranking.shadow_strategy_version == "atr-rsi-fibonacci-entry-v2.1.0"
    assert [
        row.opportunity.current_opportunity_score
        for row in ranking.rows
        if row.opportunity is not None
    ] == sorted(
        (
            row.opportunity.current_opportunity_score
            for row in ranking.rows
            if row.opportunity is not None
        ),
        reverse=True,
    )


def test_radar_fetches_deep_risk_only_for_light_candidates() -> None:
    risk = RecordingRiskEnrichment()
    service = RadarService(
        universe=StaticUniverse(),
        history=RecordingHistory(),
        enrichment=StaticEnrichment(),
        risk_enrichment=risk,
        candidate_limit=3,
        top_n=2,
        now=lambda: NOW,
    )

    service.generate()

    assert risk.codes == ["600000.SH", "600001.SH", "600002.SH"]


class CompleteSignalEnrichment:
    def fetch(self, securities, *, trade_date: date):
        return ProviderResult(
            source="eastmoney-push2+eastmoney+ths",
            as_of=NOW,
            data={
                security.qualified: RadarEnrichment(
                    sector="银行",
                    sector_strength=80,
                    fund_flow=70,
                    catalyst=65,
                    risk=RiskInputs(risk_data_complete=True),
                )
                for security in securities
            },
        )


def test_radar_reports_structured_dimension_coverage() -> None:
    service = RadarService(
        universe=StaticUniverse(),
        history=RecordingHistory(),
        enrichment=CompleteSignalEnrichment(),
        candidate_limit=3,
        top_n=2,
        now=lambda: NOW,
    )

    ranking = service.generate()

    quality = ranking.data_quality
    assert quality.dimensions["sector_strength"].available_count == 2
    assert quality.dimensions["sector_strength"].coverage_pct == 100
    assert quality.dimensions["fund_flow"].available_count == 2
    assert "sector_strength" in quality.complete_dimensions
    assert "fund_flow" not in quality.missing_dimensions


def test_radar_excludes_candidate_missing_core_trend_from_rows() -> None:
    class MissingTrendHistory:
        def fetch_daily(self, symbol, *, limit: int):
            data = bars()[:19] if symbol.code == "600001" else bars()
            return ProviderResult(source="mootdx", as_of=NOW, data=data)

    service = RadarService(
        universe=StaticUniverse(),
        history=MissingTrendHistory(),
        enrichment=CompleteSignalEnrichment(),
        candidate_limit=3,
        top_n=3,
        now=lambda: NOW,
    )

    ranking = service.generate()

    assert "600001" not in [row.code for row in ranking.rows]
    assert "trend_structure" in ranking.data_quality.missing_dimensions
    assert ranking.data_quality.dimensions["trend_structure"].degraded is True
    assert ranking.data_quality.dimensions["trend_structure"].reason is not None


def test_radar_counts_blocked_candidate_missing_a_core_dimension() -> None:
    class MissingTrendHistory:
        def fetch_daily(self, symbol, *, limit: int):
            data = bars()[:19] if symbol.code == "600000" else bars()
            return ProviderResult(source="mootdx", as_of=NOW, data=data)

    service = RadarService(
        universe=StaticUniverse(),
        history=MissingTrendHistory(),
        enrichment=StaticEnrichment(),
        candidate_limit=3,
        top_n=3,
        now=lambda: NOW,
    )

    ranking = service.generate()

    assert "600000" not in [row.code for row in ranking.rows]
    assert ranking.blocked_count == 1


def test_ths_success_marks_non_hot_stocks_as_observed_zero_catalyst() -> None:
    class StaticThs:
        def fetch_hot_reasons(self, trade_date: date):
            return ProviderResult(
                source="ths",
                as_of=NOW,
                data=[
                    HotReason(
                        code="600000",
                        exchange="SH",
                        name="样本0",
                        reason="芯片+国产替代",
                    )
                ],
            )

    securities = [member.security for member in StaticUniverse().get_snapshot().members[:2]]
    result = ThsRadarEnrichmentProvider(StaticThs()).fetch(
        securities,
        trade_date=date(2026, 7, 10),
    )

    assert result.data["600000.SH"].catalyst == 70
    assert result.data["600001.SH"].catalyst == 0
    assert result.data["600001.SH"].catalyst_labels == ()


def test_radar_metadata_never_reports_a_future_source_timestamp() -> None:
    class FutureUniverse(StaticUniverse):
        def get_snapshot(self, *, force_refresh: bool = False) -> UniverseSnapshot:
            snapshot = super().get_snapshot(force_refresh=force_refresh)
            return snapshot.model_copy(update={"as_of": NOW + timedelta(hours=3)})

    service = RadarService(
        universe=FutureUniverse(),
        history=RecordingHistory(),
        enrichment=StaticEnrichment(),
        candidate_limit=3,
        top_n=2,
        now=lambda: NOW,
    )

    ranking = service.generate()

    assert ranking.meta.as_of == NOW


def test_history_quality_explains_sample_threshold_instead_of_source_failure() -> None:
    class ShortHistory:
        def fetch_daily(self, symbol, *, limit: int):
            return ProviderResult(source="mootdx", as_of=NOW, data=bars()[:40])

    service = RadarService(
        universe=StaticUniverse(),
        history=ShortHistory(),
        enrichment=CompleteSignalEnrichment(),
        candidate_limit=3,
        top_n=2,
        now=lambda: NOW,
    )

    ranking = service.generate()

    quality = ranking.data_quality.dimensions["historical_performance"]
    assert quality.degraded is True
    assert quality.reason is not None
    assert "30 次" in quality.reason
    assert "并非 K 线缺失" in quality.reason


def test_intraday_radar_excludes_the_incomplete_current_daily_bar() -> None:
    intraday_now = NOW.replace(hour=2)

    class HistoryWithIncompleteBar(RecordingHistory):
        def fetch_daily(self, symbol, *, limit: int):
            result = super().fetch_daily(symbol, limit=limit)
            incomplete = KlineBar(
                timestamp=NOW,
                open=99,
                high=101,
                low=98,
                close=100,
                volume=99_000_000,
                amount=9_900_000_000,
            )
            return ProviderResult(
                source=result.source,
                as_of=result.as_of,
                data=[*result.data, incomplete],
                warnings=result.warnings,
            )

    baseline = RadarService(
        universe=StaticUniverse(),
        history=RecordingHistory(),
        enrichment=StaticEnrichment(),
        candidate_limit=3,
        top_n=2,
        now=lambda: intraday_now,
    ).generate()
    with_incomplete = RadarService(
        universe=StaticUniverse(),
        history=HistoryWithIncompleteBar(),
        enrichment=StaticEnrichment(),
        candidate_limit=3,
        top_n=2,
        now=lambda: intraday_now,
    ).generate()

    assert [row.opportunity for row in with_incomplete.rows] == [
        row.opportunity for row in baseline.rows
    ]
    assert all(
        row.technical is not None
        and row.technical.as_of is not None
        and row.technical.as_of.date() < intraday_now.date()
        for row in with_incomplete.rows
    )
