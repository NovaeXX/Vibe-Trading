from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from novae_api.config import Settings, get_settings

router = APIRouter(tags=["system"])


class HealthResponse(BaseModel):
    ok: bool
    version: str
    time: datetime


@router.get("/health", response_model=HealthResponse)
def read_health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(
        ok=True,
        version=settings.version,
        time=datetime.now(timezone.utc),
    )
