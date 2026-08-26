from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from statistics import median

from novae_api.models.auction import AuctionCandidate, AuctionSignal
from novae_api.models.market import BoardKind, BoardSnapshot, MarketSentiment
from novae_api.models.signals import SignalSnapshot
from novae_api.models.universe import StockMaster
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderError
from novae_api.scoring.auction_board import AuctionScoreInput
from novae_api.scoring.risk_gate import RiskInputs, assess_risk
from novae_api.services.auction_signal import AuctionSignalContext, AuctionSignalService
from novae_api.services.radar_enrichment import RadarEnrichment
from novae_api.services.sector_resolver import resolve_sector
from novae_api.storage.auction_signals import AuctionSignalStore


def _safe(call: Callable[[], object]):
    try:
        return call()
    except ProviderError:
        return None


def _advancement_rate(
    previous: MarketSentiment | None,
    prior: MarketSentiment | None,
) -> float | None:
    if previous is None or prior is None or prior.limit_up_count in (None, 0):
        return None
    advanced = sum(
        count
        for streak, count in previous.streak_ladder.items()
        if streak >= 2
    )
    return advanced / prior.limit_up_count * 100


def _reason_strength(reason: str | None) -> float:
    length = len((reason or "").strip())
    if length >= 18:
        return 1.0
    if length >= 8:
        return 0.7
    if length:
        return 0.4
    return 0.0


class AuctionSignalPipeline:
    def __init__(
        self,
        *,
        store: AuctionSignalStore,
        universe,
        final_quotes,
        market,
        signals,
        risks,
        signal_service: AuctionSignalService,
        strategy_version: str,
    ) -> None:
        self._store = store
        self._universe = universe
        self._final_quotes = final_quotes
        self._market = market
        self._signals = signals
        self._risks = risks
        self._signal_service = signal_service
        self._strategy_version = strategy_version

    def freeze(
        self,
        *,
        trade_date: date,
        previous_trade_date: date,
        prior_trade_date: date,
        candidates: Sequence[AuctionCandidate] | None = None,
    ) -> list[AuctionSignal]:
        existing = self._store.list_signals(
            trade_date=trade_date,
            strategy_version=self._strategy_version,
        )
        if existing:
            return existing

        if candidates is None:
            universe_result = self._universe.build(previous_trade_date)
            candidates = list(universe_result.data)
        else:
            candidates = list(candidates)
        symbols = [
            normalize_symbol(f"{candidate.code}.{candidate.exchange}")
            for candidate in candidates
        ]
        securities = [
            StockMaster(
                code=symbol.code,
                exchange=symbol.exchange.value,
                name=candidate.name,
                board=symbol.board.value,
                kind=symbol.kind.value,
            )
            for candidate, symbol in zip(candidates, symbols, strict=True)
        ]
        final_result = _safe(
            lambda: self._final_quotes.fetch_final(symbols, trade_date)
        )
        previous_result = _safe(
            lambda: self._market.fetch_sentiment(previous_trade_date)
        )
        prior_result = _safe(lambda: self._market.fetch_sentiment(prior_trade_date))
        boards_result = _safe(
            lambda: self._market.fetch_boards(BoardKind.INDUSTRY, limit=100)
        )
        signals_result = _safe(lambda: self._signals.fetch(symbols))
        risks_result = _safe(
            lambda: self._risks.fetch(securities, trade_date=trade_date)
        )

        finals = final_result.data if final_result is not None else {}
        previous = previous_result.data if previous_result is not None else None
        prior = prior_result.data if prior_result is not None else None
        boards: list[BoardSnapshot] = (
            boards_result.data if boards_result is not None else []
        )
        signal_rows: dict[str, SignalSnapshot] = (
            signals_result.data if signals_result is not None else {}
        )
        risk_rows: dict[str, RadarEnrichment] = (
            risks_result.data if risks_result is not None else {}
        )
        board_pcts = [board.pct for board in boards if board.pct is not None]
        market_median = median(board_pcts) if board_pcts else None
        candidate_boards = {
            candidate.qualified_symbol: (
                resolve_sector(
                    signal_rows.get(candidate.qualified_symbol).industry,
                    boards,
                )
                if signal_rows.get(candidate.qualified_symbol) is not None
                else None
            )
            or resolve_sector(candidate.industry, boards)
            for candidate in candidates
        }
        theme_counts = Counter(
            board.code for board in candidate_boards.values() if board is not None
        )
        sector_ranks = self._sector_ranks(candidates, finals, candidate_boards)

        contexts: list[AuctionSignalContext] = []
        advancement = _advancement_rate(previous, prior)
        for candidate in candidates:
            key = candidate.qualified_symbol
            final = finals.get(key)
            board = candidate_boards[key]
            stock_signal = signal_rows.get(key)
            risk_row = risk_rows.get(key)
            risk_inputs = risk_row.risk if risk_row is not None else RiskInputs()
            at_limit_up = bool(
                final is not None and final.price >= final.limit_up * 0.999
            )
            assessment = assess_risk(
                replace(
                    risk_inputs,
                    st_or_delisting=candidate.name.upper().startswith(("ST", "*ST")),
                    at_limit_up=risk_inputs.at_limit_up or at_limit_up,
                )
            )
            institutional_net = None
            if risks_result is not None:
                institutional_net = (
                    risk_row.dragon_tiger.institutional_net
                    if risk_row is not None and risk_row.dragon_tiger is not None
                    else 0.0
                )
            contexts.append(
                AuctionSignalContext(
                    score_input=AuctionScoreInput(
                        candidate=candidate,
                        final_auction=final,
                        advancement_rate=advancement,
                        break_rate=previous.break_rate if previous else None,
                        max_streak=previous.max_streak if previous else None,
                        limit_up_count=(previous.limit_up_count if previous else None),
                        limit_down_count=(
                            previous.limit_down_count if previous else None
                        ),
                        sector_return_pct=board.pct if board else None,
                        market_median_pct=market_median,
                        sector_main_net_ratio=(
                            board.main_net_ratio if board else None
                        ),
                        theme_limit_count=(
                            theme_counts[board.code]
                            if board is not None
                            else None
                        ),
                        sector_leader_rank=sector_ranks.get(key),
                        reason_strength=_reason_strength(candidate.reason),
                        yesterday_amount=candidate.amount,
                        float_shares=(
                            candidate.float_cap / final.previous_close
                            if candidate.float_cap not in (None, 0)
                            and final is not None
                            else None
                        ),
                        sector_change_pct=board.pct if board else None,
                        hot_rank=candidate.hot_rank,
                        hot_rank_change=(0 if candidate.hot_rank is not None else None),
                        recent_main_net_ratio=(
                            stock_signal.main_net_ratio if stock_signal else None
                        ),
                        institutional_net=institutional_net,
                        popularity_rank=candidate.popularity_rank,
                        popularity_heat=candidate.popularity_heat,
                        popularity_rank_change=candidate.popularity_rank_change,
                        popularity_tag=candidate.popularity_tag,
                    ),
                    risk_gate=assessment.gate,
                    risk_flags=tuple(assessment.flags),
                    tradeable=not at_limit_up,
                )
            )
        return self._signal_service.freeze_trade_date(trade_date, contexts)

    @staticmethod
    def _sector_ranks(candidates, finals, candidate_boards) -> dict[str, int]:
        groups: dict[str, list[tuple[str, float]]] = {}
        for candidate in candidates:
            final = finals.get(candidate.qualified_symbol)
            board = candidate_boards.get(candidate.qualified_symbol)
            if board is None or final is None:
                continue
            change = (final.price / final.previous_close - 1) * 100
            groups.setdefault(board.code, []).append(
                (candidate.qualified_symbol, change)
            )
        ranks: dict[str, int] = {}
        for rows in groups.values():
            for rank, (key, _) in enumerate(
                sorted(rows, key=lambda item: item[1], reverse=True),
                start=1,
            ):
                ranks[key] = rank
        return ranks
