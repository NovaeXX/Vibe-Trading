# NOVAE Global Market, Radar, and Daily K-line Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Correct global-market semantics, make the first observation load non-blocking, compact the mobile radar, and replace minute charts with a mature daily K-line experience.

**Architecture:** Keep the existing FastAPI/React boundaries. Add a composite Sina + FRED macro provider, retain official-index-first industry calculation with an explicitly labelled constituent-basket fallback, and add stale-while-revalidate at the global observation service boundary. Reuse the installed ECharts and Lucide packages; add no frontend dependency.

**Tech Stack:** Python 3.11, FastAPI, Pydantic, pytest, React 19, TypeScript, Vitest, Testing Library, Apache ECharts 6, Lucide React.

## Global Constraints

- Keep the current NOVAE dark-green workspace and compact-card design.
- `全部` counts both SK Hynix `000660` and `SKHY`; no issuer de-duplication.
- Official market index cards say `板块指数`; constituent fallbacks say `龙头综合`.
- DXY, Brent, gold, silver, and U.S. Treasury yields do not appear in A/KR/JP tabs; VIX appears in ALL and US.
- Do not add another charting or animation dependency.
- Every production behavior starts with a failing automated test.
- Existing user changes must not be reverted.

---

### Task 1: Global Macro Semantics and Industry Constituents

**Files:**
- Modify: `novae/backend/src/novae_api/providers/global_market/macro.py`
- Modify: `novae/backend/src/novae_api/services/global_observation.py`
- Modify: `novae/backend/src/novae_api/api/routes/global_observation.py`
- Modify: `novae/backend/src/novae_api/data/industry_catalog.v1.json`
- Modify: `novae/backend/tests/providers/test_global_macro.py`
- Modify: `novae/backend/tests/services/test_industry_catalog.py`

**Interfaces:**
- Produces: `SinaMacroProvider.snapshot(factor_ids) -> dict[str, ObservationValue]`.
- Produces: `CompositeMacroProvider.snapshot(factor_ids) -> dict[str, ObservationValue]`.
- Produces factor IDs `dollar-index`, `gold`, and `silver`; removes `broad-dollar` from the default snapshot.

- [ ] **Step 1: Write failing provider tests**

Add tests using `httpx.MockTransport` which return:

```python
body = (
    'var hq_str_DINIW="02:12:44,100.40,100.41,100.92,0,100.94,101.02,100.39,100.40,美元指数,2026-07-16";\n'
    'var hq_str_hf_XAU="4066.54,,4066.54,4066.89,4073.96,4017.33,02:13:00,4052.64,4052.44,0,0,0,2026-07-16,伦敦金";\n'
    'var hq_str_hf_XAG="57.96,,57.96,58.02,59.04,56.59,02:13:00,58.67,58.68,0,0,0,2026-07-16,伦敦银";'
)
result = SinaMacroProvider(client=client, now=clock).snapshot(
    ("dollar-index", "gold", "silver"),
)
assert result["dollar-index"].name == "美元指数"
assert result["gold"].value == 4066.54
assert result["silver"].value == 57.96
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
E:\AI\python\python.exe -m pytest novae/backend/tests/providers/test_global_macro.py -q
```

Expected: import or assertion failure because `SinaMacroProvider` and the new factors do not exist.

- [ ] **Step 3: Implement Sina and composite providers**

Add exact factor routing:

```python
SINA_MACRO_FACTORS = {
    "dollar-index": SinaMacroFactor("dollar-index", "美元指数", "DINIW", "点", "forex"),
    "gold": SinaMacroFactor("gold", "黄金", "hf_XAU", "美元/盎司", "metal"),
    "silver": SinaMacroFactor("silver", "白银", "hf_XAG", "美元/盎司", "metal"),
}

class CompositeMacroProvider:
    def snapshot(self, factor_ids: Sequence[str]) -> dict[str, ObservationValue]:
        fred_ids = tuple(item for item in factor_ids if item in MACRO_FACTORS)
        sina_ids = tuple(item for item in factor_ids if item in SINA_MACRO_FACTORS)
        return {
            **self._fred.snapshot(fred_ids),
            **self._sina.snapshot(sina_ids),
        }
```

For DINIW use field 8 as current price and field 3 as previous close. For `hf_XAU`/`hf_XAG` use field 0 as current and field 7 as previous settlement. Parse date/time in `Asia/Shanghai` and calculate percentage change locally.

- [ ] **Step 4: Add catalog regression tests and verify RED**

```python
assert (MarketCode.US, "SPCX") in {
    (item.instrument.market, item.instrument.symbol)
    for item in industries["commercial-space"].constituents
}
assert (MarketCode.US, "SKHY") in {
    (item.instrument.market, item.instrument.symbol)
    for item in industries["hbm"].constituents
}
assert (MarketCode.KR, "000660") in {
    (item.instrument.market, item.instrument.symbol)
    for item in industries["hbm"].constituents
}
```

Run the catalog test and confirm it fails because `SPCX` and `SKHY` are absent.

- [ ] **Step 5: Add `SPCX` and `SKHY`, update default factors, and verify GREEN**

Add `SPCX` as core to `commercial-space` and `satellite`. Add `SKHY` as core to `dram`, `nand`, `hbm`, `storage`, and `semiconductor`, without removing `000660`. Replace `broad-dollar` in `DEFAULT_MACRO_FACTOR_IDS` with `dollar-index`, `gold`, and `silver`. Construct `CompositeMacroProvider` in the route.

Run:

```powershell
E:\AI\python\python.exe -m pytest novae/backend/tests/providers/test_global_macro.py novae/backend/tests/services/test_industry_catalog.py -q
```

Expected: all selected tests pass.

- [ ] **Step 6: Commit**

Commit message: `feat: correct global macro factors and industry leaders`.

---

### Task 2: Stale-While-Revalidate Observation Snapshot

**Files:**
- Modify: `novae/backend/src/novae_api/services/global_observation.py`
- Modify: `novae/backend/tests/services/test_global_observation.py`

**Interfaces:**
- Produces: `GlobalObservationService.get_snapshot(force_refresh=False)` returns the latest snapshot without waiting for an in-progress background refresh.
- Produces: private `_schedule_background_refresh()` with one daemon thread maximum.

- [ ] **Step 1: Write failing stale-first and mutual-exclusion tests**

Use a persisted snapshot, advance the mutable clock beyond TTL, create a new service whose providers block on an event, and assert:

```python
started = monotonic()
snapshot = restarted.get_snapshot()
elapsed = monotonic() - started
assert elapsed < 0.5
assert snapshot.global_industries[0].value is not None
assert restarted_macro.started.wait(timeout=1)

restarted.get_snapshot()
assert restarted_macro.max_concurrent_calls == 1
```

Add a separate assertion that `force_refresh=True` performs a synchronous provider call.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
E:\AI\python\python.exe -m pytest novae/backend/tests/services/test_global_observation.py -q
```

Expected: stale restart request blocks on the fake provider or performs more than one refresh.

- [ ] **Step 3: Implement snapshot cache and background refresh**

Add state:

```python
self._latest_snapshot: GlobalObservationSnapshot | None = None
self._background_refreshing = False
self._background_lock = Lock()
self._next_background_refresh_at: datetime | None = None
```

Normal requests return `_latest_snapshot` immediately. If absent, `_build_snapshot(..., allow_expired_cache=True)` returns persisted values and then schedules one background force refresh. If the in-memory snapshot is older than the shortest quote TTL, schedule another background refresh. Manual force refresh keeps the current synchronous contract.

When `_load_section` serves expired persisted values, copy their stamp to `stale` and append warning code `stale_cache_served`; do not call the loader in that request.

- [ ] **Step 4: Verify GREEN and regression**

Run:

```powershell
E:\AI\python\python.exe -m pytest novae/backend/tests/services/test_global_observation.py novae/backend/tests/api/test_global_observation_api.py -q
```

Expected: all selected tests pass with no hanging worker threads.

- [ ] **Step 5: Commit**

Commit message: `perf: serve global observation snapshots before refresh`.

---

### Task 3: Market Filtering, Method Labels, and Coverage Disclosure

**Files:**
- Modify: `novae/frontend/src/lib/observationMarket.ts`
- Modify: `novae/frontend/src/lib/observationMarket.test.ts`
- Modify: `novae/frontend/src/pages/MarketOverview.tsx`
- Modify: `novae/frontend/src/pages/MarketOverview.test.tsx`
- Modify: `novae/frontend/src/components/observation/IndustryDetailPanel.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Produces: `filterObservationsForMarket(values, market)` with explicit ALL-only global factor IDs and US-only VIX behavior.
- Produces: visible card method labels `板块指数` and `龙头综合`.

- [ ] **Step 1: Write failing market-classification tests**

```typescript
expect(filterObservationsForMarket(values, "A").map(({ id }) => id)).toEqual(["shanghai"]);
expect(filterObservationsForMarket(values, "US").map(({ id }) => id)).toEqual(["vix", "sp500"]);
expect(filterObservationsForMarket(values, "ALL").map(({ id }) => id)).toContain("gold");
```

Include `brent`, `dollar-index`, `gold`, `silver`, `treasury-10y`, `vix`, `shanghai`, and `sp500` in the fixture.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
E:\AI\node.js\npm.cmd --prefix novae/frontend test -- src/lib/observationMarket.test.ts --run
```

Expected: A/KR/JP still retain global factors.

- [ ] **Step 3: Implement explicit market filtering**

```typescript
const ALL_ONLY_FACTORS = new Set([
  "brent", "dollar-index", "gold", "silver", "treasury-2y", "treasury-10y",
]);

if (market === "ALL") return values;
return values.filter((value) => {
  if (ALL_ONLY_FACTORS.has(value.id)) return false;
  if (value.id === "vix") return market === "US";
  return value.market === market;
});
```

- [ ] **Step 4: Write failing rendering tests**

Assert a basket card renders `龙头综合`, an official card renders `板块指数`, coverage `100%` is absent from detail, and coverage `75%` displays `覆盖 75%` plus an accessible explanation button.

- [ ] **Step 5: Implement compact cards and conditional coverage**

Keep card content to name, value, change, and method badge. In the detail summary, remove the permanent third coverage KPI. Render coverage only when `summary.method === "novae_basket" && summary.coverage_pct < 100` and use the existing `InfoPopover` behavior for hover/click.

- [ ] **Step 6: Verify GREEN and build**

Run:

```powershell
E:\AI\node.js\npm.cmd --prefix novae/frontend test -- src/lib/observationMarket.test.ts src/pages/MarketOverview.test.tsx --run
E:\AI\node.js\npm.cmd --prefix novae/frontend run build
```

- [ ] **Step 7: Commit**

Commit message: `feat: clarify market index and basket presentation`.

---

### Task 4: Compact Mobile Radar Controls and Cards

**Files:**
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`
- Modify: `novae/frontend/src/components/ranking/FilterBar.tsx`
- Modify: `novae/frontend/src/components/ranking/FilterBar.test.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.test.tsx`
- Modify: `novae/frontend/src/components/ranking/RankingTable.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Adds optional `mobileSort` props to `FilterBar`: options, current sort, and `onSortChange`.
- Adds `hideMobileSortControls?: boolean` through `RankingTable` to `MobileRankingList` so Radar can use the shared one-row toolbar without changing other ranking pages.

- [ ] **Step 1: Write failing radar tests**

Assert `数据质量` is not in the Radar page, and in mobile mode the document order is `search -> filter button -> sort button -> first stock card`, with no separate `mobile-ranking-controls` region.

- [ ] **Step 2: Run tests and verify RED**

```powershell
E:\AI\node.js\npm.cmd --prefix novae/frontend test -- src/pages/Radar.test.tsx src/components/ranking/FilterBar.test.tsx src/components/ranking/MobileRankingList.test.tsx --run
```

- [ ] **Step 3: Implement one-row controls**

Move the mobile sort sheet trigger into `FilterBar` for Radar. Keep the existing sort sheet implementation and sort state; remove only its standalone row when `hideMobileSortControls` is true. Use the grid:

```css
.ranking-filter-bar {
  grid-template-columns: minmax(0, 1fr) 44px 44px;
  gap: 6px;
}
```

- [ ] **Step 4: Implement aligned mobile identity and metrics**

Render stock identity as one line:

```tsx
<div className="stock-name-line">
  <strong>{row.name}</strong>
  <span>{row.exchange} · {row.code}</span>
  <WatchButton stock={row} source="radar" />
</div>
```

Use `24px / minmax(0,1fr)` for rank and identity, constrain the watch button to `40px`, reduce virtual estimate size to the measured card height, and preserve the three-column metrics grid.

- [ ] **Step 5: Verify GREEN and regression**

Run the three focused tests, then all frontend tests:

```powershell
E:\AI\node.js\npm.cmd --prefix novae/frontend test -- --run
```

- [ ] **Step 6: Commit**

Commit message: `fix: compact mobile radar controls and stock cards`.

---

### Task 5: Daily K-line and NOVAE Scout Loader

**Files:**
- Modify: `novae/frontend/src/lib/api.ts`
- Create: `novae/frontend/src/components/stock/klineMath.ts`
- Create: `novae/frontend/src/components/stock/klineMath.test.ts`
- Modify: `novae/frontend/src/components/stock/KlineChart.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.test.tsx`
- Create: `novae/frontend/src/components/feedback/NovaeScoutLoader.tsx`
- Create: `novae/frontend/src/components/feedback/NovaeScoutLoader.test.tsx`
- Modify: `novae/frontend/src/pages/MarketOverview.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Produces: `movingAverage(bars: KlineBar[], period: number): Array<number | null>`.
- Changes `getStockKline` to request `/kline?interval=1d&limit=260`.
- Produces: reusable `<NovaeScoutLoader label="..." compact={boolean} />`.

- [ ] **Step 1: Write failing moving-average and request tests**

```typescript
expect(movingAverage(bars, 5)).toEqual([null, null, null, null, 3, 4]);
expect(fetchMock).toHaveBeenCalledWith(
  expect.stringContaining("interval=1d&limit=260"),
  expect.anything(),
);
```

- [ ] **Step 2: Run tests and verify RED**

```powershell
E:\AI\node.js\npm.cmd --prefix novae/frontend test -- src/components/stock/klineMath.test.ts src/components/stock/StockDrawer.test.tsx --run
```

- [ ] **Step 3: Implement daily ECharts series**

Register `LineChart` and `LegendComponent`. Add MA5/10/20/30/60/200 series using `connectNulls: false`, `showSymbol: false`, and distinct non-gradient colors. Use `MM-DD` labels, keep candlestick and volume, and set default data zoom to the latest 120 of 260 bars.

- [ ] **Step 4: Write failing loader tests**

Assert the loader has a status label, renders Lucide `Cat`, `ScanSearch`, and `ChartNoAxesCombined` icons through accessible-hidden SVGs, and contains no remote image or animation URL.

- [ ] **Step 5: Implement the loader and replace the old runner**

Compose the existing Lucide components inside a single `novae-scout-loader` surface, retain card-shaped skeleton lines, and disable movement in `prefers-reduced-motion`. Do not install Lottie or a remote asset package.

- [ ] **Step 6: Verify GREEN and build**

```powershell
E:\AI\node.js\npm.cmd --prefix novae/frontend test -- src/components/stock/klineMath.test.ts src/components/stock/StockDrawer.test.tsx src/components/feedback/NovaeScoutLoader.test.tsx --run
E:\AI\node.js\npm.cmd --prefix novae/frontend run build
```

- [ ] **Step 7: Commit**

Commit message: `feat: add daily kline and branded loading state`.

---

### Task 6: Full Verification, Visual Regression, and Deployment

**Files:**
- Modify only files required by defects discovered during verification.
- Add regression tests before every defect fix.

**Interfaces:**
- Produces a verified build deployed to `https://36.151.146.124/`.

- [ ] **Step 1: Run full backend verification**

```powershell
E:\AI\python\python.exe -m pytest novae/backend/tests -q
```

Expected: zero failures.

- [ ] **Step 2: Run full frontend verification**

```powershell
E:\AI\node.js\npm.cmd --prefix novae/frontend test -- --run
E:\AI\node.js\npm.cmd --prefix novae/frontend run build
```

Expected: zero test failures and production build exit code 0.

- [ ] **Step 3: Start local production-equivalent services**

Start the FastAPI service on `127.0.0.1:8771` and serve the production frontend build on `127.0.0.1:4173`:

```powershell
$backend = Start-Process -FilePath 'E:\AI\python\python.exe' -ArgumentList @('-m', 'uvicorn', 'novae_api.main:app', '--host', '127.0.0.1', '--port', '8771') -WorkingDirectory 'E:\AI\项目\berkshire\novae\backend' -WindowStyle Hidden -PassThru
$frontend = Start-Process -FilePath 'E:\AI\node.js\npm.cmd' -ArgumentList @('--prefix', 'novae/frontend', 'run', 'preview', '--', '--host', '127.0.0.1', '--port', '4173') -WorkingDirectory 'E:\AI\项目\berkshire' -WindowStyle Hidden -PassThru
```

Verify `/api/novae/v1/global-observation` twice with `curl.exe -w '%{time_starttransfer} %{time_total}'`: once after deleting only the test process's in-memory state and once as a warm request. Stop both recorded process IDs after QA; do not terminate unrelated Node or Python processes.

- [ ] **Step 4: Visual QA in the user-approved Chrome browser**

Capture and inspect `1440x900`, `768x1024`, and `390x844` states for Market Overview, Radar, and the stock drawer. Verify method labels, no overflow, one-row mobile controls, at least one complete mobile card, daily K-line, MA legend, and reduced-motion fallback. Do not use the Codex in-app browser.

- [ ] **Step 5: Commit verification fixes**

Before committing, list only the files changed by regression fixes. Commit message: `fix: complete novae responsive regression pass`.

- [ ] **Step 6: Deploy through the existing NOVAE server workflow**

Build the frontend locally because the production host has no Node.js. Package only `backend/src`, `backend/pyproject.toml`, `frontend/dist`, and `deploy` into a release archive named from the verified commit:

```powershell
$release = & 'E:\AI\git\Git\cmd\git.exe' rev-parse --short=12 HEAD
tar.exe -czf "$env:TEMP\novae-$release.tgz" -C 'E:\AI\项目\berkshire\novae' backend/src backend/pyproject.toml frontend/dist deploy
scp -i 'E:\AI\项目\miyao7.pem' "$env:TEMP\novae-$release.tgz" "root@36.151.146.124:/tmp/novae-$release.tgz"
```

On the server, record the three current symlink targets, extract into `/opt/novae/releases/$release`, install the backend wheel contents into the existing virtual environment, and atomically replace only the NOVAE `backend`, `frontend`, and `deploy` symlinks:

```bash
set -euo pipefail
release='<verified-commit>'
archive="/tmp/novae-${release}.tgz"
target="/opt/novae/releases/${release}"
mkdir "$target"
tar -xzf "$archive" -C "$target"
/opt/novae/venv/bin/python -m pip install --no-deps --upgrade "$target/backend"
ln -s "$target/backend" /opt/novae/.backend-next
ln -s "$target/frontend/dist" /opt/novae/.frontend-next
ln -s "$target/deploy" /opt/novae/.deploy-next
mv -Tf /opt/novae/.backend-next /opt/novae/backend
mv -Tf /opt/novae/.frontend-next /opt/novae/frontend
mv -Tf /opt/novae/.deploy-next /opt/novae/deploy
systemctl restart novae-api.service
bash /opt/novae/deploy/check-novae-health.sh \
  http://127.0.0.1:8770/api/novae/v1/health \
  http://127.0.0.1/
```

Do not modify or restart Novae News, Clash/proxy, Nginx, certificate, or authorization services. If health checks fail, reinstall the recorded previous backend release, restore the three previous symlinks with the same temporary-link-plus-`mv -Tf` pattern, and restart only `novae-api.service`.

- [ ] **Step 7: Public smoke test**

Run public `curl` checks for `/`, `/api/novae/v1/global-observation`, `/api/novae/v1/radar`, and one `/stocks/{code}/kline?interval=1d&limit=260` request. Confirm HTTP 200, non-empty real data, and acceptable response times.

---

## Execution Choice

The user delegated implementation decisions and requested uninterrupted completion. Execute inline in this session with `superpowers:executing-plans`, preserving the red-green-refactor sequence and committing each stable phase.
