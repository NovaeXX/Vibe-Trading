from datetime import date, datetime, timedelta, timezone

import pytest

from novae_api.models.universe import (
    LiquidityBasis,
    LiquidityMetric,
    SecurityMasterSnapshot,
    StockMaster,
    UniverseMember,
    UniverseSnapshot,
)
from novae_api.providers.base import ProviderResult
from novae_api.models.market import KlineBar
from novae_api.services.quant_candidates import (
    CandidateInputsIncomplete,
    QuantCandidateService,
)


SIGNAL_DATE = date(2026, 8, 25)
NOW = datetime(2026, 8, 25, 7, 10, tzinfo=timezone.utc)


def master(code: str = "600000", exchange: str = "SH") -> StockMaster:
    return StockMaster(
        code=code,
        exchange=exchange,
        name="浦发银行",
        board="main",
        kind="stock",
    )


class MasterStore:
    def current(self):
        record = master()
        return SecurityMasterSnapshot(
            snapshot_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            captured_at=NOW,
            source="tonghuasun_plugin",
            plugin_version="0.2.5",
            complete=True,
            partition_report={},
            record_count=1,
            content_sha256="a" * 64,
            records=[record],
            published_at=NOW,
        )


class Universe:
    def __init__(self, eligible: bool, *, as_of: datetime = NOW) -> None:
        self.eligible = eligible
        self.as_of = as_of

    def get_snapshot(self):
        record = master()
        return UniverseSnapshot(
            source="tonghuasun_plugin",
            as_of=self.as_of,
            total_count=1,
            eligible_count=int(self.eligible),
            members=[UniverseMember(
                security=record,
                liquidity=LiquidityMetric(
                    amount=300_000_000,
                    basis=LiquidityBasis.CURRENT_SESSION,
                ),
                eligible=self.eligible,
                exclusion_reasons=[] if self.eligible else ["risk_warning"],
            )],
        )


class Data:
    def __init__(self, bars: list[KlineBar] | None = None) -> None:
        self.requested_end_date = None
        self.bars = bars or []
        self.wencai_requested = False

    def daily_bars(self, symbol, *, end_date, limit):
        self.requested_end_date = end_date
        return ProviderResult(source="tonghuasun_plugin", as_of=NOW, data=self.bars)

    def industry_names(self, symbols):
        return {symbol.qualified: "银行" for symbol in symbols}

    def wencai_snapshot(self, query_text, *, signal_date):
        self.wencai_requested = True
        from novae_api.models.market import WencaiSnapshot

        return WencaiSnapshot(
            query_text=query_text,
            signal_date=signal_date,
            rows=[{"security": {"fullCode": "600000.SH"}}],
            source="tonghuasun_plugin",
            source_timestamp=NOW,
            freshness="fresh",
        )


class Store:
    def __init__(self) -> None:
        self.frozen = None

    def candidates_for(self, signal_date, *, strategy_version):
        return None

    def freeze(self, run, candidates, *, wencai):
        self.frozen = (run, candidates, wencai)
        return candidates


def service(
    *, eligible: bool, data: Data, universe_as_of: datetime = NOW,
    now: datetime = NOW,
) -> QuantCandidateService:
    return QuantCandidateService(
        security_master=MasterStore(),
        universe=Universe(eligible, as_of=universe_as_of),
        data=data,
        store=Store(),
        now=lambda: now,
    )


def test_candidate_requests_only_bars_completed_on_signal_date() -> None:
    data = Data()

    with pytest.raises(CandidateInputsIncomplete):
        service(eligible=True, data=data).generate(SIGNAL_DATE)

    assert data.requested_end_date == SIGNAL_DATE


def test_incomplete_bars_are_not_frozen_as_an_empty_run() -> None:
    data = Data()
    store = Store()
    candidate_service = QuantCandidateService(
        security_master=MasterStore(),
        universe=Universe(True),
        data=data,
        store=store,
        now=lambda: NOW,
    )

    with pytest.raises(CandidateInputsIncomplete):
        candidate_service.generate(SIGNAL_DATE)

    assert store.frozen is None


def test_disabled_wencai_cannot_bypass_risk_exclusion() -> None:
    data = Data()

    result = service(eligible=False, data=data).generate(SIGNAL_DATE)

    assert result == []
    assert data.requested_end_date is None
    assert data.wencai_requested is False


def test_same_day_generation_is_rejected_before_market_close() -> None:
    before_close = datetime(2026, 8, 25, 6, 59, tzinfo=timezone.utc)

    with pytest.raises(ValueError, match="after close"):
        service(eligible=True, data=Data(), now=before_close).generate(SIGNAL_DATE)


def test_universe_snapshot_must_belong_to_signal_date() -> None:
    previous_day = NOW - timedelta(days=1)

    with pytest.raises(ValueError, match="must belong to signal date"):
        service(
            eligible=True, data=Data(), universe_as_of=previous_day
        ).generate(SIGNAL_DATE)


def test_eligible_symbol_can_create_explainable_account_candidate() -> None:
    start = datetime(2026, 8, 6, 7, tzinfo=timezone.utc)
    bars = []
    for index in range(20):
        close = 10 + index * 0.05
        bars.append(KlineBar(
            timestamp=start + timedelta(days=index),
            open=close - 0.02,
            high=close + 0.2,
            low=close - 0.2,
            close=close,
            volume=10_000_000,
            amount=300_000_000,
        ))

    data = Data(bars)
    result = service(eligible=True, data=data).generate(SIGNAL_DATE)

    assert result
    assert all(candidate.reasons for candidate in result)
    assert all(not candidate.wencai_enhanced for candidate in result)
    assert all(candidate.industry == "银行" for candidate in result)
    assert data.wencai_requested is False
