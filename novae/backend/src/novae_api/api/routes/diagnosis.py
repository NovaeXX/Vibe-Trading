from fastapi import APIRouter, Depends, HTTPException, Query, Request

from novae_api.api.routes.announcements import (
    create_announcement_service,
    get_announcement_service,
)
from novae_api.api.routes.auth import require_connected
from novae_api.config import get_settings
from novae_api.models.diagnosis import StockDiagnosis
from novae_api.providers.astock.eastmoney import EastmoneyClient
from novae_api.providers.astock.eastmoney_signals import (
    EastmoneyRiskSnapshotProvider,
    EastmoneySignalSnapshotProvider,
)
from novae_api.providers.astock.fundamentals import (
    MootdxFinancialProvider,
    SinaFinancialProvider,
)
from novae_api.providers.astock.history import (
    AStockHistoryRouter,
    BaiduKlineProvider,
    MootdxKlineProvider,
)
from novae_api.providers.astock.symbols import (
    Exchange,
    InstrumentKind,
    normalize_symbol,
)
from novae_api.providers.astock.tencent import TencentQuoteProvider
from novae_api.providers.news.novae_news import NovaeNewsProvider
from novae_api.services.diagnosis import AStockDiagnosisSource, DiagnosisService
from novae_api.services.fundamentals import FundamentalsService


router = APIRouter(tags=["diagnosis"])


def create_diagnosis_service(*, announcement_service=None) -> DiagnosisService:
    settings = get_settings()
    eastmoney = EastmoneyClient()
    return DiagnosisService(
        source=AStockDiagnosisSource(
            quotes=TencentQuoteProvider(),
            history=AStockHistoryRouter(
                [MootdxKlineProvider(), BaiduKlineProvider()],
                ttl_seconds=600,
            ),
            fundamentals=FundamentalsService(
                quick_provider=MootdxFinancialProvider(),
                deep_provider=SinaFinancialProvider(),
            ),
            signals=EastmoneySignalSnapshotProvider(client=eastmoney),
            risks=EastmoneyRiskSnapshotProvider(client=eastmoney),
            announcements=announcement_service or create_announcement_service(),
            news=NovaeNewsProvider(
                base_url=settings.news_base_url,
                page_size=settings.news_page_size,
                max_pages=min(settings.news_max_pages, 10),
            ),
        )
    )


def get_diagnosis_service(request: Request) -> DiagnosisService:
    service = getattr(request.app.state, "diagnosis_service", None)
    if service is None:
        service = create_diagnosis_service(
            announcement_service=get_announcement_service(request)
        )
        request.app.state.diagnosis_service = service
    return service


@router.post(
    "/stocks/{code}/diagnosis",
    response_model=StockDiagnosis,
    response_model_exclude_none=True,
)
def diagnose_stock(
    code: str,
    force_refresh: bool = Query(default=False),
    _session=Depends(require_connected),
    service: DiagnosisService = Depends(get_diagnosis_service),
) -> StockDiagnosis:
    try:
        symbol = normalize_symbol(code)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="股票代码格式不正确") from error
    if (
        symbol.exchange not in {Exchange.SHANGHAI, Exchange.SHENZHEN}
        or symbol.kind is not InstrumentKind.EQUITY
    ):
        raise HTTPException(status_code=422, detail="当前诊股仅支持沪深 A 股")
    try:
        return service.diagnose(symbol.qualified, force_refresh=force_refresh)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
