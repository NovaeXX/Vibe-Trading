from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from threading import RLock
from typing import Protocol
from zoneinfo import ZoneInfo

from novae_api.models.market import Quote
from novae_api.models.universe import (
    LiquidityBasis,
    LiquidityMetric,
    StockMaster,
    UniverseMember,
    UniverseSnapshot,
)
from novae_api.providers.astock.symbols import AStockSymbol, normalize_symbol
from novae_api.providers.base import ProviderResult
from novae_api.services.eligibility import EligibilityPolicy
from novae_api.services.quote_cache import QuoteSnapshotCache

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class StockMasterProvider(Protocol):
    def fetch_stock_universe(self) -> ProviderResult[list[StockMaster]]: ...


LiquidityProvider = Callable[
    [Sequence[StockMaster], dict[str, Quote]],
    dict[str, LiquidityMetric],
]


class UniverseService:
    def __init__(
        self,
        *,
        master_provider: StockMasterProvider,
        quote_cache: QuoteSnapshotCache,
        policy: EligibilityPolicy | None = None,
        liquidity_provider: LiquidityProvider | None = None,
        master_ttl_seconds: int = 86_400,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._master_provider = master_provider
        self._quote_cache = quote_cache
        self._policy = policy or EligibilityPolicy()
        self._liquidity_provider = liquidity_provider or self._current_amounts
        self._master_ttl = timedelta(seconds=master_ttl_seconds)
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._lock = RLock()
        self._master_result: ProviderResult[list[StockMaster]] | None = None
        self._master_fetched_at: datetime | None = None

    def get_snapshot(self, *, force_refresh: bool = False) -> UniverseSnapshot:
        with self._lock:
            now = self._now()
            masters = self._get_masters(now, force_refresh=force_refresh)
            trade_date = now.astimezone(SHANGHAI_TZ).date()
            static_reasons = {
                security.qualified: self._policy.security_reasons(
                    security,
                    as_of=trade_date,
                )
                for security in masters.data
            }
            quote_candidates = [
                security
                for security in masters.data
                if not static_reasons[security.qualified]
            ]
            symbols = [self._to_symbol(security) for security in quote_candidates]
            quotes = self._quote_cache.get(symbols, force_refresh=force_refresh)
            liquidity = self._liquidity_provider(quote_candidates, quotes.data)
            members: list[UniverseMember] = []
            exclusion_counts: Counter[str] = Counter()

            for security in masters.data:
                security_reasons = static_reasons[security.qualified]
                if security_reasons:
                    reasons = [reason.value for reason in security_reasons]
                    exclusion_counts.update(reasons)
                    members.append(
                        UniverseMember(
                            security=security,
                            quote=None,
                            liquidity=LiquidityMetric(
                                amount=None,
                                basis=LiquidityBasis.UNKNOWN,
                            ),
                            eligible=False,
                            exclusion_reasons=reasons,
                        )
                    )
                    continue
                quote = quotes.data.get(security.qualified)
                liquidity_metric = liquidity.get(
                    security.qualified,
                    LiquidityMetric(amount=None, basis=LiquidityBasis.UNKNOWN),
                )
                evaluation = self._policy.evaluate(
                    security,
                    quote,
                    as_of=trade_date,
                    liquidity_amount=liquidity_metric.amount,
                    is_suspended=quote is not None and quote.price is None,
                )
                reasons = [reason.value for reason in evaluation.reasons]
                exclusion_counts.update(reasons)
                members.append(
                    UniverseMember(
                        security=security,
                        quote=quote,
                        liquidity=liquidity_metric,
                        eligible=evaluation.eligible,
                        exclusion_reasons=reasons,
                    )
                )

            warnings = list(dict.fromkeys((*masters.warnings, *quotes.warnings)))
            missing_listing_dates = sum(
                security.list_date is None for security in quote_candidates
            )
            if missing_listing_dates:
                warnings.append(
                    f"{missing_listing_dates} 只静态合格股票缺少上市日期，新股过滤未完全核验"
                )
            return UniverseSnapshot(
                source="+".join(dict.fromkeys((masters.source, quotes.source))),
                as_of=max(masters.as_of, quotes.as_of),
                total_count=len(members),
                eligible_count=sum(member.eligible for member in members),
                members=members,
                exclusion_counts=dict(exclusion_counts),
                warnings=warnings,
            )

    def _get_masters(
        self,
        now: datetime,
        *,
        force_refresh: bool,
    ) -> ProviderResult[list[StockMaster]]:
        cache_valid = (
            self._master_result is not None
            and self._master_fetched_at is not None
            and now - self._master_fetched_at <= self._master_ttl
        )
        if force_refresh or not cache_valid:
            self._master_result = self._master_provider.fetch_stock_universe()
            self._master_fetched_at = now
        assert self._master_result is not None
        return self._master_result

    @staticmethod
    def _to_symbol(security: StockMaster) -> AStockSymbol:
        return normalize_symbol(security.qualified)

    @staticmethod
    def _current_amounts(
        securities: Sequence[StockMaster],
        quotes: dict[str, Quote],
    ) -> dict[str, LiquidityMetric]:
        return {
            security.qualified: LiquidityMetric(
                amount=(
                    quotes[security.qualified].amount
                    if security.qualified in quotes
                    else None
                ),
                basis=(
                    LiquidityBasis.CURRENT_SESSION
                    if security.qualified in quotes
                    else LiquidityBasis.UNKNOWN
                ),
            )
            for security in securities
        }
