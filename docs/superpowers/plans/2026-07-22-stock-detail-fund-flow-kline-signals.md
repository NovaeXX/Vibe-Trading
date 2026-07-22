# NOVAE Stock Detail and Kline Signals Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 让自选股可稳定进入统一个股详情，补齐资金分与历史信号解释，并在日 K 图中以无浮层静态标记展示可复核的趋势信号。

**Architecture:** 后端继续以日 K、资金流和现有评分服务为唯一事实来源，在决策快照中补齐维度分与历史表现；K 线接口只返回规则化信号，不把图表展示逻辑写进后端。前端统一使用 `StockDrawer` 展示雷达、高倍潜力和自选股详情，并把列表收敛为决策所需信息。

**Tech Stack:** FastAPI、Pydantic、stockstats、React、TypeScript、ECharts、Vitest、pytest。

---

## Task 1: 明确历史信号可靠性

**Files:**
- Modify: `novae/backend/src/novae_backend/models/radar.py`
- Modify: `novae/backend/src/novae_backend/scoring/confidence.py`
- Modify: `novae/backend/tests/test_confidence_scoring.py`

- [ ] 先增加测试：样本少于 10 条不显示胜率，10-29 条显示试算胜率但标记“低可靠”，30 条及以上标记“可靠”。
- [ ] 在 `HistoricalPerformance` 增加 `reliability` 与 `minimum_required`，保持原有 30 条样本才进入评分的规则。
- [ ] 运行 `pytest novae/backend/tests/test_confidence_scoring.py -q`，确认测试通过。

## Task 2: 为任意自选股补齐全市场资金分

**Files:**
- Create: `novae/backend/src/novae_backend/services/fund_flow_score.py`
- Modify: `novae/backend/src/novae_backend/services/decision_snapshot.py`
- Modify: `novae/backend/src/novae_backend/models/decision.py`
- Modify: `novae/backend/src/novae_backend/api/routes/decision.py`
- Modify: `novae/backend/tests/test_decision_snapshot.py`

- [ ] 先增加测试：决策快照必须返回 `dimension_scores.fund_flow`；上游资金数据失败时仅返回警告，不阻断详情。
- [ ] 基于全市场主力净流入额 60% + 净流入占比 40% 的分位数计算资金分，避免按自选股小样本相对排名。
- [ ] 将资金分和历史表现写入 `DecisionSnapshot`，沿用 60 秒缓存并保留非阻断降级。
- [ ] 运行决策快照和资金服务测试。

## Task 3: 生成无未来函数的日 K 信号

**Files:**
- Modify: `novae/backend/src/novae_backend/models/market.py`
- Create: `novae/backend/src/novae_backend/services/kline_signals.py`
- Modify: `novae/backend/src/novae_backend/services/kline_service.py`
- Create: `novae/backend/tests/test_kline_signals.py`
- Modify: `novae/backend/tests/test_kline_service.py`

- [ ] 先用固定 K 线序列测试四类信号：趋势企稳、多头确认、警惕回撤、趋势转弱。
- [ ] 使用 stockstats 一次性计算 MA5/10/20、RSI14、ATR14；任何一天只能使用当天及以前数据。
- [ ] 同类信号设置 10 个交易日冷却，同日冲突按“趋势转弱 > 警惕回撤 > 多头确认 > 趋势企稳”保留一条，最多返回最近 12 条。
- [ ] 仅在日 K 接口返回信号，分钟周期不生成。
- [ ] 运行 K 线信号与接口测试。

## Task 4: 统一自选股和详情页数据结构

**Files:**
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/pages/Watchlist.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.test.tsx`
- Modify: `novae/frontend/src/pages/Watchlist.test.tsx`

- [ ] 先增加测试：只有决策快照的自选股也能点击打开详情，并展示资金分和历史可靠性。
- [ ] `StockDrawer` 接受雷达、高倍潜力、决策快照三种来源，缺字段时展示明确原因，不伪造数据。
- [ ] 将“交易区间暂不完整”改为具体状态：条件尚未形成、风险不通过、数据确实缺失。
- [ ] 在评分详情中承接置信度、历史表现、资金分、市值与风险信息。
- [ ] 运行相关 Vitest。

## Task 5: 收敛雷达表头并升级 K 线视觉

**Files:**
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/components/stock/KlineChart.tsx`
- Modify: `novae/frontend/src/components/stock/klineMath.ts`
- Modify: `novae/frontend/src/components/stock/KlineChart.test.tsx`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`

- [ ] PC 雷达仅保留排名、股票、价格/涨跌、机会分、板块、操作建议和走势，其他评分移到详情页。
- [ ] 设置 MA5 白、MA10 黄、MA20 芭比粉、MA30 绿、MA60 蓝，并保持 tooltip 关闭。
- [ ] 在对应日 K 上方或下方展示静态信号标签，避免遮挡蜡烛和均线；移动端点击 K 线不弹浮层。
- [ ] 运行前端组件与页面测试。

## Task 6: 全量验证、视觉验收、提交与部署

**Files:**
- Modify only if verification exposes defects.

- [ ] 运行后端目标测试和完整测试集。
- [ ] 运行前端 Vitest、TypeScript 检查和生产构建。
- [ ] 启动关闭热更新的静态预览；内置浏览器健康检查最多 10 秒且只恢复一次。
- [ ] 批量检查 PC 雷达、自选股详情、移动端详情和 K 线关键状态截图；如浏览器通道失败，明确记录未完成的视觉风险。
- [ ] 展示拟提交文件，排除用户既有文件，分阶段提交。
- [ ] 部署到云服务器，检查 `/api/novae/health`、自选股决策快照和生产页面静态资源。

