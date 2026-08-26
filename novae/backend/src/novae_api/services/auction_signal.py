from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from novae_api.models.auction import AuctionSignal
from novae_api.models.common import RiskGate
from novae_api.scoring.auction_board import (
    AuctionScoreInput,
    classify_formal_state,
    score_auction_candidate,
)
from novae_api.storage.auction_signals import AuctionSignalStore

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


@dataclass(frozen=True, slots=True)
class AuctionSignalContext:
    score_input: AuctionScoreInput
    risk_gate: RiskGate
    risk_flags: tuple[str, ...] = ()
    tradeable: bool = True


class AuctionSignalService:
    def __init__(
        self,
        *,
        store: AuctionSignalStore,
        strategy_version: str,
        now: Callable[[], datetime] | None = None,
        id_factory: Callable[[], str] | None = None,
    ) -> None:
        version = strategy_version.strip()
        if not version:
            raise ValueError("auction strategy version cannot be empty")
        self._store = store
        self._strategy_version = version
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._id_factory = id_factory or (lambda: uuid4().hex)

    def freeze_trade_date(
        self,
        trade_date: date,
        contexts: Sequence[AuctionSignalContext],
    ) -> list[AuctionSignal]:
        created_at = self._now()
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise ValueError("auction service clock must include timezone")
        local = created_at.astimezone(SHANGHAI_TZ)
        if local.date() != trade_date or local.time() < time(9, 25):
            raise ValueError("formal auction signal cannot freeze before 09:25")

        frozen: list[AuctionSignal] = []
        for context in contexts:
            breakdown = score_auction_candidate(context.score_input)
            complete = (
                context.score_input.final_auction is not None
                and not breakdown.critical_missing_reasons
            )
            formal_state = classify_formal_state(
                breakdown,
                risk_gate=context.risk_gate,
                complete=complete,
                tradeable=context.tradeable,
            )
            candidate = context.score_input.candidate
            signal = AuctionSignal(
                id=self._id_factory(),
                trade_date=trade_date,
                code=candidate.code,
                exchange=candidate.exchange,
                name=candidate.name,
                strategy_version=self._strategy_version,
                score=breakdown.total,
                formal_state=formal_state,
                breakdown=breakdown,
                final_auction=context.score_input.final_auction,
                risk_gate=context.risk_gate,
                risk_flags=list(context.risk_flags),
                created_at=created_at,
            )
            frozen.append(self._store.insert_signal_once(signal))
        return frozen
