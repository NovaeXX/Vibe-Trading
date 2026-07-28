from datetime import date, datetime, timedelta, timezone

from novae_api.models.fundamentals import FundamentalProfile
from novae_api.models.market import KlineBar, Quote
from novae_api.models.universe import (
    LiquidityBasis,
    LiquidityMetric,
    StockMaster,
    UniverseMember,
    UniverseSnapshot,
)
from novae_api.providers.base import ProviderResult
from novae_api.scoring.risk_gate import RiskInputs
from novae_api.services.multibagger_service import MultibaggerService
from novae_api.services.radar_service import RadarEnrichment


NOW = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)


class StaticUniverse:
    def get_snapshot(self, *, force_refresh: bool = False):
        members = []
        for index in range(5):
            code = f"60001{index}"
            quote = Quote(
                code=code,
                exchange="SH",
                name=f"成长样本{index}",
                price=20,
                pct=2,
                amount=800_000_000 - index * 50_000_000,
                turnover=2,
                pe_ttm=20 + index,
                pb=3,
                market_cap=20_000_000_000 + index * 2_000_000_000,
                timestamp=NOW,
            )
            members.append(
                UniverseMember(
                    security=StockMaster(
                        code=code,
                        exchange="SH",
                        name=f"成长样本{index}",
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


class RecordingFundamentals:
    def __init__(self) -> None:
        self.quick_calls = []
        self.deep_calls = []

    def _profile(self, code: str, quote: Quote, periods: int):
        index = int(code[-1])
        return ProviderResult(
            source="mootdx" if periods == 1 else "mootdx+sina",
            as_of=NOW,
            data=FundamentalProfile(
                report_period=date(2026, 3, 31) if periods > 1 else None,
                financial_periods=periods,
                revenue_yoy=30 - index,
                net_profit_yoy=35 - index,
                gross_margin=40,
                net_margin=15,
                debt_ratio=35,
                current_ratio=1.5,
                ocf_to_profit=120,
                roe=15,
                rd_ratio=6,
                pe_ttm=quote.pe_ttm,
                pb=quote.pb,
                market_cap=quote.market_cap,
                revenue=1000,
                net_profit=150,
                operating_cash_flow=180,
                missing_fields=[],
            ),
        )

    def quick(self, symbol, quote):
        self.quick_calls.append(symbol.qualified)
        return self._profile(symbol.code, quote, 1)

    def deep(self, symbol, quote):
        self.deep_calls.append(symbol.qualified)
        return self._profile(symbol.code, quote, 8)


class RecordingHistory:
    def __init__(self) -> None:
        self.calls = []

    def fetch_daily(self, symbol, *, limit: int):
        self.calls.append(symbol.qualified)
        bars = [
            KlineBar(
                timestamp=NOW - timedelta(days=90 - index),
                open=10 + index * 0.05,
                high=10.3 + index * 0.05,
                low=9.8 + index * 0.05,
                close=10.1 + index * 0.05,
                volume=1_000_000 + index * 20_000,
                amount=100_000_000,
            )
            for index in range(90)
        ]
        return ProviderResult(source="mootdx", as_of=NOW, data=bars)


class StaticEnrichment:
    def fetch(self, securities, *, trade_date: date):
        return ProviderResult(
            source="ths",
            as_of=NOW,
            data={
                security.qualified: RadarEnrichment(
                    sector="通信设备",
                    sector_strength=82,
                    catalyst=70,
                    catalyst_labels=("产业催化",),
                    risk=RiskInputs(risk_data_complete=True),
                )
                for security in securities
            },
        )


def test_multibagger_pipeline_limits_quick_and_deep_requests() -> None:
    fundamentals = RecordingFundamentals()
    history = RecordingHistory()
    service = MultibaggerService(
        universe=StaticUniverse(),
        fundamentals=fundamentals,
        history=history,
        enrichment=StaticEnrichment(),
        candidate_limit=3,
        deep_limit=2,
        top_n=2,
        now=lambda: NOW,
    )

    ranking = service.generate(previous_ranks={"600010": 4})

    assert len(fundamentals.quick_calls) == 3
    assert len(fundamentals.deep_calls) == 2
    assert len(history.calls) == 2
    assert ranking.candidate_count == 3
    assert ranking.deep_candidate_count == 2
    assert len(ranking.rows) == 2
    assert ranking.rows[0].rank_change == 3
    assert ranking.score_version == "potential-v1.2.0"
    assert all(row.sector == "通信设备" for row in ranking.rows)
    assert all(row.dimension_scores["industry_space"] == 82 for row in ranking.rows)


def test_multibagger_metadata_never_reports_a_future_source_timestamp() -> None:
    class FutureUniverse(StaticUniverse):
        def get_snapshot(self, *, force_refresh: bool = False) -> UniverseSnapshot:
            snapshot = super().get_snapshot(force_refresh=force_refresh)
            return snapshot.model_copy(update={"as_of": NOW + timedelta(hours=3)})

    service = MultibaggerService(
        universe=FutureUniverse(),
        fundamentals=RecordingFundamentals(),
        history=RecordingHistory(),
        enrichment=StaticEnrichment(),
        candidate_limit=3,
        deep_limit=2,
        top_n=2,
        now=lambda: NOW,
    )

    ranking = service.generate()

    assert ranking.meta.as_of == NOW
