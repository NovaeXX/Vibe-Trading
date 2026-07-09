# A股数据系统 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 NOVAE 从报告生成导向调整为 A 股实时市场观察导向，优先使用 a-stock-data V3.3.0 的数据分层和限流原则。

**Architecture:** 后端新增市场总览接口，按轻重数据分层缓存；前端新增首屏 A股市场总览，并让 30 秒自动刷新只命中轻量行情接口。重数据如龙虎榜、解禁、公告、研报、互动易保持按需或低频加载。

**Tech Stack:** Python 标准库 HTTP 服务、腾讯财经、东财 push2/push2ex/push2delay、同花顺热点、现有 Vanilla JS 前端。

---

### Task 1: 后端市场总览数据层

**Files:**
- Modify: `src/ashare_us_catalyst/providers/a_stock_provider.py`
- Modify: `src/ashare_us_catalyst/web.py`

- [ ] 新增 `market_overview()` 聚合方法，返回指数、行业板块、概念板块、热门个股、涨停/炸板/跌停、情绪指标。
- [ ] 腾讯行情和同花顺热点使用短缓存，东财 push2/push2ex 使用较长缓存，避免 30 秒刷新时触发风控。
- [ ] `/api/market-overview` 返回统一字段：`ok/result/generated_at/asof/source/cache_policy/warnings`。
- [ ] 失败时返回空数组和 warnings，不让单个数据源拖垮整个页面。

### Task 2: 前端信息架构

**Files:**
- Modify: `web/index.html`
- Modify: `web/app.js`
- Modify: `web/styles.css`

- [ ] 左侧菜单第一项改为 `A股市场总览`，第二项改为 `A股实时雷达`。
- [ ] 首页展示指数卡片、行业板块、概念板块、市场情绪、涨停池、热度榜。
- [ ] 保留现有 A 股候选列表，但改名并放在第二菜单。
- [ ] 页面显示数据来源、更新时间、缓存状态。

### Task 3: 刷新策略

**Files:**
- Modify: `web/app.js`

- [ ] 首次进入页面先加载市场总览，再加载其他模块。
- [ ] 手动刷新当前视图关键数据。
- [ ] 自动刷新每 30 秒只刷新市场总览；页面不可见时跳过，避免无意义请求。
- [ ] 加载中使用现有 NOVAE 主题动画。

### Task 4: 验证与部署

**Files:**
- Test: `python3 -m compileall`
- Test: `node --check web/app.js`
- Test: `/api/market-overview`
- Test: public `/catdesk/`

- [ ] 本地检查 JS 语法。
- [ ] 服务器检查 Python 编译。
- [ ] 服务重启后验证接口数据非空。
- [ ] 验证公开页面可访问并出现新菜单。
