from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from novae_api.api.routes import radar as radar_route
from novae_api.main import app
from novae_api.models.common import (
    CacheState,
    DataMeta,
    JobState,
    JobStatus,
    MarketPhase,
    RiskGate,
)
from novae_api.models.market import LiveQuoteBatch, Quote
from novae_api.models.radar import (
    DimensionQuality,
    EntryPlan,
    EntryState,
    HistoricalPerformance,
    OpportunityScoreSnapshot,
    RadarDataQuality,
    RadarRanking,
    RadarRow,
    TechnicalSnapshot,
)
from novae_api.providers.base import ProviderError
from novae_api.services.ranking_jobs import JobAuthorizationRequired
from novae_api.api.routes.radar import create_radar_service
from novae_api.services.radar_enrichment import (
    AStockRadarEnrichmentProvider,
    AStockRadarRiskEnrichmentProvider,
)
from novae_api.services.radar_service import ThsRadarEnrichmentProvider


NOW = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 7, 10, 2, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 7, 10, 2, 0, 30, tzinfo=timezone.utc)


def ranking() -> RadarRanking:
    return RadarRanking(
        meta=DataMeta(
            source="cninfo+tencent+mootdx",
            as_of=NOW,
            trade_date=date(2026, 7, 10),
            market_phase=MarketPhase.AFTER_CLOSE,
            cache_state=CacheState.FRESH,
        ),
        score_version="radar-v2.0.0",
        shadow_strategy_version="atr-rsi-shadow-v1.0.0",
        universe_count=5000,
        eligible_count=4100,
        candidate_count=300,
        blocked_count=5,
        data_quality=RadarDataQuality(
            dimensions={
                "fund_flow": DimensionQuality(
                    available_count=96,
                    total_count=100,
                    coverage_pct=96,
                    source="eastmoney-push2",
                    as_of=NOW,
                    degraded=True,
                    reason="4 只股票缺少该维度",
                )
            },
            missing_dimensions=["fund_flow"],
        ),
        rows=[],
    )


def live_ranking(
    *,
    entry_state: EntryState = EntryState.WAIT_CONFIRMATION,
    timing_score: float | None = None,
) -> RadarRanking:
    base = ranking()
    row = RadarRow(
        rank=1,
        code="600001",
        exchange="SH",
        name="测试股份",
        score=66,
        opportunity=OpportunityScoreSnapshot(
            base_value_score=70,
            intraday_opportunity_score=None,
            intraday_adjustment=0,
            current_opportunity_score=70,
        ),
        confidence=80,
        risk_gate=RiskGate.PASSED,
        risk_data_complete=True,
        dimension_scores={"momentum": 60, "trend_structure": 70, "liquidity": 65},
        contributions={"momentum": 12},
        timing_score=timing_score,
        quote=_live_quote(T1),
        historical=HistoricalPerformance(sample_count=40, note="可用"),
        technical=TechnicalSnapshot(
            ma5=10,
            ma10=10.1,
            ma20=9.8,
            atr14=1,
            support=9,
            resistance=12,
            trend_score=70,
        ),
        entry_plan=EntryPlan(
            state=entry_state,
            entry_low=9.5,
            entry_high=10.5,
            stop_loss=8.5,
            target_low=12,
            target_high=13,
            risk_reward_ratio=2,
            trigger="等待盘中确认",
            rationale="基础榜单状态",
        ),
    )
    return base.model_copy(update={"rows": [row]})


def _live_quote(timestamp: datetime) -> Quote:
    return Quote(
        code="600001",
        exchange="SH",
        name="测试股份",
        price=10,
        pct=4,
        amount=1_200_000_000,
        turnover=3,
        volume_ratio=1.5,
        open=9.8,
        high=10.2,
        low=9.5,
        timestamp=timestamp,
    )


def _live_batch(timestamp: datetime) -> LiveQuoteBatch:
    return LiveQuoteBatch(
        meta=DataMeta(
            source="tencent",
            as_of=timestamp,
            trade_date=timestamp.date(),
            market_phase=MarketPhase.INTRADAY,
            cache_state=CacheState.FRESH,
        ),
        requested_count=1,
        quotes=[_live_quote(timestamp)],
    )


def _clear_app_state() -> None:
    for name in (
        "ranking_job_service",
        "radar_service",
        "radar_runner_jobs",
        "live_quote_service",
        "radar_timing_stabilizer",
    ):
        if hasattr(app.state, name):
            delattr(app.state, name)


class StubJobs:
    def __init__(self) -> None:
        self.triggered = False

    def get_latest_result(self, kind: str):
        assert kind == "radar"
        return ranking().model_dump(mode="json")

    def get_latest_job(self, kind: str):
        return JobState(
            id="radar-job",
            kind=kind,
            status=JobStatus.SUCCEEDED,
            started_at=NOW,
            finished_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )

    def register(self, kind: str, runner) -> None:
        assert kind == "radar"

    def trigger(self, kind: str, *, authorized: bool) -> JobState:
        assert kind == "radar"
        assert authorized is True
        self.triggered = True
        return JobState(
            id="radar-rebuild",
            kind=kind,
            status=JobStatus.QUEUED,
            created_at=NOW,
            updated_at=NOW,
        )


class LiveJobs(StubJobs):
    def __init__(self, result: RadarRanking) -> None:
        super().__init__()
        self.result = result

    def get_latest_result(self, kind: str):
        assert kind == "radar"
        return self.result.model_dump(mode="json")


class SequencedLiveQuotes:
    def __init__(self, *batches: LiveQuoteBatch) -> None:
        self.batches = list(batches)

    def get_quotes(self, symbols) -> LiveQuoteBatch:
        assert [symbol.qualified for symbol in symbols] == ["600001.SH"]
        return self.batches.pop(0)


class FailedLiveQuotes:
    def get_quotes(self, symbols) -> LiveQuoteBatch:
        raise ProviderError("upstream unavailable")


def test_timing_stabilizer_is_created_once_for_concurrent_first_requests(
    monkeypatch,
) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    instances = []

    def create_stabilizer():
        time.sleep(0.05)
        service = object()
        instances.append(service)
        return service

    monkeypatch.setattr(radar_route, "RadarTimingStabilizer", create_stabilizer)

    with ThreadPoolExecutor(max_workers=2) as executor:
        services = list(
            executor.map(
                lambda _index: radar_route.get_radar_timing_stabilizer(request),
                range(2),
            )
        )

    assert len(instances) == 1
    assert services[0] is services[1]


def test_radar_reuses_one_stabilizer_until_two_quotes_confirm_ready() -> None:
    jobs = LiveJobs(live_ranking())
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    app.state.live_quote_service = SequencedLiveQuotes(
        _live_batch(T1),
        _live_batch(T2),
    )
    try:
        with TestClient(app) as client:
            first = client.get("/api/novae/v1/radar")
            second = client.get("/api/novae/v1/radar")
    finally:
        _clear_app_state()

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["data"]["rows"][0]["entry_plan"]["state"] == "wait_confirmation"
    assert second.json()["data"]["rows"][0]["entry_plan"]["state"] == "ready"
    opportunity = second.json()["data"]["rows"][0]["opportunity"]
    assert opportunity["intraday_opportunity_score"] is not None
    assert abs(opportunity["intraday_adjustment"]) <= 8


def test_stale_cached_quote_immediately_clears_ready_state() -> None:
    stale_batch = _live_batch(T2).model_copy(
        update={
            "meta": _live_batch(T2).meta.model_copy(
                update={"cache_state": CacheState.STALE}
            ),
            "stale_symbols": ["600001.SH"],
        }
    )
    jobs = LiveJobs(live_ranking())
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    app.state.live_quote_service = SequencedLiveQuotes(
        _live_batch(T1),
        _live_batch(T2),
        stale_batch,
    )
    try:
        with TestClient(app) as client:
            client.get("/api/novae/v1/radar")
            ready = client.get("/api/novae/v1/radar")
            stale = client.get("/api/novae/v1/radar")
    finally:
        _clear_app_state()

    assert ready.json()["data"]["rows"][0]["entry_plan"]["state"] == "ready"
    row = stale.json()["data"]["rows"][0]
    assert row["timing_score"] is None
    assert row["entry_plan"]["state"] == "insufficient_data"


def test_off_market_live_failure_clears_timing_but_preserves_daily_plan() -> None:
    jobs = LiveJobs(live_ranking(entry_state=EntryState.READY, timing_score=88))
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    app.state.live_quote_service = FailedLiveQuotes()
    try:
        response = TestClient(app).get("/api/novae/v1/radar")
    finally:
        _clear_app_state()

    assert response.status_code == 200
    row = response.json()["data"]["rows"][0]
    assert row["timing_score"] is None
    assert row["entry_plan"]["state"] == "ready"
    assert row["opportunity"]["intraday_opportunity_score"] is None
    assert row["opportunity"]["current_opportunity_score"] == 70
    assert row["score"] == 66
    assert row["rank"] == 1
    assert any(
        "盘中行情刷新失败" in warning
        for warning in response.json()["data"]["meta"]["warnings"]
    )


def test_cached_radar_is_publicly_readable() -> None:
    jobs = StubJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    try:
        response = TestClient(app).get("/api/novae/v1/radar")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        if hasattr(app.state, "radar_runner_jobs"):
            del app.state.radar_runner_jobs

    assert response.status_code == 200
    payload = response.json()
    assert payload["data"]["score_version"] == "radar-v2.0.0"
    assert payload["data"]["data_quality"]["dimensions"]["fund_flow"]["coverage_pct"] == 96
    assert payload["refresh_job"]["status"] == "queued"
    assert jobs.triggered is True


def test_current_but_legacy_strategy_cache_starts_internal_rebuild(monkeypatch) -> None:
    class LegacyJobs(StubJobs):
        def get_latest_result(self, kind: str):
            return ranking().model_copy(
                update={
                    "score_version": "radar-v1.1.0",
                    "shadow_strategy_version": None,
                }
            ).model_dump(mode="json")

    jobs = LegacyJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    monkeypatch.setattr(radar_route, "ranking_needs_refresh", lambda *_args, **_kwargs: False)
    try:
        response = TestClient(app).get("/api/novae/v1/radar")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        if hasattr(app.state, "radar_runner_jobs"):
            del app.state.radar_runner_jobs

    assert response.status_code == 200
    assert response.json()["data"]["score_version"] == "radar-v1.1.0"
    assert response.json()["refresh_job"]["status"] == "queued"
    assert jobs.triggered is True


class EmptyJobs:
    def __init__(self) -> None:
        self.registered = False
        self.triggered = False

    def get_latest_result(self, kind: str):
        return None

    def get_latest_job(self, kind: str):
        return None

    def register(self, kind: str, runner) -> None:
        self.registered = kind == "radar"

    def trigger(self, kind: str, *, authorized: bool) -> JobState:
        assert kind == "radar"
        assert authorized is True
        self.triggered = True
        return JobState(
            id="initial-radar-build",
            kind=kind,
            status=JobStatus.QUEUED,
            created_at=NOW,
            updated_at=NOW,
        )


def test_empty_radar_returns_explicit_loading_state_instead_of_fake_rows() -> None:
    jobs = EmptyJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    try:
        response = TestClient(app).get("/api/novae/v1/radar")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        del app.state.radar_runner_jobs

    assert response.status_code == 200
    payload = response.json()
    _legacy_response = {
        "data": None,
        "refresh_job": None,
        "message": "实时雷达尚未生成",
    }
    assert payload["data"] is None
    assert payload["refresh_job"]["status"] == "queued"
    assert payload["message"]
    assert jobs.registered is True
    assert jobs.triggered is True


class RefreshJobs(EmptyJobs):
    def __init__(self) -> None:
        self.registered = False

    def register(self, kind: str, runner) -> None:
        self.registered = kind == "radar"

    def trigger(self, kind: str, *, authorized: bool):
        if not authorized:
            raise JobAuthorizationRequired()
        raise AssertionError("unauthorized test must not start a job")


class FailedJobs(EmptyJobs):
    def get_latest_job(self, kind: str) -> JobState:
        return JobState(
            id="failed-radar",
            kind=kind,
            status=JobStatus.FAILED,
            error="provider unavailable",
            started_at=NOW,
            finished_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )


def test_failed_radar_build_is_retried_after_cooldown() -> None:
    jobs = FailedJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    try:
        response = TestClient(app).get("/api/novae/v1/radar")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        del app.state.radar_runner_jobs

    assert response.status_code == 200
    assert response.json()["refresh_job"]["status"] == "queued"
    assert jobs.triggered is True


def test_public_radar_refresh_is_denied() -> None:
    jobs = RefreshJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    try:
        response = TestClient(app).post("/api/novae/v1/radar/refresh")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        del app.state.radar_runner_jobs

    assert response.status_code == 403
    assert jobs.registered is True


def test_radar_factory_wires_batch_signal_and_combined_risk_providers() -> None:
    service = create_radar_service(announcement_service=object())

    assert isinstance(service._enrichment, ThsRadarEnrichmentProvider)
    assert isinstance(service._risk_enrichment, AStockRadarRiskEnrichmentProvider)
    assert isinstance(
        service._risk_enrichment._signals,
        AStockRadarEnrichmentProvider,
    )


class IncompatibleJobs:
    def __init__(self) -> None:
        self.registered = False
        self.triggered = False

    def get_latest_result(self, kind: str):
        assert kind == "radar"
        return {"legacy_score_version": "radar-v0"}

    def get_latest_job(self, kind: str):
        return JobState(
            id="legacy-job",
            kind=kind,
            status=JobStatus.SUCCEEDED,
            started_at=NOW,
            finished_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )

    def register(self, kind: str, runner) -> None:
        self.registered = kind == "radar"

    def trigger(self, kind: str, *, authorized: bool) -> JobState:
        assert kind == "radar"
        assert authorized is True
        self.triggered = True
        return JobState(
            id="rebuild-job",
            kind=kind,
            status=JobStatus.QUEUED,
            created_at=NOW,
            updated_at=NOW,
        )


def test_incompatible_radar_cache_starts_one_internal_rebuild() -> None:
    jobs = IncompatibleJobs()
    app.state.ranking_job_service = jobs
    app.state.radar_service = object()
    try:
        response = TestClient(app).get("/api/novae/v1/radar")
    finally:
        del app.state.ranking_job_service
        del app.state.radar_service
        del app.state.radar_runner_jobs

    assert response.status_code == 200
    assert response.json()["data"] is None
    assert response.json()["refresh_job"]["status"] == "queued"
    assert "正在重建" in response.json()["message"]
    assert jobs.registered is True
    assert jobs.triggered is True
