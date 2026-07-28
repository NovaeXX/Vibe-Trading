# NOVAE Fibonacci Current-Price Guidance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the K-line chart and stock-detail strategy use the same latest price for Fibonacci support/resistance, while reducing the visible strategy metrics to decision-critical information.

**Architecture:** Keep Fibonacci price selection in `klineMath.ts` as a pure function. `StockDrawer` selects the latest quote price and passes it to both the strategy summary and `KlineChart`; the chart only renders current price, nearest support, and nearest resistance. Existing backend data and scoring remain unchanged.

**Tech Stack:** React 19, TypeScript, ECharts 6, Vitest, Testing Library, Vite.

## Global Constraints

- Use live quote price first, row quote second, and latest valid daily close only as chart fallback.
- Fibonacci swing anchors remain based on completed daily bars.
- Support must be strictly below current price; resistance must be strictly above current price.
- Keep daily candles, MA5/10/20/30/60, signal annotations, zoom, and pan behavior.
- Do not change backend scoring, entry-state rules, APIs, or persisted data.
- Preserve existing unrelated workspace changes.

---

### Task 1: Current-Price Fibonacci Selection

**Files:**
- Modify: `novae/frontend/src/components/stock/klineMath.ts`
- Test: `novae/frontend/src/components/stock/klineMath.test.ts`

**Interfaces:**
- Consumes: `TechnicalSnapshot`, `currentPrice`.
- Produces: `buildFibonacciGuidance(technical, currentPrice)` with `primarySupport` strictly below and `nearestResistance` strictly above the current price.

- [ ] **Step 1: Write failing boundary tests**

Add cases proving that a level equal to the current price is excluded, a crossed level switches from resistance to support, prices above the swing high have no resistance, and prices below the swing low have no support.

- [ ] **Step 2: Run the focused test**

Run:

```powershell
node_modules\.bin\vitest.cmd run src/components/stock/klineMath.test.ts
```

Expected: the equality test fails because current code uses `<=` for support.

- [ ] **Step 3: Implement strict support/resistance selection**

Use a small price tolerance based on the current price to avoid floating-point equality being misclassified:

```ts
const tolerance = Math.max(Math.abs(currentPrice) * 1e-8, 1e-8);
const supports = levels.filter((item) => item.value < currentPrice - tolerance);
const resistances = levels.filter((item) => item.value > currentPrice + tolerance);
```

- [ ] **Step 4: Run the focused test**

Expected: all `klineMath` tests pass.

- [ ] **Step 5: Commit**

```bash
git add novae/frontend/src/components/stock/klineMath.ts novae/frontend/src/components/stock/klineMath.test.ts
git commit -m "fix(novae): anchor Fibonacci levels to current price"
```

### Task 2: K-Line Decision Lines

**Files:**
- Modify: `novae/frontend/src/components/stock/KlineChart.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Test: `novae/frontend/src/components/stock/KlineChart.test.tsx`

**Interfaces:**
- Consumes: new optional prop `currentPrice?: number | null`.
- Produces: three mark-line entries at most: current price, nearest support, nearest resistance.

- [ ] **Step 1: Write the failing chart test**

Pass `currentPrice={10.6}` and assert the ECharts option contains labels for current price, nearest support, and nearest resistance, and contains no Fibonacci `markArea`.

- [ ] **Step 2: Run the focused chart test**

Expected: fail because the chart still uses `bars.at(-1)?.close` and renders fixed 38.2%/50%/61.8% lines plus a golden-zone area.

- [ ] **Step 3: Implement the chart prop and decision lines**

Resolve the display price with:

```ts
const resolvedCurrentPrice =
  typeof currentPrice === "number" && Number.isFinite(currentPrice) && currentPrice > 0
    ? currentPrice
    : bars.at(-1)?.close;
```

Build mark lines from the resolved price, `primarySupport`, and `nearestResistance`. Use a muted solid current-price line, green dashed support, and red dashed resistance. Remove the fixed Fibonacci lines and golden-zone mark area.

- [ ] **Step 4: Pass the same quote price from `StockDrawer`**

Set `currentPrice={quote.price}` on `KlineChart`, matching the value already passed to `TechnicalStrategy`.

- [ ] **Step 5: Run focused tests**

Run:

```powershell
node_modules\.bin\vitest.cmd run src/components/stock/KlineChart.test.tsx src/components/stock/StockDrawer.test.tsx
```

Expected: both files pass.

- [ ] **Step 6: Commit**

```bash
git add novae/frontend/src/components/stock/KlineChart.tsx novae/frontend/src/components/stock/KlineChart.test.tsx novae/frontend/src/components/stock/StockDrawer.tsx
git commit -m "feat(novae): show current Fibonacci support and resistance"
```

### Task 3: Compact Strategy Summary

**Files:**
- Modify: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Consumes: existing `TechnicalSnapshot`, `EntryPlan`, and `InfoPopover`.
- Produces: five visible technical fields and three visible trade-plan fields.

- [ ] **Step 1: Write failing detail tests**

Assert that the visible technical section contains trend, merged RSI status/value, Fibonacci position, nearest support, and nearest resistance. Assert that ATR rows, golden zone, swing range, and strong support are absent. Assert that a complete trade plan shows buy, risk, and take-profit ranges but not a visible risk/reward field.

- [ ] **Step 2: Run the focused detail test**

Expected: fail because the old twelve-field technical grid and four-field trade plan remain visible.

- [ ] **Step 3: Implement progressive disclosure**

Render:

```text
趋势 | RSI状态 · 数值 | 斐波那契位置 | 最近支撑 | 最近压力
```

Move ATR values, Fibonacci swing/golden-zone values, and risk/reward ratio into the relevant `InfoPopover`. Keep “待形成” for missing support or resistance.

- [ ] **Step 4: Update layout**

Use a five-column desktop technical grid and responsive two-column mobile layout without relying on fragile `nth-child(3n)` borders. Change the trade-plan grid to three desktop columns and one or two mobile columns according to available width.

- [ ] **Step 5: Run focused tests**

Expected: `StockDrawer.test.tsx` passes, including mobile CSS contract assertions.

- [ ] **Step 6: Commit**

```bash
git add novae/frontend/src/components/stock/StockDrawer.tsx novae/frontend/src/components/stock/StockDrawer.test.tsx novae/frontend/src/styles.css
git commit -m "feat(novae): simplify stock strategy guidance"
```

### Task 4: Full Verification and Production Release

**Files:**
- Verify only; no additional source files unless a verified regression requires a scoped fix.

**Interfaces:**
- Consumes: verified frontend source and production API.
- Produces: committed production build deployed to `https://36.151.146.124/`.

- [ ] **Step 1: Run the complete frontend suite**

Run Vitest, `tsc --noEmit`, `vite build`, and `git diff --check`.

- [ ] **Step 2: Run code review**

Review the branch against `09594f9c`, checking spec compliance, missing edge cases, and unrelated changes.

- [ ] **Step 3: Verify local production build**

Use headless Chrome at desktop and mobile viewports. Open a stock drawer and assert the chart canvas has non-transparent pixels, the three decision-line labels are present, and removed detail fields are absent.

- [ ] **Step 4: Deploy frontend atomically**

Package only `novae/frontend/dist`, upload with `E:\AI\项目\miyao7.pem`, create a new `/opt/novae/releases/<release>/frontend/dist`, and atomically replace `/opt/novae/frontend`. Retain the previous release path.

- [ ] **Step 5: Verify production**

Check Nginx, `/api/novae/v1/health`, desktop and mobile chart rendering, and the compact strategy fields. Record the previous frontend target for rollback.
