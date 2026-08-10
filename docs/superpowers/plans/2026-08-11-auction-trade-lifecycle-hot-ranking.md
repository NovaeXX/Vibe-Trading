# NOVAE Auction Trade Lifecycle And Hot Ranking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a persistent simulated-trade lifecycle for the auction strategy, expose close-market review and strategy performance, improve candidate recall with the real THS popularity ranking, and deliver verified desktop/mobile stage previews.

**Architecture:** Keep `AuctionOutcome` as signal-after-performance evidence and add a separate simulated-trade aggregate plus immutable trade events. A pure exit-policy module evaluates fresh quote, daily technical, and intraday evidence; a lifecycle service owns idempotent entry/exit persistence; the runtime only invokes services and assembles formal, review, observation, and trade rows. The React page consumes explicit server states and uses one phase-aware column/card model.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLite migrations, httpx, existing mootdx/Tencent history and quote providers, React 18, TypeScript, Vitest, Testing Library, existing NOVAE CSS and virtual mobile ranking list.

## Global Constraints

- This is strategy simulation only; never call it a broker order, account position, or real fill.
- The first opening-window `ALLOW` price and timestamp are immutable.
- A-share signal-day positions cannot exit until the next trading day.
- Missing or stale market data must never manufacture an entry or exit.
- A sealed limit-up overrides ordinary technical exits; a locked limit-down becomes `exit_pending` rather than a fake sale.
- THS popularity contributes at most 10 points and cannot bypass formal auction, liquidity, or risk gates.
- Candidate capacity stays at 80: reserve 20 places for popularity-only stocks and 60 for board-pool stocks, with reciprocal fill when one side is short.
- Official strategy performance requires 30 completed simulated trades across 10 trading days; smaller samples are labeled provisional.
- Production deployment replaces only NOVAE backend, frontend, and deploy symlinks and restarts only `novae-api.service`.
- Do not modify Novae News, proxy, Nginx, certificates, authorization services, or existing user data.
- Do not stage `novae/backend/.test-runtime/` or unrelated workspace changes.

## File Structure

- `novae/backend/src/novae_api/models/auction.py`: simulated-trade contracts and explicit popularity fields.
- `novae/backend/src/novae_api/storage/schema.py`: schema version 12 tables and indexes.
- `novae/backend/src/novae_api/storage/auction_trades.py`: trade aggregate/event persistence and idempotency.
- `novae/backend/src/novae_api/scoring/auction_exit.py`: pure, deterministic exit policy.
- `novae/backend/src/novae_api/services/auction_trade_lifecycle.py`: entry synchronization, technical evidence, quote refresh, and exit persistence.
- `novae/backend/src/novae_api/providers/astock/ths.py`: real THS popularity endpoint and parser.
- `novae/backend/src/novae_api/services/auction_universe.py`: 60/20 source allocation and merged candidate evidence.
- `novae/backend/src/novae_api/scoring/auction_board.py`: bounded popularity scoring.
- `novae/backend/src/novae_api/services/auction_runtime.py`: lifecycle invocation and composite close snapshot.
- `novae/backend/src/novae_api/services/auction_performance.py`: completed-trade performance and legacy signal benchmark.
- `novae/backend/src/novae_api/api/routes/auction.py`: review/trade/detail response fields.
- `novae/frontend/src/lib/auctionApi.ts`: wire contracts and normalization.
- `novae/frontend/src/pages/auctionBoardModel.ts`: phase-aware row mappings and mobile card layouts.
- `novae/frontend/src/pages/AuctionBoard.tsx`: review/observation/trade tabs and phase columns.
- `novae/frontend/src/components/auction/AuctionPerformance.tsx`: completed-trade headline metrics.
- `novae/frontend/src/dev/auctionStagePreview.ts`: development-only preview fixtures.
- `novae/frontend/src/pages/Radar.tsx`: development-only `auction_demo` loader selection.
- `novae/frontend/src/styles.css`: compact responsive cards and close-tab layout.

---

### Task 1: Persist simulated trades independently from outcomes

**Files:**
- Modify: `novae/backend/src/novae_api/models/auction.py`
- Modify: `novae/backend/src/novae_api/storage/schema.py`
- Create: `novae/backend/src/novae_api/storage/auction_trades.py`
- Create: `novae/backend/tests/storage/test_auction_trades.py`
- Modify: `novae/backend/tests/models/test_auction_contracts.py`

**Interfaces:**
- Produces: `AuctionTradeState`, `AuctionTradeEventKind`, `AuctionSimulatedTrade`, `AuctionTradeEvent`.
- Produces: `AuctionTradeStore.create_from_allow()`, `get_for_signal()`, `list_open()`, `list_trades()`, `update_monitor_state()`, `append_event()`, and `close_trade()`.
- Consumes: existing `AuctionSignal`, `AuctionExecutionEvent`, `Database`, and timezone validators.

- [ ] **Step 1: Write failing model and persistence tests**

```python
def test_simulated_trade_requires_complete_exit_tuple() -> None:
    with pytest.raises(ValueError, match="exit fields must be recorded together"):
        trade(exit_timestamp=NOW, exit_price=None, exit_reason="technical_weakness")

def test_create_from_allow_is_idempotent_and_entry_is_immutable(tmp_path) -> None:
    store = store_for(tmp_path)
    first = store.create_from_allow(signal(), allow(price=10.20))
    repeated = store.create_from_allow(signal(), allow(price=10.80))
    assert repeated.id == first.id
    assert repeated.entry_price == 10.20

def test_close_trade_records_one_exit_event(tmp_path) -> None:
    store = store_for(tmp_path)
    opened = store.create_from_allow(signal(), allow(price=10.20))
    closed = store.close_trade(opened.id, timestamp=NEXT_DAY, price=10.71,
                               reason="time_exit", evidence={"phase": "t1_close"})
    assert closed.state is AuctionTradeState.CLOSED
    assert closed.return_pct == 5.0
    assert [event.kind for event in store.list_events(opened.id)].count(
        AuctionTradeEventKind.EXIT
    ) == 1
```

- [ ] **Step 2: Run focused tests and confirm schema/model failures**

Run: `cd novae/backend; python -m pytest tests/models/test_auction_contracts.py tests/storage/test_auction_trades.py -q`

Expected: FAIL because simulated-trade contracts, schema migration 12, and store do not exist.

- [ ] **Step 3: Add contracts and migration 12**

Implement these stable shapes:

```python
class AuctionTradeState(str, Enum):
    OPEN = "open"
    EXIT_PENDING = "exit_pending"
    CLOSED = "closed"

class AuctionTradeEventKind(str, Enum):
    ENTRY = "entry"
    HOLD = "hold"
    EXIT_PENDING = "exit_pending"
    EXIT = "exit"

class AuctionSimulatedTrade(ContractModel):
    id: str
    signal_id: str
    strategy_version: str
    code: str
    exchange: str
    name: str
    state: AuctionTradeState
    entry_timestamp: datetime
    entry_price: float = Field(gt=0)
    highest_price: float = Field(gt=0)
    weakness_confirmations: int = Field(default=0, ge=0, le=2)
    pending_exit_reason: str | None = None
    exit_timestamp: datetime | None = None
    exit_price: float | None = Field(default=None, gt=0)
    exit_reason: str | None = None
    return_pct: float | None = None
    holding_trade_days: int = Field(default=0, ge=0)
    last_evaluated_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

class AuctionTradeEvent(ContractModel):
    id: str
    trade_id: str
    kind: AuctionTradeEventKind
    source_timestamp: datetime
    reference_price: float | None = Field(default=None, gt=0)
    reason: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
```

Migration 12 creates `auction_simulated_trades` with `UNIQUE(signal_id)` and `auction_trade_events` with `UNIQUE(trade_id, kind, source_timestamp, reason)`, plus indexes on `(strategy_version, state, entry_timestamp)` and `(trade_id, source_timestamp)`.

- [ ] **Step 4: Implement `AuctionTradeStore` transactions**

Use `INSERT ... ON CONFLICT(signal_id) DO NOTHING` for entry and a single database transaction for close aggregate plus event. `update_monitor_state()` may only change `highest_price`, `weakness_confirmations`, `pending_exit_reason`, `state`, `last_evaluated_at`, and `updated_at`; it must never update entry fields.

- [ ] **Step 5: Run migration and store tests**

Run: `cd novae/backend; python -m pytest tests/models/test_auction_contracts.py tests/storage/test_auction_trades.py tests/storage/test_auction_signals.py -q`

Expected: PASS.

- [ ] **Step 6: Commit the persistence boundary**

```powershell
git add novae/backend/src/novae_api/models/auction.py novae/backend/src/novae_api/storage/schema.py novae/backend/src/novae_api/storage/auction_trades.py novae/backend/tests/models/test_auction_contracts.py novae/backend/tests/storage/test_auction_trades.py
git commit -m "feat(novae): persist auction simulated trades"
```

### Task 2: Implement the pure adaptive exit policy

**Files:**
- Create: `novae/backend/src/novae_api/scoring/auction_exit.py`
- Create: `novae/backend/tests/scoring/test_auction_exit.py`

**Interfaces:**
- Consumes: `AuctionSimulatedTrade`, `Quote`, `RiskGate`, and precomputed technical evidence.
- Produces: `AuctionExitEvidence`, `AuctionExitDecision`, `AuctionExitAction`, and `evaluate_auction_exit(inputs)`.

- [ ] **Step 1: Write table-driven failing policy tests**

```python
@pytest.mark.parametrize(("changes", "action", "reason_code"), [
    ({"price": 9.55, "atr_percent": 4.0}, "sell", "hard_stop"),
    ({"price": 11.00, "limit_up": 11.00}, "hold", "sealed_limit_up"),
    ({"price": 9.00, "limit_down": 9.00}, "pending", "limit_down_locked"),
])
def test_priority_exit_rules(changes, action, reason_code):
    decision = evaluate_auction_exit(exit_input(**changes))
    assert decision.action.value == action
    assert decision.reason_code == reason_code

def test_two_confirmed_weakness_cycles_sell() -> None:
    first = evaluate_auction_exit(exit_input(
        price_below_vwap_and_ma5=True, rsi_breakdown=True,
        weakness_confirmations=0,
    ))
    second = evaluate_auction_exit(exit_input(
        price_below_vwap_and_ma5=True, rsi_breakdown=True,
        weakness_confirmations=first.next_weakness_confirmations,
    ))
    assert first.action is AuctionExitAction.HOLD
    assert second.action is AuctionExitAction.SELL

def test_t1_1455_exits_unsealed_position() -> None:
    assert evaluate_auction_exit(exit_input(local_time=time(14, 55))).reason_code == "t1_time_exit"
```

Also cover stale quote, signal day, T+3 forced exit, high-price update, single weak indicator, missing technical data, and new blocked risk evidence.

- [ ] **Step 2: Run policy tests and verify the missing-module failure**

Run: `cd novae/backend; python -m pytest tests/scoring/test_auction_exit.py -q`

Expected: FAIL because `novae_api.scoring.auction_exit` does not exist.

- [ ] **Step 3: Implement typed inputs and rule priority**

```python
class AuctionExitAction(str, Enum):
    HOLD = "hold"
    PENDING = "pending"
    SELL = "sell"

@dataclass(frozen=True, slots=True)
class AuctionExitEvidence:
    quote_fresh: bool
    tradable: bool
    sealed_limit_up: bool
    locked_limit_down: bool
    atr_percent: float | None
    provisional_rsi14: float | None
    previous_rsi14: float | None
    provisional_ma5: float | None
    intraday_vwap: float | None
    volume_ratio: float | None
    risk_gate: RiskGate

@dataclass(frozen=True, slots=True)
class AuctionExitDecision:
    action: AuctionExitAction
    reason_code: str
    reason: str
    next_highest_price: float
    next_weakness_confirmations: int
    evidence: dict[str, object]
```

Evaluate in this order: stale/untradable, signal-day hold, locked limit-down pending, sealed-limit-up hold, blocked-risk exit, ATR hard stop, two-cycle weakness exit, T+1 14:55 exit, T+3 14:55 forced exit, hold. Clamp hard-stop and trailing thresholds to 3%-5% exactly as specified.

- [ ] **Step 4: Run policy tests**

Run: `cd novae/backend; python -m pytest tests/scoring/test_auction_exit.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the pure policy**

```powershell
git add novae/backend/src/novae_api/scoring/auction_exit.py novae/backend/tests/scoring/test_auction_exit.py
git commit -m "feat(novae): add adaptive auction exit policy"
```

### Task 3: Drive entries and exits through a restart-safe lifecycle service

**Files:**
- Create: `novae/backend/src/novae_api/services/auction_trade_lifecycle.py`
- Create: `novae/backend/tests/services/test_auction_trade_lifecycle.py`
- Modify: `novae/backend/src/novae_api/services/auction_runtime.py`
- Modify: `novae/backend/tests/services/test_auction_runtime.py`

**Interfaces:**
- Consumes: `AuctionSignalStore`, `AuctionTradeStore`, quote/history/minute providers, `ChinaTradingCalendar`, and `evaluate_auction_exit()`.
- Produces: `AuctionTradeLifecycle.refresh(moment: datetime) -> AuctionTradeRefreshResult`.
- Produces: `AuctionTradeTechnicalEvidence` with provisional RSI14, previous RSI14, provisional MA5, ATR%, and intraday VWAP.

- [ ] **Step 1: Write failing lifecycle tests**

```python
def test_first_allow_creates_one_trade_and_restart_does_not_duplicate(tmp_path) -> None:
    first = lifecycle(tmp_path)
    assert first.refresh(OPEN_WINDOW).created_entries == 1
    restarted = lifecycle(tmp_path)
    assert restarted.refresh(OPEN_WINDOW).created_entries == 0
    assert len(restarted.trade_store.list_open(VERSION)) == 1

def test_signal_day_never_sells_and_t1_weakness_closes_after_two_cycles(tmp_path) -> None:
    service = lifecycle_with_open_trade(tmp_path)
    assert service.refresh(SIGNAL_DAY_AFTERNOON).closed_trades == 0
    assert service.refresh(T1_WEAK_FIRST).closed_trades == 0
    assert service.refresh(T1_WEAK_SECOND).closed_trades == 1

def test_missing_minute_data_keeps_hard_and_time_rules_available(tmp_path) -> None:
    service = lifecycle_with_open_trade(tmp_path, minute_error=True, quote_price=9.50)
    assert service.refresh(T1_MORNING).closed_trades == 1
```

- [ ] **Step 2: Run lifecycle tests and verify failure**

Run: `cd novae/backend; python -m pytest tests/services/test_auction_trade_lifecycle.py tests/services/test_auction_runtime.py -q`

Expected: FAIL because lifecycle injection and service are absent.

- [ ] **Step 3: Implement technical evidence calculation**

For each open trade, fetch completed daily bars once per trading day, append a provisional bar built from `Quote.open/high/low/price/volume/amount`, then reuse `TechnicalIndicatorService` calculations. Compute intraday VWAP from valid 5-minute bars as `sum(amount) / sum(volume)` with the provider's normalized share units; if amount or volume is missing, leave VWAP `None` and record `minute_vwap_missing`.

- [ ] **Step 4: Implement lifecycle refresh**

```python
@dataclass(frozen=True, slots=True)
class AuctionTradeRefreshResult:
    created_entries: int
    updated_trades: int
    closed_trades: int
    warnings: tuple[str, ...]

class AuctionTradeLifecycle:
    def refresh(self, moment: datetime) -> AuctionTradeRefreshResult:
        self._sync_entries(moment)
        return self._refresh_open_trades(moment)
```

`_sync_entries()` scans only current-version triggered signals and their first valid opening-window `ALLOW`. `_refresh_open_trades()` batches quotes, calculates evidence only for open trades, persists state only when highest price, confirmation count, pending reason, or final state changes, and converts provider failures to warnings.

- [ ] **Step 5: Inject lifecycle into the stage refresher**

Add optional `trade_lifecycle` to `AuctionExecutionRefresher`. Call it once before building the snapshot during `OPEN_EXECUTION`, `EARLY_INTRADAY`, `INTRADAY`, and `CLOSED`; do not let a lifecycle provider failure erase the last valid snapshot.

- [ ] **Step 6: Run lifecycle and runtime tests**

Run: `cd novae/backend; python -m pytest tests/services/test_auction_trade_lifecycle.py tests/services/test_auction_runtime.py tests/performance/test_auction_polling_performance.py -q`

Expected: PASS and no polling regression.

- [ ] **Step 7: Commit the lifecycle integration**

```powershell
git add novae/backend/src/novae_api/services/auction_trade_lifecycle.py novae/backend/src/novae_api/services/auction_runtime.py novae/backend/tests/services/test_auction_trade_lifecycle.py novae/backend/tests/services/test_auction_runtime.py
git commit -m "feat(novae): run auction simulated trade lifecycle"
```

### Task 4: Add real THS popularity ranking and bounded candidate allocation

**Files:**
- Modify: `novae/backend/src/novae_api/providers/astock/ths.py`
- Modify: `novae/backend/src/novae_api/models/auction.py`
- Modify: `novae/backend/src/novae_api/services/auction_universe.py`
- Modify: `novae/backend/src/novae_api/scoring/auction_observation.py`
- Modify: `novae/backend/src/novae_api/scoring/auction_board.py`
- Modify: `novae/backend/src/novae_api/services/auction_pipeline.py`
- Modify: `novae/backend/tests/providers/test_secondary_sources.py`
- Modify: `novae/backend/tests/services/test_auction_universe.py`
- Modify: `novae/backend/tests/scoring/test_auction_observation.py`
- Modify: `novae/backend/tests/scoring/test_auction_board.py`

**Interfaces:**
- Produces: `ThsPopularityItem` and `ThsProvider.fetch_popularity(period="day")`.
- Extends: `AuctionCandidate` with `popularity_rank`, `popularity_heat`, `popularity_rank_change`, `popularity_tag`, and `popularity_concepts`.
- Keeps: existing `fetch_hot_reasons()` solely for strong-stock reason attribution.

- [ ] **Step 1: Write failing provider, quota, and score-cap tests**

```python
def test_ths_popularity_parser_preserves_rank_heat_and_tags() -> None:
    result = ThsProvider(client=client_for("ths_popularity.json")).fetch_popularity("day")
    assert result.data[0].rank == 1
    assert result.data[0].popularity_tag == "5天5板"
    assert result.data[0].concepts == ["光纤概念", "第三代半导体"]

def test_universe_reserves_twenty_popularity_only_slots() -> None:
    rows = service(board_count=80, popularity_count=100).build(DATE).data
    assert len(rows) == 80
    assert sum(row.sources == ["ths_popularity"] for row in rows) == 20

def test_popularity_never_contributes_more_than_ten_points() -> None:
    result = score_auction(full_input(popularity_rank=1, popularity_heat=9_999_999))
    assert result.popularity_fund <= 10
```

- [ ] **Step 2: Run focused tests and confirm semantic failures**

Run: `cd novae/backend; python -m pytest tests/providers/test_secondary_sources.py tests/services/test_auction_universe.py tests/scoring/test_auction_observation.py tests/scoring/test_auction_board.py -q`

Expected: FAIL because popularity parsing and allocation do not exist and `hot_rank` still represents strong-list order.

- [ ] **Step 3: Implement the actual THS endpoint**

Request `https://dq.10jqka.com.cn/fuyao/hot_list_data/out/hot_list/v1/stock` with `stock_type=a`, `type=hour|day`, and `list_type=normal`. Parse `order`, `rate`, `hot_rank_chg`, `rise_and_fall`, `tag.concept_tag`, and `tag.popularity_tag`. Reject non-list payloads and preserve source timestamp as fetch time because the endpoint does not provide a reliable row timestamp.

- [ ] **Step 4: Implement 60/20 allocation with reciprocal fill**

Build and merge board candidates first without truncation, build popularity-only candidates separately, select at most 60 and 20 respectively, then fill unused capacity from the other ordered list. Multi-source symbols occupy one slot and retain every source plus popularity evidence. Sorting remains deterministic by source priority, popularity rank, previous limit days, and code.

- [ ] **Step 5: Replace false hot-rank semantics in scoring**

Use only explicit popularity fields in popularity scoring. Normalize rank, log-scaled heat, rank change, and a parsed multi-board tag into a maximum of 10 points. Keep missing popularity auxiliary so provider failure cannot make a formal signal `incomplete`. Increment strategy version from `auction-board-v1.3.0` to `auction-board-v1.4.0` in configuration and tests.

- [ ] **Step 6: Run provider, universe, pipeline, and scoring tests**

Run: `cd novae/backend; python -m pytest tests/providers/test_secondary_sources.py tests/services/test_auction_universe.py tests/services/test_auction_pipeline.py tests/services/test_auction_observation.py tests/scoring/test_auction_observation.py tests/scoring/test_auction_board.py tests/test_config.py -q`

Expected: PASS.

- [ ] **Step 7: Commit popularity recall**

```powershell
git add novae/backend/src/novae_api/providers/astock/ths.py novae/backend/src/novae_api/models/auction.py novae/backend/src/novae_api/services/auction_universe.py novae/backend/src/novae_api/scoring/auction_observation.py novae/backend/src/novae_api/scoring/auction_board.py novae/backend/src/novae_api/services/auction_pipeline.py novae/backend/src/novae_api/config.py novae/backend/tests/providers/test_secondary_sources.py novae/backend/tests/services/test_auction_universe.py novae/backend/tests/services/test_auction_pipeline.py novae/backend/tests/services/test_auction_observation.py novae/backend/tests/scoring/test_auction_observation.py novae/backend/tests/scoring/test_auction_board.py novae/backend/tests/test_config.py
git commit -m "feat(novae): add THS popularity recall to auction strategy"
```

### Task 5: Expose close review, trade history, and completed-trade performance

**Files:**
- Modify: `novae/backend/src/novae_api/models/auction.py`
- Modify: `novae/backend/src/novae_api/services/auction_runtime.py`
- Modify: `novae/backend/src/novae_api/services/auction_performance.py`
- Modify: `novae/backend/src/novae_api/api/routes/auction.py`
- Modify: `novae/backend/tests/services/test_auction_runtime.py`
- Modify: `novae/backend/tests/services/test_auction_performance.py`
- Modify: `novae/backend/tests/api/test_auction_api.py`

**Interfaces:**
- Extends ranking data with `review_trade_date`, `review_rows`, and `trade_rows` in every response, defaulting to empty arrays.
- Extends `AuctionPerformance` with `completed_trade_count`, `open_trade_count`, `trade_win_rate`, `average_trade_return`, and `trade_maximum_drawdown_pct`.
- Extends detail response with `simulated_trade` and `trade_events`.

- [ ] **Step 1: Write failing close-response and performance tests**

```python
def test_closed_snapshot_contains_review_observation_and_trades() -> None:
    snapshot = refresher(now=CLOSED_TIME)()
    assert snapshot["view_mode"] == "review"
    assert snapshot["review_trade_date"] == "2026-08-11"
    assert snapshot["review_rows"][0]["trade"]["state"] == "open"
    assert snapshot["observation_rows"]
    assert snapshot["trade_rows"]

def test_performance_uses_completed_simulated_trades_for_headline_win_rate() -> None:
    result = AuctionPerformanceService(store).summarize(VERSION)
    assert result.completed_trade_count == 30
    assert result.trade_win_rate == 60.0
    assert result.ready is True

def test_detail_keeps_outcome_and_simulated_trade_separate(client) -> None:
    body = client.get("/api/novae/v1/radar/auction/600001").json()
    assert body["outcome"]["exit_reason"] == "T+1 收盘评估"
    assert body["simulated_trade"]["exit_reason"] == "trend_weakness"
```

- [ ] **Step 2: Run tests and verify missing response fields**

Run: `cd novae/backend; python -m pytest tests/services/test_auction_runtime.py tests/services/test_auction_performance.py tests/api/test_auction_api.py -q`

Expected: FAIL on the new view mode, fields, and performance metrics.

- [ ] **Step 3: Build a composite close snapshot**

At `CLOSED`, load formal signals for `session_dates.source_trade_date`, attach latest execution event, latest quote, and simulated trade, and return them as `review_rows`. Keep next-session observations in `observation_rows`. Return all current-version open trades plus recently closed trades in `trade_rows`. Do not expose dragon-tiger as a review-row display field; it remains reachable through detail evidence.

- [ ] **Step 4: Calculate completed-trade performance**

Use closed simulated-trade returns for `trade_win_rate`, average return, covered days, readiness, and drawdown. Keep legacy T+1/T+3/T+5 outcome metrics as secondary benchmark fields. `execution_coverage_pct` still includes triggered signals that were cancelled or untradeable.

- [ ] **Step 5: Update API defaults and detail response**

Normalize all three arrays in `_snapshot_response()`. Inject `AuctionTradeStore` into performance and detail dependencies. Return `simulated_trade=None` and `trade_events=[]` for legacy signals without a trade.

- [ ] **Step 6: Run backend feature tests**

Run: `cd novae/backend; python -m pytest tests/services/test_auction_runtime.py tests/services/test_auction_performance.py tests/api/test_auction_api.py -q`

Expected: PASS.

- [ ] **Step 7: Commit the close API contract**

```powershell
git add novae/backend/src/novae_api/models/auction.py novae/backend/src/novae_api/services/auction_runtime.py novae/backend/src/novae_api/services/auction_performance.py novae/backend/src/novae_api/api/routes/auction.py novae/backend/tests/services/test_auction_runtime.py novae/backend/tests/services/test_auction_performance.py novae/backend/tests/api/test_auction_api.py
git commit -m "feat(novae): expose auction close review and trade performance"
```

### Task 6: Implement the close tabs and phase-aware cards

**Files:**
- Modify: `novae/frontend/src/lib/auctionApi.ts`
- Modify: `novae/frontend/src/lib/api.test.ts`
- Modify: `novae/frontend/src/pages/auctionBoardModel.ts`
- Modify: `novae/frontend/src/pages/AuctionBoard.tsx`
- Modify: `novae/frontend/src/pages/AuctionBoard.test.tsx`
- Modify: `novae/frontend/src/components/auction/AuctionPerformance.tsx`
- Modify: `novae/frontend/src/components/auction/AuctionPerformance.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Produces: `AuctionReviewRow`, `AuctionTradeRow`, and `AuctionClosedTab = "review" | "observation" | "trades"`.
- Consumes: explicit backend `review_rows`, `observation_rows`, `trade_rows`, and completed-trade performance.
- Keeps: existing `RankingTable`, `MobileRankingList`, `StockDrawer`, and `WatchButton` components.

- [ ] **Step 1: Write failing contract and interaction tests**

```tsx
it("defaults closed market to today's review and keeps performance visible", async () => {
  render(<AuctionBoardPage loadAuction={closedCompositeLoader} loadPerformance={performanceLoader} />);
  expect(await screen.findByRole("tab", { name: "今日复盘" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByText("策略执行胜率")).toBeInTheDocument();
  expect(screen.getByText("模拟买入")).toBeInTheDocument();
});

it("removes dragon tiger from closed cards and aligns risk in column three", async () => {
  const card = (await renderClosedMobileCard()).card;
  expect(within(card).queryByText("龙虎榜")).not.toBeInTheDocument();
  expect(mobileTerms(card)).toEqual(["打板分", "收盘涨跌", "模拟状态"]);
  expect(mobileMetaTerms(card)).toEqual(["题材", "买入价/收益", "风险提示"]);
});

it("shows completed trades with entry exit return and reason", async () => {
  await openClosedTab("交易记录");
  expect(screen.getByText("已卖出")).toBeInTheDocument();
  expect(screen.getByText("趋势转弱")).toBeInTheDocument();
  expect(screen.getByText("+5.00%")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run frontend tests and verify failures**

Run: `cd novae/frontend; pnpm test -- --run src/lib/api.test.ts src/components/auction/AuctionPerformance.test.tsx src/pages/AuctionBoard.test.tsx`

Expected: FAIL because close tabs and review/trade mappings do not exist.

- [ ] **Step 3: Extend API contracts without client inference**

Normalize missing `review_rows` and `trade_rows` to empty arrays. Map status labels directly from `trade.state` and event reason codes. Never derive “sold” from `AuctionOutcome.exit_price`.

- [ ] **Step 4: Add the three close tabs and filters**

Use the existing `drawer-tabs` visual component. Closed mode defaults to `review`; `observation` reveals the existing core/reserve tabs; `trades` provides `全部 / 持仓中 / 等待可卖 / 已卖出` status filters plus date input on desktop and a compact filter menu on mobile.

- [ ] **Step 5: Implement exact phase column layouts**

```ts
export const previewAuctionMobileLayout = layout(
  ["score", "auction_change", "auction_amount"],
  ["sector", "pattern", "risk"],
);
export const formalAuctionMobileLayout = layout(
  ["score", "current_change", "action"],
  ["sector", "pattern", "risk"],
);
export const reviewAuctionMobileLayout = layout(
  ["score", "close_change", "trade_state"],
  ["sector", "entry_return", "risk"],
);
export const closedTradeMobileLayout = layout(
  ["trade_return", "entry_exit", "holding_days"],
  ["exit_reason", "exit_time", "risk"],
);
```

Remove the closed list dragon-tiger column on desktop and mobile. Keep dragon-tiger evidence in `StockDrawer` detail. Place `risk` in the third grid track for both rows.

- [ ] **Step 6: Update performance presentation**

Use `trade_win_rate` as the headline. Show `试算胜率` until `ready`, then `策略执行胜率`. At close, show completed count, open count, average trade return, and maximum drawdown; retain T+1/T+3/T+5 signal benchmark inside the existing info popover.

- [ ] **Step 7: Run targeted UI tests and build**

Run: `cd novae/frontend; pnpm test -- --run src/lib/api.test.ts src/components/auction/AuctionPerformance.test.tsx src/pages/AuctionBoard.test.tsx src/components/ranking/MobileRankingList.test.tsx; pnpm build`

Expected: PASS with no TypeScript or overflow regression.

- [ ] **Step 8: Commit responsive close UI**

```powershell
git add novae/frontend/src/lib/auctionApi.ts novae/frontend/src/lib/api.test.ts novae/frontend/src/pages/auctionBoardModel.ts novae/frontend/src/pages/AuctionBoard.tsx novae/frontend/src/pages/AuctionBoard.test.tsx novae/frontend/src/components/auction/AuctionPerformance.tsx novae/frontend/src/components/auction/AuctionPerformance.test.tsx novae/frontend/src/styles.css
git commit -m "feat(novae): add auction close review experience"
```

### Task 7: Add development-only three-stage webpage simulation and visual QA

**Files:**
- Create: `novae/frontend/src/dev/auctionStagePreview.ts`
- Create: `novae/frontend/src/dev/auctionStagePreview.test.ts`
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`
- Modify: `design-qa.md`

**Interfaces:**
- Produces development-only URLs: `?view=radar&auction_demo=preview`, `formal`, and `closed`.
- Production builds ignore `auction_demo` and always use live API loaders.

- [ ] **Step 1: Write failing development-gate tests**

```ts
it.each(["preview", "formal", "closed"])("builds a complete %s preview", (phase) => {
  const payload = auctionStagePreview(phase as AuctionDemoPhase);
  expect(payload.data.strategy_version).toBe("auction-board-v1.4.0");
  expect(payload.updated_at).toBeTruthy();
});

it("ignores auction_demo outside development", () => {
  expect(resolveAuctionDemo("?auction_demo=closed", false)).toBeNull();
});
```

- [ ] **Step 2: Run preview tests and verify failure**

Run: `cd novae/frontend; pnpm test -- --run src/dev/auctionStagePreview.test.ts src/pages/Radar.test.tsx`

Expected: FAIL because fixtures and gated routing do not exist.

- [ ] **Step 3: Implement realistic stage fixtures and local routing**

Fixtures must include ordinary candidate, high-popularity observation, simulated buy, open position, exit pending, completed winner, and completed loser. `RadarPage` may select fixture loaders only when `import.meta.env.DEV` is true and the query value is one of the three exact phase names.

- [ ] **Step 4: Run the static preview and perform the browser health check**

Run: `cd novae/frontend; pnpm build; pnpm preview --host 127.0.0.1 --port 4174`

Before browser control, confirm `NO_PROXY` includes `localhost,127.0.0.1,::1`. Perform one in-app browser auxiliary-channel health check capped at 10 seconds; if it fails, attempt one recovery only and then use Playwright screenshots without repeated browser retries.

- [ ] **Step 5: Capture the three phases at desktop and mobile widths**

Capture `1440x900` and `390x844` for each development URL. Verify: no card clipping; three equal data columns; risk left-aligned with the third primary column; no dragon-tiger text on closed cards; tabs fit within 390px; simulated states are distinguishable without color alone; all touch targets are at least 44px.

- [ ] **Step 6: Record accepted evidence and rerun UI tests**

Add screenshot paths, viewport, checked state, and pass/fail notes to `design-qa.md`. Run: `cd novae/frontend; pnpm test -- --run src/dev/auctionStagePreview.test.ts src/pages/Radar.test.tsx src/pages/AuctionBoard.test.tsx; pnpm build`.

- [ ] **Step 7: Commit preview and QA evidence**

```powershell
git add novae/frontend/src/dev/auctionStagePreview.ts novae/frontend/src/dev/auctionStagePreview.test.ts novae/frontend/src/pages/Radar.tsx novae/frontend/src/pages/Radar.test.tsx design-qa.md
git commit -m "test(novae): add auction stage preview and visual QA"
```

### Task 8: Full verification, release, and production smoke test

**Files:**
- Modify: `novae/README.md`
- Modify only if required by contract changes: `novae/deploy/novae.env.production.example`

**Interfaces:**
- Verifies all backend/frontend contracts and production lifecycle behavior.
- Produces one atomic release directory keyed by the verified commit.

- [ ] **Step 1: Document the strategy lifecycle and source semantics**

Update README with simulated-trade wording, T+1/T+3 exit policy, THS popularity versus strong-reason distinction, provisional sample threshold, and the fact that missing market evidence suppresses simulated fills.

- [ ] **Step 2: Run the full local verification suite**

```powershell
Set-Location novae/backend
python -m pytest -q
Set-Location ../frontend
pnpm test -- --run
pnpm build
Set-Location ../..
git diff --check
```

Expected: every test passes, frontend production build succeeds, and `git diff --check` is clean.

- [ ] **Step 3: Review changed files before the release commit**

Run `git status --short`, list the proposed staged files, exclude `.test-runtime`, generated dependencies, screenshots not referenced by `design-qa.md`, and unrelated changes, then commit documentation if Task 8 changed tracked files.

- [ ] **Step 4: Back up production state and deploy atomically**

Record current `/opt/novae/backend`, `/opt/novae/frontend`, and `/opt/novae/deploy` symlink targets. Copy `/var/lib/novae/novae.db` to a timestamped backup before migration 12. Build a release archive from committed files, upload with `E:\AI\项目\miyao7.pem`, extract to `/opt/novae/releases/<verified-commit>`, install backend code into the existing virtual environment, atomically switch only the three NOVAE symlinks, and restart only `novae-api.service`.

- [ ] **Step 5: Verify schema, service, API, and public assets**

Run production checks:

```bash
systemctl is-active novae-api.service
journalctl -u novae-api.service -n 200 --no-pager
curl -ks https://36.151.146.124/api/novae/v1/health
curl -ks https://36.151.146.124/api/novae/v1/radar/auction
curl -ks https://36.151.146.124/api/novae/v1/radar/auction/performance
```

Confirm schema version 12, `review_rows`/`observation_rows`/`trade_rows` arrays, `auction-board-v1.4.0`, no fake historical trades, and a frontend asset hash from the new release. Existing pre-v1.4 records remain visible as legacy evidence but do not become simulated trades automatically.

- [ ] **Step 6: Roll back if any smoke check fails**

Restore the three recorded symlink targets using temporary links plus atomic `mv -Tf`, reinstall the previous backend release into the existing virtual environment, restart only `novae-api.service`, and retain the migrated database plus backup for diagnosis. Do not delete production trade or observation data.
