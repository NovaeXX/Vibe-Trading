from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time
from enum import Enum
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from novae_api.models.common import JobState, JobStatus
from novae_api.providers.ai.base import AnalysisModel
from novae_api.services.trading_calendar import ChinaTradingCalendar


SHANGHAI = ZoneInfo("Asia/Shanghai")
SCHEDULE_START = time(8, 30)
SCHEDULE_END = time(9, 30)


class ScheduledDailyReportStatus(str, Enum):
    GENERATED = "generated"
    SKIPPED_TIME = "skipped_time"
    SKIPPED_NON_TRADING_DAY = "skipped_non_trading_day"
    SKIPPED_ALREADY_GENERATED = "skipped_already_generated"
    SKIPPED_RUNNING = "skipped_running"


@dataclass(frozen=True)
class ScheduledDailyReportOutcome:
    status: ScheduledDailyReportStatus
    message: str
    job_id: str | None = None


class DailyReportGenerator(Protocol):
    def latest(self, owner_id: str) -> Any | None: ...

    def generate(
        self,
        owner_id: str,
        *,
        model: AnalysisModel | None,
    ) -> Any: ...


class DailyReportJobs(Protocol):
    def get_latest_job(self, kind: str) -> JobState | None: ...

    def trigger(
        self,
        kind: str,
        *,
        authorized: bool,
        runner: Callable[[], Any],
    ) -> JobState: ...

    def wait(self, job_id: str, *, timeout: float | None = None) -> JobState: ...


def run_scheduled_daily_report(
    *,
    owner_id: str,
    service: DailyReportGenerator,
    jobs: DailyReportJobs,
    model: AnalysisModel | None,
    now: Callable[[], datetime],
    calendar: ChinaTradingCalendar | None = None,
) -> ScheduledDailyReportOutcome:
    current = now()
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("scheduled daily report clock must include timezone")
    local_now = current.astimezone(SHANGHAI)
    trading_calendar = calendar or ChinaTradingCalendar()
    if not trading_calendar.is_trading_day(local_now.date()):
        return ScheduledDailyReportOutcome(
            ScheduledDailyReportStatus.SKIPPED_NON_TRADING_DAY,
            "今日不是 A 股交易日，跳过自动日报",
        )
    if not SCHEDULE_START <= local_now.time().replace(tzinfo=None) < SCHEDULE_END:
        return ScheduledDailyReportOutcome(
            ScheduledDailyReportStatus.SKIPPED_TIME,
            "当前不在 08:30 至 09:30 的盘前补偿窗口",
        )

    latest_report = service.latest(owner_id)
    if (
        latest_report is not None
        and latest_report.created_at.astimezone(SHANGHAI).date() == local_now.date()
    ):
        return ScheduledDailyReportOutcome(
            ScheduledDailyReportStatus.SKIPPED_ALREADY_GENERATED,
            "今日已有日报，跳过重复生成",
        )

    kind = f"daily_report:{owner_id}"
    latest_job = jobs.get_latest_job(kind)
    if latest_job is not None and latest_job.status is JobStatus.RUNNING:
        return ScheduledDailyReportOutcome(
            ScheduledDailyReportStatus.SKIPPED_RUNNING,
            "日报任务已在运行",
            latest_job.id,
        )

    job = jobs.trigger(
        kind,
        authorized=True,
        runner=lambda: service.generate(owner_id, model=model).model_dump(mode="json"),
    )
    completed = jobs.wait(job.id)
    if completed.status is JobStatus.RUNNING:
        return ScheduledDailyReportOutcome(
            ScheduledDailyReportStatus.SKIPPED_RUNNING,
            "日报任务已由其他进程接管",
            completed.id,
        )
    if completed.status is JobStatus.FAILED:
        raise RuntimeError(completed.error or "自动日报生成失败")
    return ScheduledDailyReportOutcome(
        ScheduledDailyReportStatus.GENERATED,
        "自动日报生成完成",
        completed.id,
    )
