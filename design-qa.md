# NOVAE 雷达稳定性与移动端密度 Design QA

## 对照目标

- source visual truth path: `C:\Users\MaFangming\AppData\Local\Temp\codex-clipboard-d9d4f182-d6b0-4758-b4b6-9b1147c7f553.png`
- implementation URL: `http://127.0.0.1:5173/`
- desktop evidence: `.tmp/design-qa-20260718/08-overview-1440-final.png`、`.tmp/design-qa-20260718/09-radar-1440-final.png`
- mobile evidence: `.tmp/design-qa-20260718/02-radar-list-390-final.png`、`.tmp/design-qa-20260718/04-watchlist-390.png`、`.tmp/design-qa-20260718/05-daily-report-390-final.png`、`.tmp/design-qa-20260718/07-overview-ai-390-final.png`
- viewports: desktop `1440 x 900`；mobile `390 x 844`
- state: 深色主题、真实缓存数据、自动市场 Tab、日报事实降级状态

## Full-view Comparison Evidence

参考交易工作台与 NOVAE 桌面实现已在同一次视觉输入中对照。当前实现延续深青背景、荧光绿主强调、细描边、低圆角、紧凑工具栏和高密度数据面板；没有引入新的色板、卡片体系或自制图标。NOVAE 按业务要求使用无外围留白的全屏工作台，信息架构由账户交易改为市场观察，不把参考图中的营销内容机械复制进研究系统。

移动端以用户提供的改版前截图与当前实现进行同次对照。市场总览由长列表改为一级分类窄栏加右侧数据区；实时雷达在保持信息完整的前提下缩短卡片高度，筛选和排序位于同一行。

## Focused Region Comparison Evidence

- 市场总览：AI 产业链左栏为 `84px`，右侧卡片保持两列；分类、标题和指数卡片遵循“对齐、亲密、重复、对比”，四位数指数完整显示。
- 实时雷达/高倍潜力：名称、代码和关注按钮同一标题行；价格、稳定评分、盘中时机/确信度组成三列；风险和入场状态位于对应指标下方。
- 自选股：单条列表随内容收口，不再绘制大面积空框；名称和代码不再与价格列重叠。
- 个股详情：当前入场状态显示实时状态和原因，静态触发条件移到“条件触发规则”，避免把规则误读成当前状态。
- 每日日报：不展示看涨/看跌数量汇总；影响方向、对象类型和对象名称在同一信息组内。
- 视觉资产：所有功能图标来自现有 Lucide 体系；没有 CSS 绘图、自制 SVG 或占位图片。

## Comparison History

### Iteration 1 - blocked

- [P1] 盘中价格变化会直接推动综合评分和入场状态反复跳变。
- [P1] 移动卡片名称、代码、关注按钮的布局关系不稳定，自选股短列表存在大面积空框。
- [P2] AI 产业链四位数指数在 `390px` 下截断，分类扫描成本高。
- [P2] 详情页把静态触发规则放在“当前入场状态”下，语义矛盾。

Fixes made:

- 拆分稳定研究评分与 30 秒盘中时机评分；入场状态加入连续确认、退出迟滞、失效重置和安全条件即时退出。
- 统一移动榜单卡片几何；自选股短列表改为内容高度，代码并入标题行。
- AI 产业链改为左侧一级分类、右侧指数卡片；缩小四位数指数内部间距和字号。
- 详情页单独展示当前状态、判断原因和条件触发规则。

### Iteration 2 - passed

- `390 x 844` 下市场总览、实时雷达、高倍潜力、自选股、每日日报均无页面级横向溢出。
- 实时雷达首屏连续展示四只候选；排序和筛选可直接操作，底部导航不遮挡列表。
- 自选股名称/代码/关注按钮无越界，单条卡片后恢复普通页面背景。
- AI 产业链分类栏可独立扫描，当前分类高亮稳定，指数值无截断。
- 桌面雷达首行紧接表头，横向滚动条固定在列表底部，不需要滚到页面底部才能操作。

## Interaction And Runtime Checks

- 外部 Chrome 完成全球市场/AI 产业链切换、五个主入口、日报和自选股状态复核。
- 页面 `documentElement.scrollWidth === clientWidth`；外部 Chrome 应用日志无 `error` 或 `warn`。
- 前端全量测试：`24` 个文件、`94/94` 通过。
- TypeScript `--noEmit` 通过；Vite 生产构建通过。
- 后端本轮全量测试：`376 passed`。
- 构建只保留现有 Kline 独立 chunk 大于 `500 kB` 的提示，不阻塞首屏或交互。

## Findings

无仍需修复的 P0、P1 或 P2 设计问题。

## Follow-up Polish

- [P3] Kline 独立 chunk 可在真实网络性能数据证明有收益后再拆分；当前不为消除警告增加架构复杂度。
- Codex 内置浏览器闪退单独排查，不作为本轮产品验收阻断项；本轮只使用外部 Chrome。

final result: passed
