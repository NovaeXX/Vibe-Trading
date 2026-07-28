from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import ValidationError

from novae_api.api.routes.jobs import get_ranking_job_service, is_job_authorized
from novae_api.models.common import CacheState, JobState, JobStatus
from novae_api.models.multibagger import PotentialRanking, PotentialReadResponse
from novae_api.providers.astock.cninfo import CninfoProvider
from novae_api.providers.astock.eastmoney import EastmoneyClient, EastmoneyMarketProvider
from novae_api.providers.astock.eastmoney_signals import EastmoneySignalSnapshotProvider
from novae_api.providers.astock.fundamentals import (
    MootdxFinancialProvider,
    SinaFinancialProvider,
)
from novae_api.providers.astock.history import (
    AStockHistoryRouter,
    BaiduKlineProvider,
    MootdxKlineProvider,
)
from novae_api.providers.astock.router import AStockMarketRouter, AStockSignalRouter
from novae_api.providers.astock.sina import SinaMarketProvider
from novae_api.providers.astock.sina_signals import SinaSignalSnapshotProvider
from novae_api.providers.astock.tencent import TencentQuoteProvider
from novae_api.services.eligibility import EligibilityPolicy
from novae_api.services.fundamentals import FundamentalsService
from novae_api.services.multibagger_service import SCORE_VERSION, MultibaggerService
from novae_api.services.quote_cache import QuoteSnapshotCache
from novae_api.services.radar_enrichment import AStockRadarEnrichmentProvider
from novae_api.services.ranking_jobs import (
    JobAuthorizationRequired,
    RankingJobService,
    RankingJobUnavailable,
)
from novae_api.services.ranking_freshness import ranking_needs_refresh
from novae_api.services.universe import UniverseService

router = APIRouter(tags=["potential"])


def create_multibagger_service() -> MultibaggerService:
    eastmoney = EastmoneyClient()
    enrichment = AStockRadarEnrichmentProvider(
        signals=AStockSignalRouter(
            providers=[
                EastmoneySignalSnapshotProvider(client=eastmoney),
                SinaSignalSnapshotProvider(),
            ]
        ),
        market=AStockMarketRouter(
            board_providers=[
                EastmoneyMarketProvider(client=eastmoney),
                SinaMarketProvider(),
            ],
            sentiment_provider=EastmoneyMarketProvider(client=eastmoney),
        ),
        hot_reasons=None,
    )
    universe = UniverseService(
        master_provider=CninfoProvider(),
        quote_cache=QuoteSnapshotCache(
            provider=TencentQuoteProvider(),
            batch_size=200,
            ttl_seconds=30,
        ),
        policy=EligibilityPolicy(),
    )
    return MultibaggerService(
        universe=universe,
        fundamentals=FundamentalsService(
            quick_provider=MootdxFinancialProvider(),
            deep_provider=SinaFinancialProvider(),
        ),
        history=AStockHistoryRouter(
            [MootdxKlineProvider(), BaiduKlineProvider()],
            ttl_seconds=600,
        ),
        enrichment=enrichment,
        candidate_limit=300,
        deep_limit=120,
        top_n=100,
    )


def ensure_multibagger_service(
    request: Request,
    jobs: RankingJobService,
) -> MultibaggerService:
    service = getattr(request.app.state, "multibagger_service", None)
    if service is None:
        service = create_multibagger_service()
        request.app.state.multibagger_service = service
    registered_for = getattr(request.app.state, "potential_runner_jobs", None)
    if registered_for is not jobs:
        jobs.register("potential", lambda: _generate_potential(service, jobs))
        request.app.state.potential_runner_jobs = jobs
    return service


def _start_internal_rebuild(
    request: Request,
    jobs: RankingJobService,
    latest_job: JobState | None,
) -> JobState | None:
    if latest_job is not None:
        if latest_job.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
            return latest_job
        if (
            latest_job.status is JobStatus.FAILED
            and datetime.now(timezone.utc) - latest_job.updated_at
            < timedelta(minutes=1)
        ):
            return latest_job
    ensure_multibagger_service(request, jobs)
    try:
        return jobs.trigger("potential", authorized=True)
    except RankingJobUnavailable:
        return latest_job


def _generate_potential(service: MultibaggerService, jobs: RankingJobService) -> dict:
    previous_raw = jobs.get_latest_result("potential")
    previous_ranks: dict[str, int] = {}
    if previous_raw is not None:
        try:
            previous = PotentialRanking.model_validate(previous_raw)
            previous_ranks = {row.code: row.rank for row in previous.rows}
        except ValidationError:
            previous_ranks = {}
    result = service.generate(previous_ranks=previous_ranks, force_refresh=True)
    return result.model_dump(mode="json")


@router.get("/potential", response_model=PotentialReadResponse)
def read_potential(
    request: Request,
    limit: int = Query(default=100, ge=1, le=100),
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> PotentialReadResponse:
    raw = jobs.get_latest_result("potential")
    latest_job = jobs.get_latest_job("potential")
    if raw is None:
        latest_job = _start_internal_rebuild(request, jobs, latest_job)
        return PotentialReadResponse(
            data=None,
            refresh_job=latest_job,
            message="高倍潜力榜正在生成最新数据",
        )
    try:
        ranking = PotentialRanking.model_validate(raw)
    except ValidationError:
        latest_job = _start_internal_rebuild(request, jobs, latest_job)
        return PotentialReadResponse(
            data=None,
            refresh_job=latest_job,
            message="高倍潜力缓存版本已升级，正在重新生成",
        )
    version_outdated = ranking.score_version != SCORE_VERSION
    if version_outdated or ranking_needs_refresh(
        ranking.meta,
        now=datetime.now(timezone.utc),
    ):
        latest_job = _start_internal_rebuild(request, jobs, latest_job)
        refresh_warning = (
            "长线策略已升级，正在重算行业景气与趋势确认"
            if version_outdated
            else "中长期榜单正在后台更新"
        )
        ranking = ranking.model_copy(
            update={
                "meta": ranking.meta.model_copy(
                    update={
                        "cache_state": CacheState.STALE,
                        "warnings": list(
                            dict.fromkeys(
                                (*ranking.meta.warnings, refresh_warning)
                            )
                        ),
                    }
                )
            }
        )
    if len(ranking.rows) > limit:
        ranking = ranking.model_copy(update={"rows": ranking.rows[:limit]})
    return PotentialReadResponse(data=ranking, refresh_job=latest_job)


@router.post(
    "/potential/refresh",
    response_model=JobState,
    status_code=status.HTTP_202_ACCEPTED,
)
async def refresh_potential(
    request: Request,
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> JobState:
    ensure_multibagger_service(request, jobs)
    try:
        return jobs.trigger("potential", authorized=await is_job_authorized(request))
    except JobAuthorizationRequired as error:
        raise HTTPException(status_code=403, detail="需要授权后才能重新计算高倍潜力榜") from error
    except RankingJobUnavailable as error:
        raise HTTPException(status_code=503, detail="高倍潜力计算服务尚未就绪") from error
