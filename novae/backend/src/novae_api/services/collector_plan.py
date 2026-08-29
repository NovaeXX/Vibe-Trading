from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta, timezone

from novae_api.models.collector import (
    CollectorCodeGroup,
    CollectorDataset,
    CollectorLevel2Plan,
    CollectorPlan,
    CollectorSubscriptionPlan,
)
from novae_api.models.simulation import FillSide, IntentState
from novae_api.storage.collector_batches import CollectorBatchStore
from novae_api.storage.cache import CacheStore
from novae_api.storage.database import Database
from novae_api.storage.kline_requests import KlineRequestStore
from novae_api.storage.quant_candidates import QuantCandidateStore
from novae_api.storage.security_master import SecurityMasterStore
from novae_api.storage.simulation import SimulationStore


GROUPS: tuple[tuple[str, int], ...] = (
    ("pending_exits", 1),
    ("positions", 2),
    ("buy_intents", 3),
    ("candidates", 4),
    ("watchlist", 5),
    ("auction_focus", 6),
    ("shortline_focus", 7),
)


def _unique_codes(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(
        str(value).strip().upper() for value in values if str(value).strip()
    ))


class CollectorPlanService:
    """Build the one cloud-owned collection plan consumed by Windows."""

    def __init__(
        self,
        database: Database,
        *,
        strategy_version: str,
        max_codes: int = 100,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not 1 <= max_codes <= 100:
            raise ValueError("collector plan limit must be between 1 and 100")
        self.database = database
        self.strategy_version = strategy_version
        self.max_codes = max_codes
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.batches = CollectorBatchStore(database)
        self.cache = CacheStore(database)
        self.master = SecurityMasterStore(database)
        self.kline_requests = KlineRequestStore(database)
        self.candidates = QuantCandidateStore(database)
        self.ledger = SimulationStore(database)

    def _latest_candidate_codes(self) -> list[str]:
        with self.database.connection() as connection:
            row = connection.execute(
                """
                SELECT signal_date FROM quant_candidate_runs
                WHERE strategy_version = ?
                ORDER BY signal_date DESC, created_at DESC LIMIT 1
                """,
                (self.strategy_version,),
            ).fetchone()
        if row is None:
            return []
        return [
            candidate.full_code
            for candidate in self.candidates.candidates_for(
                date.fromisoformat(row["signal_date"]),
                strategy_version=self.strategy_version,
            ) or []
        ]

    def _qualified_watchlist_codes(self, known_codes: set[str]) -> list[str]:
        by_symbol = {code[:6]: code for code in known_codes}
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT item.symbol
                FROM watchlist_items AS item
                JOIN watchlists AS list ON list.id = item.watchlist_id
                WHERE item.market = 'A'
                ORDER BY item.added_at DESC, item.symbol ASC
                """
            ).fetchall()
        result: list[str] = []
        for row in rows:
            symbol = str(row["symbol"]).strip().upper()
            qualified = symbol if symbol in known_codes else by_symbol.get(symbol)
            if qualified is not None:
                result.append(qualified)
        return _unique_codes(result)

    def _auction_focus_codes(self) -> list[str]:
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT code, exchange
                FROM auction_observations
                WHERE strategy_version = ?
                  AND target_trade_date = (
                      SELECT MAX(target_trade_date)
                      FROM auction_observations
                      WHERE strategy_version = ?
                  )
                ORDER BY CASE tier WHEN 'core' THEN 0 ELSE 1 END,
                         score DESC, code ASC
                """,
                (self.strategy_version, self.strategy_version),
            ).fetchall()
        return _unique_codes(
            [f"{row['code']}.{row['exchange']}" for row in rows]
        )

    def _priority_plan(
        self, grouped_codes: dict[str, Sequence[str]]
    ) -> CollectorSubscriptionPlan:
        selected: list[str] = []
        dropped: list[str] = []
        groups: list[CollectorCodeGroup] = []
        seen: set[str] = set()
        for name, priority in GROUPS:
            group_selected: list[str] = []
            for code in _unique_codes(grouped_codes.get(name, ())):
                if code in seen:
                    continue
                seen.add(code)
                if len(selected) < self.max_codes:
                    selected.append(code)
                    group_selected.append(code)
                else:
                    dropped.append(code)
            groups.append(CollectorCodeGroup(
                name=name,
                priority=priority,
                codes=group_selected,
            ))
        return CollectorSubscriptionPlan(
            maxCodes=self.max_codes,
            codes=selected,
            groups=groups,
            droppedCodes=dropped,
        )

    def _candle_work(self, universe_codes: Sequence[str]) -> tuple[list[str], str]:
        universe = _unique_codes(universe_codes)
        if not universe:
            return [], (
                "backfill70"
                if self.batches.latest(CollectorDataset.CANDLE) is None
                else "incremental2"
            )
        period_scopes = [f"{code}|7" for code in universe]
        placeholders = ",".join("?" for _ in period_scopes)
        with self.database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT DISTINCT scope_key
                FROM collector_batch_scopes
                WHERE dataset = 'candle'
                  AND scope_kind = 'symbol_period'
                  AND scope_key IN ({placeholders})
                """,
                tuple(period_scopes),
            ).fetchall()
        covered = {
            str(row["scope_key"]).split("|", 1)[0] for row in rows
        }
        missing = [code for code in universe if code not in covered]
        return (missing, "backfill70") if missing else (universe, "incremental2")

    def _classification_work(self, universe_codes: Sequence[str]) -> list[str]:
        universe = _unique_codes(universe_codes)
        if not universe:
            return []
        keys = [
            f"{code}|{kind}"
            for code in universe
            for kind in ("block", "industry")
        ]
        rows = []
        with self.database.connection() as connection:
            for offset in range(0, len(keys), 500):
                batch = keys[offset:offset + 500]
                placeholders = ",".join("?" for _ in batch)
                rows.extend(
                    connection.execute(
                        f"""
                        SELECT scope_key
                        FROM collector_batch_scopes
                        WHERE dataset = 'classification'
                          AND scope_kind = 'symbol_classification'
                          AND scope_key IN ({placeholders})
                        """,
                        tuple(batch),
                    ).fetchall()
                )
        counts: dict[str, set[str]] = {}
        for row in rows:
            code, kind = str(row["scope_key"]).split("|", 1)
            counts.setdefault(code, set()).add(kind)
        return [
            code for code in universe
            if counts.get(code) != {"block", "industry"}
        ]

    def _shortline_focus_codes(self) -> list[str]:
        codes: list[str] = []
        cached = self.cache.get("ranking:radar:latest", lambda value: value)
        raw = cached.result.data if cached is not None else None
        if isinstance(raw, dict) and isinstance(raw.get("rows"), list):
            for row in raw["rows"]:
                if not isinstance(row, dict):
                    continue
                code = str(row.get("code") or "")
                exchange = str(row.get("exchange") or "").upper()
                full_code = f"{code}.{exchange}"
                if len(code) == 6 and exchange in {"SH", "SZ", "BJ"}:
                    codes.append(full_code)
        latest = self.batches.latest(CollectorDataset.RANKING)
        if latest is not None:
            for item in latest.items:
                security = item.get("security")
                security = security if isinstance(security, dict) else {}
                full_code = str(
                    security.get("fullCode") or item.get("fullCode") or ""
                ).strip().upper()
                if (
                    len(full_code) == 9
                    and full_code[:6].isdigit()
                    and full_code[6:] in {".SH", ".SZ", ".BJ"}
                ):
                    codes.append(full_code)
        return _unique_codes(codes)

    def build(self) -> CollectorPlan:
        now = self.now()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("collector plan clock must be timezone-aware")
        master = self.master.current_or_none()
        master_codes = _unique_codes(
            [record.qualified for record in master.records] if master else []
        )
        known_codes = set(master_codes)
        intents = self.ledger.list_intents(strategy_version=self.strategy_version)
        grouped_codes = {
            "pending_exits": [
                item.full_code for item in intents
                if item.side is FillSide.SELL
                and item.state in {IntentState.PENDING, IntentState.DEFERRED_EXIT}
            ],
            "positions": [
                item.full_code for item in self.ledger.list_lots(
                    strategy_version=self.strategy_version
                )
            ],
            "buy_intents": [
                item.full_code for item in intents
                if item.side is FillSide.BUY and item.state is IntentState.PENDING
            ],
            "candidates": self._latest_candidate_codes(),
            "watchlist": self._qualified_watchlist_codes(known_codes),
            "auction_focus": self._auction_focus_codes(),
            "shortline_focus": self._shortline_focus_codes(),
        }
        realtime = self._priority_plan(grouped_codes)
        level2 = CollectorLevel2Plan(**realtime.model_dump(by_alias=True))
        catalog_due = (
            master is None or now - master.captured_at > timedelta(hours=20)
        )
        requested_daily = self.kline_requests.recent(
            period=7,
            since=now - timedelta(minutes=15),
            limit=self.max_codes,
        )
        candle_codes, candle_mode = self._candle_work(
            _unique_codes([
                *(master_codes or realtime.codes),
                *requested_daily,
            ])
        )
        candle_set = set(candle_codes)
        candle_codes = _unique_codes([
            *(code for code in requested_daily if code in candle_set),
            *candle_codes,
        ])
        requested_minutes = self.kline_requests.recent(
            period=2,
            since=now - timedelta(minutes=15),
            limit=self.max_codes,
        )
        minute_candle_codes = _unique_codes(
            [*requested_minutes, *realtime.codes]
        )[: self.max_codes]
        classification_codes = self._classification_work(
            master_codes or realtime.codes
        )
        names_by_code = {
            record.qualified: record.name for record in master.records
        } if master else {}
        news_keywords = list(dict.fromkeys(
            names_by_code.get(code, code[:6])
            for code in realtime.codes[:20]
        )) or ["A股"]
        return CollectorPlan(
            strategyVersion=self.strategy_version,
            generatedAt=now,
            catalogDue=catalog_due,
            closeSnapshotCodes=master_codes,
            candleCodes=candle_codes,
            candleMode=candle_mode,
            minuteCandleCodes=minute_candle_codes,
            classificationCodes=classification_codes,
            rankingsDue=True,
            newsKeywords=news_keywords,
            auctionCodes=grouped_codes["auction_focus"][: self.max_codes],
            realtime=realtime,
            level2=level2,
        )
