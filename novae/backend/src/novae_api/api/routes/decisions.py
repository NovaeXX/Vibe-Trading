from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from novae_api.models.common import ContractModel
from novae_api.models.decision import DecisionSnapshot, DecisionSnapshotBatch
from novae_api.providers.astock.eastmoney import EastmoneySectorProvider
from novae_api.providers.astock.eastmoney_signals import (
    EastmoneySignalSnapshotProvider,
)
from novae_api.providers.astock.history import (
    AStockHistoryRouter,
    BaiduKlineProvider,
    MootdxKlineProvider,
)
from novae_api.providers.astock.sina_signals import SinaSignalSnapshotProvider
from novae_api.providers.astock.tencent import TencentQuoteProvider
from novae_api.services.decision_snapshot import (
    DecisionSnapshotService,
    DecisionSnapshotUnavailable,
)


from novae_api.services.fund_flow_score import FundFlowScoreService

router = APIRouter(tags=["decisions"])


class DecisionBatchRequest(ContractModel):
    codes: list[str] = Field(min_length=1, max_length=100)


def create_decision_snapshot_service() -> DecisionSnapshotService:
    return DecisionSnapshotService(
        quotes=TencentQuoteProvider(),
        sector_provider=EastmoneySectorProvider(),
        fund_flow=FundFlowScoreService(
            [
                EastmoneySignalSnapshotProvider(page_size=5_000),
                SinaSignalSnapshotProvider(),
            ],
            ttl_seconds=60,
        ),
        history=AStockHistoryRouter(
            [MootdxKlineProvider(), BaiduKlineProvider()],
            ttl_seconds=600,
        ),
    )


def get_decision_snapshot_service(request: Request) -> DecisionSnapshotService:
    service = getattr(request.app.state, "decision_snapshot_service", None)
    if service is None:
        service = create_decision_snapshot_service()
        request.app.state.decision_snapshot_service = service
    return service


@router.get(
    "/stocks/{code}/decision",
    response_model=DecisionSnapshot,
    response_model_exclude_none=True,
)
def read_stock_decision(
    code: str,
    service: DecisionSnapshotService = Depends(get_decision_snapshot_service),
) -> DecisionSnapshot:
    try:
        return service.snapshot(code)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except DecisionSnapshotUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post(
    "/stocks/decisions",
    response_model=DecisionSnapshotBatch,
    response_model_exclude_none=True,
)
def read_stock_decisions(
    payload: DecisionBatchRequest,
    service: DecisionSnapshotService = Depends(get_decision_snapshot_service),
) -> DecisionSnapshotBatch:
    return service.batch(payload.codes)