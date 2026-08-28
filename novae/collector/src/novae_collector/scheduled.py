from collections import deque
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta

from novae_collector.realtime import CloudSubscriptionProvider, CollectionWorkPlan


class PlanTaskRunner:
    """Consume non-streaming work from NOVAE's signed collector plan."""

    def __init__(
        self,
        *,
        plan_provider: CloudSubscriptionProvider,
        collect_catalog: Callable[[], object],
        collect_snapshot: Callable[[Sequence[str]], object],
        collect_candle: Callable[[str, int], object],
        collect_minute_candle: Callable[[str, int], object],
        collect_classifications: Callable[[Sequence[str]], object],
        collect_rankings: Callable[[Sequence[str]], object],
        collect_news: Callable[[str], object],
        collect_auction: Callable[[Sequence[str]], object],
    ) -> None:
        self.plan_provider = plan_provider
        self.collect_catalog = collect_catalog
        self.collect_snapshot = collect_snapshot
        self.collect_candle = collect_candle
        self.collect_minute_candle = collect_minute_candle
        self.collect_classifications = collect_classifications
        self.collect_rankings = collect_rankings
        self.collect_news = collect_news
        self.collect_auction = collect_auction
        self._catalog_last_success_at: datetime | None = None
        self._snapshot_date = None
        self._snapshot_done: set[str] = set()
        self._snapshot_pending: deque[str] = deque()
        self._candle_key: tuple[str, object] | None = None
        self._candle_done: set[str] = set()
        self._candle_pending: deque[str] = deque()
        self._last_auction_slot: tuple[object, int] | None = None
        self._minute_last_attempt_at: dict[str, datetime] = {}
        self._classification_done: set[str] = set()
        self._classification_pending: deque[str] = deque()
        self._ranking_last_attempt_at: datetime | None = None
        self._news_last_attempt_at: dict[str, datetime] = {}

    @staticmethod
    def _extend_pending(
        pending: deque[str], done: set[str], codes: Sequence[str]
    ) -> None:
        queued = set(pending)
        for code in codes:
            if code not in done and code not in queued:
                pending.append(code)
                queued.add(code)

    def _sync_snapshot(self, plan: CollectionWorkPlan, now: datetime) -> None:
        if self._snapshot_date != now.date():
            self._snapshot_date = now.date()
            self._snapshot_done.clear()
            self._snapshot_pending.clear()
        self._extend_pending(
            self._snapshot_pending,
            self._snapshot_done,
            plan.close_snapshot_codes,
        )

    def _sync_candles(self, plan: CollectionWorkPlan, now: datetime) -> None:
        key = (
            ("backfill", None)
            if plan.candle_limit == 70
            else ("incremental", now.date())
        )
        if self._candle_key != key:
            self._candle_key = key
            self._candle_done.clear()
            self._candle_pending.clear()
        self._extend_pending(
            self._candle_pending,
            self._candle_done,
            plan.candle_codes,
        )

    @staticmethod
    def _after_close(now: datetime) -> bool:
        return now.weekday() < 5 and (now.hour, now.minute) >= (15, 5)

    @staticmethod
    def _backfill_window(now: datetime) -> bool:
        return (
            now.weekday() >= 5
            or (now.hour, now.minute) < (9, 0)
            or (now.hour, now.minute) >= (15, 5)
        )

    @staticmethod
    def _auction_slot(now: datetime) -> tuple[object, int] | None:
        seconds = now.hour * 3_600 + now.minute * 60 + now.second
        start = 9 * 3_600 + 15 * 60
        end = 9 * 3_600 + 26 * 60
        if now.weekday() >= 5 or not start <= seconds < end:
            return None
        return now.date(), seconds // 5

    @staticmethod
    def _market_window(now: datetime) -> bool:
        if now.weekday() >= 5:
            return False
        clock = (now.hour, now.minute)
        return (9, 30) <= clock < (11, 31) or (13, 0) <= clock < (15, 1)

    def tick(self, now: datetime) -> tuple[str, ...]:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("scheduled collector clock must be timezone-aware")
        self.plan_provider()
        plan = self.plan_provider.collection_plan
        actions: list[str] = []

        if plan.catalog_due and (
            self._catalog_last_success_at is None
            or now - self._catalog_last_success_at >= timedelta(hours=20)
        ):
            self.collect_catalog()
            self._catalog_last_success_at = now
            actions.append("catalog")

        slot = self._auction_slot(now)
        if plan.auction_codes and slot is not None and slot != self._last_auction_slot:
            self.collect_auction(plan.auction_codes)
            self._last_auction_slot = slot
            actions.append("auction")

        self._sync_snapshot(plan, now)
        if self._after_close(now) and self._snapshot_pending:
            chunk = tuple(list(self._snapshot_pending)[:100])
            self.collect_snapshot(chunk)
            for code in chunk:
                self._snapshot_pending.popleft()
                self._snapshot_done.add(code)
            actions.append("snapshot")

        self._sync_candles(plan, now)
        candle_window = (
            self._backfill_window(now)
            if plan.candle_limit == 70
            else self._after_close(now)
        )
        if candle_window and self._candle_pending:
            code = self._candle_pending[0]
            self.collect_candle(code, plan.candle_limit)
            self._candle_pending.popleft()
            self._candle_done.add(code)
            actions.append("candle")

        if self._market_window(now) and plan.minute_candle_codes:
            active = set(plan.minute_candle_codes)
            self._minute_last_attempt_at = {
                code: attempted
                for code, attempted in self._minute_last_attempt_at.items()
                if code in active
            }
            due_code = next(
                (
                    code for code in plan.minute_candle_codes
                    if code not in self._minute_last_attempt_at
                    or now - self._minute_last_attempt_at[code]
                    >= timedelta(seconds=60)
                ),
                None,
            )
            if due_code is not None:
                self._minute_last_attempt_at[due_code] = now
                self.collect_minute_candle(due_code, 260)
                actions.append("minute_candle")

        self._extend_pending(
            self._classification_pending,
            self._classification_done,
            plan.classification_codes,
        )
        if self._backfill_window(now) and self._classification_pending:
            chunk = tuple(list(self._classification_pending)[:100])
            self.collect_classifications(chunk)
            for code in chunk:
                self._classification_pending.popleft()
                self._classification_done.add(code)
            actions.append("classification")

        if (
            plan.rankings_due
            and plan.close_snapshot_codes
            and self._market_window(now)
            and (
                self._ranking_last_attempt_at is None
                or now - self._ranking_last_attempt_at >= timedelta(seconds=60)
            )
        ):
            self._ranking_last_attempt_at = now
            self.collect_rankings(plan.close_snapshot_codes)
            actions.append("ranking")

        active_keywords = set(plan.news_keywords)
        self._news_last_attempt_at = {
            keyword: attempted
            for keyword, attempted in self._news_last_attempt_at.items()
            if keyword in active_keywords
        }
        due_keyword = next((
            keyword for keyword in plan.news_keywords
            if keyword not in self._news_last_attempt_at
            or now - self._news_last_attempt_at[keyword] >= timedelta(minutes=5)
        ), None)
        if due_keyword is not None:
            self._news_last_attempt_at[due_keyword] = now
            self.collect_news(due_keyword)
            actions.append("news")

        return tuple(actions)
