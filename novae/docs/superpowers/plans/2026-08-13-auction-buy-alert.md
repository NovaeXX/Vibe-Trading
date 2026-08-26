# Auction Buy Alert Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在打板页面顶部持续显示可关闭、可记忆、支持多标的的买入提醒。

**Architecture:** 纯函数模块从正式快照提取提醒并管理关闭键；独立 React 组件负责展示、展开和关闭；页面仅连接快照与现有详情抽屉。所有状态保存在当前浏览器，不新增后端接口。

**Tech Stack:** React 19、TypeScript、Vitest、Testing Library、CSS、Lucide React。

## Global Constraints

- 仅提醒 `allow` 或已有模拟交易的正式信号。
- `pending_order`、`wait`、观察池和预览不得误报。
- 同时支持多只股票，不设置数量为 1 的限制。
- 默认显示 3 条，逐条关闭，关闭键为 `trade_date + signal.id`。
- 不新增依赖，不修改后端策略、交易阈值或数据库。

---

### Task 1: 提醒数据与关闭记忆

**Files:**
- Create: `novae/frontend/src/components/auction/auctionBuyAlerts.ts`
- Test: `novae/frontend/src/components/auction/auctionBuyAlerts.test.ts`

**Interfaces:**
- Produces: `AuctionBuyAlert`, `collectAuctionBuyAlerts(payload)`, `readDismissedAuctionAlerts(storage)`, `dismissAuctionAlert(storage, key)`。

- [x] 先写测试，覆盖多信号、排除 wait/pending、竞价与盘中价格、存储损坏和 200 条上限。
- [x] 运行定向测试，确认因模块不存在而失败。
- [x] 实现纯函数和容错存储。
- [x] 运行定向测试，确认通过。

### Task 2: 置顶提醒组件

**Files:**
- Create: `novae/frontend/src/components/auction/AuctionBuyAlertBanner.tsx`
- Test: `novae/frontend/src/components/auction/AuctionBuyAlertBanner.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Consumes: `AuctionBuyAlert[]`、`onDismiss(key)`、`onOpen(code)`。
- Produces: 可展开、逐条关闭并可打开详情的 `AuctionBuyAlertBanner`。

- [x] 先写组件测试，覆盖默认 3 条、展开、关闭隔离和详情点击。
- [x] 运行测试并确认失败。
- [x] 实现组件与桌面/移动样式。
- [x] 运行组件测试并确认通过。

### Task 3: 页面集成与验收

**Files:**
- Modify: `novae/frontend/src/pages/AuctionBoard.tsx`
- Modify: `novae/frontend/src/pages/AuctionBoard.test.tsx`

**Interfaces:**
- Consumes: `snapshot.data` 和现有 `setSelectedCode` 详情入口。

- [x] 先写页面测试，覆盖首次展示、关闭后重新挂载不出现和详情打开。
- [x] 运行页面测试并确认失败。
- [x] 在模式 Tab 与阶段标题之间接入提醒，并监听快照新增信号。
- [x] 运行页面测试、完整前端测试和生产构建。
- [x] 使用本地演示预览检查桌面和 390px 移动端，无溢出、无控制台错误。
- [x] 提交并仅部署前端静态资源，验证线上首页与健康接口。
