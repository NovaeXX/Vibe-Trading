import sqlite3
from datetime import datetime, timezone
from uuid import uuid4

from novae_api.models.common import JobState, JobStatus
from novae_api.storage.database import Database


class JobAlreadyRunning(RuntimeError):
    def __init__(self, kind: str, job_id: str) -> None:
        super().__init__(f"job kind {kind!r} is already running")
        self.kind = kind
        self.job_id = job_id


class JobNotFound(KeyError):
    pass


class InvalidJobTransition(RuntimeError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_storage_time(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timezone-aware datetime is required")
    return value.astimezone(timezone.utc).isoformat()


def row_to_job(row: sqlite3.Row) -> JobState:
    return JobState.model_validate(dict(row))


class JobStore:
    def __init__(self, database: Database) -> None:
        self.database = database

    def start(self, kind: str) -> JobState:
        normalized_kind = kind.strip()
        if not normalized_kind:
            raise ValueError("job kind cannot be empty")

        job_id = uuid4().hex
        now = to_storage_time(utc_now())

        with self.database.transaction(immediate=True) as connection:
            existing = connection.execute(
                "SELECT id FROM jobs WHERE kind = ? AND status = 'running'",
                (normalized_kind,),
            ).fetchone()
            if existing:
                raise JobAlreadyRunning(normalized_kind, existing["id"])

            try:
                connection.execute(
                    """
                    INSERT INTO jobs (
                        id, kind, status, started_at, finished_at, error, created_at, updated_at
                    ) VALUES (?, ?, 'running', ?, NULL, NULL, ?, ?)
                    """,
                    (job_id, normalized_kind, now, now, now),
                )
            except sqlite3.IntegrityError as error:
                existing = connection.execute(
                    "SELECT id FROM jobs WHERE kind = ? AND status = 'running'",
                    (normalized_kind,),
                ).fetchone()
                if existing:
                    raise JobAlreadyRunning(normalized_kind, existing["id"]) from error
                raise

        return self.get(job_id)

    def get(self, job_id: str) -> JobState:
        with self.database.connection() as connection:
            row = connection.execute(
                """
                SELECT id, kind, status, started_at, finished_at, error, created_at, updated_at
                FROM jobs
                WHERE id = ?
                """,
                (job_id,),
            ).fetchone()
        if row is None:
            raise JobNotFound(job_id)
        return row_to_job(row)

    def latest(self, kind: str, *, status: JobStatus | None = None) -> JobState | None:
        normalized_kind = kind.strip()
        if not normalized_kind:
            raise ValueError("job kind cannot be empty")
        query = """
            SELECT id, kind, status, started_at, finished_at, error, created_at, updated_at
            FROM jobs
            WHERE kind = ?
        """
        parameters: list[str] = [normalized_kind]
        if status is not None:
            query += " AND status = ?"
            parameters.append(status.value)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT 1"
        with self.database.connection() as connection:
            row = connection.execute(query, parameters).fetchone()
        return row_to_job(row) if row is not None else None

    def fail_stale(
        self,
        *,
        before: datetime,
        error: str = "服务重启，任务已中断",
    ) -> int:
        cutoff = to_storage_time(before)
        message = error.strip()
        if not message:
            raise ValueError("job error cannot be empty")
        finished_at = to_storage_time(utc_now())
        with self.database.transaction(immediate=True) as connection:
            cursor = connection.execute(
                """
                UPDATE jobs
                SET status = 'failed', finished_at = ?, error = ?, updated_at = ?
                WHERE status = 'running' AND updated_at < ?
                """,
                (finished_at, message, finished_at, cutoff),
            )
        return cursor.rowcount

    def succeed(self, job_id: str) -> JobState:
        return self._finish(job_id, JobStatus.SUCCEEDED, error=None)

    def fail(self, job_id: str, error: str) -> JobState:
        message = error.strip()
        if not message:
            raise ValueError("job error cannot be empty")
        return self._finish(job_id, JobStatus.FAILED, error=message)

    def _finish(
        self,
        job_id: str,
        status: JobStatus,
        *,
        error: str | None,
    ) -> JobState:
        now = to_storage_time(utc_now())
        with self.database.transaction(immediate=True) as connection:
            cursor = connection.execute(
                """
                UPDATE jobs
                SET status = ?, finished_at = ?, error = ?, updated_at = ?
                WHERE id = ? AND status = 'running'
                """,
                (status.value, now, error, now, job_id),
            )
            if cursor.rowcount == 0:
                exists = connection.execute(
                    "SELECT status FROM jobs WHERE id = ?",
                    (job_id,),
                ).fetchone()
                if exists is None:
                    raise JobNotFound(job_id)
                raise InvalidJobTransition(
                    f"job {job_id!r} cannot transition from {exists['status']!r} to {status.value!r}"
                )
        return self.get(job_id)
