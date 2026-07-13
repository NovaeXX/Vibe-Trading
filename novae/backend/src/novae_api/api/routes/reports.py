from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import ValidationError

from novae_api.api.routes.announcements import get_announcement_service
from novae_api.api.routes.jobs import (
    get_ranking_job_service,
    is_job_authorized,
)
from novae_api.api.routes.market import get_market_overview_service
from novae_api.config import get_settings
from novae_api.models.common import JobState
from novae_api.models.radar import RadarRanking
from novae_api.models.report import (
    DailyReportReadResponse,
    ReportHistoryResponse,
    ReportVersion,
)
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.news.novae_news import NovaeNewsProvider
from novae_api.services.daily_report import DailyReportService
from novae_api.services.news_window import NewsWindowService
from novae_api.services.ranking_jobs import RankingJobService
from novae_api.storage.database import Database
from novae_api.storage.reports import ReportStore


router = APIRouter(tags=["reports"])
DEFAULT_REPORT_OWNER = "owner"
DAILY_JOB_KIND = "daily_report"


def create_daily_report_service(
    request: Request,
    jobs: RankingJobService,
) -> DailyReportService:
    settings = get_settings()
    database = Database(settings.database_path)
    database.initialize()
    market = get_market_overview_service(request)
    announcements = get_announcement_service(request)

    def load_radar() -> RadarRanking | None:
        raw = jobs.get_latest_result("radar")
        if raw is None:
            return None
        try:
            return RadarRanking.model_validate(raw)
        except ValidationError:
            return None

    def load_announcement(code: str, announcement_id: str):
        try:
            return announcements.read(announcement_id)
        except KeyError:
            announcements.list_for_stock(normalize_symbol(code), page_size=30)
            try:
                return announcements.read(announcement_id)
            except KeyError:
                return None

    return DailyReportService(
        news=NewsWindowService(
            provider=NovaeNewsProvider(
                base_url=settings.news_base_url,
                page_size=settings.news_page_size,
                max_pages=settings.news_max_pages,
            ),
            stale_after=timedelta(minutes=settings.news_stale_after_minutes),
        ),
        reports=ReportStore(database),
        market_loader=lambda: market.get_overview(force_refresh=False),
        radar_loader=load_radar,
        announcement_loader=load_announcement,
    )


def get_daily_report_service(
    request: Request,
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> DailyReportService:
    service = getattr(request.app.state, "daily_report_service", None)
    if service is None:
        service = create_daily_report_service(request, jobs)
        request.app.state.daily_report_service = service
    registered_for = getattr(request.app.state, "daily_report_runner_jobs", None)
    if registered_for is not jobs:
        jobs.register(
            DAILY_JOB_KIND,
            lambda: service.generate(DEFAULT_REPORT_OWNER).model_dump(mode="json"),
        )
        request.app.state.daily_report_runner_jobs = jobs
    return service


@router.get("/reports/daily/latest", response_model=DailyReportReadResponse)
def read_latest_daily_report(
    service: DailyReportService = Depends(get_daily_report_service),
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> DailyReportReadResponse:
    report = service.latest(DEFAULT_REPORT_OWNER)
    refresh_job = jobs.get_latest_job(DAILY_JOB_KIND)
    return DailyReportReadResponse(
        report=report,
        refresh_job=refresh_job,
        message=None if report is not None else "每日日报尚未生成",
    )


@router.post(
    "/reports/daily/generate",
    response_model=JobState,
    status_code=status.HTTP_202_ACCEPTED,
)
async def generate_daily_report(
    request: Request,
    service: DailyReportService = Depends(get_daily_report_service),
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> JobState:
    del service
    if not await is_job_authorized(request):
        raise HTTPException(status_code=403, detail="需要授权后才能生成每日日报")
    return jobs.trigger(DAILY_JOB_KIND, authorized=True)


@router.get("/reports/daily/status", response_model=JobState)
def read_daily_report_status(
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> JobState:
    job = jobs.get_latest_job(DAILY_JOB_KIND)
    if job is None:
        raise HTTPException(status_code=404, detail="暂无日报生成记录")
    return job


@router.get("/reports/daily/history", response_model=ReportHistoryResponse)
def read_daily_report_history(
    limit: int = Query(default=50, ge=1, le=200),
    query: str | None = Query(default=None, max_length=80),
    service: DailyReportService = Depends(get_daily_report_service),
) -> ReportHistoryResponse:
    reports = service.history(
        DEFAULT_REPORT_OWNER,
        limit=limit,
        query=query,
    )
    return ReportHistoryResponse(
        reports=[
            report.model_copy(update={"content_markdown": None})
            for report in reports
        ]
    )


@router.get("/reports/{report_id}", response_model=ReportVersion)
def read_report_detail(
    report_id: str,
    service: DailyReportService = Depends(get_daily_report_service),
) -> ReportVersion:
    report = service.get(DEFAULT_REPORT_OWNER, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    return report
