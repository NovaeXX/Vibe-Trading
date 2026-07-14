# NOVAE 实时雷达与高倍潜力 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 A 股实时雷达和高倍潜力稳定显示各 100 只真实股票：雷达盘中反映价格、轻量评分和入场状态变化；高倍潜力每日生成并在盘中叠加实时价格。

**Architecture:** 雷达分成“日内轻量刷新”和“完整重排”两条链路。30 秒接口只更新行情相关维度、评分和入场计划；5 分钟完整任务更新全维度并生成候选新排名，前端由用户确认后换序。高倍潜力评分是交易日快照，16:20 自动生成，并在用户首次访问时执行缺口补算；盘中价格由统一可见行情接口刷新，不重算长期投资评分。

**Tech Stack:** 现有 a-stock-data Provider、FastAPI、SQLite jobs/cache、pytest、React 19、Vitest、react-virtual、Lucide React、CSS。

## Stable Scoring

雷达现有权重保持：动量 20、板块强度 15、资金流 15、趋势结构 15、历史表现 15、催化 10、流动性 10。

高倍潜力现有权重保持：行业空间 20、成长质量 20、财务安全 15、估值空间 15、竞争优势 10、催化 10、趋势确认 10。

所有评分响应新增 `score_version`、`calculated_at`、`live_dimensions`、`missing_dimensions` 和 `data_quality`。维度缺失仍按现有透明规则计 0，但页面必须显示缺失，不得把降级结果包装成完整评分。

```python
class RadarLiveRow(ContractModel):
    code: str
    price: float | None
    pct: float | None
    score: float
    score_delta: float
    entry_state: EntryState
    entry_plan: EntryPlan | None
    calculated_at: datetime
    live_dimensions: list[str]
    missing_dimensions: list[str]

class RankingFreshness(ContractModel):
    snapshot_date: date
    calculated_at: datetime
    next_due_at: datetime | None
    state: Literal["fresh", "due", "running", "failed"]
```

---

### Task 1: 固定雷达动态评分合同和回归基线

**Files:**
- Modify: `novae/backend/src/novae_api/models/radar.py`
- Modify: `novae/backend/src/novae_api/scoring/radar.py`
- Modify: `novae/backend/tests/scoring/test_radar.py`
- Modify: `novae/backend/tests/models/test_contracts.py`

- [ ] **Step 1: 写失败测试**：同一股票价格、涨跌幅、成交额变化时，动量 / 流动性、总分和入场状态可以变化；历史表现和催化在轻量刷新中保持不变；缺失维度列表完整。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 将轻量合并实现为纯函数** `merge_live_radar_score(base_row, quote, intraday)`，不在路由里复制评分公式。
- [ ] **Step 4: 为评分版本加常量，例如 `RADAR_SCORE_VERSION = "2026.07-v1"`，响应中可追踪算法版本。
- [ ] **Step 5: 运行测试并提交**。

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/scoring/test_radar.py novae/backend/tests/models/test_contracts.py -q
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/models/radar.py novae/backend/src/novae_api/scoring/radar.py novae/backend/tests/scoring/test_radar.py novae/backend/tests/models/test_contracts.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: version live radar scoring contracts'
```

### Task 2: 实现 30 秒雷达轻量快照和 5 分钟完整重排

**Files:**
- Create: `novae/backend/src/novae_api/services/radar_live.py`
- Modify: `novae/backend/src/novae_api/services/radar_service.py`
- Modify: `novae/backend/src/novae_api/services/ranking_jobs.py`
- Modify: `novae/backend/src/novae_api/api/routes/radar.py`
- Test: `novae/backend/tests/services/test_radar_live.py`
- Modify: `novae/backend/tests/services/test_ranking_jobs.py`
- Modify: `novae/backend/tests/api/test_radar_api.py`

- [ ] **Step 1: 写失败测试**：`GET /api/novae/v1/radar/live?codes=...` 只接受当前 Top100 内代码；批量行情只请求一次；30 秒缓存；完整排名超过 5 分钟标记 due；并发访问只创建一个完整任务。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 实现 `RadarLiveService`**：从最后完整榜单读取静态维度，批量拉行情和可得日内资金数据，计算轻量结果；单只失败返回该行 warning，不拖垮整批。
- [ ] **Step 4: 扩展 `RankingJobService.ensure_due(kind, due_after)`**：只在交易时段为雷达补任务，使用数据库唯一运行锁避免重复；接口读取不等待重任务完成。
- [ ] **Step 5: API 返回 `data`、`freshness`、`refresh_job`，完整重排仍通过新排名提示应用。
- [ ] **Step 6: 运行测试并提交**。

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_radar_live.py novae/backend/tests/services/test_ranking_jobs.py novae/backend/tests/api/test_radar_api.py -q
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/services/radar_live.py novae/backend/src/novae_api/services/radar_service.py novae/backend/src/novae_api/services/ranking_jobs.py novae/backend/src/novae_api/api/routes/radar.py novae/backend/tests/services/test_radar_live.py novae/backend/tests/services/test_ranking_jobs.py novae/backend/tests/api/test_radar_api.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: refresh live radar scores without ranking jumps'
```

### Task 3: 修复高倍潜力首次不可用并加入日频调度

**Files:**
- Create: `novae/backend/src/novae_api/cli/__init__.py`
- Create: `novae/backend/src/novae_api/cli/generate_rankings.py`
- Modify: `novae/backend/src/novae_api/services/multibagger_service.py`
- Modify: `novae/backend/src/novae_api/services/ranking_jobs.py`
- Modify: `novae/backend/src/novae_api/api/routes/multibagger.py`
- Create: `novae/deploy/novae-potential-refresh.service`
- Create: `novae/deploy/novae-potential-refresh.timer`
- Modify: `novae/backend/tests/services/test_multibagger_service.py`
- Modify: `novae/backend/tests/api/test_multibagger_api.py`
- Create: `novae/backend/tests/cli/test_generate_rankings.py`

- [ ] **Step 1: 写失败测试**：无缓存时首次 GET 创建一次补算任务并返回 202 语义状态；已有上一交易日榜单时继续显示旧榜单和“正在更新”；16:20 后只补一次；手动刷新执行真实 POST 任务；失败保留旧榜单。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 实现 `ensure_potential_snapshot()`**：以 A 股交易日和 16:20 为边界，使用持久化 job 状态而不是进程内布尔值。
- [ ] **Step 4: 实现 CLI 和 systemd timer**：工作日 16:20 调用同一服务层，不能绕过评分服务直接写缓存；第二天启动时 catch-up 保底。
- [ ] **Step 5: 运行测试并提交**。

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_multibagger_service.py novae/backend/tests/api/test_multibagger_api.py novae/backend/tests/cli/test_generate_rankings.py -q
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/cli novae/backend/src/novae_api/services/multibagger_service.py novae/backend/src/novae_api/services/ranking_jobs.py novae/backend/src/novae_api/api/routes/multibagger.py novae/deploy/novae-potential-refresh.service novae/deploy/novae-potential-refresh.timer novae/backend/tests/services/test_multibagger_service.py novae/backend/tests/api/test_multibagger_api.py novae/backend/tests/cli/test_generate_rankings.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'fix: generate and retain daily multibagger rankings'
```

### Task 4: 前端合并动态行数据与入场状态筛选

**Files:**
- Create: `novae/frontend/src/hooks/useRadarLive.ts`
- Create: `novae/frontend/src/hooks/useRadarLive.test.tsx`
- Modify: `novae/frontend/src/hooks/useRankingFeed.ts`
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/lib/ranking.ts`
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`
- Modify: `novae/frontend/src/components/ranking/FilterBar.tsx`

- [ ] **Step 1: 写失败测试**：30 秒后同一行价格 / 总分 / 入场状态更新；排名不因轻量刷新跳动；完整榜单有变化时出现“应用新排名”；入场状态支持多选筛选并可清空；刷新失败保留旧值与时间。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 实现 `useRadarLive`**：页面可见时轮询，隐藏时暂停，恢复时立即请求；只请求当前可见 / 已筛选的代码；用 `(market, symbol)` 合并，不改 `rank`。
- [ ] **Step 4: 修复 `useRankingFeed` fingerprint**：完整快照与动态行情分离，避免“排名相同就忽略所有行字段”或“价格变化触发换序”。
- [ ] **Step 5: 实现入场状态筛选**，文案使用“可观察 / 等待确认 / 接近入场 / 暂不介入”等现有中文语义。
- [ ] **Step 6: 运行测试并提交**。

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run src/hooks/useRadarLive.test.tsx src/pages/Radar.test.tsx
& 'E:\AI\git\Git\cmd\git.exe' add novae/frontend/src/hooks/useRadarLive.ts novae/frontend/src/hooks/useRadarLive.test.tsx novae/frontend/src/hooks/useRankingFeed.ts novae/frontend/src/lib/api.ts novae/frontend/src/lib/ranking.ts novae/frontend/src/pages/Radar.tsx novae/frontend/src/pages/Radar.test.tsx novae/frontend/src/components/ranking/FilterBar.tsx
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: show live radar scores and entry filters'
```

### Task 5: Top100 表格排序和移动卡片体验

**Files:**
- Modify: `novae/frontend/src/components/ranking/RankingTable.tsx`
- Modify: `novae/frontend/src/components/ranking/RankingTable.test.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.tsx`
- Create: `novae/frontend/src/components/ranking/MobileRankingList.test.tsx`
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Multibagger.tsx`
- Modify: `novae/frontend/src/pages/Multibagger.test.tsx`
- Modify: `novae/frontend/src/styles.css`

- [ ] **Step 1: 调用 `product-design:image-to-code`**，检查深色视觉、字号、桌面高密度列表和移动触控路径。
- [ ] **Step 2: 写失败测试**：评分、涨跌幅、确信度、历史胜率、数据完整度等关键列可排序；排序状态可清除；360px 使用卡片而非宽表；卡片显示排名、股票、价格、核心评分、状态、自选和详情入口。
- [ ] **Step 3: 运行测试并确认失败**。
- [ ] **Step 4: 实现桌面虚拟表格与移动卡片两种渲染**：数据源和筛选状态共用；不通过 CSS 把整张表缩小。移动卡片可纵向滚动，页面无横向滚动。
- [ ] **Step 5: 高倍潜力状态明确区分“尚未生成 / 正在生成 / 沿用昨日 / 生成失败”，评分旁展示快照日期，价格旁展示行情时间。
- [ ] **Step 6: 运行测试、构建并提交**。

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run src/components/ranking/RankingTable.test.tsx src/components/ranking/MobileRankingList.test.tsx src/pages/Radar.test.tsx src/pages/Multibagger.test.tsx
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend run build
& 'E:\AI\git\Git\cmd\git.exe' add novae/frontend/src/components/ranking/RankingTable.tsx novae/frontend/src/components/ranking/RankingTable.test.tsx novae/frontend/src/components/ranking/MobileRankingList.tsx novae/frontend/src/components/ranking/MobileRankingList.test.tsx novae/frontend/src/pages/Radar.tsx novae/frontend/src/pages/Multibagger.tsx novae/frontend/src/pages/Multibagger.test.tsx novae/frontend/src/styles.css
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: add sortable desktop and mobile ranking views'
```

### Task 6: 评分真实性和稳定性回归

- [ ] 后端完整测试；前端完整测试和生产构建。
- [ ] 用固定股票连续采集至少 3 次盘中快照，证实价格变化会更新相关评分，静态维度不会无故漂移。
- [ ] 盘前、盘中、午休、盘后分别检查时间语义；非交易时段不伪装 30 秒实时。
- [ ] 验证 Top100 无重复代码、无样例行、每个缺失维度都有可见说明。
- [ ] 验证高倍潜力定时器、首次补算、手动刷新三条路径落到同一 job，失败时旧榜单仍可读。
