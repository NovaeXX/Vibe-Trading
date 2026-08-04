# NOVAE Auction Observation Pool Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让闭市观察池、09:15 竞价预览和 09:25 正式信号形成连续且可恢复的数据链路，同时修复板块强度、最终竞价完整性和移动榜单裁切问题。

**Architecture:** 新增独立持久化的 `AuctionObservation`，闭市阶段只生成观察候选，竞价预览阶段为同一批候选附加实时 Level-1 行情，09:25 才冻结 `AuctionSignal`。板块名称解析、正式评分和数据完整性在后端统一处理，前端只根据 `view_mode` 呈现当前阶段必要字段；共享移动榜单用显式变体同步虚拟行高与卡片实际高度。

**Tech Stack:** Python 3.11、FastAPI、Pydantic、SQLite、pytest、React 19、TypeScript、Vitest、Testing Library、TanStack React Virtual、CSS。

## Global Constraints

- 正式策略版本固定升级为 `auction-board-v1.1.0`，不得与 `auction-board-v1.0.0` 的绩效混算。
- 观察候选不是正式信号，不得写入 `auction_signals`、`auction_execution_events` 或策略胜率样本。
- 核心观察池最多 20 只且观察分不低于 72；储备池最多 30 只且观察分为 58–71.99。
- 观察分维度固定为板型与承接 30、题材与板块 25、人气与资金 20、市场情绪 15、龙虎榜修正 -10 至 +10。
- 09:15–09:24:59 只批量刷新 Level-1 行情，健康状态目标 1–2 秒；09:25 才创建正式信号。
- 板块、龙虎榜、公告等辅助证据缺失降低覆盖率或进入储备池，不得把真实最终竞价快照清空。
- 页面 GET 刷新无需授权；重建观察池和正式信号仍为受保护的运维能力。
- 禁止返回样例数据；上游失败返回最近有效快照、真实时间和结构化警告。
- 移动端字号固定：标签 12px、值 14px、股票名 15px；三组核心指标间隔 24px。
- 移动虚拟几何固定：短线/长线/普通自选行高 156px、卡片高 148px；打板行高 172px、卡片高 164px；持仓不低于 208px。
- 不修改短线、长线和自选原有评分算法，只改标签和兼容性布局。
- 不触碰现有未提交的 `design-qa.md`、依赖缓存、临时目录和用户文件。
- 生产发布只替换 NOVAE 的 backend、frontend、deploy 链接，只重启 `novae-api.service`；不修改 NOVAE News、代理、Nginx、证书或授权服务。

---

## File Map

- `novae/backend/src/novae_api/models/auction.py`：观察池模型、分层和证据合同。
- `novae/backend/src/novae_api/storage/schema.py`：SQLite v9 观察池迁移。
- `novae/backend/src/novae_api/storage/auction_observations.py`：观察池幂等写入和按目标交易日读取。
- `novae/backend/src/novae_api/services/sector_resolver.py`：板块名称规范化、精确匹配和唯一前缀匹配。
- `novae/backend/src/novae_api/scoring/auction_observation.py`：闭市观察分与核心/储备分层。
- `novae/backend/src/novae_api/services/auction_observation.py`：聚合候选、板块、情绪、资金、龙虎榜和风险，持久化观察池。
- `novae/backend/src/novae_api/services/auction_pipeline.py`：从观察池候选冻结正式信号并使用统一板块解析。
- `novae/backend/src/novae_api/scoring/auction_board.py`：最终竞价与板块解耦、覆盖率和正式状态规则。
- `novae/backend/src/novae_api/services/auction_runtime.py`：按阶段生成观察池、刷新预览、冻结正式信号和恢复快照。
- `novae/backend/src/novae_api/api/routes/auction.py`：稳定 GET 合同和观察详情入口。
- `novae/backend/src/novae_api/config.py`：默认策略版本升级。
- `novae/frontend/src/lib/api.ts`：`view_mode`、观察行和观察详情类型与解析。
- `novae/frontend/src/pages/AuctionBoard.tsx`：闭市观察、竞价预览、正式信号三个阶段视图。
- `novae/frontend/src/components/ranking/MobileRankingList.tsx`：打板独立几何变体。
- `novae/frontend/src/pages/Radar.tsx`、`Multibagger.tsx`、`Watchlist.tsx`：移动标签缩短。
- `novae/frontend/src/styles.css`：移动卡片对齐、字号、间距和防裁切。

### Task 1: Persist the Closed-Market Observation Domain

**Files:**
- Modify: `novae/backend/src/novae_api/models/auction.py`
- Modify: `novae/backend/src/novae_api/storage/schema.py`
- Create: `novae/backend/src/novae_api/storage/auction_observations.py`
- Create: `novae/backend/tests/storage/test_auction_observations.py`
- Modify: `novae/backend/tests/storage/test_database.py`

**Interfaces:**
- Produces: `AuctionObservationTier`, `AuctionDragonTigerState`, `AuctionObservationBreakdown`, `AuctionObservation`.
- Produces: `AuctionObservationStore.upsert_many(rows) -> list[AuctionObservation]` and `list_for_date(target_trade_date, strategy_version) -> list[AuctionObservation]`.
- Consumed by: Tasks 3, 4, 6 and 7.

- [ ] **Step 1: Write failing model and storage tests**

```python
def test_observation_round_trip_is_idempotent(tmp_path) -> None:
    store = observation_store(tmp_path)
    first = observation(score=76, tier=AuctionObservationTier.CORE)
    changed = first.model_copy(update={"score": 80})

    store.upsert_many([first])
    rows = store.upsert_many([changed])

    assert len(rows) == 1
    assert rows[0].score == 80
    assert store.list_for_date(
        target_trade_date=date(2026, 8, 5),
        strategy_version="auction-board-v1.1.0",
    ) == rows
```

Add a migration assertion that a version-8 database initializes to version 9 and contains `auction_observations` without altering existing `auction_signals` rows.

- [ ] **Step 2: Run tests and verify the missing contracts fail**

Run: `cd novae/backend; python -m pytest tests/storage/test_auction_observations.py tests/storage/test_database.py -q`

Expected: FAIL because the observation models, store and migration do not exist.

- [ ] **Step 3: Add the observation models and validation**

```python
class AuctionObservationTier(str, Enum):
    CORE = "core"
    RESERVE = "reserve"


class AuctionDragonTigerState(str, Enum):
    VERIFIED_NOT_LISTED = "verified_not_listed"
    VERIFIED_LISTED = "verified_listed"
    UNVERIFIED = "unverified"


class AuctionObservationBreakdown(ContractModel):
    board_acceptance: float | None = Field(default=None, ge=0, le=30)
    sector_theme: float | None = Field(default=None, ge=0, le=25)
    popularity_fund: float | None = Field(default=None, ge=0, le=20)
    market_sentiment: float | None = Field(default=None, ge=0, le=15)
    dragon_tiger_adjustment: float = Field(default=0, ge=-10, le=10)
    total: float = Field(ge=0, le=100)
    coverage_pct: float = Field(ge=0, le=100)
    missing_reasons: dict[str, str] = Field(default_factory=dict)


class AuctionObservation(ContractModel):
    id: str
    target_trade_date: date
    source_trade_date: date
    strategy_version: str
    candidate: AuctionCandidate
    score: float = Field(ge=0, le=100)
    tier: AuctionObservationTier
    breakdown: AuctionObservationBreakdown
    risk_gate: RiskGate
    risk_flags: list[str] = Field(default_factory=list)
    dragon_tiger_state: AuctionDragonTigerState
    evidence: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
```

Validate that `score == breakdown.total`, core scores are at least 72, reserve scores are 58–71.99, and all timestamps are timezone-aware.

- [ ] **Step 4: Add SQLite migration 9 and the dedicated store**

Create one row per `(target_trade_date, code, strategy_version)` with candidate, breakdown, risk flags and evidence stored as JSON. `upsert_many` must update score/evidence/timestamps for the same target date, while `list_for_date` orders core before reserve, then score descending and code ascending.

- [ ] **Step 5: Run storage tests**

Run: `cd novae/backend; python -m pytest tests/storage/test_auction_observations.py tests/storage/test_database.py tests/storage/test_auction_signals.py -q`

Expected: PASS; existing frozen formal signals remain immutable.

- [ ] **Step 6: Commit the observation persistence boundary**

```bash
git add novae/backend/src/novae_api/models/auction.py novae/backend/src/novae_api/storage/schema.py novae/backend/src/novae_api/storage/auction_observations.py novae/backend/tests/storage/test_auction_observations.py novae/backend/tests/storage/test_database.py
git commit -m "feat(novae): persist auction observation pool"
```

### Task 2: Normalize and Resolve Industry Board Names

**Files:**
- Create: `novae/backend/src/novae_api/services/sector_resolver.py`
- Create: `novae/backend/tests/services/test_sector_resolver.py`
- Modify: `novae/backend/src/novae_api/services/radar_enrichment.py`
- Modify: `novae/backend/src/novae_api/services/auction_pipeline.py`
- Modify: `novae/backend/tests/services/test_radar_enrichment.py`
- Modify: `novae/backend/tests/services/test_auction_pipeline.py`

**Interfaces:**
- Produces: `normalize_sector_name(name: str) -> str`.
- Produces: `resolve_sector(name: str | None, boards: Sequence[BoardSnapshot]) -> BoardSnapshot | None`.
- Consumed by: Tasks 3 and 5.

- [ ] **Step 1: Write failing normalization and ambiguity tests**

```python
@pytest.mark.parametrize(
    ("candidate", "expected"),
    [("IT服务Ⅱ", "IT服务"), (" 自动化 设备 ", "自动化设备"), ("互联网电", "互联网电商")],
)
def test_resolve_sector_supports_nfkc_suffix_and_unique_prefix(candidate, expected):
    result = resolve_sector(candidate, boards("IT服务", "自动化设备", "互联网电商"))
    assert result is not None
    assert result.name == expected


def test_resolve_sector_rejects_ambiguous_prefix():
    assert resolve_sector("半导体", boards("半导体材料", "半导体设备")) is None
```

- [ ] **Step 2: Run the focused tests and verify failure**

Run: `cd novae/backend; python -m pytest tests/services/test_sector_resolver.py tests/services/test_auction_pipeline.py -q`

Expected: FAIL because auction currently uses exact dictionary lookup.

- [ ] **Step 3: Implement one shared resolver**

```python
ROMAN_SUFFIX = re.compile(r"(?:IV|III|II|I)$", re.IGNORECASE)

def normalize_sector_name(name: str) -> str:
    compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", name))
    return ROMAN_SUFFIX.sub("", compact)

def resolve_sector(name, boards):
    if not name:
        return None
    key = normalize_sector_name(name)
    exact = [board for board in boards if normalize_sector_name(board.name) == key]
    if len(exact) == 1:
        return exact[0]
    prefixes = [board for board in boards if normalize_sector_name(board.name).startswith(key)]
    return prefixes[0] if len(prefixes) == 1 else None
```

Replace `radar_enrichment._sector_key` and `board_by_name.get(candidate.industry or "")` in the auction pipeline with this module. Do not select an arbitrary board when a prefix is ambiguous.

- [ ] **Step 4: Run affected enrichment and pipeline tests**

Run: `cd novae/backend; python -m pytest tests/services/test_sector_resolver.py tests/services/test_radar_enrichment.py tests/services/test_auction_pipeline.py -q`

Expected: PASS, including abbreviated industries and Roman suffixes.

- [ ] **Step 5: Commit the shared board resolver**

```bash
git add novae/backend/src/novae_api/services/sector_resolver.py novae/backend/src/novae_api/services/radar_enrichment.py novae/backend/src/novae_api/services/auction_pipeline.py novae/backend/tests/services/test_sector_resolver.py novae/backend/tests/services/test_radar_enrichment.py novae/backend/tests/services/test_auction_pipeline.py
git commit -m "fix(novae): resolve abbreviated auction sectors"
```

### Task 3: Score and Build the Closed-Market Observation Pool

**Files:**
- Create: `novae/backend/src/novae_api/scoring/auction_observation.py`
- Create: `novae/backend/src/novae_api/services/auction_observation.py`
- Create: `novae/backend/tests/scoring/test_auction_observation.py`
- Create: `novae/backend/tests/services/test_auction_observation.py`

**Interfaces:**
- Consumes: `AuctionObservation`, `AuctionObservationStore`, `resolve_sector` from Tasks 1–2.
- Produces: `AuctionObservationScoreInput` and `score_auction_observation(value) -> AuctionObservationBreakdown`.
- Produces: `AuctionObservationService.ensure(target_trade_date, source_trade_date) -> list[AuctionObservation]`.
- Consumed by: Tasks 5–7.

- [ ] **Step 1: Write failing scoring tests for weights, coverage and tiers**

```python
def test_complete_observation_uses_declared_weights_and_lhb_adjustment():
    result = score_auction_observation(full_input(institutional_net=8_000_000))
    assert result.board_acceptance <= 30
    assert result.sector_theme <= 25
    assert result.popularity_fund <= 20
    assert result.market_sentiment <= 15
    assert 0 < result.dragon_tiger_adjustment <= 10
    assert result.coverage_pct == 100
    assert result.total == pytest.approx(sum_present_dimensions(result))


def test_unavailable_lhb_is_unverified_not_neutral():
    result = score_auction_observation(full_input(lhb_verified=False, institutional_net=None))
    assert result.dragon_tiger_adjustment == 0
    assert result.coverage_pct < 100
    assert result.missing_reasons["dragon_tiger"] == "龙虎榜来源暂未核验"
```

Also cover `verified_not_listed` as neutral, positive institutional net as a bonus, anomalous net selling as a penalty, score 72 as core, 71.99 and 58 as reserve, and below 58 as excluded.

- [ ] **Step 2: Run scoring tests and verify failure**

Run: `cd novae/backend; python -m pytest tests/scoring/test_auction_observation.py -q`

Expected: FAIL because observation scoring does not exist.

- [ ] **Step 3: Implement the deterministic observation formula**

Use these exact subweights:

```python
# board_acceptance, max 30
streak = scale(previous_limit_days, 0, 5, 8)
first_seal = first_seal_score(first_seal, max_points=6)
seal_quality = scale(seal_fund / float_cap, 0, 0.05, 7)
break_resilience = (1 - clamp(break_times / 4, 0, 1)) * 5
reason_quality = clamp(reason_strength, 0, 1) * 4

# sector_theme, max 25
relative_board = scale(board_pct - market_median_pct, 0, 5, 9)
board_flow = scale(board_main_net_ratio, -2, 5, 7)
theme_breadth = scale(theme_limit_count, 0, 5, 6)
leader_rank = {1: 3, 2: 2, 3: 1}.get(sector_leader_rank, 0)

# popularity_fund, max 20
hot_rank = scale(101 - hot_rank, 1, 100, 8)
stock_flow = scale(recent_main_net_ratio, -2, 5, 7)
turnover_quality = scale(turnover, 1, 12, 5)

# market_sentiment, max 15
advancement = scale(advancement_rate, 10, 50, 5)
break_control = (1 - clamp(break_rate / 60, 0, 1)) * 4
streak_height = scale(max_streak, 1, 5, 3)
breadth = limit_up_count / max(1, limit_up_count + limit_down_count) * 3
```

For a missing base dimension, normalize the available base score to a 90-point base before adding龙虎榜 adjustment, clamp the final result to 0–100, and store the original missing reason and weighted coverage. A missing risk/announcement source forces a score of at least 58 into reserve rather than core; a score below 58 is still excluded. A blocked risk follows the same visibility threshold, remains `risk_gate=blocked`, and never enters core.

- [ ] **Step 4: Write the failing service test**

Build provider fakes with 35 candidates and assert that `ensure` stores at most 20 core plus 30 reserve rows, does not refetch when the target date already exists, preserves provider warnings in evidence, and distinguishes “verified not listed” from “source unavailable”.

- [ ] **Step 5: Implement `AuctionObservationService`**

The service must call the existing universe, market, signal and risk providers once per target date, use `resolve_sector`, score every candidate, apply risk/LHB rules, sort deterministically, cap tiers, and upsert the result. It must never call final-auction quote providers.

- [ ] **Step 6: Run observation scoring and service tests**

Run: `cd novae/backend; python -m pytest tests/scoring/test_auction_observation.py tests/services/test_auction_observation.py -q`

Expected: PASS with deterministic core/reserve membership.

- [ ] **Step 7: Commit the observation builder**

```bash
git add novae/backend/src/novae_api/scoring/auction_observation.py novae/backend/src/novae_api/services/auction_observation.py novae/backend/tests/scoring/test_auction_observation.py novae/backend/tests/services/test_auction_observation.py
git commit -m "feat(novae): build closed-market auction observations"
```

### Task 4: Decouple Final Auction Scoring from Auxiliary Sector Data

**Files:**
- Modify: `novae/backend/src/novae_api/models/auction.py`
- Modify: `novae/backend/src/novae_api/scoring/auction_board.py`
- Modify: `novae/backend/src/novae_api/services/auction_signal.py`
- Modify: `novae/backend/tests/scoring/test_auction_board.py`
- Modify: `novae/backend/tests/services/test_auction_signal.py`

**Interfaces:**
- Produces: `AuctionScoreBreakdown.coverage_pct: float` and critical/auxiliary missing reasons.
- Produces: unchanged `score_auction_candidate` and `classify_formal_state` call surfaces.
- Consumed by: Tasks 5–7 and existing performance code.

- [ ] **Step 1: Write failing final-auction completeness tests**

```python
def test_real_final_auction_scores_without_sector_change():
    result = score_auction_candidate(full_input(sector_change_pct=None))
    assert result.final_auction is not None
    assert "final_auction" not in result.missing_reasons
    assert result.coverage_pct < 100


def test_missing_critical_final_snapshot_remains_incomplete():
    breakdown = score_auction_candidate(full_input(final_auction=None))
    assert classify_formal_state(breakdown, RiskGate.PASSED, tradeable=True) is AuctionFormalState.INCOMPLETE
```

Add cases showing that auxiliary popularity absence does not become `INCOMPLETE`, blocked risk remains `BLOCKED`, and an untradeable final price remains `UNTRADEABLE`.

- [ ] **Step 2: Run scoring tests and verify the current cascade failure**

Run: `cd novae/backend; python -m pytest tests/scoring/test_auction_board.py tests/services/test_auction_signal.py -q`

Expected: FAIL because `_final_auction_score` currently requires `sector_change_pct` and `classify_formal_state` requires all five dimensions.

- [ ] **Step 3: Implement available-weight final scoring**

Keep final-auction total at 25 points, with critical change/amount/volume inputs and optional relative-sector input:

```python
components = [
    (_auction_change_score(change_pct), 8),
    (_scale(amount_ratio, 0, 0.1, 7), 7),
    (_scale(volume_ratio, 0, 0.02, 5), 5),
]
if sector_change_pct is not None:
    components.append((_scale(change_pct - sector_change_pct, -1, 3, 5), 5))
score = sum(points for points, _ in components) * 25 / sum(weight for _, weight in components)
```

Only a missing `FinalAuctionSnapshot`, invalid previous close, yesterday amount or float shares is critical. Missing sector/popularity/board evidence lowers `coverage_pct`; it does not erase the final-auction dimension. `TRIGGERED` still requires market >=10, sector >=11, final >=17, risk passed, tradeable, total >=72 and all critical inputs.

- [ ] **Step 4: Run formal scoring tests**

Run: `cd novae/backend; python -m pytest tests/scoring/test_auction_board.py tests/services/test_auction_signal.py -q`

Expected: PASS; existing risk precedence remains intact.

- [ ] **Step 5: Commit the completeness correction**

```bash
git add novae/backend/src/novae_api/models/auction.py novae/backend/src/novae_api/scoring/auction_board.py novae/backend/src/novae_api/services/auction_signal.py novae/backend/tests/scoring/test_auction_board.py novae/backend/tests/services/test_auction_signal.py
git commit -m "fix(novae): preserve valid final auction scores"
```

### Task 5: Freeze Formal Signals from the Persisted Observation Universe

**Files:**
- Modify: `novae/backend/src/novae_api/services/auction_pipeline.py`
- Modify: `novae/backend/tests/services/test_auction_pipeline.py`

**Interfaces:**
- Consumes: observations from Task 3 and sector resolver from Task 2.
- Produces: `AuctionSignalPipeline.freeze(*, trade_date: date, previous_trade_date: date, prior_trade_date: date, candidates: Sequence[AuctionCandidate] | None = None) -> list[AuctionSignal]`.
- Consumed by: Task 6 runtime wiring.

- [ ] **Step 1: Write a failing consistency test**

```python
def test_pipeline_freezes_the_persisted_observation_universe(tmp_path):
    observed = [candidate("600001", industry="互联网电")]
    pipeline = make_pipeline(tmp_path, universe=ProviderThatMustNotRun())

    signals = pipeline.freeze(
        trade_date=date(2026, 8, 5),
        previous_trade_date=date(2026, 8, 4),
        prior_trade_date=date(2026, 8, 3),
        candidates=observed,
    )

    assert [signal.code for signal in signals] == ["600001"]
    assert signals[0].breakdown.sector_strength is not None
    assert signals[0].final_auction is not None
```

- [ ] **Step 2: Run the pipeline test and verify failure**

Run: `cd novae/backend; python -m pytest tests/services/test_auction_pipeline.py -q`

Expected: FAIL because `freeze` always rebuilds the universe.

- [ ] **Step 3: Add explicit candidate injection**

When `candidates` is supplied, skip `self._universe.build`; otherwise preserve the existing fallback for maintenance tooling. Continue freezing once per `(trade_date, code, strategy_version)`, use `resolve_sector`, and preserve all raw scoring inputs for the detail page.

- [ ] **Step 4: Run pipeline and idempotency tests**

Run: `cd novae/backend; python -m pytest tests/services/test_auction_pipeline.py tests/storage/test_auction_signals.py -q`

Expected: PASS and no provider calls on a second freeze.

- [ ] **Step 5: Commit observation-to-formal handoff**

```bash
git add novae/backend/src/novae_api/services/auction_pipeline.py novae/backend/tests/services/test_auction_pipeline.py
git commit -m "feat(novae): freeze auction signals from observations"
```

### Task 6: Make Runtime Stage-Aware and Recoverable

**Files:**
- Modify: `novae/backend/src/novae_api/services/auction_runtime.py`
- Modify: `novae/backend/src/novae_api/services/trading_calendar.py`
- Modify: `novae/backend/src/novae_api/config.py`
- Modify: `novae/backend/tests/services/test_auction_runtime.py`
- Modify: `novae/backend/tests/services/test_trading_calendar.py`
- Modify: `novae/backend/tests/test_config.py`

**Interfaces:**
- Consumes: observation service/store from Tasks 1 and 3 and formal pipeline from Task 5.
- Produces: runtime `data` containing `strategy_version`, `phase`, `view_mode`, `target_trade_date`, `observation_rows`, `rows`, `warnings`.
- Consumed by: Task 7 API and Task 8 frontend.

- [ ] **Step 1: Write failing stage-boundary tests**

Cover after close, weekend, 08:30, 09:15, 09:24:59, 09:25, 09:30 and lunch. Lunch must keep the day's formal view even if the cadence phase is represented as closed. Assert:

```python
preview = refresher_at("2026-08-05T09:16:00+08:00")()
assert preview["view_mode"] == "preview"
assert preview["rows"] == []
assert preview["observation_rows"][0]["quote"] is not None
assert preview["target_trade_date"] == "2026-08-05"

formal = refresher_at("2026-08-05T09:25:01+08:00")()
assert formal["view_mode"] == "formal"
assert formal["rows"]
assert formal["observation_rows"] == []
```

Also assert a restarted runtime restores stored observations before any upstream provider succeeds.

- [ ] **Step 2: Run runtime/calendar/config tests and verify failure**

Run: `cd novae/backend; python -m pytest tests/services/test_auction_runtime.py tests/services/test_trading_calendar.py tests/test_config.py -q`

Expected: FAIL because preview reads only formal signals and the default version is v1.0.0.

- [ ] **Step 3: Add a single auction-session date resolver**

Return today's session before formal freeze, next session after close, and next session on holidays. The resolver must provide target, source and prior source dates so runtime and observation service never infer them differently.

- [ ] **Step 4: Refactor the refresher by phase**

```python
view_mode = view_mode_for(now, session_dates)
if view_mode in {"observation", "preview"}:
    observations = ensure_observations(session_dates)
    return build_observation_snapshot(
        observations,
        quotes=fetch_quotes(observations) if view_mode == "preview" else {},
        view_mode=view_mode,
    )
if view_mode == "formal" and phase is AuctionMarketPhase.AUCTION_FINAL:
    observations = ensure_observations(session_dates)
    prepare_signals([row.candidate for row in observations])
signals = self._store.list_signals(
    trade_date=session_dates.target_trade_date,
    strategy_version=self._strategy_version,
)
return self._build_formal_snapshot(
    phase=phase,
    target_trade_date=session_dates.target_trade_date,
    signals=signals,
)
```

Extract the existing quote/execution row loop into `_build_formal_snapshot(*, phase: AuctionMarketPhase, target_trade_date: date, signals: Sequence[AuctionSignal]) -> dict[str, Any]`; it returns both `observation_rows=[]` and the existing formal `rows`. `view_mode_for` is based on trading session date and local clock, not only `AuctionMarketPhase`: before 09:15 is observation, 09:15–09:24:59 is preview, the same trading day from 09:25 through lunch and close is formal, and after close/non-trading days is the next-session observation. Do not fetch transactions outside `OPEN_EXECUTION`. Preserve last successful snapshot on provider errors. Use stored observations after restart. Set default config version and its test to `auction-board-v1.1.0`.

- [ ] **Step 5: Run all runtime tests including polling performance**

Run: `cd novae/backend; python -m pytest tests/services/test_auction_runtime.py tests/services/test_trading_calendar.py tests/performance/test_auction_polling_performance.py tests/test_config.py -q`

Expected: PASS; 09:15 preview returns candidates and recommended polling remains 1–2 seconds when healthy.

- [ ] **Step 6: Commit the stage-aware runtime**

```bash
git add novae/backend/src/novae_api/services/auction_runtime.py novae/backend/src/novae_api/services/trading_calendar.py novae/backend/src/novae_api/config.py novae/backend/tests/services/test_auction_runtime.py novae/backend/tests/services/test_trading_calendar.py novae/backend/tests/performance/test_auction_polling_performance.py novae/backend/tests/test_config.py
git commit -m "fix(novae): refresh auction candidates by market stage"
```

### Task 7: Stabilize the Auction API Contract and Detail Routes

**Files:**
- Modify: `novae/backend/src/novae_api/api/routes/auction.py`
- Modify: `novae/backend/tests/api/test_auction_api.py`

**Interfaces:**
- Consumes: Task 6 runtime data and Task 1 observation store.
- Produces: anonymous `GET /radar/auction`, protected `POST /radar/auction/refresh`, and `GET /radar/auction/observations/{code}`.
- Produces response wrapper with top-level snapshot metadata and stage data inside `data`.

- [ ] **Step 1: Write failing API contract tests**

```python
def test_anonymous_get_returns_stage_snapshot_without_refreshing_provider(client):
    response = client.get("/api/radar/auction")
    assert response.status_code == 200
    body = response.json()
    assert body["data"]["view_mode"] == "observation"
    assert body["phase"] == body["data"]["phase"]
    assert body["recommended_poll_ms"] >= 1_000


def test_observation_detail_does_not_impersonate_formal_signal(client):
    body = client.get("/api/radar/auction/observations/600001").json()
    assert body["observation"]["candidate"]["code"] == "600001"
    assert "signal" not in body
```

Keep the existing assertion that anonymous POST refresh is 403.

- [ ] **Step 2: Run API tests and verify missing view contract**

Run: `cd novae/backend; python -m pytest tests/api/test_auction_api.py -q`

Expected: FAIL because observation detail and view fields do not exist.

- [ ] **Step 3: Implement the stable wrapper and observation detail**

`GET /radar/auction` must only return `runtime.snapshot()` and never call providers. The page refresh button will use this GET. Preserve protected POST as an operator-only rebuild/refresh action. Observation detail resolves the latest matching target date and strategy version, returning 404 only when neither current nor most recent persisted observation exists.

- [ ] **Step 4: Run API and backend auction suites**

Run: `cd novae/backend; python -m pytest tests/api/test_auction_api.py tests/models/test_auction_contracts.py tests/services/test_auction_runtime.py -q`

Expected: PASS with no anonymous POST regression.

- [ ] **Step 5: Commit the API contract**

```bash
git add novae/backend/src/novae_api/api/routes/auction.py novae/backend/tests/api/test_auction_api.py
git commit -m "feat(novae): expose auction observation snapshots"
```

### Task 8: Parse Stage Views in the Frontend API Layer

**Files:**
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/lib/api.test.ts`

**Interfaces:**
- Consumes: Task 7 JSON.
- Produces: `AuctionViewMode`, `AuctionObservation`, `AuctionObservationRow`, updated `AuctionRankingData` and `getAuctionObservationDetail`.
- Consumed by: Task 9.

- [ ] **Step 1: Write failing normalization tests**

```typescript
it("preserves observation rows and stage metadata", async () => {
  fetchMock.mockResolvedValue(jsonResponse({
    data: { strategy_version: "auction-board-v1.1.0", phase: "closed", view_mode: "observation", target_trade_date: "2026-08-05", observation_rows: [observationRow], rows: [], warnings: [] },
    updated_at: "2026-08-04T16:00:00+08:00", phase: "closed", recommended_poll_ms: 300000, degraded: false, last_error: null,
  }));
  const result = await getAuctionRanking();
  expect(result.data.view_mode).toBe("observation");
  expect(result.data.observation_rows).toHaveLength(1);
});
```

Also test missing optional arrays normalize to empty arrays and top-level/data phase mismatch resolves to `data.phase` only after logging a structured warning.

- [ ] **Step 2: Run the API unit test and verify failure**

Run: `cd novae/frontend; pnpm test -- --run src/lib/api.test.ts`

Expected: FAIL because normalization currently discards observation fields.

- [ ] **Step 3: Add explicit TypeScript contracts and normalization**

```typescript
export type AuctionViewMode = "observation" | "preview" | "formal";

export interface AuctionRankingData {
  strategy_version: string;
  phase: AuctionMarketPhase;
  view_mode: AuctionViewMode;
  target_trade_date: string | null;
  observation_rows: AuctionObservationRow[];
  rows: AuctionRow[];
  warnings: string[];
}
```

Add an observation detail loader using `/api/novae/v1/radar/auction/observations/{code}`. Keep formal detail loader unchanged.

- [ ] **Step 4: Run API tests and TypeScript build**

Run: `cd novae/frontend; pnpm test -- --run src/lib/api.test.ts && pnpm build`

Expected: PASS with no TypeScript errors.

- [ ] **Step 5: Commit the frontend contract**

```bash
git add novae/frontend/src/lib/api.ts novae/frontend/src/lib/api.test.ts
git commit -m "feat(novae): parse auction observation views"
```

### Task 9: Render Observation, Preview and Formal Auction States

**Files:**
- Modify: `novae/frontend/src/pages/AuctionBoard.tsx`
- Modify: `novae/frontend/src/pages/AuctionBoard.test.tsx`

**Interfaces:**
- Consumes: Task 8 typed loaders.
- Produces: stage-aware table/card rows, core/reserve tabs and GET-only user refresh.
- Consumed by: Task 10 styling and visual QA.

- [ ] **Step 1: Write failing page behavior tests**

Add tests that assert:

```typescript
expect(await screen.findByRole("heading", { name: "次日观察" })).toBeInTheDocument();
expect(screen.getByRole("tab", { name: "核心池" })).toHaveAttribute("aria-selected", "true");
expect(screen.getByText("观察池，不是买入信号")).toBeInTheDocument();
expect(screen.queryByText("最终竞价")).not.toBeInTheDocument();
```

For preview, assert quote and preview ordering are visible without a formal-state column. For formal, keep formal/execution states. Clicking the page refresh button must call `loadRanking` GET again and never call `refreshAuction` POST. Clicking an observation must call the observation detail loader, not the formal detail loader.

- [ ] **Step 2: Run the page tests and verify failure**

Run: `cd novae/frontend; pnpm test -- --run src/pages/AuctionBoard.test.tsx`

Expected: FAIL because the page only maps formal rows.

- [ ] **Step 3: Implement one discriminated page-row mapper**

Create local `AuctionDisplayRow` with `kind: "observation" | "preview" | "formal"`. Choose columns, filters, empty-state text, heading and detail loader from `snapshot.data.view_mode`. Preserve one page URL and automatically switch views when polling receives a new phase.

Use `核心池` and `储备池` tabs only for observation/preview. Formal rows continue to display risk and execution status. Remove the “正式触发” count from observation mode so it cannot imply a buy signal.

- [ ] **Step 4: Replace manual POST refresh with a snapshot GET**

`handleRefresh` must call `loadRanking({ signal })`, update request sequence protection, and leave protected `refreshAuction` unused by normal UI. Keep background polling cancellation and stale-response protection.

- [ ] **Step 5: Run page tests**

Run: `cd novae/frontend; pnpm test -- --run src/pages/AuctionBoard.test.tsx`

Expected: PASS for observation, preview, formal, degraded and stale-request cases.

- [ ] **Step 6: Commit stage-aware page behavior**

```bash
git add novae/frontend/src/pages/AuctionBoard.tsx novae/frontend/src/pages/AuctionBoard.test.tsx
git commit -m "feat(novae): render auction stages continuously"
```

### Task 10: Fix Shared Mobile Card Geometry and Information Hierarchy

**Files:**
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.test.tsx`
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`
- Modify: `novae/frontend/src/pages/Multibagger.tsx`
- Modify: `novae/frontend/src/pages/Multibagger.test.tsx`
- Modify: `novae/frontend/src/pages/Watchlist.tsx`
- Modify: `novae/frontend/src/pages/Watchlist.test.tsx`
- Modify: `novae/frontend/src/pages/AuctionBoard.tsx`
- Modify: `novae/frontend/src/pages/AuctionBoard.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Consumes: Task 9 display rows.
- Produces: `MobileRankingLayout.variant` extended to `"default" | "auction" | "portfolio"` and synchronized virtual geometry.

- [ ] **Step 1: Write failing geometry and label tests**

```typescript
it("uses dedicated geometry for three-row auction cards", () => {
  const { container } = render(<Harness mobileLayout={{ primaryColumnIds: ["score", "price", "execution"], secondaryColumnIds: ["sector", "streak", "pattern"], variant: "auction" }} />);
  const [card] = screen.getAllByTestId("mobile-ranking-row");
  const list = container.querySelector<HTMLElement>(".mobile-ranking-list");
  expect(card.style.height).toBe("172px");
  expect(list?.style.getPropertyValue("--mobile-ranking-card-height")).toBe("164px");
});
```

Assert mobile labels are exactly `短线分`, `长线分`, `机会分`, `打板分`; stock name/code/watch stay on one line; the watch icon keeps a 44px hit target without a visible rectangle; and topic/streak/yesterday-pattern values are present.

- [ ] **Step 2: Run affected frontend tests and verify failure**

Run: `cd novae/frontend; pnpm test -- --run src/components/ranking/MobileRankingList.test.tsx src/pages/Radar.test.tsx src/pages/Multibagger.test.tsx src/pages/Watchlist.test.tsx src/pages/AuctionBoard.test.tsx`

Expected: FAIL because only default/portfolio geometry exists and current auction meta row is clipped.

- [ ] **Step 3: Add synchronized geometry variants**

```typescript
const MOBILE_RANKING_GEOMETRY = {
  default: { rowHeight: 156, cardHeight: 148 },
  auction: { rowHeight: 172, cardHeight: 164 },
  portfolio: { rowHeight: 208, cardHeight: 200 },
} as const;
```

Set the inner card height from `--mobile-ranking-card-height`; never hard-code a conflicting CSS height. Pass `variant: "auction"` only from the打板 page.

- [ ] **Step 4: Apply the approved information hierarchy**

At 320–430px widths:

- heading row: rank top-aligned with stock name; code inline after name; watch action right-aligned;
- primary row: three non-wrapping groups with 24px gap;
- auction meta row: equal 12px labels and 14px values for题材、连板、昨日形态;
- card top and bottom padding visually equal;
- long stock names ellipsize before code/watch collision;
- remove page-specific 10px/11px auction label overrides.

- [ ] **Step 5: Run component/page tests and production build**

Run: `cd novae/frontend; pnpm test -- --run src/components/ranking/MobileRankingList.test.tsx src/pages/Radar.test.tsx src/pages/Multibagger.test.tsx src/pages/Watchlist.test.tsx src/pages/AuctionBoard.test.tsx && pnpm build`

Expected: PASS; no text wrapping or virtual overlap assertions fail.

- [ ] **Step 6: Commit mobile hierarchy and geometry**

```bash
git add novae/frontend/src/components/ranking/MobileRankingList.tsx novae/frontend/src/components/ranking/MobileRankingList.test.tsx novae/frontend/src/pages/Radar.tsx novae/frontend/src/pages/Radar.test.tsx novae/frontend/src/pages/Multibagger.tsx novae/frontend/src/pages/Multibagger.test.tsx novae/frontend/src/pages/Watchlist.tsx novae/frontend/src/pages/Watchlist.test.tsx novae/frontend/src/pages/AuctionBoard.tsx novae/frontend/src/pages/AuctionBoard.test.tsx novae/frontend/src/styles.css
git commit -m "fix(novae): prevent mobile ranking card clipping"
```

### Task 11: Full Regression, Visual QA and Production Release

**Files:**
- Modify only if verification finds a scoped defect: files already listed in Tasks 1–10.
- Modify: `design-qa.md` only after preserving the user's existing content and reviewing its diff separately.
- Modify: `NOVAE_PROJECT_CONTEXT.md` if API/version handoff is stale.

**Interfaces:**
- Consumes: all prior tasks.
- Produces: a verified commit deployed to `https://36.151.146.124/` with recorded rollback targets.

- [ ] **Step 1: Run complete backend regression**

Run: `cd novae/backend; python -m pytest -q`

Expected: all tests PASS. Permission warnings from old `.test-runtime` folders must not be treated as test success or failure; use the configured writable test temp path if collection is blocked.

- [ ] **Step 2: Run complete frontend regression and build**

Run: `cd novae/frontend; pnpm test -- --run && pnpm build`

Expected: all tests PASS and `frontend/dist` builds successfully.

- [ ] **Step 3: Perform static-preview visual QA efficiently**

Serve the built frontend without HMR. Per repository rules, perform one in-app browser helper health check capped at 10 seconds. If healthy, batch-capture the auction, short, long and watchlist pages at 320x800, 390x844, 430x932 and 1366x768; if the helper fails after one recovery, use the already established external headless screenshot path and do not repeatedly wait on the in-app browser.

Verify: no card overlap/cropping, all third-row auction fields visible, rank/name top alignment, code/watch single-line layout, 24px metric separation, consistent 12/14/15px hierarchy, core/reserve tabs, correct phase-specific empty states, and no horizontal overflow.

- [ ] **Step 4: Review the complete diff and commit QA-only corrections**

Run: `git diff --check && git status --short && git diff --stat`

Inspect every staged path and exclude `.pnpm-store`, `.tmp`, `.python-deps`, untracked lock/workspace files and unrelated user changes. Run the `code-review` skill, address high/medium findings, rerun affected tests, then commit only scoped fixes.

- [ ] **Step 5: Build and upload an atomic release**

Build frontend locally, package only `novae/backend`, `novae/frontend/dist` and `novae/deploy`, and upload with the configured host alias/key. Before switching links, record:

```powershell
$previousBackend = ssh miyao7 "readlink -f /opt/novae/backend"
$previousFrontend = ssh miyao7 "readlink -f /opt/novae/frontend"
$previousDeploy = ssh miyao7 "readlink -f /opt/novae/deploy"
```

Extract to `/opt/novae/releases/<verified-commit>`, install the backend into `/opt/novae/venv`, atomically replace the three symlinks with temporary links plus `mv -Tf`, and restart only `novae-api.service`.

- [ ] **Step 6: Verify production immediately**

Run the server health script and inspect:

```bash
curl -fsS https://36.151.146.124/api/novae/v1/health
curl -fsS https://36.151.146.124/api/novae/v1/radar/auction
systemctl is-active novae-api.service
journalctl -u novae-api.service -n 200 --no-pager
```

Assert the production payload reports `auction-board-v1.1.0`, contains `view_mode`, does not return sample rows, and serves the new frontend bundle.

- [ ] **Step 7: Verify one complete market cycle**

Record row counts, timestamps and source coverage after close, 08:30, 09:15, 09:24:59, 09:25 and 09:30–09:35. During 09:15–09:25, `updated_at`, quote and preview order must change at the recommended cadence. At 09:25, formal rows must have real final snapshots; board mapping coverage must not collapse to zero; auxiliary missing data must not make every row incomplete.

- [ ] **Step 8: Roll back atomically if any production gate fails**

Restore the three recorded symlink targets with the same temporary-link plus `mv -Tf` method, reinstall the previous backend release, and restart only `novae-api.service`. Preserve the SQLite database and observation rows for diagnosis; do not delete production data.

- [ ] **Step 9: Update handoff and commit verification notes**

Record the deployed commit, release path, previous rollback paths, market-cycle evidence, remaining source warnings and the exact strategy sample start date in `NOVAE_PROJECT_CONTEXT.md`. Commit only that handoff file and any deliberately updated `design-qa.md` content after diff review.

---

## Role Collaboration and Acceptance

- 产品经理参与：确认观察池与正式信号口径、核心/储备数量、整体策略绩效版本；受影响的是打板决策流程和后续胜率样本。
- 设计师参与：验收阶段文案、卡片密度、标签层级、四个移动视口和桌面表格；无需再次确认已批准的视觉规格，只对偏差做走查。
- 前端参与：实现阶段状态、GET 刷新、移动虚拟几何和详情路由；共享卡片变更会影响短线、长线、自选和持仓回归。
- 后端参与：实现观察持久化、交易日边界、板块映射、评分完整性和 API；SQLite v9 与策略版本会影响生产启动和绩效隔离。
- 测试参与：覆盖时间边界、来源降级、幂等、重启恢复、匿名/授权边界、虚拟列表和完整交易日生产证据。
- 发布确认：自动化测试、构建和即时生产健康检查通过后可发布；首次完整交易日结果用于验收数据质量，不回写旧策略样本。
