from collections.abc import Callable
from datetime import date, datetime, time, timezone
import hashlib
import json
import math
from uuid import uuid4
from zoneinfo import ZoneInfo
from typing import Protocol

from novae_api.models.market import KlineBar, WencaiSnapshot
from novae_api.models.quant_strategy import (
    STRATEGY_VERSION,
    QuantCandidate,
    QuantCandidateRun,
    StrategyAccountKind,
)
from novae_api.models.universe import (
    SecurityMasterSnapshot,
    UniverseMember,
    UniverseSnapshot,
)
from novae_api.providers.astock.symbols import AStockSymbol, normalize_symbol
from novae_api.providers.base import ProviderResult
from novae_api.scoring.quant_strategy import (
    Composite69Inputs,
    derive_signal_factors,
    MarketStabilizationInputs,
    QuantScore,
    RsiSignalInputs,
    rank_candidates,
    score_composite_69,
    score_market_stabilization,
    score_rsi,
)


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_WENCAI_QUERY = "非ST，上市天数大于60天，近20日日均成交额大于2亿元"


class CandidateInputsIncomplete(RuntimeError):
    pass


class SecurityMasterSnapshotProvider(Protocol):
    def current(self) -> SecurityMasterSnapshot: ...


class SecurityMasterServiceAccess(Protocol):
    store: SecurityMasterSnapshotProvider


class UniverseProvider(Protocol):
    def get_snapshot(self) -> UniverseSnapshot: ...


class CandidateDataProvider(Protocol):
    def daily_bars(
        self, symbol: AStockSymbol, *, end_date: date, limit: int
    ) -> ProviderResult[list[KlineBar]]: ...

    def wencai_snapshot(
        self, query_text: str, *, signal_date: date
    ) -> WencaiSnapshot: ...


class CandidateStore(Protocol):
    def candidates_for(
        self, signal_date: date, *, strategy_version: str
    ) -> list[QuantCandidate] | None: ...

    def freeze(
        self,
        run: QuantCandidateRun,
        candidates: list[QuantCandidate],
        *,
        wencai: WencaiSnapshot | None,
        operation_claim=None,
    ) -> list[QuantCandidate]: ...


def _unit(value: float) -> float:
    return min(1.0, max(0.0, value)) if math.isfinite(value) else 0.0


def _canonical_hash(value) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _canonical_bytes(value) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


class QuantCandidateService:
    """Generate one immutable, explainable candidate set after the signal close."""

    def __init__(
        self,
        *,
        security_master: SecurityMasterSnapshotProvider | SecurityMasterServiceAccess,
        universe: UniverseProvider,
        data: CandidateDataProvider,
        store: CandidateStore,
        wencai_query: str = DEFAULT_WENCAI_QUERY,
        market_regime: float = 0.7,
        sector_strength: Callable[[UniverseMember], float] | None = None,
        auction_strength: Callable[[UniverseMember, date], float] | None = None,
        max_eligible_symbols: int = 6_000,
        strategy_version: str = STRATEGY_VERSION,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._security_master = security_master
        self._universe = universe
        self._data = data
        self._store = store
        self._wencai_query = wencai_query
        self._market_regime = _unit(market_regime)
        self._sector_strength = sector_strength or (lambda member: 0.5)
        self._auction_strength = auction_strength or (
            lambda member, signal_date: 0.0
        )
        if max_eligible_symbols < 1:
            raise ValueError("max eligible symbols must be positive")
        self._max_eligible_symbols = max_eligible_symbols
        self._strategy_version = strategy_version
        self._now = now or (lambda: datetime.now(timezone.utc))

    def _master_snapshot(self) -> SecurityMasterSnapshot:
        backing_store = getattr(self._security_master, "store", None)
        snapshot = (
            backing_store.current()
            if backing_store is not None
            else self._security_master.current()
        )
        if not isinstance(snapshot, SecurityMasterSnapshot):
            raise TypeError("security master must expose its frozen snapshot")
        return snapshot

    def generate(
        self, signal_date: date, *, operation_claim=None
    ) -> list[QuantCandidate]:
        frozen = self._store.candidates_for(
            signal_date, strategy_version=self._strategy_version
        )
        if frozen is not None:
            return frozen

        created_at = self._now()
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise ValueError("candidate clock must be timezone-aware")
        local_now = created_at.astimezone(SHANGHAI_TZ)
        if signal_date > local_now.date():
            raise ValueError("signal date cannot be in the future")
        if signal_date == local_now.date() and local_now.time() < time(15):
            raise ValueError("same-day candidates can only be generated after close")
        master = self._master_snapshot()
        universe = self._universe.get_snapshot()
        if master.captured_at.astimezone(SHANGHAI_TZ).date() > signal_date:
            raise ValueError("security master snapshot is newer than signal date")
        if universe.as_of.astimezone(SHANGHAI_TZ).date() != signal_date:
            raise ValueError("universe snapshot must belong to signal date")

        wencai = self._data.wencai_snapshot(
            self._wencai_query, signal_date=signal_date
        )
        wencai_available = wencai.freshness == "fresh"
        wencai_codes = self._wencai_codes(wencai) if wencai_available else set()
        incomplete_symbols: list[str] = []
        master_codes = {record.qualified for record in master.records}
        eligible_members = sorted(
            (
                member for member in universe.members
                if member.eligible
                and member.security.qualified in master_codes
            ),
            key=lambda member: member.security.qualified,
        )
        if len(eligible_members) > self._max_eligible_symbols:
            raise CandidateInputsIncomplete(
                f"eligible universe exceeds limit: {len(eligible_members)}"
            )
        run_id = f"run-{uuid4()}"
        bar_hasher = hashlib.sha256()
        candidates: list[QuantCandidate] = []
        sector_inputs: dict[str, float] = {}
        auction_inputs: dict[str, float] = {}

        for member in eligible_members:
            full_code = member.security.qualified
            result = self._data.daily_bars(
                normalize_symbol(full_code), end_date=signal_date, limit=70
            )
            bars = sorted(
                (
                    bar for bar in result.data
                    if bar.timestamp.astimezone(SHANGHAI_TZ).date() <= signal_date
                ),
                key=lambda bar: bar.timestamp,
            )
            bar_hasher.update(_canonical_bytes({
                "fullCode": full_code,
                "bars": [bar.model_dump(mode="json") for bar in bars],
            }))
            bar_hasher.update(b"\n")
            if (
                len(bars) < 20
                or bars[-1].timestamp.astimezone(SHANGHAI_TZ).date()
                != signal_date
            ):
                incomplete_symbols.append(full_code)
                continue
            sector = _unit(self._sector_strength(member))
            auction = _unit(self._auction_strength(member, signal_date))
            sector_inputs[full_code] = sector
            auction_inputs[full_code] = auction
            candidates.extend(self._score_member(
                member,
                bars,
                signal_date=signal_date,
                run_id=run_id,
                enhanced=full_code in wencai_codes,
                sector=sector,
                auction=auction,
                created_at=created_at,
            ))

        if incomplete_symbols:
            preview = ", ".join(incomplete_symbols[:5])
            raise CandidateInputsIncomplete(
                "completed signal-date daily bars unavailable for "
                f"{len(incomplete_symbols)} eligible symbols: {preview}"
            )

        bar_hash = bar_hasher.hexdigest()
        wencai_snapshot_id = (
            f"wencai-{_canonical_hash(wencai.model_dump(mode='json'))[:32]}"
            if wencai_available else None
        )
        run = QuantCandidateRun(
            id=run_id,
            strategy_version=self._strategy_version,
            signal_date=signal_date,
            security_master_snapshot_id=master.snapshot_id,
            bar_content_sha256=bar_hash,
            wencai_snapshot_id=wencai_snapshot_id,
            wencai_state="available" if wencai_available else "unavailable",
            inputs={
                "marketRegime": self._market_regime,
                "wencaiQuery": self._wencai_query,
                "wencaiState": (
                    "available" if wencai_available else "unavailable"
                ),
                "universeSource": universe.source,
                "universeAsOf": universe.as_of.isoformat(),
                "universeContentSha256": _canonical_hash([
                    {
                        "fullCode": member.security.qualified,
                        "eligible": member.eligible,
                        "exclusionReasons": member.exclusion_reasons,
                    }
                    for member in sorted(
                        universe.members,
                        key=lambda item: item.security.qualified,
                    )
                ]),
                "minimumBaseScore": 60,
                "minimumFinalScore": 70,
                "barEndDate": signal_date.isoformat(),
                "sectorStrengthBySymbol": sector_inputs,
                "auctionStrengthBySymbol": auction_inputs,
                "pluginEnhancementWeights": {
                    "auction": 10 / 3,
                    "sector": 10 / 3,
                    "wencai": 10 / 3,
                    "maximum": 10,
                },
            },
            created_at=created_at,
        )
        freeze_options = {
            "wencai": wencai if wencai_available else None,
        }
        if operation_claim is not None:
            freeze_options["operation_claim"] = operation_claim
        return self._store.freeze(
            run, rank_candidates(candidates), **freeze_options
        )

    @staticmethod
    def _wencai_codes(snapshot: WencaiSnapshot) -> set[str]:
        codes: set[str] = set()
        for row in snapshot.rows:
            security = row.get("security")
            if isinstance(security, dict):
                full_code = str(security.get("fullCode") or "")
                if full_code:
                    codes.add(full_code)
        return codes

    def _score_member(
        self,
        member: UniverseMember,
        bars: list[KlineBar],
        *,
        signal_date: date,
        run_id: str,
        enhanced: bool,
        sector: float,
        auction: float,
        created_at: datetime,
    ) -> list[QuantCandidate]:
        candidates: list[QuantCandidate] = []
        factors = derive_signal_factors(bars)
        if factors is None:
            return candidates
        amount = (
            bars[-1].amount
            if bars[-1].amount is not None
            else member.liquidity.amount or 0
        )
        liquidity = _unit(amount / 200_000_000)
        enhancement = 1.0 if enhanced else 0.0
        scores = {
                StrategyAccountKind.RSI: score_rsi(RsiSignalInputs(
                    rsi_recovery=factors.rsi_recovery,
                    trend=factors.trend,
                    liquidity=liquidity,
                    sector=sector,
                    wencai_bonus=enhancement * 10,
                )),
                StrategyAccountKind.MARKET_STABILIZATION:
                    score_market_stabilization(MarketStabilizationInputs(
                        market_regime=self._market_regime,
                        individual_trend=factors.trend,
                        liquidity=liquidity,
                        sector=sector,
                        wencai_bonus=enhancement * 10,
                    )),
                StrategyAccountKind.COMPOSITE_69:
                    score_composite_69(Composite69Inputs(
                        atr_structure=factors.atr_structure,
                        rsi=factors.rsi_position,
                        trend=factors.trend,
                        fibonacci_proximity=factors.fibonacci_proximity,
                        liquidity=liquidity,
                        auction_bonus=auction * 10 / 3,
                        sector_bonus=sector * 10 / 3,
                        wencai_bonus=enhancement * 10 / 3,
                    )),
        }
        for account, score in scores.items():
            if score.eligible:
                candidates.append(self._candidate(
                    member,
                    account=account,
                    score=score,
                    amount=amount,
                    atr=factors.atr,
                    enhanced=enhanced,
                    signal_date=signal_date,
                    run_id=run_id,
                    created_at=created_at,
                ))
        return candidates

    def _candidate(
        self,
        member: UniverseMember,
        *,
        account: StrategyAccountKind,
        score: QuantScore,
        amount: float,
        atr: float,
        enhanced: bool,
        signal_date: date,
        run_id: str,
        created_at: datetime,
    ) -> QuantCandidate:
        identity = _canonical_hash({
            "version": self._strategy_version,
            "account": account.value,
            "signalDate": signal_date.isoformat(),
            "fullCode": member.security.qualified,
        })
        return QuantCandidate(
            id=f"candidate-{identity[:32]}",
            strategy_version=self._strategy_version,
            account=account,
            signal_date=signal_date,
            full_code=member.security.qualified,
            name=member.security.name,
            score=score.total,
            amount=amount,
            signal_atr=round(atr, 6),
            reasons=list(score.reasons),
            wencai_enhanced=enhanced,
            input_snapshot_id=run_id,
            created_at=created_at,
        )
