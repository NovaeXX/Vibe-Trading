from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from novae_api.api.routes.decisions import router
from novae_api.models.common import RiskGate
from novae_api.models.decision import DecisionSnapshot, DecisionSnapshotBatch
from novae_api.models.market import Quote
from novae_api.models.radar import EntryPlan, EntryState


NOW = datetime(2026, 7, 20, 2, 0, tzinfo=timezone.utc)


def snapshot(code: str) -> DecisionSnapshot:
    return DecisionSnapshot(
        code=code,
        exchange="SH",
        name="测试股票",
        quote=Quote(code=code, exchange="SH", name="测试股票", price=10),
        score=66,
        confidence=80,
        risk_gate=RiskGate.CAUTION,
        risk_flags=["风险数据未完整核验"],
        entry_plan=EntryPlan(
            state=EntryState.WAIT_CONFIRMATION,
            trigger="等待确认",
            rationale="等待价格进入计划区间。",
        ),
        generated_at=NOW,
        data_as_of=NOW,
    )


class StaticService:
    def __init__(self) -> None:
        self.calls = []

    def snapshot(self, code: str) -> DecisionSnapshot:
        self.calls.append(("single", code))
        return snapshot(code.split(".")[0])

    def batch(self, codes: list[str]) -> DecisionSnapshotBatch:
        self.calls.append(("batch", codes))
        return DecisionSnapshotBatch(snapshots=[snapshot(codes[0])], errors={})


def client() -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.state.decision_snapshot_service = StaticService()
    return TestClient(app)


def test_single_decision_snapshot_is_available_without_ai_authorization() -> None:
    api = client()

    response = api.get("/api/stocks/600000/decision")

    assert response.status_code == 200
    assert response.json()["score"] == 66
    assert response.json()["entry_plan"]["entry_low"] is None
    assert api.app.state.decision_snapshot_service.calls == [("single", "600000")]


def test_batch_decision_snapshot_accepts_watchlist_symbols() -> None:
    api = client()

    response = api.post("/api/stocks/decisions", json={"codes": ["600000", "000001"]})

    assert response.status_code == 200
    assert response.json()["snapshots"][0]["code"] == "600000"
    assert response.json()["snapshots"][0]["entry_plan"]["entry_low"] is None
    assert api.app.state.decision_snapshot_service.calls == [
        ("batch", ["600000", "000001"])
    ]
