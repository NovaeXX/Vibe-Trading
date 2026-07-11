# NOVAE A股 MVP Implementation Plan

> 设计依据：`docs/superpowers/specs/2026-07-12-novae-a-share-mvp-design.md`

**Goal:** 在当前仓库新增运行时独立的 NOVAE A股应用，在 `/catdesk/` 完成验收后替换服务器根入口。

**Architecture:** `novae/frontend` 使用 React + TypeScript + Vite + ECharts；`novae/backend` 使用 FastAPI + SQLite WAL。后端通过独立 provider 契约访问 `a-stock-data`、NOVAE NEWS 和 Codex，不导入 Vibe 运行时。

**Primary stack:** Python 3.11+、FastAPI、Pydantic、httpx、pandas、numpy、React 19、TypeScript、Vite、ECharts、Vitest、pytest、Playwright。

**Branch:** `feature/novae-a-share-mvp`

## 0. 执行规则与安全检查点

- 每个任务先写失败测试，再实现最小代码使测试通过。
- 每个稳定任务单独 commit，提交前检查暂存文件列表。
- 不修改或删除现有 `agent/`、`frontend/` 和服务器旧项目。
- 不把生产凭据复制到仓库、测试或日志。
- 本地项目目录固定为 `novae/`，服务器目录固定为 `/opt/novae`。
- 本地 Python 使用 `E:\AI\python\python.exe`，Node 使用 `E:\AI\node.js\node.exe` 与 `npm.cmd`。
- 服务器配置修改前创建带时间戳备份。
- 修改 news-web systemd 配置、轮换凭据、替换 Nginx 根入口前必须再次向用户确认。
- 根入口切换不属于普通代码部署；只有 `/catdesk/` 验收完成后才能执行。

## Task 1: 创建独立应用骨架

**Files:**

- Create: `novae/README.md`
- Create: `novae/.gitignore`
- Create: `novae/backend/pyproject.toml`
- Create: `novae/backend/src/novae_api/__init__.py`
- Create: `novae/backend/src/novae_api/main.py`
- Create: `novae/backend/src/novae_api/config.py`
- Create: `novae/backend/src/novae_api/api/routes/health.py`
- Create: `novae/backend/tests/test_health.py`
- Create: `novae/frontend/package.json`
- Create: `novae/frontend/tsconfig.json`
- Create: `novae/frontend/vite.config.ts`
- Create: `novae/frontend/vitest.config.ts`
- Create: `novae/frontend/index.html`
- Create: `novae/frontend/src/main.tsx`
- Create: `novae/frontend/src/app/App.tsx`
- Create: `novae/frontend/src/app/App.test.tsx`
- Create: `novae/frontend/src/styles.css`

**Steps:**

1. 后端测试先断言 `/api/novae/v1/health` 返回 `ok/version/time`，当前应失败。
2. 建立最小 FastAPI 应用、配置对象和健康路由。
3. 前端测试先断言品牌 `NOVAE`、五个一级入口和市场状态区存在，当前应失败。
4. 建立 React 应用壳，不实现业务页面。
5. 设置 Vite 代理 `/api/novae` 到本地后端。
6. 提供 `.env.example`，仅包含变量名和无敏感默认值。

**Verify:**

```powershell
E:\AI\python\python.exe -m venv novae\backend\.venv
novae\backend\.venv\Scripts\python.exe -m pip install -e "novae\backend[dev]"
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\test_health.py -q
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend install
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend test -- --run
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend run build
```

**Commit:** `feat: scaffold independent NOVAE application`

## Task 2: 定义公共数据契约与 SQLite 存储

**Files:**

- Create: `novae/backend/src/novae_api/models/common.py`
- Create: `novae/backend/src/novae_api/models/market.py`
- Create: `novae/backend/src/novae_api/models/ranking.py`
- Create: `novae/backend/src/novae_api/models/report.py`
- Create: `novae/backend/src/novae_api/storage/database.py`
- Create: `novae/backend/src/novae_api/storage/schema.py`
- Create: `novae/backend/src/novae_api/storage/jobs.py`
- Create: `novae/backend/tests/storage/test_database.py`
- Create: `novae/backend/tests/storage/test_jobs.py`

**Contracts:**

- `DataMeta`: source、as_of、trade_date、market_phase、cache_state、warnings。
- `Quote`: code、name、price、pct、volume、amount、turnover。
- `KlineBar`: timestamp、open、high、low、close、volume。
- `RankingRow`: score、confidence、risk_gate、factors、missing_fields。
- `JobState`: queued/running/succeeded/failed、started_at、finished_at、error。

**Schema:**

- `schema_meta`
- `jobs`
- `watchlists`
- `watchlist_items`
- `report_versions`
- `auth_sessions`
- `cache_meta`

**Steps:**

1. 测试先断言数据库创建后启用 WAL、外键和 busy timeout。
2. 测试同类刷新任务只能存在一个 running 记录。
3. 实现显式 schema version 和幂等迁移。
4. 所有时间以带时区 ISO 字符串存储。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\storage -q
```

**Commit:** `feat: add NOVAE contracts and SQLite storage`

## Task 3: 建立独立 a-stock-data Provider 边界

**Files:**

- Create: `novae/backend/src/novae_api/providers/base.py`
- Create: `novae/backend/src/novae_api/providers/registry.py`
- Create: `novae/backend/src/novae_api/providers/astock/symbols.py`
- Create: `novae/backend/src/novae_api/providers/astock/tencent.py`
- Create: `novae/backend/src/novae_api/providers/astock/mootdx.py`
- Create: `novae/backend/src/novae_api/providers/astock/eastmoney.py`
- Create: `novae/backend/src/novae_api/providers/astock/ths.py`
- Create: `novae/backend/src/novae_api/providers/astock/cninfo.py`
- Create: `novae/backend/src/novae_api/providers/astock/router.py`
- Create: `novae/backend/src/novae_api/services/trading_calendar.py`
- Create: `novae/backend/tests/providers/fixtures/*.json`
- Create: `novae/backend/tests/providers/test_router.py`
- Create: `novae/backend/tests/providers/test_source_fallback.py`
- Create: `novae/backend/tests/services/test_trading_calendar.py`

**Steps:**

1. 先测试股票代码规范化、市场识别和北交所/ETF排除。
2. 先测试行情优先级：腾讯/mootdx 成功时不得调用东方财富。
3. 先测试东方财富共享节流、超时和熔断。
4. 从现有实现迁移最小必要逻辑，但禁止导入 `agent` 或 `backtest` 包。
5. Provider 统一返回结构化对象，不把第三方原始字段传到页面。
6. 交易日历覆盖工作日、节假日、盘前、盘中、收盘后和休市。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\providers novae\backend\tests\services\test_trading_calendar.py -q
rg -n "from (agent|backtest)|import (agent|backtest)" novae\backend\src
```

第二条命令必须无输出。

**Commit:** `feat: add independent a-stock-data provider routing`

## Task 4: 实现市场总览与首屏

**Files:**

- Create: `novae/backend/src/novae_api/services/market_overview.py`
- Create: `novae/backend/src/novae_api/api/routes/market.py`
- Create: `novae/backend/tests/services/test_market_overview.py`
- Create: `novae/backend/tests/api/test_market_api.py`
- Create: `novae/frontend/src/pages/MarketOverview.tsx`
- Create: `novae/frontend/src/pages/MarketOverview.test.tsx`
- Create: `novae/frontend/src/components/market/MarketStatusBar.tsx`
- Create: `novae/frontend/src/components/market/IndexStrip.tsx`
- Create: `novae/frontend/src/components/market/BoardTable.tsx`
- Create: `novae/frontend/src/components/market/SentimentPanel.tsx`
- Create: `novae/frontend/src/lib/api.ts`

**Endpoint:** `GET /api/novae/v1/market/overview`

**Steps:**

1. 用固定 provider 测试指数、行业、概念、涨跌停、情绪部分失败时仍返回 200。
2. 测试盘前返回最近收盘数据且元数据标记 `previous_close`。
3. 实现轻重缓存和 warnings。
4. 前端先测试加载、成功、部分失败、数据过期四种状态。
5. 页面打开立即请求缓存，后台 30 秒刷新；隐藏标签页时暂停。
6. 点击板块写入导航筛选状态并跳到实时雷达。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\services\test_market_overview.py novae\backend\tests\api\test_market_api.py -q
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend test -- --run MarketOverview
```

**Commit:** `feat: add A-share market overview`

## Task 5: 实现全市场股票池、基础过滤与任务缓存

**Files:**

- Create: `novae/backend/src/novae_api/services/universe.py`
- Create: `novae/backend/src/novae_api/services/eligibility.py`
- Create: `novae/backend/src/novae_api/services/quote_cache.py`
- Create: `novae/backend/src/novae_api/services/ranking_jobs.py`
- Create: `novae/backend/src/novae_api/api/routes/jobs.py`
- Create: `novae/backend/tests/services/test_universe.py`
- Create: `novae/backend/tests/services/test_eligibility.py`
- Create: `novae/backend/tests/services/test_ranking_jobs.py`
- Create: `novae/backend/tests/performance/test_universe_pipeline.py`

**Steps:**

1. 使用 5000 行合成真实结构数据测试过滤：ST、退市、停牌、新股、低流动性、北交所、ETF。
2. 测试缺失价格不被转换成 0。
3. 实现批量股票主数据与报价快照。
4. 实现同类排名任务去重和最近成功结果缓存。
5. 公共接口只能读取缓存或触发轻量报价更新；重算要求授权。
6. 纯过滤和轻评分的 5000 行测试目标小于 2 秒。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\services\test_universe.py novae\backend\tests\services\test_eligibility.py novae\backend\tests\services\test_ranking_jobs.py -q
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\performance\test_universe_pipeline.py -q
```

**Commit:** `feat: add full-market universe and ranking jobs`

## Task 6: 实现实时雷达评分与 API

**Files:**

- Create: `novae/backend/src/novae_api/scoring/radar.py`
- Create: `novae/backend/src/novae_api/scoring/risk_gate.py`
- Create: `novae/backend/src/novae_api/scoring/confidence.py`
- Create: `novae/backend/src/novae_api/services/radar_service.py`
- Create: `novae/backend/src/novae_api/api/routes/radar.py`
- Create: `novae/backend/tests/scoring/test_radar.py`
- Create: `novae/backend/tests/scoring/test_risk_gate.py`
- Create: `novae/backend/tests/scoring/test_confidence.py`
- Create: `novae/backend/tests/api/test_radar_api.py`

**Steps:**

1. 为七个维度分别写边界测试并验证权重合计 100%。
2. 测试风险闸门可覆盖高综合分结果。
3. 测试样本少于 30 时胜率返回 `null` 和“样本不足”。
4. 测试 confidence 仅依赖完整度、样本和一致性，不重复综合分。
5. 实现 ATR、MA5/10/20、支撑阻力和入场状态。
6. 先从基础池轻评分保留约 300 只，再补充历史/资金/公告。
7. 返回 Top 100、排名变化和评分版本。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\scoring\test_radar.py novae\backend\tests\scoring\test_risk_gate.py novae\backend\tests\scoring\test_confidence.py novae\backend\tests\api\test_radar_api.py -q
```

**Commit:** `feat: add explainable real-time radar scoring`

## Task 7: 实现高倍潜力评分与 API

**Files:**

- Create: `novae/backend/src/novae_api/scoring/multibagger.py`
- Create: `novae/backend/src/novae_api/services/fundamentals.py`
- Create: `novae/backend/src/novae_api/services/multibagger_service.py`
- Create: `novae/backend/src/novae_api/api/routes/multibagger.py`
- Create: `novae/backend/tests/scoring/test_multibagger.py`
- Create: `novae/backend/tests/services/test_fundamentals.py`
- Create: `novae/backend/tests/api/test_multibagger_api.py`

**Steps:**

1. 测试七个维度权重合计 100%。
2. 测试缺失财务数据不触发其他维度重分配，只降低 confidence。
3. 测试负现金流、高负债、解禁和公告风险进入风险闸门。
4. 实现季度财务归一化、同比成长、现金流和估值指标。
5. 批量轻评分保留约 300 只，深度计算后输出 Top 100。
6. 盘中使用 10 分钟缓存，收盘后完整重算。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\scoring\test_multibagger.py novae\backend\tests\services\test_fundamentals.py novae\backend\tests\api\test_multibagger_api.py -q
```

**Commit:** `feat: add fundamental multibagger ranking`

## Task 8: 实现批量报价、迷你分时和详情 K线

**Files:**

- Create: `novae/backend/src/novae_api/services/live_quotes.py`
- Create: `novae/backend/src/novae_api/services/kline_service.py`
- Create: `novae/backend/src/novae_api/api/routes/quotes.py`
- Create: `novae/backend/tests/api/test_quotes_api.py`
- Create: `novae/backend/tests/services/test_kline_service.py`

**Endpoints:**

- `GET /api/novae/v1/quotes?symbols=...`
- `GET /api/novae/v1/sparklines?symbols=...`
- `GET /api/novae/v1/stocks/{code}/kline?interval=1m&limit=240`

**Steps:**

1. 测试 symbols 数量上限、去重和无效代码拒绝。
2. 测试批量接口只调用 provider 一次。
3. 测试盘前、盘中和收盘后 K线截止点。
4. 实现 15-30 秒报价缓存与可见行迷你分时。
5. 不引入 WebSocket；MVP 使用可控轮询。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\api\test_quotes_api.py novae\backend\tests\services\test_kline_service.py -q
```

**Commit:** `feat: add batched live quotes and kline APIs`

## Task 9: 构建榜单页面、排序筛选和详情抽屉

**Files:**

- Modify: `novae/frontend/package.json`
- Create: `novae/frontend/src/pages/Radar.tsx`
- Create: `novae/frontend/src/pages/Multibagger.tsx`
- Create: `novae/frontend/src/components/ranking/RankingTable.tsx`
- Create: `novae/frontend/src/components/ranking/FilterBar.tsx`
- Create: `novae/frontend/src/components/ranking/ColumnHeader.tsx`
- Create: `novae/frontend/src/components/ranking/Sparkline.tsx`
- Create: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Create: `novae/frontend/src/components/stock/KlineChart.tsx`
- Create: `novae/frontend/src/hooks/useVisibleQuotes.ts`
- Create: `novae/frontend/src/hooks/useRankingPreferences.ts`
- Create: `novae/frontend/src/pages/Radar.test.tsx`
- Create: `novae/frontend/src/pages/Multibagger.test.tsx`
- Create: `novae/frontend/src/components/ranking/RankingTable.test.tsx`

**Steps:**

1. 添加 `@tanstack/react-virtual`，只用于 100 行虚拟滚动。
2. 测试表头降序、升序、默认三态。
3. 测试行业、板块、评级、风险、市值和阶段筛选。
4. 测试偏好持久化和返回页面恢复滚动位置。
5. 只为可见行请求报价和 sparkline。
6. 后台排名更新不自动移动行；显示“应用新排名”。
7. 详情抽屉在桌面右侧、平板底部、手机全屏。
8. 固定股票/价格列，并提供视口底部横向滚动控制。

**Verify:**

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend test -- --run Radar Multibagger RankingTable
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend run build
```

**Commit:** `feat: add NOVAE ranking workspaces`

## Task 10: 实现授权与跨设备自选股

**Files:**

- Create: `novae/backend/src/novae_api/security/passcode.py`
- Create: `novae/backend/src/novae_api/security/sessions.py`
- Create: `novae/backend/src/novae_api/api/routes/auth.py`
- Create: `novae/backend/src/novae_api/storage/watchlists.py`
- Create: `novae/backend/src/novae_api/api/routes/watchlists.py`
- Create: `novae/backend/tests/security/test_passcode.py`
- Create: `novae/backend/tests/security/test_sessions.py`
- Create: `novae/backend/tests/api/test_watchlists_api.py`
- Create: `novae/frontend/src/pages/Watchlist.tsx`
- Create: `novae/frontend/src/components/auth/AuthDialog.tsx`
- Create: `novae/frontend/src/components/settings/SettingsDrawer.tsx`
- Create: `novae/frontend/src/lib/offlineWatchQueue.ts`
- Create: `novae/frontend/src/pages/Watchlist.test.tsx`

**Steps:**

1. 迁移现有上海时区动态授权逻辑，但页面和错误不泄露规则。
2. 会话 token 只保存哈希，Cookie 设置 HttpOnly/SameSite/有效期。
3. 测试连续失败限流和过期会话。
4. 测试公共接口不能写自选。
5. 实现默认分组、备注、幂等添加/删除。
6. 前端无永久右侧空栏；空状态提供前往雷达入口。
7. 同步失败写入浏览器待提交队列，成功后清除。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\security novae\backend\tests\api\test_watchlists_api.py -q
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend test -- --run Watchlist
```

**Commit:** `feat: add owner auth and synced watchlists`

## Task 11: 恢复新闻采集并建立新闻适配器

**Local files:**

- Create: `novae/backend/src/novae_api/providers/news/base.py`
- Create: `novae/backend/src/novae_api/providers/news/novae_news.py`
- Create: `novae/backend/src/novae_api/providers/news/astock_news.py`
- Create: `novae/backend/src/novae_api/services/news_window.py`
- Create: `novae/backend/tests/providers/test_novae_news.py`
- Create: `novae/backend/tests/services/test_news_window.py`

**Server checkpoint requiring explicit approval:**

- Backup: `/etc/systemd/system/news-web.service.d/`
- Correct proxy from inactive `7891` to active `7890`.
- Move credentials to `/etc/news-web/secrets.env` with mode `600`.
- Rotate exposed third-party keys before re-enabling affected engines.
- Restart `news-web.service` and verify latest news advances beyond 2026-07-04.

**Steps:**

1. Adapter 通过 `/api/latest` 分页读取，直到早于窗口起点。
2. 禁止直接打开 news-web SQLite。
3. 按 id 和内容 hash 去重，保留来源列表。
4. a-stock-data 个股新闻和巨潮公告作为补充。
5. 测试周末、节假日和跨交易日窗口。
6. 最新新闻过期时返回 blocking freshness 状态。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\providers\test_novae_news.py novae\backend\tests\services\test_news_window.py -q
```

服务器验证在获批后执行：

```bash
systemctl is-active clash.service news-web.service
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS 'http://127.0.0.1:8000/api/latest?limit=1'
journalctl -u news-web.service -n 50 --no-pager
```

**Commit:** `feat: add resilient NOVAE news ingestion`

## Task 12: 实现日报、Codex Provider 和报告版本

**Files:**

- Create: `novae/backend/src/novae_api/providers/ai/base.py`
- Create: `novae/backend/src/novae_api/providers/ai/codex.py`
- Create: `novae/backend/src/novae_api/providers/ai/openai_compatible.py`
- Create: `novae/backend/src/novae_api/services/news_analysis.py`
- Create: `novae/backend/src/novae_api/services/daily_report.py`
- Create: `novae/backend/src/novae_api/storage/reports.py`
- Create: `novae/backend/src/novae_api/api/routes/reports.py`
- Create: `novae/backend/tests/providers/test_codex_provider.py`
- Create: `novae/backend/tests/services/test_news_analysis.py`
- Create: `novae/backend/tests/services/test_daily_report.py`
- Create: `novae/backend/tests/api/test_reports_api.py`

**Steps:**

1. 从现有 `openai_codex.py` 迁移最小 OAuth Responses 客户端，不导入 Vibe provider。
2. 固定 Codex token 只能发送到官方 ChatGPT Codex endpoint。
3. 用户 API 配置仅存在请求对象和内存，不进入数据库或日志。
4. 每条新闻执行分类、股票/板块映射和重要性判断。
5. 对聚类结果、代表原文、行情和风险生成结构化 prompt。
6. 使用输入内容 hash 避免无变化重复生成。
7. Codex 失败时尝试用户 provider；全部失败时保存失败原因，不保存空报告。
8. API 支持 latest、generate、force、status、history、detail。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\providers\test_codex_provider.py novae\backend\tests\services\test_news_analysis.py novae\backend\tests\services\test_daily_report.py novae\backend\tests\api\test_reports_api.py -q
```

敏感扫描必须无命中。

**Commit:** `feat: add AI daily reports and version history`

## Task 13: 构建日报与历史报告前端

**Files:**

- Create: `novae/frontend/src/pages/DailyReport.tsx`
- Create: `novae/frontend/src/components/report/ReportStatus.tsx`
- Create: `novae/frontend/src/components/report/ReportBody.tsx`
- Create: `novae/frontend/src/components/report/ReportHistoryDialog.tsx`
- Create: `novae/frontend/src/lib/browserModelSettings.ts`
- Create: `novae/frontend/src/pages/DailyReport.test.tsx`
- Create: `novae/frontend/src/components/report/ReportHistoryDialog.test.tsx`

**Steps:**

1. 先显示最近报告，再检查更新。
2. 数据 hash 无变化时不显示重复生成。
3. 生成中保留旧报告和进度。
4. 历史弹窗左侧日期/阶段，右侧纯报告正文。
5. 支持日期、板块、股票搜索和复制 Markdown。
6. 用户 API Key 密码输入并只存浏览器。
7. 新闻过期状态阻止生成按钮并说明截止时间。

**Verify:**

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend test -- --run DailyReport ReportHistoryDialog
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend run build
```

**Commit:** `feat: add NOVAE daily report experience`

## Task 14: 数据质量、健康检查与性能加固

**Files:**

- Create: `novae/backend/src/novae_api/services/data_quality.py`
- Create: `novae/backend/src/novae_api/services/freshness.py`
- Modify: `novae/backend/src/novae_api/api/routes/health.py`
- Create: `novae/backend/tests/services/test_data_quality.py`
- Create: `novae/backend/tests/services/test_freshness.py`
- Create: `novae/backend/tests/integration/test_full_refresh.py`
- Create: `novae/frontend/src/components/common/DataWarning.tsx`
- Create: `novae/frontend/src/components/common/CatLoading.tsx`
- Create: `novae/frontend/src/components/common/ErrorState.tsx`
- Create: `novae/frontend/src/components/common/DataWarning.test.tsx`

**Steps:**

1. 测试价格、交易日、阶段、缺失值和跨源差异规则。
2. 健康接口检查最新行情、新闻、雷达和高倍潜力时间。
3. 对外错误不包含内部路径、凭据或第三方响应正文。
4. 失败保持最近成功缓存并标记 stale。
5. 为数据源调用增加指标：延迟、成功、失败、缓存命中。
6. 猫动画只用于超过 800ms 的长任务。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\services\test_data_quality.py novae\backend\tests\services\test_freshness.py novae\backend\tests\integration\test_full_refresh.py -q
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend test -- --run DataWarning
```

**Commit:** `feat: harden NOVAE data freshness and errors`

## Task 15: 全量测试、响应式与视觉验收

**Files:**

- Modify: `novae/frontend/package.json`
- Create: `novae/frontend/playwright.config.ts`
- Create: `novae/frontend/e2e/market-overview.spec.ts`
- Create: `novae/frontend/e2e/rankings.spec.ts`
- Create: `novae/frontend/e2e/watchlist-report.spec.ts`
- Create: `novae/backend/tests/integration/test_public_private_boundary.py`

**Viewports:**

- Desktop: 1440x900、1920x1080。
- Tablet: 1024x768。
- Mobile: 390x844。

**Steps:**

1. 添加 `@playwright/test` 和 `test:e2e` 脚本。
2. 跑后端全部测试和前端全部单测。
3. Playwright 验证导航、刷新、排序、筛选、详情、自选、日报和历史。
4. 截图检查无重叠、无大面积空白、文本不溢出。
5. 验证表格横向滚动不要求先滚到第 100 行。
6. 验证 100 行列表只请求可见行报价。
7. 检查生产构建大小和控制台错误。

**Verify:**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests -q
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend test -- --run
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend run build
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend run test:e2e
```

**Commit:** `test: verify NOVAE MVP workflows`

## Task 16: 部署 `/catdesk/` 并准备根入口切换

**Files:**

- Create: `novae/deploy/novae-api.service`
- Create: `novae/deploy/nginx-novae-staging.conf`
- Create: `novae/deploy/nginx-novae-root.conf`
- Create: `novae/deploy/novae.env.example`
- Create: `novae/deploy/deploy.ps1`
- Create: `novae/deploy/check-health.sh`
- Create: `novae/DEPLOY_ZH.md`

**Staging deployment:**

- Backend: `127.0.0.1:8770`。
- Public API: `/api/novae/v1/`。
- Frontend staging: `/catdesk/`。
- 原 `catdesk9.service` 保留但取消 `/catdesk/` 路由，便于回滚。

**Steps:**

1. 构建前后端并创建部署包，不包含 `.env`、数据库、缓存和 OAuth token。
2. 备份 `/opt/novae`、Nginx site 和 systemd unit。
3. 上传到 `/opt/novae`，创建独立 venv 和只读服务用户。
4. 安装并启动 `novae-api.service`。
5. 添加 `/api/novae/` 和 `/catdesk/` 路由。
6. 执行 `nginx -t` 后 reload，不 restart。
7. 运行健康、市场、雷达、高倍、自选和日报 smoke test。
8. 用户在 `/catdesk/` 完成验收。

**Root cutover requires a new explicit confirmation:**

1. 重新构建根路径前端。
2. 备份当前 `ai-berkshire-ip` 配置。
3. 根 `/` 改为 NOVAE 静态前端，保留 `/api/novae/`。
4. `nginx -t`、reload、公共 smoke test。
5. AI Berkshire 取消公开入口，文件与服务保留 7 天。

**Rollback:**

- 恢复 Nginx 备份并 reload。
- 停止 `novae-api.service`。
- 恢复 `/catdesk/` 到 `catdesk9.service` 或根入口到 AI Berkshire。
- 不删除 `/opt/novae/data`。

**Verify:**

```bash
nginx -t
systemctl is-active novae-api.service nginx.service
curl -fsS http://127.0.0.1:8770/api/novae/v1/health
curl -fsS http://36.151.146.124/catdesk/
curl -fsS http://36.151.146.124/api/novae/v1/market/overview
```

**Commit:** `chore: add NOVAE deployment and rollback tooling`

## 最终验收清单

- [ ] 市场总览在四种市场阶段显示正确数据时间。
- [ ] 实时雷达输出全市场过滤后的 100 只真实股票。
- [ ] 高倍潜力输出 100 只并显示基本面缺失状态。
- [ ] 可见行价格和迷你分时稳定刷新。
- [ ] 完整 1 分钟 K线可打开。
- [ ] 排序、筛选、排名变化和状态保留工作正常。
- [ ] 自选股跨设备同步，未授权用户无法读取。
- [ ] NOVAE NEWS 恢复到当前时间窗口。
- [ ] 日报只在数据变化时生成新版本。
- [ ] 报告历史弹窗可搜索和阅读。
- [ ] Codex 不可用时用户 API 可回退。
- [ ] 样例模式关闭，缺失值不伪造成 0。
- [ ] 桌面、平板、手机无重叠和大面积空白。
- [ ] `/catdesk/` 通过用户验收。
- [ ] 根入口切换和回滚均经过明确确认。
