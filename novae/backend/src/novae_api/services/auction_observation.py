"""Closed-market builder for the next-session auction observation pool."""

from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timezone
from statistics import median
from typing import Any, Callable, TypeVar
from uuid import uuid4

from novae_api.models.auction import (
    AuctionCandidate,
    AuctionDragonTigerState,
    AuctionObservation,
    AuctionObservationTier,
)
from novae_api.models.market import BoardKind, BoardSnapshot, MarketSentiment
from novae_api.models.signals import SignalSnapshot
from novae_api.models.universe import StockMaster
from novae_api.providers.astock.router import AStockMarketRouter, AStockSignalRouter
from novae_api.providers.astock.symbols import normalize_symbol
from novae_api.providers.base import ProviderError, ProviderResult
from novae_api.scoring.auction_observation import (
    AuctionObservationScoreInput,
    classify_observation_tier,
    score_auction_observation,
)
from novae_api.scoring.risk_gate import RiskInputs, assess_risk
from novae_api.services.auction_universe import AuctionUniverseService
from novae_api.services.radar_enrichment import RadarEnrichment, RiskEnrichmentProvider
from novae_api.services.sector_resolver import resolve_sector
from novae_api.storage.auction_observations import AuctionObservationStore

CORE_LIMIT = 20
RESERVE_LIMIT = 50
MAX_FLOAT_CAP = 50_000_000_000
_DataT = TypeVar("_DataT")


def _provider_evidence(
    result: ProviderResult[Any] | None,
    error: ProviderError | None,
) -> dict[str, Any]:
    if result is None:
        return {
            "source": None,
            "as_of": None,
            "warnings": [str(error)] if error is not None else [],
            "available": False,
        }
    return {
        "source": result.source,
        "as_of": result.as_of.isoformat(),
        "warnings": list(result.warnings),
        "available": True,
    }


def _safe(
    call: Callable[[], ProviderResult[_DataT]],
) -> tuple[ProviderResult[_DataT] | None, ProviderError | None]:
    try:
        return call(), None
    except ProviderError as error:
        return None, error


def _advancement_rate(sentiment: MarketSentiment | None) -> float | None:
    if sentiment is None or sentiment.limit_up_count in (None, 0):
        return None
    advanced = sum(
        count for streak, count in sentiment.streak_ladder.items() if streak >= 2
    )
    return advanced / sentiment.limit_up_count * 100


def _candidate_industry_key(industry: str | None) -> str | None:
    value = (industry or "").strip()
    if not value or value.casefold() in {"industry", "unknown", "other", "板块", "未知", "其他"}:
        return None
    return f"candidate-industry:{value}"


class AuctionObservationService:
    """Build and persist one immutable-by-date next-session observation pool."""

    def __init__(
        self,
        *,
        store: AuctionObservationStore,
        universe: AuctionUniverseService,
        market: AStockMarketRouter,
        quotes,
        signals: AStockSignalRouter,
        risks: RiskEnrichmentProvider,
        strategy_version: str,
        now: Callable[[], datetime] | None = None,
        id_factory: Callable[[AuctionCandidate], str] | None = None,
    ) -> None:
        """Initialize the closed-market observation builder.

        Args:
            store: Persistence store for immutable-by-date observation rows.
            universe: Candidate universe builder for the source trading date.
            market: Provider router for sector and market sentiment evidence.
            quotes: Batch quote router used to complete float-market-cap evidence.
            signals: Provider router for stock popularity and fund-flow evidence.
            risks: Provider for announcements, risk gates, and dragon-tiger data.
            strategy_version: Stable strategy identifier stored with each row.
            now: Optional timezone-aware clock used for persistence timestamps.
            id_factory: Optional deterministic identifier factory for tests.
        """

        self._store = store
        self._universe = universe
        self._market = market
        self._quotes = quotes
        self._signals = signals
        self._risks = risks
        self._strategy_version = strategy_version
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._id_factory = id_factory or (lambda candidate: str(uuid4()))

    def ensure(
        self,
        target_trade_date: date,
        source_trade_date: date,
    ) -> list[AuctionObservation]:
        """Return the saved pool or build it once from closed-market evidence.

        Args:
            target_trade_date: Trading date for which the observation pool applies.
            source_trade_date: Closed trading date supplying candidate evidence.

        Returns:
            Persisted core and reserve observation rows for the target date.

        Raises:
            ProviderError: If the required candidate universe cannot be loaded.
        """
        existing = self._store.list_for_date(
            target_trade_date,
            self._strategy_version,
        )
        if existing or self._store.has_completed_build(
            target_trade_date,
            self._strategy_version,
        ):
            return existing

        universe_result = self._universe.build(source_trade_date)
        candidates: list[AuctionCandidate] = universe_result.data
        missing_cap_symbols = [
            normalize_symbol(candidate.qualified_symbol)
            for candidate in candidates
            if candidate.float_cap in (None, 0)
        ]
        quotes_result, quotes_error = (
            _safe(lambda: self._quotes.fetch_quotes(missing_cap_symbols))
            if missing_cap_symbols
            else (None, None)
        )
        cap_quotes = quotes_result.data if quotes_result is not None else {}
        enriched_candidates: list[AuctionCandidate] = []
        for candidate in candidates:
            quote = cap_quotes.get(candidate.qualified_symbol)
            quote_cap = quote.float_market_cap if quote is not None else None
            enriched_candidates.append(
                candidate.model_copy(
                    update={
                        "float_cap": (
                            quote_cap
                            if quote_cap not in (None, 0)
                            else candidate.float_cap
                        )
                    }
                )
            )
        candidates = enriched_candidates
        excluded_large_caps = [
            candidate
            for candidate in candidates
            if candidate.float_cap is not None
            and candidate.float_cap > MAX_FLOAT_CAP
        ]
        candidates = [
            candidate
            for candidate in candidates
            if candidate.float_cap is None
            or candidate.float_cap <= MAX_FLOAT_CAP
        ]
        symbols = [
            normalize_symbol(candidate.qualified_symbol) for candidate in candidates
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
        sentiment_result, sentiment_error = _safe(
            lambda: self._market.fetch_sentiment(source_trade_date)
        )
        boards_result, boards_error = _safe(
            lambda: self._market.fetch_boards(BoardKind.INDUSTRY, limit=100)
        )
        signals_result, signals_error = _safe(lambda: self._signals.fetch(symbols))
        risks_result, risks_error = _safe(
            lambda: self._risks.fetch(securities, trade_date=source_trade_date)
        )

        sentiment = sentiment_result.data if sentiment_result is not None else None
        boards: list[BoardSnapshot] = (
            boards_result.data if boards_result is not None else []
        )
        signals: dict[str, SignalSnapshot] = (
            signals_result.data if signals_result is not None else {}
        )
        risk_rows: dict[str, RadarEnrichment] = (
            risks_result.data if risks_result is not None else {}
        )
        board_pcts = [board.pct for board in boards if board.pct is not None]
        market_median = median(board_pcts) if board_pcts else None
        resolved_boards = {
            candidate.qualified_symbol: (
                resolve_sector(
                    signals.get(candidate.qualified_symbol).industry,
                    boards,
                )
                if signals.get(candidate.qualified_symbol) is not None
                else None
            )
            or resolve_sector(candidate.industry, boards)
            for candidate in candidates
        }
        sector_keys = {
            candidate.qualified_symbol: (
                resolved_boards[candidate.qualified_symbol].code
                if resolved_boards[candidate.qualified_symbol] is not None
                else _candidate_industry_key(candidate.industry)
            )
            for candidate in candidates
        }
        theme_counts = Counter(
            key for key in sector_keys.values() if key is not None
        )
        leader_ranks = self._sector_leader_ranks(candidates, sector_keys)
        quotes_evidence = (
            _provider_evidence(quotes_result, quotes_error)
            if missing_cap_symbols
            else {
                "source": "candidate-pool",
                "as_of": universe_result.as_of.isoformat(),
                "warnings": [],
                "available": True,
            }
        )
        providers = {
            "universe": _provider_evidence(universe_result, None),
            "quotes": quotes_evidence,
            "sentiment": _provider_evidence(sentiment_result, sentiment_error),
            "boards": _provider_evidence(boards_result, boards_error),
            "signals": _provider_evidence(signals_result, signals_error),
            "risks": _provider_evidence(risks_result, risks_error),
        }
        if excluded_large_caps:
            providers["quotes"]["warnings"].append(
                "Excluded float caps above 50 billion yuan: "
                + ", ".join(
                    candidate.qualified_symbol for candidate in excluded_large_caps
                )
            )
        now = self._now()
        rows: list[AuctionObservation] = []
        for candidate in candidates:
            key = candidate.qualified_symbol
            board = resolved_boards[key]
            risk_row = risk_rows.get(key)
            risk_inputs = risk_row.risk if risk_row is not None else RiskInputs()
            dragon_tiger_state = self._dragon_tiger_state(risks_result, risk_row)
            dragon_tiger_source_available = (
                dragon_tiger_state is not AuctionDragonTigerState.UNVERIFIED
            )
            dragon_tiger = risk_row.dragon_tiger if risk_row is not None else None
            assessment = assess_risk(
                replace(
                    risk_inputs,
                    st_or_delisting=(
                        risk_inputs.st_or_delisting
                        or candidate.name.upper().startswith(("ST", "*ST"))
                    ),
                    dragon_tiger_anomaly=(
                        risk_inputs.dragon_tiger_anomaly
                        or bool(dragon_tiger and dragon_tiger.anomaly)
                    ),
                )
            )
            signal = signals.get(key)
            score_input = AuctionObservationScoreInput(
                candidate=candidate,
                board_pct=board.pct if board is not None else None,
                market_median_pct=market_median,
                board_main_net_ratio=(
                    board.main_net_ratio if board is not None else None
                ),
                theme_limit_count=(
                    theme_counts.get(sector_keys[key])
                    if sector_keys[key] is not None
                    else None
                ),
                sector_leader_rank=leader_ranks.get(key),
                recent_main_net_ratio=(
                    signal.main_net_ratio if signal is not None else None
                ),
                advancement_rate=_advancement_rate(sentiment),
                break_rate=sentiment.break_rate if sentiment is not None else None,
                max_streak=sentiment.max_streak if sentiment is not None else None,
                limit_up_count=(
                    sentiment.limit_up_count if sentiment is not None else None
                ),
                limit_down_count=(
                    sentiment.limit_down_count if sentiment is not None else None
                ),
                dragon_tiger_state=dragon_tiger_state,
                institutional_net=(
                    dragon_tiger.institutional_net if dragon_tiger is not None else None
                ),
                dragon_tiger_anomaly=(
                    dragon_tiger.anomaly if dragon_tiger is not None else None
                ),
            )
            breakdown = score_auction_observation(score_input)
            risk_coverage_complete = bool(
                risks_result is not None
                and risk_row is not None
                and assessment.data_complete
            )
            float_cap_known = candidate.float_cap not in (None, 0)
            core_eligible = (
                risk_coverage_complete
                and assessment.gate.value != "blocked"
                and float_cap_known
            )
            raw_score = breakdown.total
            if raw_score >= 72 and not core_eligible:
                restriction_reason = (
                    "Risk gate is blocked"
                    if assessment.gate.value == "blocked"
                    else "Float market cap is unavailable"
                    if not float_cap_known
                    else "Risk or announcement evidence is incomplete"
                )
                breakdown = breakdown.model_copy(
                    update={
                        "total": 71.99,
                        "missing_reasons": {
                            **breakdown.missing_reasons,
                            "core_eligibility": restriction_reason,
                        },
                    }
                )
            tier = classify_observation_tier(
                breakdown.total,
                core_eligible=core_eligible,
            )
            if tier is None:
                continue
            rows.append(
                AuctionObservation(
                    id=self._id_factory(candidate),
                    target_trade_date=target_trade_date,
                    source_trade_date=source_trade_date,
                    strategy_version=self._strategy_version,
                    candidate=candidate,
                    score=breakdown.total,
                    tier=tier,
                    breakdown=breakdown,
                    risk_gate=assessment.gate,
                    risk_flags=assessment.flags,
                    dragon_tiger_state=dragon_tiger_state,
                    evidence={
                        "providers": providers,
                        "sector": {
                            "raw": candidate.industry,
                            "signal_industry": (
                                signal.industry if signal is not None else None
                            ),
                            "resolved": board.name if board is not None else None,
                            "code": board.code if board is not None else None,
                            "grouping": (
                                "board"
                                if board is not None
                                else "candidate_industry"
                                if sector_keys[key] is not None
                                else None
                            ),
                        },
                        "risk_coverage_complete": risk_coverage_complete,
                        "float_cap": {
                            "known": float_cap_known,
                            "value": candidate.float_cap,
                            "maximum": MAX_FLOAT_CAP,
                        },
                        "dragon_tiger_source_available": dragon_tiger_source_available,
                        "raw_score": raw_score,
                        "scoring_inputs": {
                            "board_pct": score_input.board_pct,
                            "market_median_pct": score_input.market_median_pct,
                            "board_main_net_ratio": score_input.board_main_net_ratio,
                            "theme_limit_count": score_input.theme_limit_count,
                            "sector_leader_rank": score_input.sector_leader_rank,
                            "recent_main_net_ratio": score_input.recent_main_net_ratio,
                            "advancement_rate": score_input.advancement_rate,
                            "break_rate": score_input.break_rate,
                            "max_streak": score_input.max_streak,
                            "limit_up_count": score_input.limit_up_count,
                            "limit_down_count": score_input.limit_down_count,
                            "institutional_net": score_input.institutional_net,
                            "dragon_tiger_anomaly": score_input.dragon_tiger_anomaly,
                        },
                    },
                    created_at=now,
                    updated_at=now,
                )
            )

        core = sorted(
            (row for row in rows if row.tier is AuctionObservationTier.CORE),
            key=lambda row: (-row.score, row.candidate.priority, row.candidate.code),
        )[:CORE_LIMIT]
        reserve = sorted(
            (row for row in rows if row.tier is AuctionObservationTier.RESERVE),
            key=lambda row: (-row.score, row.candidate.priority, row.candidate.code),
        )[:RESERVE_LIMIT]
        selected = [*core, *reserve]
        self._store.upsert_many(selected)
        self._store.record_completed_build(
            target_trade_date=target_trade_date,
            source_trade_date=source_trade_date,
            strategy_version=self._strategy_version,
            result_count=len(selected),
            evidence={
                "providers": providers,
                "candidate_count": len(universe_result.data),
                "eligible_count": len(candidates),
                "excluded_large_caps": [
                    candidate.qualified_symbol for candidate in excluded_large_caps
                ],
            },
            completed_at=now,
        )
        return self._store.list_for_date(target_trade_date, self._strategy_version)

    @staticmethod
    def _dragon_tiger_state(
        risks_result: ProviderResult | None,
        risk_row: RadarEnrichment | None,
    ) -> AuctionDragonTigerState:
        if (
            risks_result is None
            or risk_row is None
            or risk_row.risk.dragon_tiger_anomaly is None
        ):
            return AuctionDragonTigerState.UNVERIFIED
        if risk_row.dragon_tiger is None:
            return AuctionDragonTigerState.VERIFIED_NOT_LISTED
        return AuctionDragonTigerState.VERIFIED_LISTED

    @staticmethod
    def _sector_leader_ranks(
        candidates: list[AuctionCandidate],
        sector_keys: dict[str, str | None],
    ) -> dict[str, int]:
        groups: dict[str, list[AuctionCandidate]] = {}
        for candidate in candidates:
            sector_key = sector_keys[candidate.qualified_symbol]
            if sector_key is None:
                continue
            groups.setdefault(sector_key, []).append(candidate)
        ranks: dict[str, int] = {}
        for group in groups.values():
            ordered = sorted(
                group,
                key=lambda candidate: (
                    -(candidate.previous_limit_days or 0),
                    -(
                        candidate.seal_fund / candidate.float_cap
                        if candidate.seal_fund is not None
                        and candidate.float_cap not in (None, 0)
                        else 0
                    ),
                    candidate.priority,
                    candidate.code,
                ),
            )
            for rank, candidate in enumerate(ordered, start=1):
                ranks[candidate.qualified_symbol] = rank
        return ranks
