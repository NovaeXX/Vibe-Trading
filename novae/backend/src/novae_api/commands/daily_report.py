import sys
from datetime import datetime, timezone

from novae_api.config import get_settings
from novae_api.providers.ai.codex_oauth import CodexOAuthAnalysisModel
from novae_api.services.daily_report_runtime import build_daily_report_service
from novae_api.services.ranking_jobs import RankingJobService
from novae_api.services.scheduled_daily_report import run_scheduled_daily_report
from novae_api.storage.cache import CacheStore
from novae_api.storage.database import Database
from novae_api.storage.jobs import JobStore


DEFAULT_REPORT_OWNER = "owner"


def main() -> int:
    settings = get_settings()
    database = Database(settings.database_path)
    database.initialize()
    jobs = RankingJobService(
        jobs=JobStore(database),
        cache=CacheStore(database),
    )
    try:
        service = build_daily_report_service(jobs, settings=settings)
        model = CodexOAuthAnalysisModel(
            model=settings.codex_model,
            timeout=settings.analysis_timeout_seconds,
        )
        outcome = run_scheduled_daily_report(
            owner_id=DEFAULT_REPORT_OWNER,
            service=service,
            jobs=jobs,
            model=model,
            now=lambda: datetime.now(timezone.utc),
        )
    except Exception as error:
        message = str(error).strip() or error.__class__.__name__
        print(f"NOVAE 自动日报失败：{message}", file=sys.stderr)
        return 1
    finally:
        jobs.close()
    print(f"NOVAE 自动日报：{outcome.message}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
