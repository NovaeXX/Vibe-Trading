from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field, field_validator

from novae_api.config import get_settings
from novae_api.models.common import ContractModel, require_timezone
from novae_api.providers.astock.cninfo import Announcement, CninfoProvider
from novae_api.providers.astock.symbols import (
    Exchange,
    InstrumentKind,
    normalize_symbol,
)
from novae_api.providers.base import ProviderError
from novae_api.services.announcement_content import (
    AnnouncementContent,
    AnnouncementContentService,
    AnnouncementService,
)

router = APIRouter(tags=["announcements"])


class AnnouncementListResponse(ContractModel):
    source: str = Field(min_length=1)
    as_of: datetime
    announcements: list[Announcement]
    warnings: list[str] = Field(default_factory=list)

    _validate_as_of = field_validator("as_of")(require_timezone)


def create_announcement_service() -> AnnouncementService:
    settings = get_settings()
    return AnnouncementService(
        provider=CninfoProvider(),
        content=AnnouncementContentService(
            cache_dir=settings.database_path.parent / "announcements"
        ),
    )


def get_announcement_service(request: Request) -> AnnouncementService:
    service = getattr(request.app.state, "announcement_service", None)
    if service is None:
        service = create_announcement_service()
        request.app.state.announcement_service = service
    return service


@router.get(
    "/stocks/{code}/announcements",
    response_model=AnnouncementListResponse,
)
def read_stock_announcements(
    code: str,
    limit: int = Query(default=20, ge=1, le=30),
    service: AnnouncementService = Depends(get_announcement_service),
) -> AnnouncementListResponse:
    try:
        symbol = normalize_symbol(code)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="股票代码格式不正确") from error
    if (
        symbol.exchange not in {Exchange.SHANGHAI, Exchange.SHENZHEN}
        or symbol.kind is not InstrumentKind.EQUITY
    ):
        raise HTTPException(status_code=422, detail="当前仅支持沪深 A 股公告")
    try:
        result = service.list_for_stock(symbol, page_size=limit)
    except ProviderError as error:
        raise HTTPException(status_code=503, detail=f"公告数据暂不可用: {error}") from error
    return AnnouncementListResponse(
        source=result.source,
        as_of=result.as_of,
        announcements=result.data,
        warnings=list(result.warnings),
    )


@router.get(
    "/announcements/{announcement_id}",
    response_model=AnnouncementContent,
)
def read_announcement_content(
    announcement_id: str,
    service: AnnouncementService = Depends(get_announcement_service),
) -> AnnouncementContent:
    try:
        return service.read(announcement_id)
    except KeyError as error:
        raise HTTPException(
            status_code=404,
            detail="请先读取该股票的公告列表",
        ) from error
