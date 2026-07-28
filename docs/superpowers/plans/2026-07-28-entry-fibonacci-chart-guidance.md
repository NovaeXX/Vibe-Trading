# Entry, Fibonacci, and Kline Guidance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expand actionable entry candidates without weakening hard risk controls, expose Fibonacci support/resistance references, and guarantee that candle bodies and wicks share one horizontal center.

**Architecture:** Keep trade-plan generation in `technical_strategy.py`, live confirmation in `radar_timing.py`, and stable swing analysis in `fibonacci.py`. Extend the existing technical snapshot contract rather than adding a separate endpoint. On the frontend, isolate Fibonacci view-model derivation and custom candle geometry in `klineMath.ts`, then consume both from `StockDrawer.tsx` and `KlineChart.tsx`.

**Tech Stack:** Python 3.12, FastAPI/Pydantic, pytest, React 19, TypeScript, ECharts 6, Vitest.

## Global Constraints

- Use only completed daily bars for Fibonacci swing anchors.
- Keep risk gate `blocked`, bearish trend, RSI overheated, invalid stop structure, risk distance over 8%, and reward/risk below 1.5 as hard blockers.
- `ready` requires timing score at least 65, trend score at least 55, risk gate passed, price inside the entry zone, and two consecutive valid live quotes.
- Do not add a tooltip to the Kline chart.
- Preserve mobile pinch/pan and desktop wheel/drag behavior.
- Do not stage `design-qa.md`, package-manager cache files, local Python dependencies, or untracked workspace artifacts.

---

### Task 1: Expand Entry Candidates

**Files:**
- Modify: `novae/backend/tests/scoring/test_technical_strategy.py`
- Modify: `novae/backend/tests/scoring/test_radar_timing.py`
- Modify: `novae/backend/src/novae_api/scoring/technical_strategy.py`
- Modify: `novae/backend/src/novae_api/scoring/radar_timing.py`
- Modify: `novae/backend/src/novae_api/services/radar_service.py`

**Interfaces:**
- Consumes: `build_atr_trade_plan(technical, bars, quote, risk) -> EntryPlan`
- Produces: trade plans for bullish pullback, near-breakout, and range-stabilization candidates.
- Produces: live `ready` candidate at timing score `>= 65` and trend score `>= 55`.

- [ ] **Step 1: Write failing strategy tests**

Add tests proving:

```python
def test_bullish_strong_rsi_generates_pullback_plan(): ...
def test_price_within_point_35_atr_of_structure_high_generates_breakout_watch(): ...
def test_range_golden_retracement_generates_stabilization_plan(): ...
def test_bearish_or_overheated_setup_remains_blocked_from_entry(): ...
```

- [ ] **Step 2: Verify the tests fail for missing candidate behavior**

Run:

```powershell
$env:PYTHONPATH='.python-deps;src'
python -m pytest tests/scoring/test_technical_strategy.py -q
```

Expected: the three new candidate tests fail while blocker tests pass.

- [ ] **Step 3: Implement candidate classification**

Introduce focused predicates for bullish pullback, near breakout, and range stabilization. Generate valid entry zones before evaluating live confirmation; store unmet soft conditions in `missing_conditions`.

- [ ] **Step 4: Write and verify failing timing-threshold tests**

Add tests asserting:

```python
assert evaluate_intraday_timing(... timing around 66 ...).candidate_state is EntryState.READY
assert evaluate_intraday_timing(... trend_score=54 ...).candidate_state is EntryState.WAIT_CONFIRMATION
```

- [ ] **Step 5: Implement timing thresholds and bump strategy version**

Change the ready thresholds to timing `65` and trend `55`; keep risk and reward/risk hard gates. Bump `SHADOW_STRATEGY_VERSION` so production rebuilds cached rankings.

- [ ] **Step 6: Run focused backend tests**

Run:

```powershell
python -m pytest tests/scoring/test_technical_strategy.py tests/scoring/test_radar_timing.py tests/services/test_radar_live.py tests/services/test_radar_service.py -q
```

Expected: all focused tests pass.

---

### Task 2: Complete Fibonacci Support and Resistance Data

**Files:**
- Modify: `novae/backend/tests/scoring/test_fibonacci.py`
- Modify: `novae/backend/tests/services/test_technical_indicators.py`
- Modify: `novae/backend/src/novae_api/models/radar.py`
- Modify: `novae/backend/src/novae_api/services/technical_indicators.py`
- Modify: `novae/frontend/src/lib/api.ts`

**Interfaces:**
- Consumes: `analyze_fibonacci(bars, trend_state=...) -> FibonacciAssessment | None`
- Produces: `fibonacci_23_6`, `fibonacci_50`, and `fibonacci_78_6` on `TechnicalSnapshot`.

- [ ] **Step 1: Write failing contract tests**

Assert that a known 99-160 swing exposes 23.6%, 38.2%, 50%, 61.8%, and 78.6% levels on both assessment and technical snapshot.

- [ ] **Step 2: Verify missing fields fail**

Run:

```powershell
python -m pytest tests/scoring/test_fibonacci.py tests/services/test_technical_indicators.py -q
```

Expected: failures reference the three absent snapshot fields.

- [ ] **Step 3: Extend the backend and frontend contracts**

Add optional positive numeric fields to Pydantic and TypeScript types, then populate them from `FibonacciAssessment`.

- [ ] **Step 4: Run focused data-contract tests**

Run the same pytest command and frontend type check.

Expected: tests and `tsc --noEmit` pass.

---

### Task 3: Add Fibonacci Guidance and Exact Candle Geometry

**Files:**
- Modify: `novae/frontend/src/components/stock/klineMath.test.ts`
- Modify: `novae/frontend/src/components/stock/klineMath.ts`
- Modify: `novae/frontend/src/components/stock/KlineChart.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.test.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Produces: `buildFibonacciGuidance(technical, currentPrice)` for support/resistance labels.
- Produces: `candleGeometry(categoryCenter, categoryWidth, openY, closeY, lowY, highY)` with one shared `x`.
- `KlineChart` accepts `technical?: TechnicalSnapshot | null`.

- [ ] **Step 1: Write failing frontend math tests**

Add tests proving:

```ts
expect(geometry.wickX).toBe(geometry.bodyX + geometry.bodyWidth / 2);
expect(geometry.bodyWidth % 2).toBe(1);
expect(guidance.primarySupport).toBe(knownLevel);
expect(guidance.nearestResistance).toBe(knownLevel);
```

- [ ] **Step 2: Verify the new tests fail**

Run:

```powershell
node node_modules/vitest/vitest.mjs run src/components/stock/klineMath.test.ts
```

Expected: missing helper exports cause failures.

- [ ] **Step 3: Implement pure geometry and guidance helpers**

Keep coordinate and support/resistance decisions outside React so they remain deterministic and testable.

- [ ] **Step 4: Write failing component tests**

Assert that the drawer renders swing anchors, support, resistance, and a Kline region receiving Fibonacci data; assert source uses a custom candle series and a 38.2%-61.8% mark area.

- [ ] **Step 5: Implement the chart layers**

Register ECharts custom and mark-area components. Draw the wick and body from the same category-center coordinate, add the golden-zone band and 38.2/50/61.8 reference lines, and keep signal annotations in a silent helper series.

- [ ] **Step 6: Implement compact detail values**

Render wave high/low, primary support, strong support, and nearest resistance in the technical strategy section. Use `--` or “待形成” for unavailable values.

- [ ] **Step 7: Run focused frontend tests and type check**

Run:

```powershell
node node_modules/vitest/vitest.mjs run src/components/stock/klineMath.test.ts src/components/stock/StockDrawer.test.tsx
node node_modules/typescript/bin/tsc --noEmit
```

Expected: tests and type check pass.

---

### Task 4: Regression, Review, Commit, and Deploy

**Files:**
- Verify all modified backend, frontend, test, and specification files.

**Interfaces:**
- Produces: deployable backend source and frontend `dist`.

- [ ] **Step 1: Run full backend regression**

```powershell
$env:PYTHONPATH='.python-deps;src'
python -m pytest -q
```

- [ ] **Step 2: Run full frontend regression**

```powershell
node node_modules/vitest/vitest.mjs run
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vite/bin/vite.js build
```

- [ ] **Step 3: Review the complete diff**

Run `git diff --check`, inspect only task files, and run code review against commit `9021201b`.

- [ ] **Step 4: Commit the implementation**

Stage only the reviewed implementation and tests, then commit:

```text
feat(novae): broaden entries and visualize Fibonacci guidance
```

- [ ] **Step 5: Deploy and verify production**

Build a release archive from committed source, upload it over the existing SSH path, switch the NOVAE release symlinks, restart only `novae-api.service`, and verify:

- health endpoint returns 200;
- radar strategy version is current;
- Top 100 includes actionable waiting candidates;
- stock detail returns all Fibonacci levels;
- production frontend serves the new bundle.

- [ ] **Step 6: Record rollback**

Keep the current production release path as the rollback target and report the exact symlink switch and service restart command.
