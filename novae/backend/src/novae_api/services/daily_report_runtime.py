from collections.abc import Callable
from datetime import datetime, timedelta

from pydantic import ValidationError

from novae_api.config import Settings, get_settings
from novae_api.models.instruments import MarketCode
from novae_api.models.radar import RadarRanking
from novae_api.providers.astock.cninfo import CninfoProvider
from novae_api.providers.news.novae_news import NovaeNewsProvider
from novae_api.providers.news.plugin_first import PluginFirstNewsProvider
from novae_api.services.daily_report import DailyReportService
from novae_api.services.news_events import StockEntity
from novae_api.services.news_window import NewsWindowService
from novae_api.services.ranking_jobs import RankingJobService
from novae_api.storage.database import Database
from novae_api.storage.collector_batches import CollectorBatchStore
from novae_api.storage.security_master import SecurityMasterStore
from novae_api.storage.reports import ReportStore


def build_daily_report_service(
    jobs: RankingJobService,
    *,
    settings: Settings | None = None,
    stock_provider: CninfoProvider | None = None,
    now: Callable[[], datetime] | None = None,
) -> DailyReportService:
    resolved_settings = settings or get_settings()
    database = Database(resolved_settings.database_path)
    database.initialize()
    provider = stock_provider or CninfoProvider()
    master_store = SecurityMasterStore(database)

    def load_stocks() -> tuple[StockEntity, ...]:
        sector_by_code: dict[str, str | None] = {}
        raw_radar = jobs.get_latest_result("radar")
        if raw_radar is not None:
            try:
                radar = RadarRanking.model_validate(raw_radar)
                sector_by_code = {row.code: row.sector for row in radar.rows}
            except ValidationError:
                sector_by_code = {}
        master = master_store.current_or_none()
        securities = (
            master.records
            if master is not None
            else provider.fetch_stock_universe().data
        )
        return tuple(
            StockEntity(
                code=security.code,
                name=security.name,
                market=MarketCode.A,
                sector=sector_by_code.get(security.code),
            )
            for security in securities
        )

    return DailyReportService(
        news=NewsWindowService(
            provider=PluginFirstNewsProvider(
                CollectorBatchStore(database),
                fallback=NovaeNewsProvider(
                    base_url=resolved_settings.news_base_url,
                    page_size=resolved_settings.news_page_size,
                    max_pages=resolved_settings.news_max_pages,
                ),
            ),
            stale_after=timedelta(
                minutes=resolved_settings.news_stale_after_minutes
            ),
        ),
        reports=ReportStore(database),
        stock_loader=load_stocks,
        now=now,
    )
