from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from novae_api.main import app
from novae_api.models.common import CacheState, DataMeta, JobState, JobStatus, MarketPhase
from novae_api.models.multibagger import PotentialRanking


NOW = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)


def ranking() -> PotentialRanking:
    return PotentialRanking(
        meta=DataMeta(
            source="cninfo+tencent+mootdx+sina",
            as_of=NOW,
            trade_date=date(2026, 7, 10),
            market_phase=MarketPhase.AFTER_CLOSE,
            cache_state=CacheState.FRESH,
        ),
        score_version="potential-v1.0.0",
        method_note="6-24个月研究候选，不构成收益承诺",
        universe_count=5000,
        eligible_count=4100,
        candidate_count=300,
        deep_candidate_count=120,
        blocked_count=4,
        rows=[],
    )


class StubJobs:
    def get_latest_result(self, kind: str):
        assert kind == "potential"
        return ranking().model_dump(mode="json")

    def get_latest_job(self, kind: str):
        return JobState(
            id="potential-job",
            kind=kind,
            status=JobStatus.SUCCEEDED,
            started_at=NOW,
            finished_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )


def test_cached_potential_ranking_is_publicly_readable() -> None:
    app.state.ranking_job_service = StubJobs()
    try:
        response = TestClient(app).get("/api/novae/v1/potential")
    finally:
        del app.state.ranking_job_service

    assert response.status_code == 200
    assert response.json()["data"]["score_version"] == "potential-v1.0.0"
