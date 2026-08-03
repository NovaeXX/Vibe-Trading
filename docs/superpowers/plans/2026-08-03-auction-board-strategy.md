# NOVAE 集合竞价打板策略 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在现有“短线”页面内交付可追溯的集合竞价打板模式，以 Level-1 最终竞价、开盘逐笔成交压力、动态执行闸门和策略版本级胜率完成从盘前筛选到事后迭代的闭环。

**Architecture:** 沿用 NOVAE 的 FastAPI、Pydantic、SQLite、provider/router 和 React 榜单组件。09:25 正式信号作为不可变快照，09:25 后的高频执行状态独立存储；浏览器只轮询 NOVAE 缓存，后端按市场阶段自适应抓取外部源。所有表现统计按策略版本聚合，个股只展示单次信号结果。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLite WAL、mootdx、腾讯 Level-1、东财/同花顺信号源、pytest、React 19、TypeScript、Vitest、Testing Library。

## Global Constraints

- 正式策略版本初始值固定为 `auction-board-v1.0.0`。
- 09:25 正式信号生成后不可覆盖；修正规则只能产生新策略版本。
- 胜率只属于整套策略版本，不展示个股打板胜率。
- 主胜率至少需要 30 个可执行样本且覆盖至少 10 个交易日。
- 免费 Level-1 数据不得命名为逐笔委托、撤单量、未匹配买卖量或 Level-2。
- 后端统一抓取外部源，前端只读取服务端快照。
- 东财请求保持串行、限流和缓存，不承担秒级轮询。
- 不增加第六个底部导航入口；入口位于“短线”页的 `趋势选股 / 竞价打板` Tab。
- 不引入新的前端依赖，不改变现有深绿与荧光绿视觉体系。
- 不修改或提交 `design-qa.md`、`.pnpm-store/`、`.tmp/`、`.python-deps/` 和现有未跟踪锁文件。

---

### Task 1: 定义竞价合同与不可变存储

**Files:**
- Create: `novae/backend/src/novae_api/models/auction.py`
- Create: `novae/backend/src/novae_api/storage/auction_signals.py`
- Modify: `novae/backend/src/novae_api/storage/schema.py`
- Test: `novae/backend/tests/models/test_auction_contracts.py`
- Test: `novae/backend/tests/storage/test_auction_signals.py`
- Modify: `novae/backend/tests/storage/test_database.py`

**Interfaces:**
- Produces: `AuctionFormalState`, `AuctionExecutionState`, `FinalAuctionSnapshot`, `AuctionScoreBreakdown`, `AuctionSignal`, `AuctionExecutionEvent`, `AuctionOutcome`, `AuctionPerformance`。
- Produces: `AuctionSignalStore.insert_signal_once()`, `append_execution_event()`, `record_outcome()`, `list_signals()`。
- Consumes: `Database` 和现有 `ContractModel`、`DataMeta`、`RiskGate`。

- [ ] **Step 1: 写合同与迁移失败测试**

```python
def test_formal_signal_rejects_missing_final_auction_timestamp():
    with pytest.raises(ValidationError):
        AuctionSignal.model_validate({**valid_signal(), "final_auction": {"source_timestamp": None}})

def test_schema_seven_creates_auction_tables(tmp_path):
    database = Database(tmp_path / "novae.db")
    database.initialize()
    with database.connection() as connection:
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"auction_signals", "auction_execution_events", "auction_outcomes"} <= names
```

- [ ] **Step 2: 运行测试并确认因合同和表不存在而失败**

Run: `python -m pytest tests/models/test_auction_contracts.py tests/storage/test_auction_signals.py tests/storage/test_database.py -q`

Expected: FAIL，缺少 `novae_api.models.auction` 或 schema 版本仍为 6。

- [ ] **Step 3: 实现 Pydantic 合同**

```python
class AuctionFormalState(str, Enum):
    TRIGGERED = "triggered"
    CONFIRM_OPEN = "confirm_open"
    WEAK = "weak"
    BLOCKED = "blocked"
    UNTRADEABLE = "untradeable"
    INCOMPLETE = "incomplete"

class AuctionExecutionState(str, Enum):
    ALLOW = "allow"
    WAIT = "wait"
    CANCEL = "cancel"
    UNTRADEABLE = "untradeable"

class AuctionSignal(ContractModel):
    id: str
    trade_date: date
    code: str = Field(pattern=r"^\d{6}$")
    exchange: str = Field(pattern=r"^(SH|SZ)$")
    strategy_version: str
    score: float = Field(ge=0, le=100)
    formal_state: AuctionFormalState
    breakdown: AuctionScoreBreakdown
    final_auction: FinalAuctionSnapshot
    risk_gate: RiskGate
    created_at: datetime
```

`FinalAuctionSnapshot` 必须包含 `source_timestamp`、`price`、`previous_close`、`limit_up`、`volume`、`amount`、`source`；所有时间必须带时区。

- [ ] **Step 4: 增加 schema 7 和幂等 repository**

迁移新增三张表，`auction_signals` 使用 `UNIQUE(trade_date, code, strategy_version)`；`insert_signal_once()` 使用带 `ON CONFLICT DO NOTHING` 的插入语句，冲突时读取并返回原始快照，不更新 JSON、分数或状态。`auction_execution_events` 记录每次状态变化，`auction_outcomes` 以 `signal_id` 唯一。

- [ ] **Step 5: 验证迁移、幂等写入和 JSON 往返**

Run: `python -m pytest tests/models/test_auction_contracts.py tests/storage/test_auction_signals.py tests/storage/test_database.py -q`

Expected: PASS。

- [ ] **Step 6: 提交合同与存储**

```bash
git add novae/backend/src/novae_api/models/auction.py novae/backend/src/novae_api/storage/auction_signals.py novae/backend/src/novae_api/storage/schema.py novae/backend/tests/models/test_auction_contracts.py novae/backend/tests/storage/test_auction_signals.py novae/backend/tests/storage/test_database.py
git commit -m "feat(novae): add auction signal contracts and storage"
```

### Task 2: 接入最终竞价、涨停池与候选池

**Files:**
- Create: `novae/backend/src/novae_api/providers/astock/auction.py`
- Create: `novae/backend/src/novae_api/providers/astock/limit_pool.py`
- Create: `novae/backend/src/novae_api/services/auction_universe.py`
- Modify: `novae/backend/src/novae_api/providers/astock/mootdx.py`
- Test: `novae/backend/tests/providers/astock/test_auction_provider.py`
- Test: `novae/backend/tests/providers/astock/test_limit_pool_provider.py`
- Test: `novae/backend/tests/services/test_auction_universe.py`

**Interfaces:**
- Consumes: `TencentQuoteProvider.fetch_quotes()`、`MootdxQuoteProvider.fetch_quotes()`、东财/同花顺现有客户端。
- Produces: `AuctionQuoteProvider.fetch_final(symbols, trade_date) -> ProviderResult[dict[str, FinalAuctionSnapshot]]`。
- Produces: `MootdxQuoteProvider.fetch_transactions(symbol, count=100) -> ProviderResult[list[TradePrint]]`。
- Produces: `LimitPoolProvider.fetch_previous(trade_date) -> LimitPoolSnapshot`。
- Produces: `AuctionUniverseService.build(trade_date) -> list[AuctionCandidate]`，固定去重并限制 30-80 只。

- [ ] **Step 1: 写来源时间、成交额和候选去重失败测试**

```python
def test_final_auction_rejects_quote_outside_server_window():
    result = provider.fetch_final(symbols, date(2026, 8, 3))
    assert result.data == {}
    assert "outside final auction window" in result.warnings[0]

def test_universe_merges_sources_and_caps_at_eighty():
    rows = service.build(date(2026, 8, 3))
    assert len(rows) == 80
    assert len({row.qualified_symbol for row in rows}) == 80
```

- [ ] **Step 2: 运行定向测试并确认失败**

Run: `python -m pytest tests/providers/astock/test_auction_provider.py tests/providers/astock/test_limit_pool_provider.py tests/services/test_auction_universe.py -q`

Expected: FAIL，provider 和 service 尚不存在。

- [ ] **Step 3: 实现最终竞价归一化和严格时间窗**

`AuctionQuoteProvider` 先批量读取腾讯报价，再用可用 mootdx 报价补缺；仅接受服务端计算的 09:25 最终竞价窗口，保留原来源时间。缺少成交额、涨停价或来源时间的标的返回候选警告，不构造可触发快照。

- [ ] **Step 4: 实现逐笔成交适配但不伪装 Level-2**

```python
class TradePrint(ContractModel):
    symbol: str
    timestamp: datetime
    price: float = Field(gt=0)
    volume: float = Field(gt=0)
    direction: Literal["buy", "sell", "neutral", "unknown"]
    source: Literal["mootdx"] = "mootdx"
```

`fetch_transactions()` 只包装 mootdx `transaction` 返回的成交记录；异常时关闭失效客户端并让下一次调用重连。字段不足时方向为 `unknown`，禁止推导撤单。

- [ ] **Step 5: 实现四池和候选池批量快照**

涨停、炸板、跌停、昨日涨停、连板、涨停原因和热榜按源批量读取；候选池按“昨日涨停 → 高辨识炸板 → 热榜 → 重点题材”顺序合并，过滤 ST、退市、停牌和失真行情，并将重数据放入现有 `CacheStore`。

- [ ] **Step 6: 运行 provider 与候选池测试**

Run: `python -m pytest tests/providers/astock/test_auction_provider.py tests/providers/astock/test_limit_pool_provider.py tests/services/test_auction_universe.py -q`

Expected: PASS，且测试中不出现逐股东财请求。

- [ ] **Step 7: 提交数据源与候选池**

```bash
git add novae/backend/src/novae_api/providers/astock/auction.py novae/backend/src/novae_api/providers/astock/limit_pool.py novae/backend/src/novae_api/providers/astock/mootdx.py novae/backend/src/novae_api/services/auction_universe.py novae/backend/tests/providers/astock/test_auction_provider.py novae/backend/tests/providers/astock/test_limit_pool_provider.py novae/backend/tests/services/test_auction_universe.py
git commit -m "feat(novae): build auction market candidate pipeline"
```

### Task 3: 实现确定性评分、风险闸门与信号冻结

**Files:**
- Create: `novae/backend/src/novae_api/scoring/auction_board.py`
- Create: `novae/backend/src/novae_api/services/auction_signal.py`
- Test: `novae/backend/tests/scoring/test_auction_board.py`
- Test: `novae/backend/tests/services/test_auction_signal.py`

**Interfaces:**
- Consumes: `AuctionCandidate`、`FinalAuctionSnapshot`、`AuctionSignalStore` 和现有风险证据模型。
- Produces: `score_auction_candidate(input: AuctionScoreInput) -> AuctionScoreBreakdown`。
- Produces: `classify_formal_state(breakdown, risk_gate, complete) -> AuctionFormalState`。
- Produces: `AuctionSignalService.freeze_trade_date(trade_date) -> list[AuctionSignal]`。

- [ ] **Step 1: 写 100 分拆解和阈值失败测试**

```python
def test_score_weights_total_one_hundred():
    result = score_auction_candidate(full_strength_input())
    assert result.total == 100
    assert result.market_sentiment == 20
    assert result.sector_strength == 20
    assert result.previous_board == 25
    assert result.final_auction == 25
    assert result.popularity_fund == 10

@pytest.mark.parametrize(("score", "auction", "market", "sector", "expected"), [
    (72, 17, 10, 11, AuctionFormalState.TRIGGERED),
    (71.99, 17, 10, 11, AuctionFormalState.CONFIRM_OPEN),
    (61.99, 17, 10, 11, AuctionFormalState.WEAK),
])
def test_formal_thresholds(score, auction, market, sector, expected):
    breakdown = score_breakdown(
        total=score,
        final_auction=auction,
        market_sentiment=market,
        sector_strength=sector,
    )
    assert classify_formal_state(
        breakdown,
        risk_gate=RiskGate.PASSED,
        complete=True,
    ) is expected
```

- [ ] **Step 2: 运行测试并确认评分函数不存在**

Run: `python -m pytest tests/scoring/test_auction_board.py tests/services/test_auction_signal.py -q`

Expected: FAIL。

- [ ] **Step 3: 实现纯函数评分**

五项分数严格为 20/20/25/25/10；每项同时返回原始输入、得分和 `missing_reason`。竞价涨幅使用分段曲线，极端高开不能满分。龙虎榜未上榜按中性处理，请求失败按缺失处理。

- [ ] **Step 4: 实现独立风险闸门和正式状态**

风险闸门优先级为 `blocked > untradeable > incomplete > score state`。`triggered` 必须同时满足总分、最终竞价、市场情绪、板块强度、风险通过和字段完整六项条件。

- [ ] **Step 5: 实现不可变冻结**

`freeze_trade_date()` 只在服务端确认 09:25 后运行；相同 `(trade_date, code, strategy_version)` 再次调用返回原快照。测试第二次传入更高分后数据库仍保留第一次分数。

- [ ] **Step 6: 运行评分与冻结测试**

Run: `python -m pytest tests/scoring/test_auction_board.py tests/services/test_auction_signal.py -q`

Expected: PASS。

- [ ] **Step 7: 提交评分与正式信号**

```bash
git add novae/backend/src/novae_api/scoring/auction_board.py novae/backend/src/novae_api/services/auction_signal.py novae/backend/tests/scoring/test_auction_board.py novae/backend/tests/services/test_auction_signal.py
git commit -m "feat(novae): score and freeze auction signals"
```

### Task 4: 实现动态执行状态与自适应高频运行时

**Files:**
- Create: `novae/backend/src/novae_api/services/auction_execution.py`
- Create: `novae/backend/src/novae_api/services/auction_runtime.py`
- Modify: `novae/backend/src/novae_api/config.py`
- Modify: `novae/backend/src/novae_api/main.py`
- Test: `novae/backend/tests/services/test_auction_execution.py`
- Test: `novae/backend/tests/services/test_auction_runtime.py`
- Modify: `novae/backend/tests/test_config.py`

**Interfaces:**
- Consumes: frozen `AuctionSignal`、最新 Level-1、`TradePrint` 和 `AuctionSignalStore`。
- Produces: `evaluate_execution(signal, quote, prints) -> AuctionExecutionDecision`。
- Produces: `AdaptiveAuctionCadence.record_success()`, `record_failure()`, `interval_for(phase)`。
- Produces: `AuctionRuntime.start()`, `stop()`, `snapshot()`, `refresh_once()`。

- [ ] **Step 1: 写单向降级、状态留痕和刷新档位失败测试**

```python
def test_execution_cannot_upgrade_non_triggered_signal():
    decision = evaluate_execution(confirm_open_signal(), healthy_quote(), healthy_prints())
    assert decision.state is AuctionExecutionState.WAIT

def test_cancel_is_terminal():
    runtime.apply(cancel_decision())
    runtime.apply(allow_decision())
    assert runtime.current_state(signal_id) is AuctionExecutionState.CANCEL

def test_three_failures_back_off_one_two_five_ten_seconds():
    cadence = AdaptiveAuctionCadence()
    assert [cadence.record_failure() for _ in range(3)][-1] >= 2
```

- [ ] **Step 2: 运行定向测试并确认失败**

Run: `python -m pytest tests/services/test_auction_execution.py tests/services/test_auction_runtime.py tests/test_config.py -q`

Expected: FAIL。

- [ ] **Step 3: 实现执行闸门**

只对 `triggered` 信号输出 `allow`。急跌、相对参考区间偏离、卖出成交压力持续恶化或新增风险可降为 `wait`/`cancel`；`cancel` 当日不可恢复。每次变化写入来源时间、价格、成交压力、原因和输入 JSON。

- [ ] **Step 4: 实现市场阶段刷新档位**

```python
BASE_INTERVALS = {
    "auction_preview": 2.0,
    "auction_final": 1.0,
    "open_execution": 1.0,
    "early_intraday": 4.0,
    "intraday": 20.0,
    "closed": 300.0,
}
BACKOFF_STEPS = (1.0, 2.0, 5.0, 10.0)
```

连续三次错误开始降频，连续五次成功后逐级恢复。数据时间超过当前间隔两倍时，执行状态降为 `wait` 并标记延迟。

- [ ] **Step 5: 实现单例后台运行时**

运行时用单个后台线程和 `Event.wait(interval)`，后端批量刷新候选；09:25-09:35 才对已触发的小集合读取逐笔成交。外部请求结果先写内存快照，再按状态变化写 SQLite。关闭应用时停止线程并关闭 provider。

- [ ] **Step 6: 配置生产启用并保证测试可注入**

新增 `auction_runtime_enabled`、`auction_strategy_version`、`auction_candidate_limit`。`main.py` lifespan 仅在开关启用时创建运行时；测试通过替换 `app.state.auction_runtime` 使用 fake runtime，不访问网络。

- [ ] **Step 7: 运行执行状态和运行时测试**

Run: `python -m pytest tests/services/test_auction_execution.py tests/services/test_auction_runtime.py tests/test_config.py tests/test_health.py -q`

Expected: PASS，无后台线程泄漏。

- [ ] **Step 8: 提交高频运行时**

```bash
git add novae/backend/src/novae_api/services/auction_execution.py novae/backend/src/novae_api/services/auction_runtime.py novae/backend/src/novae_api/config.py novae/backend/src/novae_api/main.py novae/backend/tests/services/test_auction_execution.py novae/backend/tests/services/test_auction_runtime.py novae/backend/tests/test_config.py
git commit -m "feat(novae): track auction execution in real time"
```

### Task 5: 回填结果并统计整套策略胜率

**Files:**
- Create: `novae/backend/src/novae_api/services/auction_outcome.py`
- Create: `novae/backend/src/novae_api/services/auction_performance.py`
- Test: `novae/backend/tests/services/test_auction_outcome.py`
- Test: `novae/backend/tests/services/test_auction_performance.py`

**Interfaces:**
- Consumes: `AuctionSignalStore`、现有 `AStockHistoryRouter` 和交易日历。
- Produces: `AuctionOutcomeService.backfill(as_of_date) -> int`。
- Produces: `AuctionPerformanceService.summarize(strategy_version) -> AuctionPerformance`。

- [ ] **Step 1: 写未来数据隔离和整体胜率失败测试**

```python
def test_performance_is_strategy_wide_not_per_symbol():
    result = service.summarize("auction-board-v1.0.0")
    assert result.strategy_version == "auction-board-v1.0.0"
    assert not hasattr(result, "symbol")
    assert result.execution_sample_count == 30

def test_win_rate_hidden_before_sample_and_day_thresholds():
    result = service.summarize("auction-board-v1.0.0")
    assert result.execution_sample_count == 29
    assert result.win_rate_1d is None
```

- [ ] **Step 2: 运行测试并确认 service 不存在**

Run: `python -m pytest tests/services/test_auction_outcome.py tests/services/test_auction_performance.py -q`

Expected: FAIL。

- [ ] **Step 3: 实现不可回看的结果回填**

规则参考价为 09:30-09:35 首次 `allow` 后第一笔可验证成交价；基准表现使用开盘价。仅用信号日之后已完成的 T+1/T+3/T+5 K 线回填，记录不可成交和排除原因。

- [ ] **Step 4: 实现策略版本级汇总**

返回策略执行胜率、正式信号基准表现、T+3/T+5 正收益率、平均/中位收益、次日连板率、最大有利/不利波动、累计最大回撤、执行覆盖率、取消后表现、错失机会和交易日等权胜率。按 `strategy_version` 隔离，不返回个股胜率字段。

- [ ] **Step 5: 运行结果和统计测试**

Run: `python -m pytest tests/services/test_auction_outcome.py tests/services/test_auction_performance.py -q`

Expected: PASS。

- [ ] **Step 6: 提交结果统计**

```bash
git add novae/backend/src/novae_api/services/auction_outcome.py novae/backend/src/novae_api/services/auction_performance.py novae/backend/tests/services/test_auction_outcome.py novae/backend/tests/services/test_auction_performance.py
git commit -m "feat(novae): measure auction strategy performance"
```

### Task 6: 暴露竞价 API 与鉴权刷新

**Files:**
- Create: `novae/backend/src/novae_api/api/routes/auction.py`
- Modify: `novae/backend/src/novae_api/main.py`
- Test: `novae/backend/tests/api/test_auction_api.py`

**Interfaces:**
- Consumes: `AuctionRuntime.snapshot()`、`AuctionSignalStore`、`AuctionPerformanceService` 和现有 `is_job_authorized()`。
- Produces: `GET /api/novae/v1/radar/auction`。
- Produces: `GET /api/novae/v1/radar/auction/{code}`。
- Produces: `GET /api/novae/v1/radar/auction/performance?strategy_version=auction-board-v1.0.0`。
- Produces: `POST /api/novae/v1/radar/auction/refresh`。

- [ ] **Step 1: 写缓存读取、详情、统计和鉴权失败测试**

```python
def test_read_auction_returns_cached_snapshot_without_provider_call(client, fake_runtime):
    response = client.get("/api/novae/v1/radar/auction")
    assert response.status_code == 200
    assert response.json()["data"]["strategy_version"] == "auction-board-v1.0.0"
    assert fake_runtime.external_calls == 0

def test_manual_refresh_requires_authorization(client):
    assert client.post("/api/novae/v1/radar/auction/refresh").status_code == 403
```

- [ ] **Step 2: 运行 API 测试并确认路由不存在**

Run: `python -m pytest tests/api/test_auction_api.py -q`

Expected: FAIL with 404。

- [ ] **Step 3: 实现四个端点**

列表端点只读内存/SQLite 快照；详情返回单次正式信号、分项、执行事件、风险和结果；performance 只返回策略级对象；强制刷新通过既有授权后只触发 `refresh_once()`，不能覆盖正式信号。

- [ ] **Step 4: 注册 router 并运行 API 回归**

Run: `python -m pytest tests/api/test_auction_api.py tests/api/test_radar_api.py tests/test_health.py -q`

Expected: PASS。

- [ ] **Step 5: 提交 API**

```bash
git add novae/backend/src/novae_api/api/routes/auction.py novae/backend/src/novae_api/main.py novae/backend/tests/api/test_auction_api.py
git commit -m "feat(novae): expose auction strategy api"
```

### Task 7: 在短线页实现竞价打板响应式体验

**Files:**
- Create: `novae/frontend/src/hooks/useRadarMode.ts`
- Create: `novae/frontend/src/hooks/useRadarMode.test.tsx`
- Create: `novae/frontend/src/pages/AuctionBoard.tsx`
- Create: `novae/frontend/src/pages/AuctionBoard.test.tsx`
- Create: `novae/frontend/src/components/auction/AuctionPerformance.tsx`
- Create: `novae/frontend/src/components/auction/AuctionPerformance.test.tsx`
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/lib/api.test.ts`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Consumes: Task 6 的四个 API 和现有 `RankingTable`、`FilterBar`、`MarketStatusBar`、`StockDrawer`、`WatchButton`。
- Produces: `useRadarMode()`，本地键固定为 `novae.radar.mode.v1`，只允许 `trend | auction`。
- Produces: `AuctionBoardPage` 和策略级 `AuctionPerformance` 面板。

- [ ] **Step 1: 写 Tab 记忆、状态渲染和移动卡片失败测试**

```tsx
it("restores the auction tab from local storage", () => {
  localStorage.setItem("novae.radar.mode.v1", "auction");
  render(<RadarPage loadAuction={loadAuction} />);
  expect(screen.getByRole("tab", { name: "竞价打板" })).toHaveAttribute("aria-selected", "true");
});

it("labels strategy performance without per-stock win rate", async () => {
  render(<AuctionPerformance loadPerformance={loadPerformance} />);
  expect(await screen.findByText("策略执行胜率")).toBeInTheDocument();
  expect(screen.queryByText("个股打板胜率")).not.toBeInTheDocument();
});
```

- [ ] **Step 2: 运行前端测试并确认组件不存在**

Run: `npm test -- --run src/hooks/useRadarMode.test.tsx src/pages/AuctionBoard.test.tsx src/components/auction/AuctionPerformance.test.tsx src/pages/Radar.test.tsx src/lib/api.test.ts`

Expected: FAIL。

- [ ] **Step 3: 增加 TypeScript 合同与请求函数**

新增 `AuctionFormalState`、`AuctionExecutionState`、`AuctionRow`、`AuctionRankingPayload`、`AuctionPerformancePayload`，以及 `getAuctionRanking()`、`getAuctionDetail()`、`getAuctionPerformance()`、`refreshAuction()`；字段与后端 Pydantic 合同逐项一致。

- [ ] **Step 4: 实现模式 Tab 与本地记忆**

Tab 使用 `role="tablist"`、方向键和点击切换；损坏值回退 `trend`。趋势模式继续渲染现有页面主体，竞价模式渲染 `AuctionBoardPage`，两者共用市场状态栏和底部“短线”入口。

- [ ] **Step 5: 实现桌面表格和移动卡片**

桌面列为股票、打板机会分、竞价涨幅/金额、正式信号、执行状态、连板、板块强度、昨日板型、风险状态。移动卡片第一行为序号/名称/代码/收藏，第二行为机会分/竞价涨幅/执行状态，第三行为题材/连板/板型；触控区至少 44×44 px，列表高度复用现有移动榜单视口。

- [ ] **Step 6: 实现策略统计与单次详情**

统计面板只展示策略版本级指标；样本不足时显示信号数、可执行样本数、交易日数和“样本积累中”。点击股票复用现有 `StockDrawer`，新增优先显示的“竞价”内容，不出现个股胜率。

- [ ] **Step 7: 实现 1 秒本地快照轮询与可见性控制**

仅在竞价/开盘执行窗口且页面可见时每秒读取 NOVAE API；其他阶段使用服务端返回的 `recommended_poll_ms`。请求互斥、旧请求可取消，切到后台停止轮询，恢复可见后立即读取一次。

- [ ] **Step 8: 运行前端定向测试和构建**

Run: `npm test -- --run src/hooks/useRadarMode.test.tsx src/pages/AuctionBoard.test.tsx src/components/auction/AuctionPerformance.test.tsx src/pages/Radar.test.tsx src/lib/api.test.ts`

Run: `npm run build`

Expected: PASS。

- [ ] **Step 9: 提交响应式页面**

```bash
git add novae/frontend/src/hooks/useRadarMode.ts novae/frontend/src/hooks/useRadarMode.test.tsx novae/frontend/src/pages/AuctionBoard.tsx novae/frontend/src/pages/AuctionBoard.test.tsx novae/frontend/src/components/auction/AuctionPerformance.tsx novae/frontend/src/components/auction/AuctionPerformance.test.tsx novae/frontend/src/pages/Radar.tsx novae/frontend/src/pages/Radar.test.tsx novae/frontend/src/lib/api.ts novae/frontend/src/lib/api.test.ts novae/frontend/src/styles.css
git commit -m "feat(novae): add auction board workspace"
```

### Task 8: 生产配置、全量回归与部署验收

**Files:**
- Modify: `novae/deploy/novae.env.production.example`
- Modify: `novae/README.md`
- Modify: `NOVAE_PROJECT_CONTEXT.md`
- Test: `novae/backend/tests/performance/test_auction_runtime.py`

**Interfaces:**
- Consumes: Tasks 1-7 的完整功能。
- Produces: 生产环境开关、数据时间可观测性、影子模式验收记录和部署说明。

- [ ] **Step 1: 写刷新稳定性失败测试**

```python
def test_one_hundred_browser_reads_do_not_multiply_external_calls(runtime, client):
    for _ in range(100):
        client.get("/api/novae/v1/radar/auction")
    assert runtime.provider_call_count == 0

def test_runtime_backoff_bounds_provider_calls(fake_clock, failing_provider):
    runtime.run_for(seconds=30)
    assert runtime.provider_call_count <= 12
```

- [ ] **Step 2: 运行性能测试并确认失败**

Run: `python -m pytest tests/performance/test_auction_runtime.py -q`

Expected: FAIL，直到端点只读缓存且熔断生效。

- [ ] **Step 3: 补齐生产配置与运维说明**

在生产示例环境中加入：

```dotenv
NOVAE_AUCTION_RUNTIME_ENABLED=true
NOVAE_AUCTION_STRATEGY_VERSION=auction-board-v1.0.0
NOVAE_AUCTION_CANDIDATE_LIMIT=80
```

README 说明 Level-1 边界、刷新档位、策略胜率口径、数据库备份和运行时健康检查；项目上下文记录新增文件和回滚点。

- [ ] **Step 4: 运行后端全量测试**

Run: `python -m pytest -q`

Expected: PASS，无网络依赖单元测试。

- [ ] **Step 5: 运行前端全量测试与构建**

Run: `npm test -- --run`

Run: `npm run build`

Expected: PASS。

- [ ] **Step 6: 启动静态预览并批量验收关键视口**

使用关闭热更新的 `npm run preview -- --host 127.0.0.1 --port 4174`，优先通过 Codex 内置浏览器做不超过 10 秒的健康检查；验收桌面 1536×864、移动 390×844 和 360×800 的趋势/竞价切换、卡片溢出、策略统计、空态和延迟态。辅助通道超时后只恢复一次，随后改用 Playwright 批量截图。

- [ ] **Step 7: 影子模式与生产部署**

先在服务器运行一个完整交易日，核对 09:25 原始行情、信号冻结、1/2/5/10 秒降级、09:30-09:35 执行事件和正式信号未被回写。通过后同步构建产物与后端代码，重启 `novae-api` 和 Web 服务，执行 `novae/deploy/check-novae-health.sh`。

- [ ] **Step 8: 提交运维与验收资料**

```bash
git add novae/deploy/novae.env.production.example novae/README.md NOVAE_PROJECT_CONTEXT.md novae/backend/tests/performance/test_auction_runtime.py
git commit -m "docs(novae): document auction strategy operations"
```

## Final Verification

- [ ] `git status --short` 仅包含用户原有未提交文件，不包含本功能漏提交文件。
- [ ] `git diff --check HEAD~8..HEAD` 无空白错误。
- [ ] 后端全量 pytest 通过。
- [ ] 前端全量 Vitest 与 TypeScript/Vite 构建通过。
- [ ] 生产 API 健康检查通过，竞价端点只读缓存且返回数据时间。
- [ ] 策略页不展示个股打板胜率，不把 Level-1 字段标为 Level-2。
- [ ] 09:25 正式信号冻结、执行状态独立留痕、策略版本统计隔离均有数据库证据。
