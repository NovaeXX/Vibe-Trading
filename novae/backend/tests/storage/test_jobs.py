from datetime import datetime

import pytest

from novae_api.models.common import JobStatus
from novae_api.storage.database import Database
from novae_api.storage.jobs import JobAlreadyRunning, JobStore


def test_only_one_running_job_is_allowed_per_kind(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    jobs = JobStore(database)

    first = jobs.start("market_overview")

    assert first.status is JobStatus.RUNNING
    assert first.started_at is not None
    assert first.started_at.tzinfo is not None

    with pytest.raises(JobAlreadyRunning) as error:
        jobs.start("market_overview")

    assert error.value.job_id == first.id


def test_finished_job_releases_kind_for_next_refresh(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    jobs = JobStore(database)

    first = jobs.start("market_overview")
    completed = jobs.succeed(first.id)
    second = jobs.start("market_overview")

    assert completed.status is JobStatus.SUCCEEDED
    assert completed.finished_at is not None
    assert completed.finished_at.tzinfo is not None
    assert second.id != first.id


def test_failed_job_records_error_and_timezone(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    jobs = JobStore(database)

    running = jobs.start("radar")
    failed = jobs.fail(running.id, "upstream timeout")

    assert failed.status is JobStatus.FAILED
    assert failed.error == "upstream timeout"
    assert datetime.fromisoformat(failed.finished_at.isoformat()).tzinfo is not None


def test_latest_job_can_be_read_by_kind_and_status(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    jobs = JobStore(database)
    first = jobs.start("radar")
    jobs.succeed(first.id)
    second = jobs.start("radar")

    assert jobs.latest("radar").id == second.id
    assert jobs.latest("radar", status=JobStatus.SUCCEEDED).id == first.id
    assert jobs.latest("potential") is None
