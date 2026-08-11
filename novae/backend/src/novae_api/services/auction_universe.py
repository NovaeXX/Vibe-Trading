from datetime import date

from novae_api.models.auction import AuctionCandidate, LimitPoolItem
from novae_api.providers.astock.symbols import Board, is_mvp_security, normalize_symbol
from novae_api.providers.astock.ths import HotReason, ThsPopularityItem
from novae_api.providers.base import ProviderError, ProviderResult


def is_main_board_candidate(qualified_symbol: str, *, name: str) -> bool:
    try:
        symbol = normalize_symbol(qualified_symbol)
    except ValueError:
        return False
    return symbol.board is Board.MAIN and is_mvp_security(symbol, name=name)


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
        popularity: list[ThsPopularityItem] = []
        try:
            hot_result = self._hot_reason_provider.fetch_hot_reasons(trade_date)
        except ProviderError as error:
            warnings.append(f"hot reasons unavailable: {error}")
        else:
            hot_reasons = hot_result.data
            warnings.extend(hot_result.warnings)
            sources.append(hot_result.source)
            as_of_values.append(hot_result.as_of)
        try:
            popularity_result = self._hot_reason_provider.fetch_popularity("day")
        except (ProviderError, AttributeError) as error:
            warnings.append(f"THS popularity unavailable: {error}")
        else:
            popularity = popularity_result.data
            warnings.extend(popularity_result.warnings)
            sources.append(popularity_result.source)
            as_of_values.append(popularity_result.as_of)

        excluded = {item.qualified_symbol for item in pool_result.data.limit_down}
        candidates: dict[str, AuctionCandidate] = {}
        for source, rows in (
            ("previous_limit_up", pool_result.data.limit_up),
            ("previous_broken", pool_result.data.broken),
            ("previous_pool", pool_result.data.previous_limit_up),
        ):
            for item in rows:
                if item.qualified_symbol in excluded or not is_main_board_candidate(
                    item.qualified_symbol,
                    name=item.name,
                ):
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
                    }
                )
                continue
            if not is_main_board_candidate(qualified, name=hot.name):
                continue
            candidates[qualified] = AuctionCandidate(
                code=hot.code,
                exchange=hot.exchange,
                name=hot.name,
                priority=len(candidates),
                sources=["hot_reason"],
                reason=hot.reason,
                amount=hot.amount,
                turnover=hot.turnover,
            )
        board_keys = set(candidates)
        for item in popularity:
            qualified = f"{item.code}.{item.exchange}"
            if qualified in excluded:
                continue
            existing = candidates.get(qualified)
            update = {
                "popularity_rank": item.rank,
                "popularity_heat": item.heat,
                "popularity_rank_change": item.rank_change,
                "popularity_tag": item.popularity_tag,
                "popularity_concepts": item.concepts,
            }
            if existing is not None:
                candidates[qualified] = existing.model_copy(
                    update={
                        **update,
                        "sources": list(
                            dict.fromkeys((*existing.sources, "ths_popularity"))
                        ),
                        "industry": existing.industry or (item.concepts[0] if item.concepts else None),
                    }
                )
                continue
            if not is_main_board_candidate(qualified, name=item.name):
                continue
            candidates[qualified] = AuctionCandidate(
                code=item.code,
                exchange=item.exchange,
                name=item.name,
                priority=len(candidates),
                sources=["ths_popularity"],
                industry=item.concepts[0] if item.concepts else None,
                reason=" / ".join(item.concepts) or item.popularity_tag,
                **update,
            )

        source_priority = {
            "previous_limit_up": 0,
            "previous_broken": 1,
            "previous_pool": 2,
            "hot_reason": 3,
        }
        board_rows = sorted(
            (candidates[key] for key in board_keys),
            key=lambda row: (
                min(source_priority.get(source, 9) for source in row.sources),
                -len(row.sources),
                row.popularity_rank or 101,
                -(row.previous_limit_days or 0),
                row.code,
            ),
        )
        popularity_rows = sorted(
            (
                row
                for key, row in candidates.items()
                if key not in board_keys
            ),
            key=lambda row: (
                row.popularity_rank or 101,
                -(row.popularity_heat or 0),
                row.code,
            ),
        )
        popularity_quota = min(20, self._candidate_limit // 4)
        board_quota = self._candidate_limit - popularity_quota
        selected = [*board_rows[:board_quota], *popularity_rows[:popularity_quota]]
        if len(board_rows) < board_quota:
            selected.extend(
                popularity_rows[popularity_quota : popularity_quota + board_quota - len(board_rows)]
            )
        if len(popularity_rows) < popularity_quota:
            selected.extend(
                board_rows[board_quota : board_quota + popularity_quota - len(popularity_rows)]
            )
        selected_keys = {row.qualified_symbol for row in selected}
        if len(selected) < self._candidate_limit:
            selected.extend(
                row
                for row in [*board_rows, *popularity_rows]
                if row.qualified_symbol not in selected_keys
            )
        ordered = [
            row.model_copy(update={"priority": index})
            for index, row in enumerate(selected[: self._candidate_limit])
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
            evidence_fields = (
                "previous_limit_days",
                "first_seal",
                "seal_fund",
                "break_times",
                "amount",
                "float_cap",
                "turnover",
                "board_stat",
            )
            candidates[item.qualified_symbol] = existing.model_copy(
                update={
                    "sources": list(dict.fromkeys((*existing.sources, source))),
                    "industry": existing.industry or item.industry,
                    **{
                        field: (
                            getattr(existing, field)
                            if getattr(existing, field) is not None
                            else getattr(item, field if field != "previous_limit_days" else "limit_days")
                        )
                        for field in evidence_fields
                    },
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
