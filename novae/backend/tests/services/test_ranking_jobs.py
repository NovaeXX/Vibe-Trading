from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from threading import Event

import pytest

from novae_api.models.common import JobStatus, MarketPhase
from novae_api.services.ranking_jobs import (
    JobAuthorizationRequired,
    RankingJobService,
)
from novae_api.storage.cache import CacheStore
from novae_api.storage.database import Database
from novae_api.storage.jobs import JobStore


NOW = datetime(2026, 7, 10, 7, 0, tzinfo=timezone.utc)


def make_service(tmp_path, runner, executor):
    database = Database(tmp_path / "novae.db")
    database.initialize()
    return RankingJobService(
        jobs=JobStore(database),
        cache=CacheStore(database),
        runners={"radar": runner},
        executor=executor,
        market_context=lambda: (date(2026, 7, 10), MarketPhase.INTRADAY),
        now=lambda: NOW,
    )


def test_heavy_ranking_refresh_requires_authorization(tmp_path) -> None:
    with ThreadPoolExecutor(max_workers=1) as executor:
        service = make_service(tmp_path, lambda: {"rows": []}, executor)

        with pytest.raises(JobAuthorizationRequired):
            service.trigger("radar", authorized=False)


def test_duplicate_running_job_reuses_existing_job(tmp_path) -> None:
    started = Event()
    release = Event()
    calls = 0

    def runner():
        nonlocal calls
        calls += 1
        started.set()
        release.wait(timeout=2)
        return {"rows": [{"code": "600519"}]}

    with ThreadPoolExecutor(max_workers=1) as executor:
        service = make_service(tmp_path, runner, executor)
        first = service.trigger("radar", authorized=True)
        assert started.wait(timeout=1)

        duplicate = service.trigger("radar", authorized=True)
        release.set()
        completed = service.wait(first.id, timeout=2)

    assert duplicate.id == first.id
    assert calls == 1
    assert completed.status is JobStatus.SUCCEEDED
    assert service.get_latest_result("radar") == {"rows": [{"code": "600519"}]}


def test_failed_ranking_job_records_error(tmp_path) -> None:
    def runner():
        raise RuntimeError("行情源超时")

    with ThreadPoolExecutor(max_workers=1) as executor:
        service = make_service(tmp_path, runner, executor)
        running = service.trigger("radar", authorized=True)
        failed = service.wait(running.id, timeout=2)

    assert failed.status is JobStatus.FAILED
    assert failed.error == "行情源超时"
    assert service.get_latest_result("radar") is None


def test_one_shot_runner_can_execute_without_being_registered(tmp_path) -> None:
    with ThreadPoolExecutor(max_workers=1) as executor:
        service = make_service(tmp_path, lambda: {"rows": []}, executor)
        running = service.trigger(
            "daily_report:member-1",
            authorized=True,
            runner=lambda: {"report_id": "report-1"},
        )
        completed = service.wait(running.id, timeout=2)

    assert completed.status is JobStatus.SUCCEEDED
    assert service.get_latest_result("daily_report:member-1") == {
        "report_id": "report-1"
    }


def test_service_marks_interrupted_running_job_as_failed_on_restart(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    jobs = JobStore(database)
    interrupted = jobs.start("radar")
    with database.transaction(immediate=True) as connection:
        connection.execute(
            "UPDATE jobs SET updated_at = ? WHERE id = ?",
            ("2026-07-09T00:00:00+00:00", interrupted.id),
        )

    with ThreadPoolExecutor(max_workers=1) as executor:
        RankingJobService(
            jobs=jobs,
            cache=CacheStore(database),
            runners={"radar": lambda: {"rows": []}},
            executor=executor,
            market_context=lambda: (date(2026, 7, 10), MarketPhase.INTRADAY),
            now=lambda: NOW,
            stale_job_seconds=1_800,
        )

    recovered = jobs.get(interrupted.id)
    assert recovered.status is JobStatus.FAILED
    assert recovered.error == "服务重启，任务已中断"
