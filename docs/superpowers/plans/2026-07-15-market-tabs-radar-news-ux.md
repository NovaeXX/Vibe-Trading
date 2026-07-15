# NOVAE Market Tabs, Radar, and News UX Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 NOVAE 增加真实的跨市场筛选和市场指数数据，同时修复实时雷达与每日日报的关键桌面和移动端体验问题。

**Architecture:** 后端在现有产业篮子结果中附加按市场独立归一化的 `market_summaries`，并用独立市场指数提供器补充宏观区的交易指数。前端使用单一持久化市场偏好派生卡片数据；雷达与日报只调整既有组件边界和 CSS，不引入新的页面或依赖。

**Tech Stack:** Python 3.11、FastAPI、Pydantic、httpx、pytest、React 19、TypeScript、Vitest、Testing Library、TanStack Virtual、现有 Lucide 图标库。

## Global Constraints

- 不新增第三方依赖。
- 不生成或展示虚假行情；上游失败时使用现有真实缓存或明确不可用。
- 现有深绿主题、字体、颜色变量、4-6px 圆角和 Lucide 图标保持不变。
- PC 验证宽度为 1536px，移动端验证视口为 390x844。
- 所有功能先写失败测试并确认失败，再实现最小代码。
- 单市场产业指数只使用对应市场成分重新计算；没有该市场成分时不返回该市场摘要。

---

### Task 1: 产业指数增加单市场计算结果

**Files:**
- Modify: `novae/backend/src/novae_api/models/global_observation.py`
- Modify: `novae/backend/src/novae_api/services/industry_index.py`
- Modify: `novae/backend/src/novae_api/services/global_observation.py`
- Test: `novae/backend/tests/models/test_global_observation_contracts.py`
- Test: `novae/backend/tests/services/test_industry_index.py`
- Test: `novae/backend/tests/services/test_global_observation.py`

**Interfaces:**
- Produces: `IndustryMarketSummary` and `IndustryIndexSummary.market_summaries`.
- Produces: `IndustryIndexEngine.calculate(..., official_by_market: Mapping[MarketCode, ObservationValue] | None)`.

- [ ] **Step 1: Write failing model and engine tests**

```python
def test_industry_summary_serializes_market_summaries() -> None:
    payload = make_summary(market_summaries=[make_market_summary(MarketCode.A, 2.0)])
    assert payload.model_dump(mode="json")["market_summaries"][0]["market"] == "A"

def test_market_summaries_recalculate_from_only_that_market() -> None:
    result = IndustryIndexEngine().calculate(industry, category="高速互联", quotes=quotes)
    by_market = {item.market: item for item in result.summary.market_summaries}
    assert by_market[MarketCode.A].change_pct == pytest.approx(4.0)
    assert by_market[MarketCode.US].change_pct == pytest.approx(-2.0)
    assert by_market[MarketCode.A].change_pct != result.summary.change_pct
```

- [ ] **Step 2: Run tests and verify RED**

Run: `novae/backend/.venv/Scripts/python.exe -m pytest novae/backend/tests/models/test_global_observation_contracts.py novae/backend/tests/services/test_industry_index.py -q`

Expected: FAIL because `IndustryMarketSummary` and `market_summaries` do not exist.

- [ ] **Step 3: Implement market summaries**

```python
class IndustryMarketSummary(ObservationValue):
    market: MarketCode
    coverage_pct: float = Field(ge=0, le=100)

class IndustryIndexSummary(ObservationValue):
    # existing fields...
    market_summaries: list[IndustryMarketSummary] = Field(default_factory=list)
```

Extract a shared basket calculation helper. For every `industry.markets`, filter constituents and quotes to that market, normalize role weights to 100%, apply the existing cap relaxation, and append one `IndustryMarketSummary`. Use a matching official index only for its own market.

- [ ] **Step 4: Pass official values by market from the service**

```python
official_by_market = {
    market: quote
    for market, symbol in industry.official_indices.items()
    if _is_usable((quote := quotes.get(f"{market.value}:{symbol}")), require_change=True)
}
```

- [ ] **Step 5: Run focused backend tests and verify GREEN**

Run: `novae/backend/.venv/Scripts/python.exe -m pytest novae/backend/tests/models/test_global_observation_contracts.py novae/backend/tests/services/test_industry_index.py novae/backend/tests/services/test_global_observation.py -q`

Expected: all selected tests pass.

### Task 2: 增加真实全球市场指数并删除天然气

**Files:**
- Create: `novae/backend/src/novae_api/providers/global_market/indices.py`
- Modify: `novae/backend/src/novae_api/providers/global_market/macro.py`
- Modify: `novae/backend/src/novae_api/services/global_observation.py`
- Modify: `novae/backend/src/novae_api/api/routes/global_observation.py`
- Test: `novae/backend/tests/providers/test_global_indices.py`
- Test: `novae/backend/tests/providers/test_global_macro.py`
- Test: `novae/backend/tests/services/test_global_observation.py`

**Interfaces:**
- Produces: `MARKET_INDEX_FACTORS: dict[str, MarketIndexFactor]`.
- Produces: `MarketIndexProvider.snapshot(ids: Sequence[str]) -> dict[str, ObservationValue]`.
- Produces: `CompositeMacroProvider.snapshot(ids)` combining FRED and market indices.

- [ ] **Step 1: Write failing provider tests with httpx MockTransport**

```python
def test_market_index_provider_normalizes_tencent_sina_and_yahoo() -> None:
    result = provider.snapshot(["shanghai", "ftse-a50", "kospi"])
    assert result["shanghai"].market is MarketCode.A
    assert result["shanghai"].value == pytest.approx(3510.2)
    assert result["ftse-a50"].stamp.source == "sina"
    assert result["kospi"].market is MarketCode.KR

def test_macro_catalog_excludes_natural_gas() -> None:
    assert "natural-gas" not in MACRO_FACTORS
```

- [ ] **Step 2: Run provider tests and verify RED**

Run: `novae/backend/.venv/Scripts/python.exe -m pytest novae/backend/tests/providers/test_global_indices.py novae/backend/tests/providers/test_global_macro.py -q`

Expected: FAIL because the index provider and market metadata do not exist.

- [ ] **Step 3: Implement the source catalog and parsers**

Use these exact IDs and UI scopes:

```python
MARKET_INDEX_FACTORS = {
    "nikkei-225": ("日经225", MarketCode.JP),
    "kospi": ("韩国综合", MarketCode.KR),
    "ftse-a50": ("富时A50", MarketCode.A),
    "hang-seng-tech": ("恒生科技", MarketCode.A),
    "yinn": ("富时中国3倍做多", MarketCode.US),
    "nasdaq-golden-dragon": ("纳斯达克金龙中国", MarketCode.US),
    "nasdaq-composite": ("纳斯达克综合", MarketCode.US),
    "sp500": ("标普500", MarketCode.US),
    "shanghai": ("上证指数", MarketCode.A),
    "shenzhen": ("深证成指", MarketCode.A),
    "star50": ("科创50", MarketCode.A),
    "chinext": ("创业板指", MarketCode.A),
}
```

Tencent is primary for A/US/HK identifiers, Sina is primary for FTSE A50 and Nikkei, and Yahoo chart is the fallback for Nikkei and KOSPI. Every parser must return `unavailable` on malformed or missing values.

- [ ] **Step 4: Integrate the composite provider**

The service requests five FRED factors plus the twelve market indices. `ObservationValue.market=None` means a global driver; a concrete market means a filterable index.

- [ ] **Step 5: Run focused tests and verify GREEN**

Run: `novae/backend/.venv/Scripts/python.exe -m pytest novae/backend/tests/providers/test_global_indices.py novae/backend/tests/providers/test_global_macro.py novae/backend/tests/services/test_global_observation.py novae/backend/tests/api/test_global_observation_api.py -q`

Expected: all selected tests pass and `natural-gas` is absent.

### Task 3: 市场选择、持久化和高密度总览卡片

**Files:**
- Create: `novae/frontend/src/lib/observationMarket.ts`
- Create: `novae/frontend/src/lib/observationMarket.test.ts`
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/pages/MarketOverview.tsx`
- Modify: `novae/frontend/src/pages/MarketOverview.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Produces: `ObservationMarket = "ALL" | MarketCode`.
- Produces: `resolveInitialObservationMarket(storage, now)` and `projectIndustryForMarket(summary, market)`.

- [ ] **Step 1: Write failing preference and projection tests**

```typescript
it("prefers a stored market over automatic session detection", () => {
  storage.setItem(OBSERVATION_MARKET_KEY, "KR");
  expect(resolveInitialObservationMarket(storage, shanghaiSession)).toBe("KR");
});

it("projects a market-specific value and rejects absent markets", () => {
  expect(projectIndustryForMarket(summary, "A")?.change_pct).toBe(2.2);
  expect(projectIndustryForMarket(summary, "JP")).toBeNull();
});
```

- [ ] **Step 2: Run frontend tests and verify RED**

Run: `E:/AI/node.js/npm.cmd test -- --run src/lib/observationMarket.test.ts src/pages/MarketOverview.test.tsx`

Working directory: `novae/frontend`

Expected: FAIL because the market helper and segmented control do not exist.

- [ ] **Step 3: Implement one shared segmented market control**

Render `全部、A股、美股、韩股、日股` below the top-level tabs. Persist manual selection in `localStorage`. Filter macro values as `market === null || selected === "ALL" || value.market === selected`. Project industries from `market_summaries`; hide empty AI categories.

- [ ] **Step 4: Simplify card anatomy**

Remove `AvailabilityBadge`, market tags, coverage text and footer metadata from overview cards. Keep the details in `SectionHeading` info and `IndustryDetailPanel`. Add a diagnostic empty state with refresh action when an AI category set has no visible industries.

- [ ] **Step 5: Implement responsive density**

Desktop: five columns, card minimum height `88px`, padding `12px 14px`. Mobile: two columns, minimum height `92px`, padding `11px`, title at least `14px`, value at least `18px`.

- [ ] **Step 6: Run focused frontend tests and verify GREEN**

Run: `E:/AI/node.js/npm.cmd test -- --run src/lib/observationMarket.test.ts src/pages/MarketOverview.test.tsx`

Expected: all selected tests pass.

### Task 4: 修复雷达 PC 首行并重做移动端工具栏和卡片

**Files:**
- Modify: `novae/frontend/src/components/ranking/FilterBar.tsx`
- Modify: `novae/frontend/src/components/ranking/RankingTable.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.tsx`
- Modify: `novae/frontend/src/components/ranking/RankingTable.test.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.test.tsx`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- `FilterBar` gains a compact mobile trigger and a bottom-sheet open state while preserving desktop selects.
- `MobileRankingList` renders one compact sorting trigger and a sorting bottom sheet.

- [ ] **Step 1: Write failing desktop offset and mobile structure tests**

```typescript
it("starts the first virtual row at the top of the body", () => {
  const first = screen.getAllByTestId("ranking-row")[0];
  expect(first).toHaveStyle({ transform: "translateY(0px)" });
});

it("keeps rank, stock and watch action in a bounded mobile heading", () => {
  const heading = screen.getByTestId("mobile-ranking-heading-600001");
  expect(heading).toContainElement(screen.getByText("1"));
  expect(screen.getByRole("button", { name: "关注 甲公司" })).toHaveClass("watch-button");
});
```

- [ ] **Step 2: Run focused tests and verify RED**

Run: `E:/AI/node.js/npm.cmd test -- --run src/components/ranking/RankingTable.test.tsx src/components/ranking/MobileRankingList.test.tsx src/pages/Radar.test.tsx`

Expected: desktop offset assertion and compact mobile controls assertions fail.

- [ ] **Step 3: Remove the duplicate desktop header offset**

Change the virtual body height to `virtualizer.getTotalSize()` and each row transform to `translateY(${virtualRow.start}px)`.

- [ ] **Step 4: Add compact filter and sort bottom sheets**

On widths up to `767px`, show search plus two icon buttons. Opening “筛选” reveals existing selects and reset command in a modal bottom sheet; opening “排序” reveals sort field and direction control. Both use `aria-modal`, Escape close, backdrop close, and 44px minimum touch targets.

- [ ] **Step 5: Stabilize mobile card geometry**

Use `grid-template-columns: 28px minmax(0,1fr) 44px` for the heading. Move the watch button into the third grid column through the existing stock renderer layout, constrain it to `44x44`, and keep metrics in three `minmax(0,1fr)` columns. Remove obsolete sort block height from the list.

- [ ] **Step 6: Run focused tests and verify GREEN**

Run: `E:/AI/node.js/npm.cmd test -- --run src/components/ranking/RankingTable.test.tsx src/components/ranking/MobileRankingList.test.tsx src/pages/Radar.test.tsx`

Expected: all selected tests pass.

### Task 5: 删除日报方向统计并合并影响标签

**Files:**
- Modify: `novae/frontend/src/components/report/NewsReport.tsx`
- Modify: `novae/frontend/src/components/report/NewsReport.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Event target chips render direction, target kind and target name in one element.

- [ ] **Step 1: Write failing report behavior tests**

```typescript
it("omits aggregate direction counts and merges direction into every target", () => {
  render(<NewsReport content={structuredReport} />);
  expect(screen.queryByRole("region", { name: "新闻影响摘要" })).not.toBeInTheDocument();
  expect(screen.getByText(/看涨.*股票.*中际旭创/)).toBeInTheDocument();
});
```

- [ ] **Step 2: Run report test and verify RED**

Run: `E:/AI/node.js/npm.cmd test -- --run src/components/report/NewsReport.test.tsx`

Expected: FAIL because the summary still exists and target chips do not contain direction.

- [ ] **Step 3: Implement the merged chip**

Remove `directionCounts` and `news-direction-overview`. Remove the separate header direction badge. Render `DirectionIcon`, direction label, target kind and target text inside `.news-target`, with `data-direction` for the existing palette.

- [ ] **Step 4: Run report test and verify GREEN**

Run: `E:/AI/node.js/npm.cmd test -- --run src/components/report/NewsReport.test.tsx`

Expected: all report tests pass.

### Task 6: 全量验证、视觉 QA 和部署

**Files:**
- Create or update: `design-qa.md`
- Modify only if verification finds defects: files listed in Tasks 1-5

**Interfaces:**
- No new interface; this task validates the integrated product.

- [ ] **Step 1: Run backend suite**

Run: `novae/backend/.venv/Scripts/python.exe -m pytest novae/backend/tests -q`

Expected: zero failures.

- [ ] **Step 2: Run frontend suite and production build**

Run: `E:/AI/node.js/npm.cmd test -- --run`

Run: `E:/AI/node.js/npm.cmd run build`

Working directory: `novae/frontend`

Expected: zero test failures and build exit code 0.

- [ ] **Step 3: Start the local app using a free port**

Run the backend and Vite development server without reusing `5173` if occupied. Keep both sessions running through visual verification.

- [ ] **Step 4: Capture same-state screenshots**

Use the user's chosen browser. Capture PC Radar at 1536px and mobile Radar at 390x844, plus Market Overview and Daily Report in matching states. Compare each capture with the user-provided references for padding, overflow, density, font readability and control behavior.

- [ ] **Step 5: Record design QA**

Write `design-qa.md` with observed P0-P3 differences. Fix all P0-P2 findings and repeat capture until `final result: passed`; leave only explicitly documented P3 polish items.

- [ ] **Step 6: Deploy and smoke test**

Deploy through the existing NOVAE server process and static asset workflow. Verify `https://36.151.146.124/` and `/api/global-observation?refresh=true`, then test market tabs, mobile filter/sort sheets, watch button, and daily report rendering.

- [ ] **Step 7: Commit verified implementation**

Before committing, inspect `git status --short` and `git diff --check`, stage only files from this plan, then commit with a scoped message describing the completed behavior.

