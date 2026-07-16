# NOVAE 雷达稳定性与移动端密度实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将实时雷达拆成稳定研究评分与 30 秒盘中时机信号，补充交易价格区间，并完成市场总览、雷达和高倍潜力的移动端密度改版。

**Architecture:** 后端保留 15 分钟基础榜单作为稳定事实层，新增纯函数盘中时机计算和按股票隔离的短期状态器；实时行情覆盖只更新报价、时机分和入场状态。前端扩展现有 API 契约与排名组件，复用 NOVAE 视觉令牌，并将移动 AI 产业链拆成独立分类浏览组件。

**Tech Stack:** Python 3.11、FastAPI、Pydantic、pytest、React 19、TypeScript、Vitest、Testing Library、TanStack Virtual、Lucide、现有 CSS 设计系统。

## Global Constraints

- 所有页面文案使用中文，交易计划只展示与当前决策直接相关的信息。
- 不新增前端或后端依赖，不引入第二套图表、图标、动画或状态管理方案。
- 只使用真实行情；缺失数据必须返回空值和明确状态，不得生成样例或随机价格。
- `综合评分`、`确信度`、维度贡献和默认排名不得被 30 秒实时覆盖修改。
- `盘中时机分`只处理买点时机；风险闸门仍是独立硬约束。
- 移动端触控按钮最小尺寸保持 36px；不能用缩小触控区换取密度。
- 生产发布只替换 NOVAE `backend`、`frontend`、`deploy` 三个软链接，只重启 `novae-api.service`。
- 每项行为修改严格执行 RED-GREEN-REFACTOR；每个稳定阶段单独提交。

---

## File Map

### Backend

- `novae/backend/src/novae_api/models/radar.py`: 扩展雷达与交易计划 API 契约。
- `novae/backend/src/novae_api/scoring/radar.py`: 稳定综合分和买入/止盈/风险价格区间。
- `novae/backend/src/novae_api/scoring/radar_timing.py`: 新建纯函数盘中时机计算。
- `novae/backend/src/novae_api/services/radar_timing_state.py`: 新建连续报价确认与滞回状态器。
- `novae/backend/src/novae_api/services/radar_live.py`: 只覆盖实时字段，不重排基础榜单。
- `novae/backend/src/novae_api/services/radar_service.py`: 升级评分版本并执行核心维度门槛。
- `novae/backend/src/novae_api/api/routes/radar.py`: 在应用状态中复用时机状态器。
- `novae/backend/tests/scoring/test_radar.py`: 综合分与价格区间回归测试。
- `novae/backend/tests/scoring/test_radar_timing.py`: 新建盘中连续评分测试。
- `novae/backend/tests/services/test_radar_timing_state.py`: 新建状态确认、滞回和重置测试。
- `novae/backend/tests/services/test_radar_live.py`: 实时覆盖稳定性测试。
- `novae/backend/tests/services/test_radar_service.py`: 核心维度和评分版本测试。
- `novae/backend/tests/api/test_radar_api.py`: 路由状态器与响应契约测试。

### Frontend

- `novae/frontend/src/lib/api.ts`: 增加 `timing_score` 和止盈区间字段。
- `novae/frontend/src/pages/Radar.tsx`: 新增盘中时机列、排序和移动指标顺序。
- `novae/frontend/src/pages/Radar.test.tsx`: 雷达时机展示与移动卡片回归。
- `novae/frontend/src/components/stock/StockDrawer.tsx`: 增加四项交易计划。
- `novae/frontend/src/components/stock/StockDrawer.test.tsx`: 交易计划完整与缺失状态测试。
- `novae/frontend/src/components/ranking/RankingTable.tsx`: 将移动指标顺序传给移动列表。
- `novae/frontend/src/components/ranking/MobileRankingList.tsx`: 接受页面级移动指标配置。
- `novae/frontend/src/components/ranking/MobileRankingList.test.tsx`: 指标顺序与卡片结构测试。
- `novae/frontend/src/pages/Multibagger.tsx`: 排序并入筛选行，名称和代码同排。
- `novae/frontend/src/pages/Multibagger.test.tsx`: 高倍潜力移动工具栏测试。
- `novae/frontend/src/components/observation/AiIndustryBrowser.tsx`: 新建 AI 分类栏与滚动联动。
- `novae/frontend/src/components/observation/AiIndustryBrowser.test.tsx`: 分类过滤、点击和观察器测试。
- `novae/frontend/src/pages/MarketOverview.tsx`: 接入分类浏览器和下划线市场 Tab。
- `novae/frontend/src/pages/MarketOverview.test.tsx`: 市场 Tab 和 AI 分类入口回归。
- `novae/frontend/src/styles.css`: 统一移动卡片、总览密度、分类栏与交易计划视觉。

### Verification and Handoff

- `design-qa.md`: 记录参考图与实现截图的并排对比和最终结论。
- `NOVAE_PROJECT_CONTEXT.md`: 更新当前分支、提交、验证结果、生产版本，并删除旧的“不要反复判断技术选项”约束。

---

### Task 1: Stable Radar Score and Price Plan Contract

**Files:**
- Modify: `novae/backend/src/novae_api/models/radar.py`
- Modify: `novae/backend/src/novae_api/scoring/radar.py`
- Modify: `novae/backend/src/novae_api/services/radar_service.py`
- Modify: `novae/backend/tests/scoring/test_radar.py`
- Modify: `novae/backend/tests/services/test_radar_service.py`

**Interfaces:**
- Produces: `RadarRow.timing_score: float | None`。
- Produces: `EntryPlan.target_low`, `target_high`, `risk_reward_ratio`。
- Produces: `score_radar(signals)` 使用可用权重归一化与覆盖系数。
- Produces: `SCORE_VERSION = "radar-v2.0.0"`。

- [ ] **Step 1: Write failing stable-score tests**

在 `test_radar.py` 增加：

```python
def test_optional_missing_dimension_is_normalized_with_a_coverage_penalty() -> None:
    result = score_radar(RadarSignals(
        momentum=80,
        sector_strength=80,
        fund_flow=80,
        trend_structure=80,
        historical_performance=None,
        catalyst=80,
        liquidity=80,
    ))

    assert result.score == 76.4
    assert result.missing_dimensions == ["historical_performance"]
```

在 `test_radar_service.py` 增加一个缺少 `trend_structure` 的候选，断言它不会进入最终 `rows`，并且缺失原因仍进入质量元数据。

- [ ] **Step 2: Run the tests and verify RED**

```powershell
& '.\novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/scoring/test_radar.py novae/backend/tests/services/test_radar_service.py -q
```

Expected: `test_optional_missing_dimension...` 因当前分数仍为 `68.0` 失败；核心维度候选仍进入榜单。

- [ ] **Step 3: Implement normalized scoring and core-dimension gate**

在 `score_radar` 中按下列公式实现，不改变七维权重：

```python
available_weight = sum(
    weight for dimension, weight in RADAR_WEIGHTS.items()
    if values[dimension.value] is not None
)
weighted_sum = sum(contributions.values())
normalized = weighted_sum / available_weight * 100 if available_weight else 0
coverage = available_weight / 100
final_score = clamp(normalized * (0.70 + 0.30 * coverage))
```

在 `RadarService.generate` 构建深度候选前要求 `momentum`、`trend_structure`、`liquidity` 非空。将 `SCORE_VERSION` 更新为 `radar-v2.0.0`。

- [ ] **Step 4: Write failing price-plan tests**

增加测试，使用 `entry_low=9.50`、`entry_high=10.35`、`stop_loss=8.50` 的技术数据，断言：

```python
assert plan.target_low is not None
assert plan.target_high is not None
assert plan.target_low > plan.entry_high
assert plan.target_high >= plan.target_low
assert plan.risk_reward_ratio == round(
    (plan.target_low - (plan.entry_low + plan.entry_high) / 2)
    / (((plan.entry_low + plan.entry_high) / 2) - plan.stop_loss),
    2,
)
```

- [ ] **Step 5: Run the price-plan test and verify RED**

Run the same pytest command. Expected: `EntryPlan` 没有目标区字段而失败。

- [ ] **Step 6: Extend models and calculate the target range**

给 `EntryPlan` 增加三个可空字段，给 `RadarRow` 增加 `timing_score: float | None = None`。在 `build_entry_plan` 中按设计规格计算 `entry_mid`、`R`、`target_low`、`target_high` 和 `risk_reward_ratio`；无有效 `R` 时目标区保持空值且状态不得为 `READY`。

- [ ] **Step 7: Run focused and full backend model tests**

```powershell
& '.\novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/scoring/test_radar.py novae/backend/tests/services/test_radar_service.py novae/backend/tests/models -q
```

Expected: PASS。

- [ ] **Step 8: Stage only Task 1 files and commit**

拟提交文件必须只包含本任务列出的五个文件。Commit message:

```text
feat: add stable radar score and trade ranges
```

---

### Task 2: Continuous Intraday Timing Score

**Files:**
- Create: `novae/backend/src/novae_api/scoring/radar_timing.py`
- Create: `novae/backend/tests/scoring/test_radar_timing.py`

**Interfaces:**
- Produces: `TimingEvaluation(timing_score, candidate_state, rationale)`。
- Produces: `evaluate_intraday_timing(plan, technical, quote, risk_gate) -> TimingEvaluation`。
- Consumes: `EntryPlan`, `TechnicalSnapshot`, `Quote`, `RiskGate`。

- [ ] **Step 1: Write failing continuous-score tests**

测试必须覆盖：

```python
def test_volume_ratio_near_old_threshold_changes_smoothly() -> None:
    low = evaluate_intraday_timing(plan(), technical(), quote(volume_ratio=1.19), RiskGate.PASSED)
    high = evaluate_intraday_timing(plan(), technical(), quote(volume_ratio=1.21), RiskGate.PASSED)
    assert 0 < high.timing_score - low.timing_score < 2

def test_price_above_entry_zone_decays_faster_than_price_below() -> None:
    below = evaluate_intraday_timing(plan(), technical(), quote(price=9.3), RiskGate.PASSED)
    above = evaluate_intraday_timing(plan(), technical(), quote(price=10.7), RiskGate.PASSED)
    assert above.timing_score < below.timing_score

def test_limit_up_and_blocked_risk_are_immediate_states() -> None:
    assert evaluate_intraday_timing(plan(), technical(), limit_quote(), RiskGate.PASSED).candidate_state is EntryState.DO_NOT_CHASE
    assert evaluate_intraday_timing(plan(), technical(), quote(), RiskGate.BLOCKED).candidate_state is EntryState.BLOCKED
```

另测 `timing_score >= 70`、价格在区间、收益风险比 `>=1.5`、趋势 `>=60`、风险通过时返回 `READY` 候选；缺失报价或目标区时返回 `INSUFFICIENT_DATA`。

- [ ] **Step 2: Run the new test file and verify RED**

```powershell
& '.\novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/scoring/test_radar_timing.py -q
```

Expected: import 失败，因为 `radar_timing.py` 尚不存在。

- [ ] **Step 3: Implement pure timing functions**

实现四个限制在 `0-100` 的连续子分：

```python
timing_score = round(clamp(
    price_location * 0.40
    + volume_confirmation * 0.25
    + intraday_structure * 0.20
    + live_liquidity * 0.15
), 2)
```

价格高于观察区时按 ATR 加速衰减；量比使用线性插值和上限，不保留 `1.2` 的加分跳点；换手率极高只连续扣分。风险与涨停只决定候选状态，不伪装成时机子分。

- [ ] **Step 4: Run timing and radar scoring tests**

```powershell
& '.\novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/scoring/test_radar_timing.py novae/backend/tests/scoring/test_radar.py -q
```

Expected: PASS。

- [ ] **Step 5: Commit the pure timing module**

Stage only the two Task 2 files. Commit message:

```text
feat: add continuous intraday timing score
```

---

### Task 3: Quote Confirmation State and Stable Live Overlay

**Files:**
- Create: `novae/backend/src/novae_api/services/radar_timing_state.py`
- Create: `novae/backend/tests/services/test_radar_timing_state.py`
- Modify: `novae/backend/src/novae_api/services/radar_live.py`
- Modify: `novae/backend/src/novae_api/api/routes/radar.py`
- Modify: `novae/backend/tests/services/test_radar_live.py`
- Modify: `novae/backend/tests/api/test_radar_api.py`

**Interfaces:**
- Produces: `RadarTimingStabilizer.update(symbol, trade_date, quote_timestamp, plan_fingerprint, evaluation) -> EntryState`。
- Produces: `apply_live_quotes(ranking, batch, stabilizer) -> RadarRanking`。
- Consumes: Task 2 `TimingEvaluation`。

- [ ] **Step 1: Write failing state-machine tests**

在新测试文件覆盖以下真实行为：

```python
def test_ready_requires_two_distinct_quote_timestamps() -> None:
    store = RadarTimingStabilizer()
    first = store.update("600001.SH", TRADE_DATE, T1, FINGERPRINT, ready())
    duplicate = store.update("600001.SH", TRADE_DATE, T1, FINGERPRINT, ready())
    second = store.update("600001.SH", TRADE_DATE, T2, FINGERPRINT, ready())
    assert first is EntryState.WAIT_CONFIRMATION
    assert duplicate is EntryState.WAIT_CONFIRMATION
    assert second is EntryState.READY

def test_ready_requires_two_failures_to_exit_but_safety_exits_immediately() -> None:
    store = ready_store()
    assert store.update(KEY, DATE, T3, FP, wait()) is EntryState.READY
    assert store.update(KEY, DATE, T4, FP, wait()) is EntryState.WAIT_CONFIRMATION
    assert store.update(KEY, DATE, T5, FP, blocked()) is EntryState.BLOCKED
```

另测交易日、买入区指纹变化和 30 分钟过期会重置连续次数。

- [ ] **Step 2: Run the state tests and verify RED**

```powershell
& '.\novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_radar_timing_state.py -q
```

Expected: import 失败，因为状态器尚不存在。

- [ ] **Step 3: Implement the isolated in-memory stabilizer**

使用受锁保护的字典保存每只股票的 `last_timestamp`、`positive_streak`、`negative_streak`、`stable_state`、`trade_date`、`plan_fingerprint` 和 `last_seen_at`。同一时间戳直接返回现有稳定状态；安全状态立即覆盖；普通 READY 和退出各需要两条新报价。

- [ ] **Step 4: Replace live-overlay behavior with failing regression tests**

将 `test_radar_live.py` 的旧“实时分数重排”断言改为：

```python
result = apply_live_quotes(ranking, batch, RadarTimingStabilizer())
row = result.rows[0]
assert row.quote.price == 10
assert row.score == 50
assert row.confidence == 50
assert row.dimension_scores == ranking.rows[0].dimension_scores
assert [item.code for item in result.rows] == [item.code for item in ranking.rows]
assert [item.rank for item in result.rows] == [item.rank for item in ranking.rows]
assert row.timing_score is not None
```

测试实时行情缺失时 `timing_score is None`、状态为 `INSUFFICIENT_DATA`，但基础分和排名不变。

- [ ] **Step 5: Run live tests and verify RED**

```powershell
& '.\novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_radar_live.py -q
```

Expected: 当前实现仍重算分数和排名，测试失败。

- [ ] **Step 6: Implement stable live overlay**

`apply_live_quotes` 只更新：

```python
{
    "quote": quote,
    "timing_score": evaluation.timing_score,
    "entry_plan": row.entry_plan.model_copy(update={
        "state": stable_state,
        "trigger": evaluation.trigger,
        "rationale": evaluation.rationale,
    }),
}
```

删除实时覆盖中的 `score_radar`、`confidence_score`、维度贡献重算和 `rows.sort`。质量元数据新增 `intraday_timing`，不得把基础 `momentum`、`liquidity` 来源改写成实时来源。

- [ ] **Step 7: Wire one stabilizer per FastAPI app**

在路由增加：

```python
def get_radar_timing_stabilizer(request: Request) -> RadarTimingStabilizer:
    service = getattr(request.app.state, "radar_timing_stabilizer", None)
    if service is None:
        service = RadarTimingStabilizer()
        request.app.state.radar_timing_stabilizer = service
    return service
```

`read_radar` 调用同一实例。API 测试清理 `app.state.radar_timing_stabilizer`，避免测试间泄漏，并断言连续两次不同时间戳请求才返回 `ready`。

- [ ] **Step 8: Run backend radar tests**

```powershell
& '.\novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/scoring novae/backend/tests/services/test_radar_live.py novae/backend/tests/services/test_radar_timing_state.py novae/backend/tests/api/test_radar_api.py -q
```

Expected: PASS。

- [ ] **Step 9: Commit stateful live overlay**

Stage only Task 3 files. Commit message:

```text
feat: stabilize intraday radar signals
```

---

### Task 4: Radar Timing and Trade Plan UI

**Files:**
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Consumes: `RadarRow.timing_score` and the three new `EntryPlan` fields.
- Produces: desktop `盘中时机` sortable column and detail `entry-plan-grid`。

- [ ] **Step 1: Extend test fixtures and write failing UI assertions**

给 Radar 测试行增加：

```typescript
timing_score: 78.4,
entry_plan: {
  state: "ready",
  entry_low: 9.8,
  entry_high: 10.1,
  target_low: 10.8,
  target_high: 11.4,
  stop_loss: 9.5,
  risk_reward_ratio: 1.72,
  trigger: "连续两次量价确认",
  rationale: "当前价位于观察区。",
},
```

断言桌面列有“盘中时机”与 `78.4`。StockDrawer 测试断言“参考买入区 9.80–10.10”“分批止盈区 10.80–11.40”“风险线 9.50”“收益风险比 1.72”。另用全空价格计划断言只显示明确缺失状态。

- [ ] **Step 2: Run focused frontend tests and verify RED**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/pages/Radar.test.tsx src/components/stock/StockDrawer.test.tsx
```

Expected: TypeScript fixture和页面查询因新字段/新文案缺失而失败。

- [ ] **Step 3: Extend API types and render decision-useful fields**

在 `api.ts` 增加可空字段。Radar 桌面列将 `timing_score` 显示为一位小数，空值显示“待更新”，排序空值保持末尾。StockDrawer 在日 K 下方增加四格计划，不改变现有四个详情 Tab；目标区缺失时显示 `交易区间暂不完整`，不输出 `--–--`。

- [ ] **Step 4: Add focused styles**

新增 `.entry-plan-grid` 和 `.entry-plan-missing`，复用 `--surface`、`--border`、`--accent`、`--warning`；桌面四列、移动两列，卡片圆角不超过 6px。

- [ ] **Step 5: Run focused tests and build**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/pages/Radar.test.tsx src/components/stock/StockDrawer.test.tsx
& 'E:\AI\node.js\npm.cmd' run build
```

Expected: PASS。

- [ ] **Step 6: Commit radar presentation**

Stage only Task 4 files. Commit message:

```text
feat: present radar timing and trade plan
```

---

### Task 5: Shared Mobile Ranking Density and High-Potential Sort

**Files:**
- Modify: `novae/frontend/src/components/ranking/RankingTable.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.test.tsx`
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`
- Modify: `novae/frontend/src/pages/Multibagger.tsx`
- Modify: `novae/frontend/src/pages/Multibagger.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Produces: `mobileColumnIds?: string[]` on `RankingTable` and `MobileRankingList`。
- Consumes: existing `FilterBar.mobileSort` and `hideMobileSortControls`。

- [ ] **Step 1: Write failing mobile-column-order test**

在 `MobileRankingList.test.tsx` 传入：

```tsx
mobileColumnIds={["price", "score", "confidence"]}
```

断言三个 `<dt>` 按该顺序出现，并且未配置的其他列不进入六项移动指标。

- [ ] **Step 2: Write failing Multibagger toolbar test**

复用 Radar 测试中的移动 `matchMedia`，断言高倍潜力的搜索、筛选、排序按钮位于同一个 `榜单筛选` 容器，且 `.mobile-ranking-controls` 不存在；股票身份同一行包含“成长公司SH · 600001”。

- [ ] **Step 3: Run tests and verify RED**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/components/ranking/MobileRankingList.test.tsx src/pages/Radar.test.tsx src/pages/Multibagger.test.tsx
```

Expected: 新 prop 不存在，高倍潜力仍有独立排序行且代码位于第二行。

- [ ] **Step 4: Add page-specific mobile metric ordering**

Radar 传入：

```typescript
["price", "score", "timing", "risk", "entry", "sector"]
```

Multibagger 传入：

```typescript
["price", "score", "confidence", "stage", "risk", "growth"]
```

若页面未传入，保留现有回退选择算法。

- [ ] **Step 5: Merge Multibagger sorting into FilterBar**

与 Radar 相同传入 `mobileSort`，并给 `RankingTable` 设置 `hideMobileSortControls`。股票单元格改用 `.stock-name-line.has-inline-code`，名称、代码、关注按钮形成稳定三段结构。

- [ ] **Step 6: Correct card alignment and density**

在移动媒体查询中执行：

- `.mobile-rank .rank-cell { grid-template-columns: 1fr; }`，序号和变化上下排列。
- 卡片头部列宽 `28px minmax(0, 1fr)`，关注按钮固定 36px。
- 指标标签/值间距 2-3px，三列行距 7px。
- 卡片内边距 9-10px，目标实际高度 132-140px。
- 名称截断、代码不换行、关注按钮不得越界。

- [ ] **Step 7: Run focused tests and build**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/components/ranking/MobileRankingList.test.tsx src/pages/Radar.test.tsx src/pages/Multibagger.test.tsx
& 'E:\AI\node.js\npm.cmd' run build
```

Expected: PASS。

- [ ] **Step 8: Commit shared mobile ranking changes**

Stage only Task 5 files. Commit message:

```text
feat: unify compact mobile ranking cards
```

---

### Task 6: Compact Market Overview and AI Category Rail

**Files:**
- Create: `novae/frontend/src/components/observation/AiIndustryBrowser.tsx`
- Create: `novae/frontend/src/components/observation/AiIndustryBrowser.test.tsx`
- Modify: `novae/frontend/src/pages/MarketOverview.tsx`
- Modify: `novae/frontend/src/pages/MarketOverview.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Consumes: filtered `AiIndustryCategory[]` and existing `IndustryIndexSummary` selection callback.
- Produces: accessible category navigation with `aria-current` and scroll synchronization.

- [ ] **Step 1: Write failing AI browser component tests**

测试两类分类，其中一类无产业数据。断言：

```typescript
expect(screen.getByRole("navigation", { name: "AI 产业链分类" })).toBeInTheDocument();
expect(screen.getByRole("button", { name: "高速互联" })).toHaveAttribute("aria-current", "true");
expect(screen.queryByRole("button", { name: "空分类" })).not.toBeInTheDocument();
```

点击“存储系统”后断言对应区块调用 `scrollIntoView({ block: "start", behavior: "smooth" })`。模拟 `IntersectionObserver` 回调后断言活动分类更新。

- [ ] **Step 2: Run component test and verify RED**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/components/observation/AiIndustryBrowser.test.tsx
```

Expected: import 失败，因为组件尚不存在。

- [ ] **Step 3: Implement AI category navigation**

组件使用语义化 `<nav>` 和 `<section>`；左侧按钮只渲染有产业指数的分类。IntersectionObserver 可用时监听右侧分类标题，不可用时点击切换仍工作。桌面 DOM 仍可复用同一数据，但 CSS 在 `min-width: 768px` 隐藏分类栏并恢复现有分块结构。

- [ ] **Step 4: Write failing MarketOverview integration tests**

在 `MarketOverview.test.tsx` 断言：

- AI Tab 内出现 `AI 产业链分类`。
- 市场 Tab 容器带 `observation-market-tabs is-underlined`。
- 切换 A 股后分类和成分继续使用独立市场结果。
- 点击产业指数仍能打开现有详情面板。

- [ ] **Step 5: Run integration tests and verify RED**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/pages/MarketOverview.test.tsx src/components/observation/AiIndustryBrowser.test.tsx
```

Expected: 分类导航和下划线 class 缺失。

- [ ] **Step 6: Integrate the browser and compact responsive CSS**

移动端使用：

```css
.ai-industry-browser {
  display: grid;
  grid-template-columns: 84px minmax(0, 1fr);
  gap: 8px;
}
```

左栏 sticky，右栏两列卡片。市场 Tab 改为底边线选中态，不再使用第二层卡片容器。宏观/产业卡片最小高度 72-76px，标题 13px，主值 17-18px，涨跌 13px；区块标题 16px。保持 `12px` 页面边距、36px 以上可点击区域和现有深绿/荧光绿令牌。

- [ ] **Step 7: Run focused tests and build**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/pages/MarketOverview.test.tsx src/components/observation/AiIndustryBrowser.test.tsx
& 'E:\AI\node.js\npm.cmd' run build
```

Expected: PASS。

- [ ] **Step 8: Commit MarketOverview mobile redesign**

Stage only Task 6 files. Commit message:

```text
feat: add compact ai industry navigation
```

---

### Task 7: Full Verification, Visual QA, Context Update, and Deployment

**Files:**
- Create: `design-qa.md`
- Modify: `NOVAE_PROJECT_CONTEXT.md`
- Modify only regression files required by failures discovered in this task; every fix starts with a failing regression test.

**Interfaces:**
- Produces: fully verified release deployed to `https://36.151.146.124/`。

- [ ] **Step 1: Run complete backend verification**

```powershell
Set-Location 'E:\AI\项目\berkshire'
& '.\novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests -q
```

Expected: all tests PASS，且无 collection error。

- [ ] **Step 2: Run complete frontend verification**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run
& 'E:\AI\node.js\npm.cmd' run build
```

Expected: all tests PASS，TypeScript 无错误，`dist` 生产构建成功。

- [ ] **Step 3: Start local production-like preview without the Codex in-app browser**

使用外部 Chrome 作为本轮已允许的回退浏览器；不要再次打开 Codex 内置浏览器。启动后端和前端预览，分别使用空闲端口，并确认控制台没有运行时错误。

- [ ] **Step 4: Capture responsive evidence**

在同一真实数据状态下捕获：

- `390x844`: 市场总览全球市场、AI 产业链、实时雷达、高倍潜力、个股交易计划。
- `768x1024`: 市场总览和雷达。
- `1440x900`: 市场总览、雷达桌面表格和个股详情。

验证交互：市场 Tab、AI 左栏分类、产业详情、关注按钮、雷达筛选/排序、入场状态筛选、高倍潜力排序、个股四个详情 Tab。

- [ ] **Step 5: Perform mandatory side-by-side Product Design QA**

将用户参考图 `F:\wechatjilu\WeChat Files\wxid_t1ztzh6efti122\FileStorage\Temp\14421d1c72ac37248435f0fced80d21.jpg` 与 `390x844` 实现截图放入同一个比较画面；另将三张改版前 NOVAE 截图与对应改版后截图分别组合比较。按 Product Design `design-qa` rubric 检查字体、间距、颜色、图标、文案、触控、溢出和响应式。

若发现 P0/P1/P2：先写回归测试，修复，重新捕获同尺寸截图，再比较。最终将证据、迭代历史和 `final result: passed` 写入根目录 `design-qa.md`；若外部 Chrome 无法捕获，写 `final result: blocked` 并停止部署。

- [ ] **Step 6: Update durable project context**

更新 `NOVAE_PROJECT_CONTEXT.md`：

- 当前分支和本轮提交。
- 雷达 V2 的稳定分/时机分/状态确认事实。
- 市场总览 AI 分类栏和移动卡片事实。
- 最新完整测试数量、构建结果和设计 QA 路径。
- 删除“选择最优方案并直接执行，不要反复让我判断技术选项”这一旧约束。
- 暂留内置浏览器闪退为后续独立问题。

- [ ] **Step 7: Commit verification artifacts**

提交前列出精确文件；不得混入临时截图、构建缓存或密钥。Commit message:

```text
docs: record novae radar mobile verification
```

- [ ] **Step 8: Package the verified release**

```powershell
Set-Location 'E:\AI\项目\berkshire'
$release = & 'E:\AI\git\Git\cmd\git.exe' rev-parse --short=12 HEAD
$archive = Join-Path $env:TEMP "novae-$release.tgz"
tar.exe -czf $archive -C 'E:\AI\项目\berkshire\novae' backend/src backend/pyproject.toml frontend/dist deploy
scp -i 'E:\AI\项目\miyao7.pem' $archive "root@36.151.146.124:/tmp/novae-$release.tgz"
```

Before changing symlinks, record:

```powershell
$previousBackend = ssh -i 'E:\AI\项目\miyao7.pem' root@36.151.146.124 "readlink -f /opt/novae/backend"
$previousFrontend = ssh -i 'E:\AI\项目\miyao7.pem' root@36.151.146.124 "readlink -f /opt/novae/frontend"
$previousDeploy = ssh -i 'E:\AI\项目\miyao7.pem' root@36.151.146.124 "readlink -f /opt/novae/deploy"
```

- [ ] **Step 9: Deploy atomically and restart only NOVAE API**

```powershell
$deployScript = @'
set -euo pipefail
release="$1"
archive="/tmp/novae-${release}.tgz"
target="/opt/novae/releases/${release}"
test ! -e "$target"
mkdir -p "$target"
tar -xzf "$archive" -C "$target"
/opt/novae/venv/bin/python -m pip install --no-deps --upgrade "$target/backend"
ln -s "$target/backend" /opt/novae/.backend-next
ln -s "$target/frontend/dist" /opt/novae/.frontend-next
ln -s "$target/deploy" /opt/novae/.deploy-next
mv -Tf /opt/novae/.backend-next /opt/novae/backend
mv -Tf /opt/novae/.frontend-next /opt/novae/frontend
mv -Tf /opt/novae/.deploy-next /opt/novae/deploy
systemctl restart novae-api.service
bash /opt/novae/deploy/check-novae-health.sh http://127.0.0.1:8770/api/novae/v1/health http://127.0.0.1/
'@
$deployScript | ssh -i 'E:\AI\项目\miyao7.pem' root@36.151.146.124 "bash -s -- '$release'"
```

不要修改或重启 Novae News、代理、Nginx、证书、Codex token 同步或授权服务。

- [ ] **Step 10: Public smoke test and rollback readiness**

检查 `/`、`/api/novae/v1/global-observation`、`/api/novae/v1/radar` 和一个 `/stocks/{code}/kline?interval=1d&limit=260` 请求。确认 HTTP 200、真实非空数据、`score_version=radar-v2.0.0`、`timing_score` 可空但不伪造、综合评分不会因连续两次读取而改变。

若健康检查或公开冒烟失败，执行：

```powershell
$rollbackScript = @'
set -euo pipefail
previous_backend="$1"
previous_frontend="$2"
previous_deploy="$3"
ln -s "$previous_backend" /opt/novae/.backend-rollback
ln -s "$previous_frontend" /opt/novae/.frontend-rollback
ln -s "$previous_deploy" /opt/novae/.deploy-rollback
mv -Tf /opt/novae/.backend-rollback /opt/novae/backend
mv -Tf /opt/novae/.frontend-rollback /opt/novae/frontend
mv -Tf /opt/novae/.deploy-rollback /opt/novae/deploy
/opt/novae/venv/bin/python -m pip install --no-deps --upgrade "$previous_backend"
systemctl restart novae-api.service
'@
$rollbackScript | ssh -i 'E:\AI\项目\miyao7.pem' root@36.151.146.124 "bash -s -- '$previousBackend' '$previousFrontend' '$previousDeploy'"
```

回滚后重新运行 NOVAE 健康检查并保留失败证据。
