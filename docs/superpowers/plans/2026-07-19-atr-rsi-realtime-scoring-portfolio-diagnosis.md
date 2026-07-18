# NOVAE ATR/RSI Realtime Scoring, Portfolio Diagnosis, and Backtest Implementation Plan

> 当前环境未加载 `writing-plans`，本计划按 Superpowers 的同等要求手工编写。实施采用测试先行、阶段提交，并严格排除工作区既有未提交文件。

**Goal:** 在现有 NOVAE A 股观察台中落地 ATR/RSI 双层实时评分、明确入场信号、手动持仓与五维诊股、AI 产业链综合指数和回测基础框架。

**Architecture:** 保留现有七维雷达和风险闸门，新增独立技术策略快照作为影子版本；日线指标按交易日缓存，盘中只基于实时行情生成有界修正。持仓与关注分表，诊股由用户主动触发且结构化结果不依赖 AI。AI 产业链综合指数由后端根据有效子指数计算，前端只负责展示。

**Tech Stack:** FastAPI、Pydantic、SQLite、pytest、pandas、stockstats、React 19、TypeScript、Vitest、Testing Library、TanStack Virtual、Lucide、现有 NOVAE CSS。

---

## Global Constraints

- 不修改或提交 `design-qa.md`、`.pnpm-store/`、`.tmp/`、`novae/frontend/pnpm-lock.yaml`、`novae/frontend/pnpm-workspace.yaml`。
- 新评分先以影子字段进入接口；现有正式 `score` 保持兼容。
- 指标公式交给 `stockstats`；业务代码只组合信号和阈值。
- 日 K 指标不在 30 秒轮询中重复计算。
- 数据缺失必须降级，不允许用样例值、零值或随机值补齐。
- 每个稳定阶段只提交该阶段文件。
- 移动端继续使用现有 NOVAE 令牌和 Lucide 图标。

## Task 1: Technical Indicator Contract and Cache

**Files:**
- Modify: `novae/backend/pyproject.toml`
- Modify: `novae/backend/src/novae_api/models/radar.py`
- Create: `novae/backend/src/novae_api/services/technical_indicators.py`
- Create: `novae/backend/tests/services/test_technical_indicators.py`
- Modify: `novae/backend/tests/models/test_contracts.py`

- [ ] 写失败测试，覆盖 60/260 根日 K、完整交易日裁剪、RSI14、ATR14、MA20/60/200、趋势状态、ATR 通道和缓存命中。
- [ ] 添加 `pandas` 与 `stockstats` 依赖。
- [ ] 新增 `TrendState`、扩展 `TechnicalSnapshot`，保留现有字段兼容。
- [ ] 实现 `TechnicalIndicatorService`，按 `symbol + trade_date + bars fingerprint` 缓存。
- [ ] 对照 `stockstats` 官方输出验证 ATR 使用 SMMA、RSI 使用 14 周期。
- [ ] 运行服务和模型测试并提交。

## Task 2: Strategy Score, Market Heat, and Trade Plan

**Files:**
- Create: `novae/backend/src/novae_api/scoring/technical_strategy.py`
- Create: `novae/backend/src/novae_api/scoring/market_heat.py`
- Modify: `novae/backend/src/novae_api/scoring/radar.py`
- Modify: `novae/backend/src/novae_api/scoring/radar_timing.py`
- Modify: `novae/backend/src/novae_api/models/radar.py`
- Create: `novae/backend/tests/scoring/test_technical_strategy.py`
- Create: `novae/backend/tests/scoring/test_market_heat.py`
- Modify: `novae/backend/tests/scoring/test_radar.py`
- Modify: `novae/backend/tests/scoring/test_radar_timing.py`

- [ ] 写失败测试锁定技术子分 45/25/20/10、空头超卖不入场、趋势回踩、放量突破、ATR 买入区、初始止损、2R 目标和保本胜率。
- [ ] 写市场热度测试，覆盖宽度、中位涨幅、涨跌停/炸板、缺失权重归一化和覆盖不足降级。
- [ ] 新增基础价值分、盘中机会分、当前机会分、盘中修正和市场热度模型。
- [ ] 当前机会分按 75/25 合成并限制在基础分 ±8。
- [ ] 将入场状态收敛为风险阻断、入场条件已满足、接近计划买点、等待回踩、暂不参与；保留旧枚举值兼容迁移。
- [ ] 运行评分测试并提交。

## Task 3: Radar Shadow Integration and Realtime Stability

**Files:**
- Modify: `novae/backend/src/novae_api/services/radar_service.py`
- Modify: `novae/backend/src/novae_api/services/radar_live.py`
- Modify: `novae/backend/src/novae_api/services/radar_timing_state.py`
- Modify: `novae/backend/src/novae_api/api/routes/radar.py`
- Modify: `novae/backend/tests/services/test_radar_service.py`
- Modify: `novae/backend/tests/services/test_radar_live.py`
- Modify: `novae/backend/tests/services/test_radar_timing_state.py`
- Modify: `novae/backend/tests/api/test_radar_api.py`

- [ ] 先写失败测试：正式分不变、影子基础分按日稳定、盘中分实时变化、修正不超过 8、普通升级连续两次、风险立即降级。
- [ ] 雷达生成时裁剪未完成日 K，调用指标服务和技术子分。
- [ ] 从全市场快照计算市场热度并放入 `RadarRanking`。
- [ ] 盘中报价应用后生成当前机会分和新版状态；实时响应按当前机会分重新排名，但保留旧排名变化兼容。
- [ ] 缺少实时报价时冻结盘中修正，保留基础价值分。
- [ ] 运行雷达服务/API 回归并提交。

## Task 4: Portfolio Storage and API

**Files:**
- Modify: `novae/backend/src/novae_api/storage/schema.py`
- Create: `novae/backend/src/novae_api/storage/portfolios.py`
- Create: `novae/backend/src/novae_api/models/portfolio.py`
- Create: `novae/backend/src/novae_api/api/routes/portfolios.py`
- Modify: `novae/backend/src/novae_api/main.py`
- Create: `novae/backend/tests/storage/test_portfolios.py`
- Create: `novae/backend/tests/api/test_portfolios_api.py`
- Modify: `novae/backend/tests/storage/test_database.py`

- [ ] 写迁移、CRUD、用户隔离、代码校验、数量/成本校验和行情计算测试。
- [ ] Schema 升级并新增 `portfolio_positions`，不改动 `watchlist_items`。
- [ ] 实现添加、修改、删除、列表接口。
- [ ] 列表合并腾讯实时价，计算持有市值、浮盈亏和收益率；行情缺失时保留持仓原始字段并标记不可用。
- [ ] 运行存储/API 测试并提交。

## Task 5: Deterministic Five-Dimension Diagnosis

**Files:**
- Create: `novae/backend/src/novae_api/models/diagnosis.py`
- Create: `novae/backend/src/novae_api/services/diagnosis.py`
- Create: `novae/backend/src/novae_api/api/routes/diagnosis.py`
- Modify: `novae/backend/src/novae_api/main.py`
- Create: `novae/backend/tests/services/test_diagnosis.py`
- Create: `novae/backend/tests/api/test_diagnosis_api.py`

- [ ] 写失败测试，覆盖技术、消息、资金、财务、估值五维输出及部分数据失败降级。
- [ ] 技术维度复用 Task 1/2，不复制公式。
- [ ] 消息维度复用公告全文与新闻事件；资金维度复用资金流、龙虎榜、融资融券可用数据；财务/估值复用 `FundamentalsService`。
- [ ] 每维输出分数、结论、最多三条证据、时间和完整度。
- [ ] `POST /stocks/{code}/diagnosis` 仅在用户点击时执行，并缓存最近成功结果。
- [ ] AI 未配置时仍返回完整结构化结果；AI 文案增强留在可选字段。
- [ ] 运行诊股测试并提交。

## Task 6: AI Chain Aggregate and Flat Browser

**Files:**
- Modify: `novae/backend/src/novae_api/models/global_observation.py`
- Modify: `novae/backend/src/novae_api/services/industry_index.py`
- Modify: `novae/backend/src/novae_api/services/global_observation.py`
- Modify: `novae/backend/tests/services/test_global_observation.py`
- Modify: `novae/backend/tests/models/test_global_observation_contracts.py`
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/pages/MarketOverview.tsx`
- Modify: `novae/frontend/src/pages/MarketOverview.test.tsx`
- Modify: `novae/frontend/src/components/observation/AiIndustryBrowser.tsx`
- Modify: `novae/frontend/src/components/observation/AiIndustryBrowser.test.tsx`
- Modify: `novae/frontend/src/styles.css`

- [ ] 写失败测试：后端返回综合指数；覆盖不足不输出假值；前端无左侧分类栏和重复分类标题。
- [ ] 按现有目录顺序和有效覆盖计算 `ai_chain_index`，前端不临时平均。
- [ ] AI 页顶部显示综合指数卡，随后扁平展示 27 个子指数。
- [ ] 保留详情、市场 Tab 和子指数成分股加入自选能力。
- [ ] 运行后端/前端目标测试并提交。

## Task 7: Radar, Portfolio, and Diagnosis Frontend

**Files:**
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/lib/ranking.ts`
- Modify: `novae/frontend/src/components/ranking/FilterBar.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.tsx`
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Watchlist.tsx`
- Create: `novae/frontend/src/components/watchlist/PortfolioDialog.tsx`
- Create: `novae/frontend/src/components/stock/DiagnosisPanel.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Modify: `novae/frontend/src/styles.css`
- Modify/Create corresponding `*.test.tsx`

- [ ] 写失败测试锁定“当前机会分”“入场条件已满足”、入场快捷筛选和移动卡片单一状态。
- [ ] 更新接口类型，兼容旧缓存没有影子字段的情况。
- [ ] 自选股增加“全部/持仓/仅关注”、添加持仓、编辑成本数量、删除持仓。
- [ ] 个股详情增加按需“开始诊股”，展示结论、交易计划、RSI/ATR 和五维证据。
- [ ] 公式与来源进入 `i`，PC 悬停、移动点击。
- [ ] 修正三类移动卡片顶部对齐、代码/涨跌同行和关注按钮边界。
- [ ] 运行目标组件、页面测试并提交。

## Task 8: Backtest Foundation

**Files:**
- Create: `novae/backend/src/novae_api/models/backtest.py`
- Create: `novae/backend/src/novae_api/services/strategy_backtest.py`
- Create: `novae/backend/tests/services/test_strategy_backtest.py`

- [ ] 写失败测试，证明没有未来数据、分别统计 1/3/5 日结果、最大不利波动、最大回撤和信号数量。
- [ ] 回测复用技术指标与交易计划服务，不建立第二套公式。
- [ ] 支持比较 `legacy` 与 `atr-rsi-v1-shadow`，输出是否达到升级门槛。
- [ ] 本轮只提供服务和测试，不自动切换正式策略。
- [ ] 运行测试并提交。

## Task 9: Full Verification and Visual QA

- [ ] 后端完整 `pytest`。
- [ ] 前端完整 Vitest 和生产构建。
- [ ] 静态预览下批量检查 `390x844`、`430x932`、`768x1024`、`1440x900`。
- [ ] 对照现有截图检查榜单卡片、AI 产业链、自选持仓和诊股详情。
- [ ] 核对 `/radar` 真实数据中基础分、盘中分、当前机会分、状态、RSI 和 ATR。
- [ ] 核对用户原有未提交文件未进入任何提交。
- [ ] 输出分支、提交、验证结果、部署影响和非破坏性回滚方式。
