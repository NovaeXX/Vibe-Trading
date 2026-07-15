from collections.abc import Callable, Mapping
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from threading import RLock
from typing import Any

from novae_api.models.common import JobState, MarketPhase
from novae_api.providers.base import ProviderResult
from novae_api.services.trading_calendar import ChinaTradingCalendar
from novae_api.storage.cache import CacheStore
from novae_api.storage.jobs import InvalidJobTransition, JobAlreadyRunning, JobStore


class JobAuthorizationRequired(PermissionError):
    pass


class RankingJobUnavailable(LookupError):
    pass


Runner = Callable[[], Any]
MarketContext = Callable[[], tuple[date, MarketPhase]]


class RankingJobService:
    def __init__(
        self,
        *,
        jobs: JobStore,
        cache: CacheStore,
        runners: Mapping[str, Runner] | None = None,
        executor: Executor | None = None,
        market_context: MarketContext | None = None,
        now: Callable[[], datetime] | None = None,
        result_ttl_seconds: int = 86_400,
        stale_job_seconds: int = 600,
    ) -> None:
        if stale_job_seconds < 1:
            raise ValueError("stale_job_seconds must be positive")
        self._jobs = jobs
        self._cache = cache
        self._runners = dict(runners or {})
        self._executor = executor or ThreadPoolExecutor(
            max_workers=2,
            thread_name_prefix="novae-ranking",
        )
        self._owns_executor = executor is None
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._calendar = ChinaTradingCalendar()
        self._market_context = market_context or self._default_market_context
        self._result_ttl_seconds = result_ttl_seconds
        self._stale_after = timedelta(seconds=stale_job_seconds)
        self._futures: dict[str, Future[Any]] = {}
        self._lock = RLock()
        self._recover_stale()

    def register(self, kind: str, runner: Runner) -> None:
        normalized_kind = kind.strip()
        if not normalized_kind:
            raise ValueError("job kind cannot be empty")
        with self._lock:
            self._runners[normalized_kind] = runner

    def trigger(
        self,
        kind: str,
        *,
        authorized: bool,
        runner: Runner | None = None,
    ) -> JobState:
        if not authorized:
            raise JobAuthorizationRequired("heavy ranking refresh requires authorization")
        normalized_kind = kind.strip()
        with self._lock:
            self._recover_stale()
            selected_runner = runner or self._runners.get(normalized_kind)
            if selected_runner is None:
                raise RankingJobUnavailable(normalized_kind)
            try:
                job = self._jobs.start(normalized_kind)
            except JobAlreadyRunning as error:
                return self._jobs.get(error.job_id)
            future = self._executor.submit(self._execute, job.id, selected_runner)
            self._futures[job.id] = future
            future.add_done_callback(lambda _: self._forget_future(job.id))
            return job

    def wait(self, job_id: str, *, timeout: float | None = None) -> JobState:
        with self._lock:
            future = self._futures.get(job_id)
        if future is not None:
            future.result(timeout=timeout)
        return self._jobs.get(job_id)

    def get_latest_job(self, kind: str) -> JobState | None:
        self._recover_stale()
        return self._jobs.latest(kind)

    def get_latest_result(self, kind: str) -> Any | None:
        cached = self._cache.get(self._cache_key(kind), lambda value: value)
        return cached.result.data if cached is not None else None

    def close(self) -> None:
        if self._owns_executor and isinstance(self._executor, ThreadPoolExecutor):
            self._executor.shutdown(wait=False, cancel_futures=False)

    def _execute(self, job_id: str, runner: Runner) -> None:
        try:
            result = runner()
            now = self._now()
            trade_date, market_phase = self._market_context()
            self._cache.put(
                self._cache_key(self._jobs.get(job_id).kind),
                ProviderResult(source="novae-ranking", as_of=now, data=result),
                trade_date=trade_date,
                market_phase=market_phase,
                updated_at=now,
                ttl_seconds=self._result_ttl_seconds,
            )
            self._jobs.succeed(job_id)
        except Exception as error:
            message = str(error).strip() or error.__class__.__name__
            try:
                self._jobs.fail(job_id, message[:1_000])
            except InvalidJobTransition:
                return

    def _recover_stale(self) -> None:
        self._jobs.fail_stale(before=self._now() - self._stale_after)

    def _forget_future(self, job_id: str) -> None:
        with self._lock:
            self._futures.pop(job_id, None)

    def _default_market_context(self) -> tuple[date, MarketPhase]:
        moment = self._calendar.inspect(self._now())
        return moment.trade_date, moment.phase

    @staticmethod
    def _cache_key(kind: str) -> str:
        return f"ranking:{kind.strip()}:latest"
