# NOVAE Mobile Ranking Decision Card and Detail Reliability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将实时雷达、高倍潜力和自选股的移动榜单改为统一决策卡，并确保个股详情在懒加载或 K 线异常时不再整页空白。

**Architecture:** 继续复用现有 `RankingTable`、`MobileRankingList`、页面列定义和 NOVAE 视觉令牌。共享组件只接收页面声明的三个主字段、一个辅助字段及可选风险提示；个股详情增加局部错误边界和独立 K 线清洗函数，单个图表失败不影响抽屉其他内容。

**Tech Stack:** React 19、TypeScript 5.7、Vitest、Testing Library、TanStack Virtual、ECharts、Lucide、现有 CSS 设计系统。

---

## Global Constraints

- 本轮不改后端接口、雷达七维权重或盘中状态机。
- 本轮不安装依赖；MACD、RSI、MFI、KDJ 与回测保持后续独立阶段。
- 桌面表格保留完整字段，只修改移动端信息层级。
- 不修改或提交现有 `design-qa.md`、`.pnpm-store/`、`.tmp/`、`pnpm-lock.yaml`、`pnpm-workspace.yaml`。
- 每个行为变化先写失败测试，再做最小实现；每个稳定阶段单独提交。
- 所有缺失数据必须显示明确状态，不以 `0`、随机值或样例值代替。

## File Map

### Shared Ranking

- `novae/frontend/src/components/ranking/MobileRankingList.tsx`: 定义页面级移动布局契约，渲染身份层、主指标层、辅助层和阻断提示。
- `novae/frontend/src/components/ranking/RankingTable.tsx`: 将移动布局透传给共享移动列表。
- `novae/frontend/src/components/ranking/MobileRankingList.test.tsx`: 验证字段顺序、缺失字段、条件提示、虚拟列表高度和触控区。
- `novae/frontend/src/styles.css`: 统一移动卡片尺寸、身份排列、主指标关系和辅助层。

### Page Configuration

- `novae/frontend/src/pages/Radar.tsx`: 配置“价格 / 综合评分 / 操作建议 + 板块”。
- `novae/frontend/src/pages/Radar.test.tsx`: 验证盘中时机和风险闸门不进入移动主卡。
- `novae/frontend/src/pages/Multibagger.tsx`: 配置“价格 / 潜力评分 / 成长阶段 + 成长质量”，仅阻断风险显示提示。
- `novae/frontend/src/pages/Multibagger.test.tsx`: 验证移动字段与阻断提示。
- `novae/frontend/src/pages/Watchlist.tsx`: 配置“价格 / 评分 / 来源 + 板块”。
- `novae/frontend/src/pages/Watchlist.test.tsx`: 验证自选股移动信息顺序与关注按钮。

### Stock Detail

- `novae/frontend/src/components/stock/KlineChartBoundary.tsx`: 捕获图表渲染和懒加载错误，处理一次性分包恢复并展示刷新按钮。
- `novae/frontend/src/components/stock/KlineChartBoundary.test.tsx`: 验证普通错误、分包错误、一次恢复限制和手动刷新。
- `novae/frontend/src/components/stock/klineValidation.ts`: 清洗 K 线日期、价格关系和成交量。
- `novae/frontend/src/components/stock/klineValidation.test.ts`: 验证保留合法行并拒绝非法行。
- `novae/frontend/src/components/stock/StockDrawer.tsx`: 接入清洗函数与图表错误边界。
- `novae/frontend/src/components/stock/StockDrawer.test.tsx`: 验证全部无效 K 线的明确状态和抽屉其他 Tab 可用。

### Market Labels

- `novae/frontend/src/components/observation/AiIndustryBrowser.tsx`: 用户可见方法标签改为“指数”“龙头”。
- `novae/frontend/src/components/observation/AiIndustryBrowser.test.tsx`: 锁定新文案，确保数据方法枚举不变。

---

### Task 1: Shared Mobile Decision Layout Contract

**Files:**
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.tsx`
- Modify: `novae/frontend/src/components/ranking/RankingTable.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.test.tsx`

- [ ] **Step 1: Write failing tests for the explicit layout**

在测试行增加 `sector`，并新增布局测试：

```tsx
const mobileLayout = {
  primaryColumnIds: ["price", "score", "confidence"] as const,
  secondaryColumnId: "sector",
  alert: {
    columnId: "risk",
    isVisible: (row: Row) => row.risk === "已阻断",
  },
};

render(
  <MobileRankingList
    rows={rows}
    columns={columns}
    sort={null}
    onSortChange={vi.fn()}
    onSelect={vi.fn()}
    mobileLayout={mobileLayout}
  />,
);

const firstCard = screen.getAllByTestId("mobile-ranking-row")[0];
expect(
  Array.from(firstCard.querySelectorAll(".mobile-ranking-primary dt"), (node) => node.textContent),
).toEqual(["价格", "评分", "确信度"]);
expect(within(firstCard).getByText("半导体")).toBeInTheDocument();
expect(within(firstCard).queryByText("需谨慎")).not.toBeInTheDocument();
```

另增加一行 `risk: "已阻断"`，断言其卡片出现 `.mobile-ranking-alert`；未阻断行不渲染提示容器。

- [ ] **Step 2: Run the focused test and verify RED**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/components/ranking/MobileRankingList.test.tsx
```

Expected: TypeScript 报告 `mobileLayout` 不存在，或测试找不到新的主指标和辅助层。

- [ ] **Step 3: Define the layout contract and resolve columns once**

在 `MobileRankingList.tsx` 导出：

```typescript
export interface MobileRankingLayout<Row> {
  primaryColumnIds: readonly [string, string, string];
  secondaryColumnId?: string;
  alert?: {
    columnId: string;
    isVisible: (row: Row) => boolean;
  };
}
```

将 `mobileColumnIds?: string[]` 替换为 `mobileLayout?: MobileRankingLayout<Row>`。用一个 `useMemo` 解析：

```typescript
const resolvedLayout = useMemo(() => {
  const columnById = new Map(columns.map((column) => [column.id, column]));
  const fallback = preferredMobileColumns
    .map((id) => columnById.get(id))
    .filter((column): column is RankingColumn<Row> => Boolean(column));
  const primary = mobileLayout
    ? mobileLayout.primaryColumnIds
        .map((id) => columnById.get(id))
        .filter((column): column is RankingColumn<Row> => Boolean(column))
    : fallback.slice(0, 3);
  return {
    primary,
    secondary: mobileLayout?.secondaryColumnId
      ? columnById.get(mobileLayout.secondaryColumnId)
      : fallback[3],
    alert: mobileLayout?.alert
      ? columnById.get(mobileLayout.alert.columnId)
      : undefined,
  };
}, [columns, mobileLayout]);
```

每张卡渲染三个区域：

```tsx
<dl className="mobile-ranking-primary">
  {resolvedLayout.primary.map((column) => (
    <div data-mobile-field={column.id} key={column.id}>
      <dt>{column.label}</dt>
      <dd>{column.render(row)}</dd>
    </div>
  ))}
</dl>
<div className="mobile-ranking-meta">
  {resolvedLayout.secondary ? (
    <span data-mobile-field={resolvedLayout.secondary.id}>
      <small>{resolvedLayout.secondary.label}</small>
      <strong>{resolvedLayout.secondary.render(row)}</strong>
    </span>
  ) : null}
  {resolvedLayout.alert && mobileLayout?.alert?.isVisible(row) ? (
    <span className="mobile-ranking-alert" data-mobile-field={resolvedLayout.alert.id}>
      {resolvedLayout.alert.render(row)}
    </span>
  ) : null}
</div>
```

- [ ] **Step 4: Pass the generic layout through RankingTable**

在 `RankingTable.tsx`：

```typescript
import {
  MobileRankingList,
  sortRankingRows,
  type MobileRankingLayout,
} from "./MobileRankingList";

export interface RankingTableProps<Row extends { code: string }> {
  // existing props
  mobileLayout?: MobileRankingLayout<Row>;
}
```

删除 `mobileColumnIds` 透传，改为 `mobileLayout`；桌面组件不消费该字段。

- [ ] **Step 5: Update geometry constants**

```typescript
const MOBILE_RANKING_ROW_HEIGHT = 148;
const MOBILE_RANKING_CARD_HEIGHT = 140;
```

更新测试断言：第二行 `translateY(148px)`，CSS 变量分别为 `148px` 和 `140px`。

- [ ] **Step 6: Run the focused test and verify GREEN**

Run the Task 1 test command. Expected: PASS。

- [ ] **Step 7: Commit the shared contract**

Stage only the three Task 1 files. Commit message:

```text
feat: add mobile ranking decision layout
```

---

### Task 2: Configure Radar, Potential, and Watchlist Cards

**Files:**
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`
- Modify: `novae/frontend/src/pages/Multibagger.tsx`
- Modify: `novae/frontend/src/pages/Multibagger.test.tsx`
- Modify: `novae/frontend/src/pages/Watchlist.tsx`
- Modify: `novae/frontend/src/pages/Watchlist.test.tsx`

- [ ] **Step 1: Write failing Radar mobile assertions**

将移动端断言改为：

```typescript
expect(
  Array.from(firstCard.querySelectorAll(".mobile-ranking-primary dt"), (node) => node.textContent),
).toEqual(["价格 / 涨跌", "综合评分", "操作建议"]);
expect(within(firstCard).getByText("半导体")).toBeInTheDocument();
expect(within(firstCard).queryByText("盘中时机")).not.toBeInTheDocument();
expect(within(firstCard).queryByText("风险闸门")).not.toBeInTheDocument();
```

并断言名称、代码、价格和涨跌幅各自位于同一容器：

```typescript
expect(within(firstCard).getByText("甲公司").closest(".stock-name-line"))
  .toHaveTextContent("甲公司SH · 600001");
expect(within(firstCard).getByText("12.00").closest(".price-cell"))
  .toHaveTextContent("12.00+2.00%");
```

- [ ] **Step 2: Write failing Multibagger and Watchlist assertions**

Multibagger 期望：

```typescript
expect(primaryLabels).toEqual(["价格 / 涨跌", "潜力评分", "成长阶段"]);
expect(within(firstCard).getByText("成长质量")).toBeInTheDocument();
expect(within(firstCard).queryByText("确信度")).not.toBeInTheDocument();
expect(within(firstCard).queryByText("需谨慎")).not.toBeInTheDocument();
```

复制响应并将第一行 `risk_gate` 改为 `blocked`，断言阻断卡显示“已阻断”。

Watchlist 移动视口期望：

```typescript
expect(primaryLabels).toEqual(["价格 / 涨跌", "评分", "来源"]);
expect(within(firstCard).getByText("实时雷达")).toBeInTheDocument();
expect(within(firstCard).getByText("板块")).toBeInTheDocument();
expect(within(firstCard).getByText("半导体")).toBeInTheDocument();
```

- [ ] **Step 3: Run page tests and verify RED**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/pages/Radar.test.tsx src/pages/Multibagger.test.tsx src/pages/Watchlist.test.tsx
```

Expected: 页面仍传递六列数组，自选股没有布局配置。

- [ ] **Step 4: Configure Radar**

```typescript
const radarMobileLayout: MobileRankingLayout<RadarRow> = {
  primaryColumnIds: ["price", "score", "entry"],
  secondaryColumnId: "sector",
};
```

将 `entry` 列标签由“入场状态”调整为“操作建议”，值仍来自稳定后的 `entry_plan.state`。筛选器文案和筛选逻辑保持“入场状态”，不改变用户已有筛选心智。

- [ ] **Step 5: Configure Multibagger**

```typescript
const multibaggerMobileLayout: MobileRankingLayout<PotentialRow> = {
  primaryColumnIds: ["price", "score", "stage"],
  secondaryColumnId: "growth",
  alert: {
    columnId: "risk",
    isVisible: (row) => row.risk_gate === "blocked",
  },
};
```

普通 `caution` 不进入移动卡，桌面风险列保持原样。

- [ ] **Step 6: Configure Watchlist**

```typescript
const watchlistMobileLayout: MobileRankingLayout<WatchlistRow> = {
  primaryColumnIds: ["price", "score", "source"],
  secondaryColumnId: "sector",
};
```

Watchlist 的 `RankingTable` 传入该配置，不改变桌面自选字段。

- [ ] **Step 7: Run page tests and verify GREEN**

Run the Task 2 test command. Expected: PASS。

- [ ] **Step 8: Commit page configurations**

Stage only the six Task 2 files. Commit message:

```text
feat: simplify mobile ranking decisions
```

---

### Task 3: Align Mobile Card Geometry and Relationships

**Files:**
- Modify: `novae/frontend/src/styles.css`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.test.tsx`

- [ ] **Step 1: Write failing CSS contract assertions**

测试应锁定：

```typescript
expect(cssRule(".mobile-ranking-card")).toContain("padding: 4px");
expect(cssRule(".mobile-ranking-card-inner")).toContain("padding: 10px 12px");
expect(cssRule(".mobile-ranking-card-inner")).toContain("height: var(--mobile-ranking-card-height)");
expect(cssRule(".mobile-stock .stock-name-line.has-inline-code")).toContain("display: flex");
expect(cssRule(".mobile-ranking-primary")).toContain("grid-template-columns: repeat(3, minmax(0, 1fr))");
expect(cssRule(".mobile-ranking-card .watch-button")).toContain("width: 44px");
expect(cssRule(".mobile-ranking-card .watch-button")).toContain("height: 44px");
```

- [ ] **Step 2: Run the component test and verify RED**

Run the Task 1 test command. Expected: 旧 CSS 仍是 132px 卡片、7×9px 内边距和 40px 关注按钮。

- [ ] **Step 3: Replace the mobile card layout rules**

核心规则：

```css
.mobile-ranking-card {
  padding: 4px;
}

.mobile-ranking-card-inner {
  display: grid;
  grid-template-rows: 44px minmax(42px, auto) minmax(20px, auto);
  height: var(--mobile-ranking-card-height);
  gap: 6px;
  padding: 10px 12px;
}

.mobile-ranking-card-heading {
  display: grid;
  grid-template-columns: 26px minmax(0, 1fr);
  gap: 8px;
  align-items: center;
}

.mobile-stock .stock-name-line.has-inline-code {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 6px;
}

.mobile-stock .stock-name-line > strong {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mobile-stock .stock-code-inline {
  flex: 0 0 auto;
}

.mobile-stock .watch-button {
  width: 44px;
  min-width: 44px;
  height: 44px;
  margin-left: auto;
}

.mobile-ranking-primary {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin: 0 0 0 34px;
}

.mobile-ranking-primary > div {
  display: grid;
  align-content: start;
  gap: 4px;
}

.mobile-ranking-primary dt {
  color: var(--subtle);
  font-size: 12px;
  line-height: 1.2;
}

.mobile-ranking-primary dd {
  min-width: 0;
  margin: 0;
  overflow: hidden;
  font-size: 14px;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mobile-ranking-primary .price-cell {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.mobile-ranking-meta {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 8px;
  margin-left: 34px;
}
```

辅助层标签与值形成相邻关系，阻断提示靠右；低于 360px 时允许辅助值省略，但主指标不得换成两行。

- [ ] **Step 4: Remove obsolete six-cell mobile overrides**

删除 `grid-template-rows: repeat(2, 36px)`、`.mobile-ranking-metrics .price-cell` 的上下排列和 40px 关注按钮覆盖，避免新旧规则互相竞争。

- [ ] **Step 5: Run ranking and page tests**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/components/ranking/MobileRankingList.test.tsx src/pages/Radar.test.tsx src/pages/Multibagger.test.tsx src/pages/Watchlist.test.tsx
```

Expected: PASS。

- [ ] **Step 6: Commit card geometry**

Stage only Task 3 files. Commit message:

```text
style: align mobile ranking decision cards
```

---

### Task 4: Protect Stock Detail and Validate K-line Data

**Files:**
- Create: `novae/frontend/src/components/stock/KlineChartBoundary.tsx`
- Create: `novae/frontend/src/components/stock/KlineChartBoundary.test.tsx`
- Create: `novae/frontend/src/components/stock/klineValidation.ts`
- Create: `novae/frontend/src/components/stock/klineValidation.test.ts`
- Modify: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.test.tsx`
- Modify: `novae/frontend/src/styles.css`

- [ ] **Step 1: Write failing K-line validation tests**

```typescript
expect(sanitizeKlineBars([
  validBar,
  { ...validBar, timestamp: "invalid" },
  { ...validBar, high: 8, close: 10 },
  { ...validBar, low: 12, open: 10 },
  { ...validBar, volume: -1 },
  { ...validBar, close: Number.NaN },
])).toEqual([validBar]);
```

合法规则：时间可解析；开高低收和成交量为有限数；价格大于 0；`high >= max(open, close, low)`；`low <= min(open, close, high)`；成交量不小于 0。

- [ ] **Step 2: Run validation test and verify RED**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/components/stock/klineValidation.test.ts
```

Expected: import 失败，因为清洗模块尚不存在。

- [ ] **Step 3: Implement the pure sanitizer**

```typescript
export function sanitizeKlineBars(bars: KlineBar[]): KlineBar[] {
  return bars.filter((bar) => {
    const prices = [bar.open, bar.high, bar.low, bar.close];
    return Number.isFinite(Date.parse(bar.timestamp))
      && prices.every((value) => Number.isFinite(value) && value > 0)
      && Number.isFinite(bar.volume)
      && bar.volume >= 0
      && bar.high >= Math.max(bar.open, bar.close, bar.low)
      && bar.low <= Math.min(bar.open, bar.close, bar.high);
  });
}
```

- [ ] **Step 4: Write failing chart-boundary tests**

使用一个在 render 时抛错的子组件，断言：

```typescript
expect(screen.getByRole("alert")).toHaveTextContent("图表暂时无法显示");
expect(screen.getByRole("button", { name: "刷新页面" })).toBeInTheDocument();
```

分包错误使用 `new Error("Failed to fetch dynamically imported module")`。注入 `storage` 和 `reload`，第一次调用应写入 `novae:kline-chunk-retry` 并调用一次 `reload`；同一会话第二次错误不得再次自动刷新。

- [ ] **Step 5: Run boundary tests and verify RED**

```powershell
& 'E:\AI\node.js\npm.cmd' test -- --run src/components/stock/KlineChartBoundary.test.tsx
```

Expected: import 失败，因为错误边界尚不存在。

- [ ] **Step 6: Implement the local error boundary**

导出 `isLazyChunkError(error)` 和 `KlineChartBoundary`。类组件使用 `getDerivedStateFromError` 保存错误；`componentDidCatch` 只在匹配 `ChunkLoadError`、`Failed to fetch dynamically imported module` 或 `Loading chunk ... failed` 且 sessionStorage 没有重试标记时调用一次 `location.reload()`。渲染失败界面时保留手动刷新按钮：

```tsx
<div className="drawer-chart-error" role="alert">
  <TriangleAlert aria-hidden="true" size={18} />
  <div>
    <strong>图表暂时无法显示</strong>
    <p>股票详情的其他内容仍可继续查看。</p>
  </div>
  <button type="button" onClick={reload}>刷新页面</button>
</div>
```

- [ ] **Step 7: Integrate validation and boundary into StockDrawer**

K 线请求成功后：

```typescript
.then((result) => {
  const bars = sanitizeKlineBars(result.bars);
  if (bars.length === 0) {
    setKline(null);
    setError("K 线数据格式异常，暂时无法显示图表。");
    return;
  }
  setKline({ ...result, bars });
})
```

仅包裹图表：

```tsx
<KlineChartBoundary resetKey={row.code}>
  <Suspense fallback={<div className="drawer-loading" role="status">正在准备图表...</div>}>
    <KlineChart bars={kline.bars} />
  </Suspense>
</KlineChartBoundary>
```

错误边界不能包住整个 `aside`，确保关闭按钮、评分、风险和公告 Tab 始终可用。

- [ ] **Step 8: Add StockDrawer regression tests**

`loadKline` 返回全部非法 K 线后，断言出现“K 线数据格式异常”，再点击“评分拆解”，断言评分区仍存在。合法和非法混合时，模拟图表模块或通过图表无障碍标签断言只传递合法数量。

- [ ] **Step 9: Run stock detail tests and verify GREEN**

```powershell
& 'E:\AI\node.js\npm.cmd' test -- --run src/components/stock/klineValidation.test.ts src/components/stock/KlineChartBoundary.test.tsx src/components/stock/StockDrawer.test.tsx
```

Expected: PASS。

- [ ] **Step 10: Commit stock detail reliability**

Stage only the seven Task 4 files. Commit message:

```text
fix: keep stock details recoverable
```

---

### Task 5: Rename Industry Method Labels and Complete Verification

**Files:**
- Modify: `novae/frontend/src/components/observation/AiIndustryBrowser.tsx`
- Modify: `novae/frontend/src/components/observation/AiIndustryBrowser.test.tsx`
- Do not modify: `design-qa.md`

- [ ] **Step 1: Write failing label tests**

分别渲染 `method: "official"`、`method: "novae_basket"` 且有 market、`method: "novae_basket"` 且无 market 的卡片，断言：

```typescript
expect(screen.getByText("板块指数")).toBeInTheDocument();
expect(screen.getByText("指数")).toBeInTheDocument();
expect(screen.getByText("龙头")).toBeInTheDocument();
expect(screen.queryByText("成分代理")).not.toBeInTheDocument();
expect(screen.queryByText("龙头综合")).not.toBeInTheDocument();
```

- [ ] **Step 2: Run the label test and verify RED**

```powershell
Set-Location 'E:\AI\项目\berkshire\novae\frontend'
& 'E:\AI\node.js\npm.cmd' test -- --run src/components/observation/AiIndustryBrowser.test.tsx
```

Expected: 当前仍显示“成分代理”和“龙头综合”。

- [ ] **Step 3: Change only user-visible labels**

```typescript
function industryMethodLabel(industry: IndustryIndexSummary): string {
  if (industry.method === "official") return "板块指数";
  if (industry.market) return "指数";
  return "龙头";
}
```

不得修改 `method`、`market`、覆盖率或指数计算逻辑。

- [ ] **Step 4: Run focused tests and production build**

```powershell
& 'E:\AI\node.js\npm.cmd' test -- --run src/components/observation/AiIndustryBrowser.test.tsx src/components/ranking/MobileRankingList.test.tsx src/pages/Radar.test.tsx src/pages/Multibagger.test.tsx src/pages/Watchlist.test.tsx src/components/stock/KlineChartBoundary.test.tsx src/components/stock/klineValidation.test.ts src/components/stock/StockDrawer.test.tsx
& 'E:\AI\node.js\npm.cmd' run build
```

Expected: 所有目标测试 PASS，TypeScript 和 Vite 生产构建成功。

- [ ] **Step 5: Run the complete frontend suite**

```powershell
& 'E:\AI\node.js\npm.cmd' test -- --run
```

Expected: 全部测试 PASS；若发现回归，先增加或收紧失败测试，再修改实现。

- [ ] **Step 6: Perform responsive visual QA**

使用关闭热更新的生产预览，在 `390×844`、`430×932`、`768×1024` 和 `1440×900` 批量检查实时雷达、高倍潜力、自选股和个股详情。将用户提供的移动截图与新截图按同一视口并排比较，检查：

- 名称与代码同排且距离 6px。
- 价格与涨跌幅同排且距离 6px。
- 三主指标标签和值层级明确。
- 卡片 12px 横向内边距、10px 纵向内边距、8px 卡片间距。
- 关注按钮不越界，触控区 44×44px。
- 长名称、缺失数据和阻断风险不造成重叠。
- 个股详情图表失败状态可见且其他 Tab 可操作。

截图写入 `.tmp/mobile-ranking-decision-card-qa/`，不得加入 Git。若内置浏览器健康检查超过 10 秒，仅恢复一次；仍失败则记录工具阻塞，不反复重试。

- [ ] **Step 7: Commit the label change**

Stage only the two Task 5 source/test files。Commit message:

```text
fix: clarify industry method labels
```

- [ ] **Step 8: Record final Git state**

```powershell
git status --short --branch
git log -5 --oneline
```

确认用户原有未提交文件仍未进入本轮提交，并向用户提供分支、提交摘要、验证结果和非破坏性回滚命令。
