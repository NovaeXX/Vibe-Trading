from datetime import datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from novae_api.models.common import JobStatus
from novae_api.services.scheduled_daily_report import (
    ScheduledDailyReportStatus,
    run_scheduled_daily_report,
)


SHANGHAI = ZoneInfo("Asia/Shanghai")


class StubCalendar:
    def __init__(self, *, trading_day: bool = True) -> None:
        self.trading_day = trading_day

    def is_trading_day(self, day) -> bool:
        del day
        return self.trading_day


class StubReportService:
    def __init__(self, latest=None) -> None:
        self._latest = latest
        self.generated = 0

    def latest(self, owner_id: str):
        assert owner_id == "owner"
        return self._latest

    def generate(self, owner_id: str, *, model):
        assert owner_id == "owner"
        assert model == "codex"
        self.generated += 1
        return SimpleNamespace(model_dump=lambda mode: {"mode": mode})


class StubJobs:
    def __init__(self, latest=None) -> None:
        self.latest = latest
        self.triggered = 0

    def get_latest_job(self, kind: str):
        assert kind == "daily_report:owner"
        return self.latest

    def trigger(self, kind: str, *, authorized: bool, runner):
        assert kind == "daily_report:owner"
        assert authorized is True
        self.triggered += 1
        runner()
        self.latest = SimpleNamespace(id="job-1", status=JobStatus.SUCCEEDED)
        return self.latest

    def wait(self, job_id: str):
        assert job_id == "job-1"
        return self.latest


def run_at(moment: datetime, *, service=None, jobs=None, trading_day=True):
    return run_scheduled_daily_report(
        owner_id="owner",
        service=service or StubReportService(),
        jobs=jobs or StubJobs(),
        model="codex",
        now=lambda: moment,
        calendar=StubCalendar(trading_day=trading_day),
    )


def test_trading_day_premarket_generates_once() -> None:
    service = StubReportService()
    jobs = StubJobs()

    outcome = run_at(
        datetime(2026, 7, 20, 8, 30, tzinfo=SHANGHAI),
        service=service,
        jobs=jobs,
    )

    assert outcome.status is ScheduledDailyReportStatus.GENERATED
    assert service.generated == 1
    assert jobs.triggered == 1


@pytest.mark.parametrize(
    "moment",
    [
        datetime(2026, 7, 20, 8, 29, tzinfo=SHANGHAI),
        datetime(2026, 7, 20, 9, 30, tzinfo=SHANGHAI),
    ],
)
def test_time_outside_premarket_window_is_skipped(moment: datetime) -> None:
    outcome = run_at(moment)

    assert outcome.status is ScheduledDailyReportStatus.SKIPPED_TIME


def test_non_trading_day_is_skipped() -> None:
    outcome = run_at(
        datetime(2026, 7, 19, 8, 30, tzinfo=SHANGHAI),
        trading_day=False,
    )

    assert outcome.status is ScheduledDailyReportStatus.SKIPPED_NON_TRADING_DAY


def test_report_created_today_prevents_duplicate_generation() -> None:
    report = SimpleNamespace(
        created_at=datetime(2026, 7, 20, 0, 5, tzinfo=timezone.utc)
    )
    service = StubReportService(latest=report)
    jobs = StubJobs()

    outcome = run_at(
        datetime(2026, 7, 20, 8, 30, tzinfo=SHANGHAI),
        service=service,
        jobs=jobs,
    )

    assert outcome.status is ScheduledDailyReportStatus.SKIPPED_ALREADY_GENERATED
    assert service.generated == 0
    assert jobs.triggered == 0


def test_running_job_prevents_duplicate_generation() -> None:
    running = SimpleNamespace(id="running-job", status=JobStatus.RUNNING)
    jobs = StubJobs(latest=running)

    outcome = run_at(
        datetime(2026, 7, 20, 8, 30, tzinfo=SHANGHAI),
        jobs=jobs,
    )

    assert outcome.status is ScheduledDailyReportStatus.SKIPPED_RUNNING
    assert jobs.triggered == 0
