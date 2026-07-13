from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import ValidationError

from novae_api.api.routes.jobs import (
    get_ranking_job_service,
    is_job_authorized,
)
from novae_api.api.routes.announcements import (
    create_announcement_service,
    get_announcement_service,
)
from novae_api.models.common import JobState
from novae_api.models.radar import RadarRanking, RadarReadResponse
from novae_api.providers.astock.cninfo import CninfoProvider
from novae_api.providers.astock.eastmoney import EastmoneyClient, EastmoneyMarketProvider
from novae_api.providers.astock.eastmoney_signals import (
    EastmoneyRiskSnapshotProvider,
    EastmoneySignalSnapshotProvider,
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
from novae_api.providers.astock.ths import ThsProvider
from novae_api.services.eligibility import EligibilityPolicy
from novae_api.services.quote_cache import QuoteSnapshotCache
from novae_api.services.announcement_content import AnnouncementService
from novae_api.services.radar_enrichment import (
    AStockAnnouncementRiskEnrichmentProvider,
    AStockRadarEnrichmentProvider,
    AStockRadarRiskEnrichmentProvider,
)
from novae_api.services.radar_service import RadarService, ThsRadarEnrichmentProvider
from novae_api.services.ranking_jobs import (
    JobAuthorizationRequired,
    RankingJobService,
    RankingJobUnavailable,
)
from novae_api.services.universe import UniverseService

router = APIRouter(tags=["radar"])


def create_radar_service(
    *,
    announcement_service: AnnouncementService | None = None,
) -> RadarService:
    cninfo = CninfoProvider()
    tencent = TencentQuoteProvider()
    ths = ThsProvider()
    eastmoney_client = EastmoneyClient()
    eastmoney_signals = EastmoneySignalSnapshotProvider(client=eastmoney_client)
    eastmoney_market = EastmoneyMarketProvider(client=eastmoney_client)
    signals = AStockSignalRouter(
        providers=[eastmoney_signals, SinaSignalSnapshotProvider()]
    )
    market = AStockMarketRouter(
        board_providers=[eastmoney_market, SinaMarketProvider()],
        sentiment_provider=eastmoney_market,
    )
    risk_snapshots = EastmoneyRiskSnapshotProvider(client=eastmoney_client)
    announcements = announcement_service or create_announcement_service()
    signal_enrichment = AStockRadarEnrichmentProvider(
        signals=signals,
        market=market,
        hot_reasons=None,
    )
    announcement_enrichment = AStockAnnouncementRiskEnrichmentProvider(
        announcements=announcements,
    )
    risk_enrichment = AStockRadarRiskEnrichmentProvider(
        snapshots=risk_snapshots,
        announcements=announcement_enrichment,
        signals=signal_enrichment,
    )
    history = AStockHistoryRouter(
        [
            MootdxKlineProvider(),
            BaiduKlineProvider(),
        ],
        ttl_seconds=600,
    )
    universe = UniverseService(
        master_provider=cninfo,
        quote_cache=QuoteSnapshotCache(
            provider=tencent,
            batch_size=200,
            ttl_seconds=30,
        ),
        policy=EligibilityPolicy(),
    )
    return RadarService(
        universe=universe,
        history=history,
        enrichment=ThsRadarEnrichmentProvider(ths),
        risk_enrichment=risk_enrichment,
        candidate_limit=300,
        top_n=100,
    )


def ensure_radar_service(
    request: Request,
    jobs: RankingJobService,
) -> RadarService:
    service = getattr(request.app.state, "radar_service", None)
    if service is None:
        service = create_radar_service(
            announcement_service=get_announcement_service(request)
        )
        request.app.state.radar_service = service
    registered_for = getattr(request.app.state, "radar_runner_jobs", None)
    if registered_for is not jobs:
        jobs.register("radar", lambda: _generate_radar(service, jobs))
        request.app.state.radar_runner_jobs = jobs
    return service


def _generate_radar(service: RadarService, jobs: RankingJobService) -> dict:
    previous_raw = jobs.get_latest_result("radar")
    previous_ranks: dict[str, int] = {}
    if previous_raw is not None:
        try:
            previous = RadarRanking.model_validate(previous_raw)
            previous_ranks = {row.code: row.rank for row in previous.rows}
        except ValidationError:
            previous_ranks = {}
    result = service.generate(previous_ranks=previous_ranks, force_refresh=True)
    return result.model_dump(mode="json")


@router.get("/radar", response_model=RadarReadResponse)
def read_radar(
    limit: int = Query(default=100, ge=1, le=100),
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> RadarReadResponse:
    raw = jobs.get_latest_result("radar")
    latest_job = jobs.get_latest_job("radar")
    if raw is None:
        return RadarReadResponse(
            data=None,
            refresh_job=latest_job,
            message="实时雷达尚未生成",
        )
    try:
        ranking = RadarRanking.model_validate(raw)
    except ValidationError:
        return RadarReadResponse(
            data=None,
            refresh_job=latest_job,
            message="雷达缓存版本不兼容，需要重新生成",
        )
    if len(ranking.rows) > limit:
        ranking = ranking.model_copy(update={"rows": ranking.rows[:limit]})
    return RadarReadResponse(data=ranking, refresh_job=latest_job)


@router.post(
    "/radar/refresh",
    response_model=JobState,
    status_code=status.HTTP_202_ACCEPTED,
)
async def refresh_radar(
    request: Request,
    jobs: RankingJobService = Depends(get_ranking_job_service),
) -> JobState:
    ensure_radar_service(request, jobs)
    try:
        return jobs.trigger("radar", authorized=await is_job_authorized(request))
    except JobAuthorizationRequired as error:
        raise HTTPException(status_code=403, detail="需要授权后才能重新计算实时雷达") from error
    except RankingJobUnavailable as error:
        raise HTTPException(status_code=503, detail="实时雷达计算服务尚未就绪") from error
