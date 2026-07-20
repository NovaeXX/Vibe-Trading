# NOVAE Mobile Decision, Portfolio, News Workspace Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` and complete tasks in order. Every behavior change starts with a failing test.

**Goal:** 统一移动榜单决策卡、稳定雷达操作建议、让任意自选和持仓获得确定性决策快照，并将日报改为 08:30 单次生成与四类新闻浏览。

**Architecture:** 保留雷达基础评分和五维诊股边界。新增按代码计算的轻量决策快照，复用现有行情、日 K、ATR/RSI 和入场计划；前端将后端细粒度状态映射为四个用户状态。日报页面只读，服务器定时命令负责早盘生成。产业目录通过聚合定义减少全球层重复分类。

**Tech Stack:** FastAPI、Pydantic、SQLite、systemd timer、React 19、TypeScript、TanStack Virtual、Vitest、pytest、现有 NOVAE CSS 设计系统。

---

## Global Constraints

- 不修改或提交既存 `design-qa.md`、`.pnpm-store/`、`.tmp/`、`.python-deps/`、`pnpm-lock.yaml`、`pnpm-workspace.yaml`。
- 确定性决策快照不调用 Codex；五维诊股仍由用户手动触发。
- 不用样例值补缺失行情，不将技术异常包装为投资建议。
- 360px、390px、430px 均需验收；小于 360px 允许主指标间距从 24px 降为 12px。
- 每个稳定阶段单独提交，提交前只暂存该阶段文件。

## Task 1: 状态收敛与容错

**Files:**
- Modify: `novae/backend/src/novae_api/scoring/radar_timing.py`
- Modify: `novae/backend/src/novae_api/services/radar_timing_state.py`
- Modify: `novae/backend/tests/scoring/test_radar_timing.py`
- Modify: `novae/backend/tests/services/test_radar_timing_state.py`
- Modify: `novae/frontend/src/lib/ranking.ts`
- Modify: `novae/frontend/src/components/ranking/FilterBar.tsx`
- Modify: corresponding frontend tests

- [ ] 写失败测试：非核心盘中字段缺失不会直接返回 `insufficient_data`。
- [ ] 写失败测试：短时缺失保留最后稳定状态 90 秒，持续缺失才返回数据异常。
- [ ] 将盘中评分改为按可用权重归一化；核心字段仅保留价格、技术快照和交易计划。
- [ ] 新增四类用户状态映射和分组筛选，移除“数据不足”筛选项。
- [ ] 运行后端 timing 测试和前端 ranking/filter 测试。
- [ ] Commit: `fix: stabilize radar action recommendations`

## Task 2: 按代码决策快照

**Files:**
- Add: `novae/backend/src/novae_api/models/decision.py`
- Add: `novae/backend/src/novae_api/services/decision_snapshot.py`
- Add/Modify: stock decision API route and router registration
- Add: backend service and API tests
- Modify: `novae/frontend/src/lib/api.ts`

- [ ] 定义快照模型：身份、行情、机会分、技术快照、入场计划、风险和数据时间。
- [ ] 复用现有 A 股行情、日 K、`TechnicalIndicatorService`、ATR/RSI 策略和入场计划。
- [ ] 加入行情短缓存和日线缓存；接口不接受也不解析 AI 配置。
- [ ] 提供单股票接口及批量接口，批量接口对单个失败返回明确缺失原因而非整体失败。
- [ ] 写 API 测试，证明任意合法 A 股代码不依赖雷达前 100 名。
- [ ] Commit: `feat: add deterministic stock decision snapshots`

## Task 3: 自选与持仓数据链路

**Files:**
- Modify: `novae/frontend/src/pages/Watchlist.tsx`
- Modify: `novae/frontend/src/pages/Watchlist.test.tsx`
- Modify: watchlist context only if an explicit add operation is missing

- [ ] 写失败测试：保存持仓后自动加入自选并立即请求决策快照。
- [ ] 为雷达/潜力榜缺失的自选和持仓批量补决策快照。
- [ ] 删除可见“来源”列；全部和仅关注视图改为机会分、价格/涨跌、操作建议。
- [ ] 持仓视图独占数量、成本、市值、盈亏，并保留手动诊股、编辑、删除。
- [ ] 将移动排序入口传入 `FilterBar.mobileSort`，隐藏列表内部旧排序条。
- [ ] Commit: `feat: enrich watchlist and portfolio decisions`

## Task 4: 共享移动卡片视觉结构

**Files:**
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.test.tsx`
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Multibagger.tsx`
- Modify: page tests
- Modify: `novae/frontend/src/styles.css`

- [ ] 扩展移动布局契约，支持普通卡片和持仓扩展卡片的固定虚拟高度。
- [ ] 第一行改为序号、名称+代码、右侧收藏按钮，取消 44px 空标题行。
- [ ] 主指标顺序统一为机会分、价格/涨跌、操作建议。
- [ ] 375px 以上设置 24px 列间距；小于 360px 使用 12px。
- [ ] 为价格最大值和两行建议增加宽度与换行测试。
- [ ] 运行移动组件和三个页面的 focused tests。
- [ ] Commit: `feat: refine mobile ranking decision cards`

## Task 5: 日报触发与四类新闻

**Files:**
- Modify: `novae/frontend/src/pages/DailyReport.tsx`
- Modify: `novae/frontend/src/pages/DailyReport.test.tsx`
- Modify: `novae/frontend/src/components/report/NewsReport.tsx`
- Modify/Add: report component tests
- Modify: `novae/frontend/src/styles.css`
- Add: backend scheduled-report command and tests
- Add: `novae/deploy/novae-daily-report.service`
- Add: `novae/deploy/novae-daily-report.timer`

- [ ] 写失败测试：页面挂载只读取最新日报，不调用 `ensure`。
- [ ] 实现四类标签：政策宏观、产业公司、资本市场、大宗跨市；默认全部。
- [ ] 标签切换只改变可见事件，不重复请求和生成报告。
- [ ] 压缩移动页头，使新闻阅读区占满剩余视口，分类栏吸顶。
- [ ] 新增 08:30 命令：检查交易日、当天记录和进行中任务后再生成。
- [ ] systemd timer 使用 `Asia/Shanghai` 语义并启用持久化补偿，但补偿执行仍受 08:30 单次守卫限制。
- [ ] Commit: `feat: schedule and categorize daily news reports`

## Task 6: 全球产业分类合并

**Files:**
- Modify: `novae/backend/src/novae_api/data/industry_catalog.v1.json`
- Modify: catalog/index tests
- Modify frontend tests only if labels change

- [ ] 新增或调整“高速光互联”“商业航天与卫星”“新能源产业链”聚合定义。
- [ ] 全球产业列表只引用聚合项；AI 八类及详情细分项保持不变。
- [ ] 验证聚合成分、四市场顺序和详情可追溯性。
- [ ] Commit: `feat: consolidate global industry groups`

## Task 7: 集成验证、算法说明与部署

**Files:**
- Add: `docs/radar-action-strategy.md`
- Modify: deployment documentation if required

- [ ] 运行后端完整 pytest。
- [ ] 运行前端完整 Vitest、TypeScript 检查和生产构建。
- [ ] 使用关闭热更新的静态预览，批量验证桌面及 360/390/430px 关键页面。
- [ ] 检查日报定时单次守卫、持仓立即评分和雷达短时字段缺失场景。
- [ ] 文档列明基础机会分、盘中修正、ATR/RSI、风险闸门、四类操作建议及稳定规则。
- [ ] 部署到生产服务器，验证 API、主页、systemd service/timer 和公开访问。
- [ ] Commit: `docs: document radar action strategy`

