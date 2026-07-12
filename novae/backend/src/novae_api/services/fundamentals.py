from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from threading import RLock
from typing import Protocol

from novae_api.models.fundamentals import FinancialSnapshot, FundamentalProfile
from novae_api.models.market import Quote
from novae_api.providers.astock.symbols import AStockSymbol
from novae_api.providers.base import ProviderError, ProviderResult


class FinancialProvider(Protocol):
    name: str

    def fetch(self, symbol: AStockSymbol) -> ProviderResult[FinancialSnapshot]: ...


def _ratio(numerator: float | None, denominator: float | None, *, percent: bool) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    value = numerator / denominator
    return value * 100 if percent else value


def _annual_factor(snapshot: FinancialSnapshot) -> float:
    if snapshot.report_period is None:
        return 1
    month = snapshot.report_period.month
    return 4 if month <= 3 else 2 if month <= 6 else 4 / 3 if month <= 9 else 1


def _rounded(value: float | None) -> float | None:
    return round(value, 2) if value is not None else None


class FundamentalsService:
    def __init__(
        self,
        *,
        quick_provider: FinancialProvider,
        deep_provider: FinancialProvider,
        ttl_seconds: int = 21_600,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._quick_provider = quick_provider
        self._deep_provider = deep_provider
        self._ttl = timedelta(seconds=ttl_seconds)
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._quick_cache: dict[
            str,
            tuple[datetime, ProviderResult[FinancialSnapshot]],
        ] = {}
        self._deep_cache: dict[
            str,
            tuple[datetime, ProviderResult[FundamentalProfile]],
        ] = {}
        self._lock = RLock()

    def quick(
        self,
        symbol: AStockSymbol,
        quote: Quote,
    ) -> ProviderResult[FundamentalProfile]:
        snapshot = self._quick_snapshot(symbol)
        return ProviderResult(
            source=snapshot.source,
            as_of=snapshot.as_of,
            data=self.build_profile(snapshot.data, quote),
            warnings=snapshot.warnings,
        )

    def deep(
        self,
        symbol: AStockSymbol,
        quote: Quote,
    ) -> ProviderResult[FundamentalProfile]:
        with self._lock:
            cached = self._deep_cache.get(symbol.qualified)
            now = self._now()
            if cached is not None and now - cached[0] <= self._ttl:
                return cached[1]

        quick_result: ProviderResult[FinancialSnapshot] | None
        quick_error: ProviderError | None = None
        try:
            quick_result = self._quick_snapshot(symbol)
        except ProviderError as error:
            quick_result = None
            quick_error = error
        deep_error: ProviderError | None = None
        try:
            deep_result = self._deep_provider.fetch(symbol)
        except ProviderError as error:
            deep_result = None
            deep_error = error
        if quick_result is None and deep_result is None:
            assert deep_error is not None
            raise deep_error from quick_error

        warnings: list[str] = []
        sources: list[str] = []
        times: list[datetime] = []
        if quick_error is not None:
            warnings.append(f"{self._quick_provider.name}: {quick_error}")
        if deep_error is not None:
            warnings.append(f"{self._deep_provider.name}: {deep_error}")
        if quick_result is not None:
            sources.append(quick_result.source)
            times.append(quick_result.as_of)
            warnings.extend(quick_result.warnings)
        if deep_result is not None:
            sources.append(deep_result.source)
            times.append(deep_result.as_of)
            warnings.extend(deep_result.warnings)

        if quick_result is not None and deep_result is not None:
            snapshot = self.merge_snapshots(quick_result.data, deep_result.data)
        elif deep_result is not None:
            snapshot = deep_result.data
        else:
            assert quick_result is not None
            snapshot = quick_result.data
        result = ProviderResult(
            source="+".join(dict.fromkeys(sources)),
            as_of=max(times),
            data=self.build_profile(snapshot, quote),
            warnings=tuple(dict.fromkeys(warnings)),
        )
        with self._lock:
            self._deep_cache[symbol.qualified] = (self._now(), result)
        return result

    def _quick_snapshot(self, symbol: AStockSymbol) -> ProviderResult[FinancialSnapshot]:
        with self._lock:
            cached = self._quick_cache.get(symbol.qualified)
            now = self._now()
            if cached is not None and now - cached[0] <= self._ttl:
                return cached[1]
        result = self._quick_provider.fetch(symbol)
        with self._lock:
            self._quick_cache[symbol.qualified] = (self._now(), result)
        return result

    @staticmethod
    def merge_snapshots(
        quick: FinancialSnapshot,
        deep: FinancialSnapshot,
    ) -> FinancialSnapshot:
        merged = quick.model_dump()
        for name, value in deep.model_dump().items():
            if name == "financial_periods":
                merged[name] = max(quick.financial_periods, deep.financial_periods)
            elif value is not None:
                merged[name] = value
        return FinancialSnapshot.model_validate(merged)

    @staticmethod
    def build_profile(
        snapshot: FinancialSnapshot,
        quote: Quote,
    ) -> FundamentalProfile:
        gross_margin = None
        if snapshot.revenue not in (None, 0) and snapshot.operating_cost is not None:
            gross_margin = (snapshot.revenue - snapshot.operating_cost) / snapshot.revenue * 100
        net_margin = _ratio(snapshot.net_profit, snapshot.revenue, percent=True)
        debt_ratio = _ratio(snapshot.total_liabilities, snapshot.total_assets, percent=True)
        current_ratio = _ratio(snapshot.current_assets, snapshot.current_liabilities, percent=False)
        ocf_to_profit = _ratio(
            snapshot.operating_cash_flow,
            snapshot.net_profit,
            percent=True,
        )
        roe = _ratio(snapshot.net_profit, snapshot.equity, percent=True)
        if roe is not None:
            roe *= _annual_factor(snapshot)
        rd_ratio = _ratio(snapshot.rd_expense, snapshot.revenue, percent=True)
        metrics = {
            "revenue_yoy": snapshot.revenue_yoy,
            "net_profit_yoy": snapshot.net_profit_yoy,
            "gross_margin": gross_margin,
            "net_margin": net_margin,
            "debt_ratio": debt_ratio,
            "current_ratio": current_ratio,
            "ocf_to_profit": ocf_to_profit,
            "roe": roe,
            "rd_ratio": rd_ratio,
        }
        return FundamentalProfile(
            report_period=snapshot.report_period,
            financial_periods=snapshot.financial_periods,
            revenue_yoy=_rounded(snapshot.revenue_yoy),
            net_profit_yoy=_rounded(snapshot.net_profit_yoy),
            gross_margin=_rounded(gross_margin),
            net_margin=_rounded(net_margin),
            debt_ratio=_rounded(debt_ratio),
            current_ratio=_rounded(current_ratio),
            ocf_to_profit=_rounded(ocf_to_profit),
            roe=_rounded(roe),
            rd_ratio=_rounded(rd_ratio),
            pe_ttm=quote.pe_ttm,
            pb=quote.pb,
            market_cap=quote.market_cap,
            revenue=snapshot.revenue,
            net_profit=snapshot.net_profit,
            operating_cash_flow=snapshot.operating_cash_flow,
            missing_fields=[name for name, value in metrics.items() if value is None],
        )

