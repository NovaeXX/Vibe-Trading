from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import ValidationError

from novae_api.api.routes.auth import require_connected, resolve_request_session
from novae_api.api.routes.jobs import get_ranking_job_service
from novae_api.config import get_settings
from novae_api.models.common import ContractModel, JobState
from novae_api.models.instruments import MarketCode
from novae_api.models.radar import RadarRanking
from novae_api.models.report import (
    DailyReportReadResponse,
    ReportHistoryResponse,
    ReportVersion,
)
from novae_api.providers.ai.codex_oauth import CodexOAuthAnalysisModel
from novae_api.providers.ai.openai_compatible import OpenAICompatibleAnalysisModel
from novae_api.providers.astock.cninfo import CninfoProvider
from novae_api.providers.news.novae_news import NovaeNewsProvider
from novae_api.security.sessions import ResolvedSession, SessionScope
from novae_api.services.daily_report import DailyReportService
from novae_api.services.model_connection import InvalidModelConnectionUrl
from novae_api.services.model_runtime import ModelRuntime, TransientModelConfig
from novae_api.services.news_events import StockEntity
from novae_api.services.news_window import NewsWindowService
from novae_api.services.ranking_jobs import RankingJobService
from novae_api.storage.database import Database
from novae_api.storage.reports import ReportStore


router = APIRouter(tags=["reports"])
DEFAULT_REPORT_OWNER = "owner"


class DailyReportGenerateRequest(ContractModel):
    analysis: TransientModelConfig | None = None


def _owner_id(session: ResolvedSession | None) -> str:
    return session.owner_id if session is not None else DEFAULT_REPORT_OWNER


def _daily_job_kind(owner_id: str) -> str:
    return f"daily_report:{owner_id}"


def create_daily_report_service(
    request: Request,
    jobs: RankingJobService,
) -> DailyReportService:
    settings = get_settings()
    database = Database(settings.database_path)
    database.initialize()
    stock_provider = getattr(request.app.state, "report_stock_provider", None)
    if stock_provider is None:
        stock_provider = CninfoProvider()
        request.app.state.report_stock_provider = stock_provider

    def load_stocks() -> tuple[StockEntity, ...]:
        sector_by_code: dict[str, str | None] = {}
        raw_radar = jobs.get_latest_result("radar")
        if raw_radar is not None:
            try:
                radar = RadarRanking.model_validate(raw_radar)
                sector_by_code = {row.code: row.sector for row in radar.rows}
            except ValidationError:
                sector_by_code = {}
        return tuple(
            StockEntity(
                code=security.code,
                name=security.name,
                market=MarketCode.A,
                sector=sector_by_code.get(security.code),
            )
            for security in stock_provider.fetch_stock_universe().data
        )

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
        stock_loader=load_stocks,
    )


def get_daily_report_service(
    request: Request,
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> DailyReportService:
    service = getattr(request.app.state, "daily_report_service", None)
    if service is None:
        service = create_daily_report_service(request, jobs)
        request.app.state.daily_report_service = service
    return service


def get_model_runtime(request: Request) -> ModelRuntime:
    runtime = getattr(request.app.state, "model_runtime", None)
    if runtime is not None:
        return runtime
    settings = get_settings()

    def create_personal(config: TransientModelConfig):
        assert config.api_key is not None
        assert config.base_url is not None
        return OpenAICompatibleAnalysisModel(
            api_key=config.api_key,
            base_url=str(config.base_url),
            model=config.model,
            timeout=settings.analysis_timeout_seconds,
        )

    runtime = ModelRuntime(
        allowed_hosts=settings.model_api_allowed_hosts,
        codex_factory=lambda model: CodexOAuthAnalysisModel(
            model=model,
            timeout=settings.analysis_timeout_seconds,
        ),
        personal_factory=create_personal,
    )
    request.app.state.model_runtime = runtime
    return runtime


def _resolve_model(
    session: ResolvedSession,
    payload: DailyReportGenerateRequest | None,
    runtime: ModelRuntime,
):
    requested = payload.analysis if payload is not None else None
    if session.scope is SessionScope.MEMBER:
        if requested is None or requested.kind != "personal_api":
            raise HTTPException(
                status_code=422,
                detail="个人 API 用户需要临时提交本次分析配置",
            )
    elif requested is None:
        settings = get_settings()
        requested = TransientModelConfig(
            kind="server_codex",
            model=settings.codex_model,
        )
    assert requested is not None
    try:
        return runtime.resolve(requested)
    except InvalidModelConnectionUrl as error:
        raise HTTPException(status_code=422, detail="连接地址不可用") from error


def _trigger_report(
    *,
    owner_id: str,
    service: DailyReportService,
    jobs: RankingJobService,
    model,
) -> JobState:
    return jobs.trigger(
        _daily_job_kind(owner_id),
        authorized=True,
        runner=lambda: service.generate(owner_id, model=model).model_dump(mode="json"),
    )


@router.get("/reports/daily/latest", response_model=DailyReportReadResponse)
def read_latest_daily_report(
    session: ResolvedSession | None = Depends(resolve_request_session),
    service: DailyReportService = Depends(get_daily_report_service),
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> DailyReportReadResponse:
    owner_id = _owner_id(session)
    report = service.latest(owner_id)
    refresh_job = jobs.get_latest_job(_daily_job_kind(owner_id))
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
def generate_daily_report(
    payload: DailyReportGenerateRequest | None = None,
    session: ResolvedSession = Depends(require_connected),
    service: DailyReportService = Depends(get_daily_report_service),
    jobs: RankingJobService = Depends(get_ranking_job_service),
    runtime: ModelRuntime = Depends(get_model_runtime),
) -> JobState:
    model = _resolve_model(session, payload, runtime)
    return _trigger_report(
        owner_id=session.owner_id,
        service=service,
        jobs=jobs,
        model=model,
    )


@router.post("/reports/daily/ensure", response_model=DailyReportReadResponse)
def ensure_daily_report(
    payload: DailyReportGenerateRequest | None = None,
    session: ResolvedSession = Depends(require_connected),
    service: DailyReportService = Depends(get_daily_report_service),
    jobs: RankingJobService = Depends(get_ranking_job_service),
    runtime: ModelRuntime = Depends(get_model_runtime),
) -> DailyReportReadResponse:
    model = _resolve_model(session, payload, runtime)
    refresh_job = jobs.get_latest_job(_daily_job_kind(session.owner_id))
    refresh_needed = service.needs_refresh(
        session.owner_id,
        analysis_expected=True,
    )
    if refresh_needed:
        refresh_job = _trigger_report(
            owner_id=session.owner_id,
            service=service,
            jobs=jobs,
            model=model,
        )
    report = service.latest(session.owner_id)
    return DailyReportReadResponse(
        report=report,
        refresh_job=refresh_job,
        message="正在根据最新新闻生成日报" if refresh_needed else None,
    )


@router.get("/reports/daily/status", response_model=JobState)
def read_daily_report_status(
    session: ResolvedSession | None = Depends(resolve_request_session),
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> JobState:
    job = jobs.get_latest_job(_daily_job_kind(_owner_id(session)))
    if job is None:
        raise HTTPException(status_code=404, detail="暂无日报生成记录")
    return job


@router.get("/reports/daily/history", response_model=ReportHistoryResponse)
def read_daily_report_history(
    limit: int = Query(default=50, ge=1, le=200),
    query: str | None = Query(default=None, max_length=80),
    session: ResolvedSession | None = Depends(resolve_request_session),
    service: DailyReportService = Depends(get_daily_report_service),
) -> ReportHistoryResponse:
    reports = service.history(
        _owner_id(session),
        limit=limit,
        query=query,
    )
    return ReportHistoryResponse(
        reports=[
            report.model_copy(update={"content_markdown": None, "content": None})
            for report in reports
        ]
    )


@router.get("/reports/{report_id}", response_model=ReportVersion)
def read_report_detail(
    report_id: str,
    session: ResolvedSession | None = Depends(resolve_request_session),
    service: DailyReportService = Depends(get_daily_report_service),
) -> ReportVersion:
    report = service.get(_owner_id(session), report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    return report
