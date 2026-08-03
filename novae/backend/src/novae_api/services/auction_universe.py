from datetime import date

from novae_api.models.auction import AuctionCandidate, LimitPoolItem
from novae_api.providers.astock.symbols import is_mvp_security, normalize_symbol
from novae_api.providers.astock.ths import HotReason
from novae_api.providers.base import ProviderError, ProviderResult


class AuctionUniverseService:
    def __init__(
        self,
        *,
        pool_provider,
        hot_reason_provider,
        candidate_limit: int = 80,
    ) -> None:
        if not 1 <= candidate_limit <= 80:
            raise ValueError("auction candidate limit must be between 1 and 80")
        self._pool_provider = pool_provider
        self._hot_reason_provider = hot_reason_provider
        self._candidate_limit = candidate_limit

    def build(self, trade_date: date) -> ProviderResult[list[AuctionCandidate]]:
        pool_result = self._pool_provider.fetch_snapshot(trade_date)
        warnings = list(pool_result.warnings)
        sources = [pool_result.source]
        as_of_values = [pool_result.as_of]
        hot_reasons: list[HotReason] = []
        try:
            hot_result = self._hot_reason_provider.fetch_hot_reasons(trade_date)
        except ProviderError as error:
            warnings.append(f"hot reasons unavailable: {error}")
        else:
            hot_reasons = hot_result.data
            warnings.extend(hot_result.warnings)
            sources.append(hot_result.source)
            as_of_values.append(hot_result.as_of)

        excluded = {item.qualified_symbol for item in pool_result.data.limit_down}
        candidates: dict[str, AuctionCandidate] = {}
        for source, rows in (
            ("previous_limit_up", pool_result.data.limit_up),
            ("previous_broken", pool_result.data.broken),
            ("previous_pool", pool_result.data.previous_limit_up),
        ):
            for item in rows:
                if item.qualified_symbol in excluded:
                    continue
                self._merge_pool_item(candidates, item, source)

        for hot_rank, hot in enumerate(hot_reasons, start=1):
            qualified = f"{hot.code}.{hot.exchange}"
            if qualified in excluded:
                continue
            existing = candidates.get(qualified)
            if existing is not None:
                candidates[qualified] = existing.model_copy(
                    update={
                        "sources": list(dict.fromkeys((*existing.sources, "hot_reason"))),
                        "reason": hot.reason or existing.reason,
                        "hot_rank": existing.hot_rank or hot_rank,
                    }
                )
                continue
            try:
                symbol = normalize_symbol(qualified)
            except ValueError:
                continue
            if not is_mvp_security(symbol, name=hot.name):
                continue
            candidates[qualified] = AuctionCandidate(
                code=hot.code,
                exchange=hot.exchange,
                name=hot.name,
                priority=len(candidates),
                sources=["hot_reason"],
                reason=hot.reason,
                hot_rank=hot_rank,
                amount=hot.amount,
                turnover=hot.turnover,
            )

        ordered = sorted(candidates.values(), key=lambda row: (row.priority, row.code))
        ordered = [
            row.model_copy(update={"priority": index})
            for index, row in enumerate(ordered[: self._candidate_limit])
        ]
        return ProviderResult(
            source="+".join(dict.fromkeys(sources)),
            as_of=max(as_of_values),
            data=ordered,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    @staticmethod
    def _merge_pool_item(
        candidates: dict[str, AuctionCandidate],
        item: LimitPoolItem,
        source: str,
    ) -> None:
        existing = candidates.get(item.qualified_symbol)
        if existing is not None:
            candidates[item.qualified_symbol] = existing.model_copy(
                update={
                    "sources": list(dict.fromkeys((*existing.sources, source))),
                    "industry": existing.industry or item.industry,
                }
            )
            return
        candidates[item.qualified_symbol] = AuctionCandidate(
            code=item.code,
            exchange=item.exchange,
            name=item.name,
            priority=len(candidates),
            sources=[source],
            industry=item.industry,
            previous_limit_days=item.limit_days,
            first_seal=item.first_seal,
            seal_fund=item.seal_fund,
            break_times=item.break_times,
            amount=item.amount,
            float_cap=item.float_cap,
            turnover=item.turnover,
            board_stat=item.board_stat,
        )
