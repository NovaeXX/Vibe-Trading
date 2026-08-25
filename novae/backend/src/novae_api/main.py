from contextlib import asynccontextmanager

from fastapi import FastAPI

from novae_api.api.routes.auth import is_request_authorized, router as auth_router
from novae_api.api.routes.auction import router as auction_router
from novae_api.api.routes.collector import router as collector_router
from novae_api.api.routes.diagnosis import router as diagnosis_router
from novae_api.api.routes.decisions import router as decisions_router
from novae_api.api.routes.health import router as health_router
from novae_api.api.routes.global_observation import router as global_observation_router
from novae_api.api.routes.announcements import router as announcements_router
from novae_api.api.routes.jobs import router as jobs_router
from novae_api.api.routes.market import router as market_router
from novae_api.api.routes.multibagger import router as multibagger_router
from novae_api.api.routes.portfolios import router as portfolios_router
from novae_api.api.routes.quotes import router as quotes_router
from novae_api.api.routes.quant import router as quant_router
from novae_api.api.routes.radar import router as radar_router
from novae_api.api.routes.reports import router as reports_router
from novae_api.api.routes.watchlists import router as watchlists_router
from novae_api.config import get_settings
from novae_api.services.auction_runtime import create_auction_runtime
from novae_api.services.quant_runtime import create_quant_runtime

settings = get_settings()


@asynccontextmanager
async def lifespan(application: FastAPI):
    runtime = getattr(application.state, "auction_runtime", None)
    if settings.auction_runtime_enabled and runtime is None:
        runtime = create_auction_runtime(
            database_path=settings.database_path,
            strategy_version=settings.auction_strategy_version,
            candidate_limit=settings.auction_candidate_limit,
        )
        application.state.auction_runtime = runtime
    if runtime is not None and settings.auction_runtime_enabled:
        runtime.start()
    if settings.quant_runtime_enabled and not hasattr(application.state, "quant_runtime"):
        application.state.quant_runtime = create_quant_runtime(
            database_path=settings.database_path,
            strategy_version=settings.quant_strategy_version,
            shadow_mode=settings.quant_shadow_mode,
        )
    try:
        yield
    finally:
        active_runtime = getattr(application.state, "auction_runtime", runtime)
        if active_runtime is not None:
            active_runtime.stop()

app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    docs_url=f"{settings.api_prefix}/docs",
    openapi_url=f"{settings.api_prefix}/openapi.json",
    lifespan=lifespan,
)
app.state.job_authorizer = is_request_authorized
app.include_router(auth_router, prefix=settings.api_prefix)
app.include_router(auction_router, prefix=settings.api_prefix)
app.include_router(collector_router, prefix=settings.api_prefix)
app.include_router(diagnosis_router, prefix=settings.api_prefix)
app.include_router(decisions_router, prefix=settings.api_prefix)
app.include_router(health_router, prefix=settings.api_prefix)
app.include_router(global_observation_router, prefix=settings.api_prefix)
app.include_router(announcements_router, prefix=settings.api_prefix)
app.include_router(market_router, prefix=settings.api_prefix)
app.include_router(jobs_router, prefix=settings.api_prefix)
app.include_router(radar_router, prefix=settings.api_prefix)
app.include_router(multibagger_router, prefix=settings.api_prefix)
app.include_router(quotes_router, prefix=settings.api_prefix)
app.include_router(quant_router, prefix=settings.api_prefix)
app.include_router(watchlists_router, prefix=settings.api_prefix)
app.include_router(portfolios_router, prefix=settings.api_prefix)
app.include_router(reports_router, prefix=settings.api_prefix)
