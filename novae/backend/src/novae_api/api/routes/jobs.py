from inspect import isawaitable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from novae_api.config import get_settings
from novae_api.models.common import JobState
from novae_api.services.ranking_jobs import (
    JobAuthorizationRequired,
    RankingJobService,
    RankingJobUnavailable,
)
from novae_api.storage.cache import CacheStore
from novae_api.storage.database import Database
from novae_api.storage.jobs import JobStore

router = APIRouter(tags=["jobs"])


def create_ranking_job_service() -> RankingJobService:
    settings = get_settings()
    database = Database(settings.database_path)
    database.initialize()
    return RankingJobService(jobs=JobStore(database), cache=CacheStore(database))


def get_ranking_job_service(request: Request) -> RankingJobService:
    service = getattr(request.app.state, "ranking_job_service", None)
    if service is None:
        service = create_ranking_job_service()
        request.app.state.ranking_job_service = service
    return service


async def is_job_authorized(request: Request) -> bool:
    authorizer = getattr(request.app.state, "job_authorizer", None)
    if authorizer is None:
        return False
    try:
        result = authorizer(request)
        if isawaitable(result):
            result = await result
        return result is True
    except Exception:
        return False


@router.post("/jobs/{kind}", response_model=JobState, status_code=status.HTTP_202_ACCEPTED)
async def trigger_ranking_job(
    kind: str,
    request: Request,
    service: RankingJobService = Depends(get_ranking_job_service),
) -> JobState:
    try:
        return service.trigger(kind, authorized=await is_job_authorized(request))
    except JobAuthorizationRequired as error:
        raise HTTPException(status_code=403, detail="需要授权后才能重新计算排行") from error
    except RankingJobUnavailable as error:
        raise HTTPException(status_code=404, detail="该排行任务尚未启用") from error


@router.get("/jobs/{kind}", response_model=JobState)
def read_latest_ranking_job(
    kind: str,
    service: RankingJobService = Depends(get_ranking_job_service),
) -> JobState:
    job = service.get_latest_job(kind)
    if job is None:
        raise HTTPException(status_code=404, detail="暂无排行任务记录")
    return job


@router.get("/jobs/{kind}/result")
def read_latest_ranking_result(
    kind: str,
    service: RankingJobService = Depends(get_ranking_job_service),
) -> Any:
    result = service.get_latest_result(kind)
    if result is None:
        raise HTTPException(status_code=404, detail="暂无成功的排行结果")
    return result
