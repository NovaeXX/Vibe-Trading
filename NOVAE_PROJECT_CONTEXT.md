# NOVAE 项目交接上下文

> 本文件是当前项目的精简事实入口，供不同 Codex 账号和新会话直接接手。开始开发前先读本文件与根目录 `AGENTS.md`；历史方案仅用于追溯，当前事实以代码、测试、Git 和生产环境为准。

## 1. 一句话状态

- NOVAE 已作为独立 A 股投研网页系统上线：<https://36.151.146.124/>。
- 当前生产前端：`/opt/novae/releases/20260813-8ad71a56/frontend/dist`；生产后端：`/opt/novae/releases/20260812-6bcf6e01/backend`，`novae-api.service` 正常运行。
- 当前 Git 分支：`codex/auction-buy-alert`；独立工作树为 `E:\AI\项目\berkshire-auction-observation-recovery`。
- 短线页已形成“趋势选股 / 竞价打板”双模式；闭市观察池、09:15 预览、09:25 正式冻结、多标的模拟成交和移动端卡片均已上线。下一步继续做交易时段影子运行与策略样本累计。
- 旧 Berkshire/Vibe AI 投研系统暂停维护，活动产品代码只看 `novae/`。

## 2. 项目目标与范围

### 目标

为个人为主、少量用户使用的 A 股投研工作台，进入页面即可看到可核验的最新市场数据，并用透明算法完成候选筛选、风险提示、新闻影响分析和自选跟踪。

### 当前产品范围

1. **市场总览**：全球宏观、全球产业、AI 产业链；支持全部/A 股/美股/韩股/日股筛选。
2. **短线**：包含 A 股趋势选股和竞价打板。趋势候选深度 300、展示前 100；竞价策略在关键阶段按 1-2 秒刷新服务器快照。
3. **高倍潜力**：A 股 6-24 个月候选，深度财务 120，只展示前 100。
4. **自选股**：浏览器本地优先；授权后可同步服务器。
5. **每日日报**：从上个 A 股交易日收盘到当前，读取 NOVAE News，按新闻类别和影响对象分析看涨/看跌/中性/待判断，并保存历史版本。
6. **个股详情**：日 K、评分拆解、五维诊股、风险与缺失、公告全文；日 K 支持 MA5/10/20/30/60。

### 暂不扩展

- 不恢复旧系统的八个 AI 投研入口。
- 不做完整的美股、韩股、日股选股系统；这些市场当前只服务于跨市场宏观和产业观察。
- 不增加社交、交易下单、模拟盘、营销首页等非核心功能。

## 3. 目录结构

```text
E:\AI\项目\berkshire
├─ NOVAE_PROJECT_CONTEXT.md        # 本交接文件
├─ AGENTS.md                       # 当前协作、Git、设计和安全约束
├─ novae/                          # 当前活动产品，优先阅读
│  ├─ backend/                     # FastAPI API、数据源、算法、SQLite、pytest
│  │  ├─ src/novae_api/api/        # API 路由
│  │  ├─ src/novae_api/providers/  # A 股、全球市场、新闻、AI 提供器
│  │  ├─ src/novae_api/scoring/    # 雷达、高倍潜力、置信度、风险闸门
│  │  ├─ src/novae_api/services/   # 业务编排、缓存、日报、行情刷新
│  │  ├─ src/novae_api/storage/    # SQLite 表与读写
│  │  └─ tests/                    # 后端测试
│  ├─ frontend/                    # React 19 + TypeScript + Vite
│  │  └─ src/
│  │     ├─ pages/                 # 五个主菜单页面
│  │     ├─ components/            # 排名、个股、日报、设置、自选等组件
│  │     ├─ hooks/                 # 30 秒轮询、偏好、自选、可见行情
│  │     └─ lib/                   # API、格式化、筛选和浏览器设置
│  ├─ deploy/                      # systemd、Nginx、证书和 token 同步模板
│  └─ README.md                    # 本地与生产运行说明
├─ docs/superpowers/               # 已完成需求的规格和实施计划，供追溯
├─ agent/、frontend/、deploy/       # 旧 Berkshire/Vibe 系统，当前暂停
└─ BERKSHIRE_DEPLOY_ZH.md          # 旧系统部署说明，不是 NOVAE 主入口
```

## 4. 已完成功能

### 产品与体验

- 深绿 + 荧光绿高密度工作台，PC 侧栏、移动端底部导航，页面四周无装饰性外边距。
- 五个主入口已中文化：市场总览、实时雷达、高倍潜力、自选股、每日日报。
- 市场总览卡片已压缩；计算方法、来源、覆盖率和降级原因收口到详情或小 `i`。
- 移动端雷达搜索/筛选/排序同一行，股票名和代码同一行，序号及关注按钮不越界。
- NOVAE 观察猫加载状态已接入，并尊重 `prefers-reduced-motion`。
- 报告表格使用 GFM 渲染；日报不展示涨跌数量汇总，方向与影响对象合并展示。

### 市场总览

- 当前数据合同为 **19 个宏观/主要指数、22 个全球产业、8 个 AI 产业分类**；AI 页面实际展示 23 个去重后的细分指数。
- 顶部一级 Tab：`全球市场 / AI 产业链`；二级 Tab：`全部 / A股 / 美股 / 韩股 / 日股`。
- 用户手动选择市场后保存浏览器；未手动选择时根据主要市场交易时段自动判断，否则显示全部。
- `全部`产业值使用跨市场龙头加权，标签为 `龙头综合`，同一发行人不去重，例如 `000660` 与 `SKHY` 都参与。
- 单市场优先使用真实板块指数；无可核验指数时使用成分代理，明确标记 `成分代理`，不得冒充官方指数。
- 已纳入布伦特、美元指数、黄金、白银、美债、VIX 和主要中美日韩指数；已补 SpaceX `SPCX`、SK 海力士 `SKHY/000660`。
- 全局观察采用 stale-while-revalidate：先返回最近一次真实快照，再单线程后台刷新；手动刷新仍同步等待真实结果。

### 实时雷达

- A 股全市场候选，深度计算 300，只展示前 100；支持板块、评分、风险、市值、入场状态筛选与表头排序。
- **稳定研究评分 `radar-v2.0.0`**：动量 20、板块强度 15、资金流 15、趋势结构 15、历史表现 15、催化 10、流动性 10；缺失维度先按可用权重归一，再与覆盖率相乘，避免少量维度把分数虚高。
- **盘中时机评分**独立于研究评分，每 30 秒按价格位置、短线动量、量价确认和追价风险计算；盘中行情只改变时机，不让中期研究价值随每个报价大幅跳变。
- 缺失维度按 0 分计入，并明确列出，不伪造历史胜率；历史信号不足 30 个样本时显示“样本不足”。
- 确信度由数据完整度 60%、样本量 20%、证据一致性 20% 构成。
- 风险闸门已接入 ST/退市、停牌、重大减持、监管、解禁、龙虎榜异常、极端波动、涨停不可追价及风险数据完整性。
- 盘中榜单和可见股票行情每 30 秒刷新；页面同时展示稳定评分与盘中时机，避免把两种时间尺度混为一个数字。
- 列表操作建议收敛为：可入场、等待机会、暂不参与、风险回避；盘中行情缺失、过期或无时间戳统一降为等待确认，不再把技术性“数据不足”当作用户操作建议。可入场需要连续两个不同时间点确认，风险阻断立即生效。
- 个股详情提供建议买入区间、目标区间、止损位和风险收益比；当前状态与静态触发规则分开展示，不构成收益承诺。

### 竞价打板

- 短线页支持“趋势选股 / 竞价打板”Tab，浏览器记忆上次停留位置；桌面表格和移动卡片共用筛选、排序与个股详情能力。
- 数据使用免费 Level-1 行情、涨停池、板块、龙虎榜和公告，不提供或伪装精确逐笔撤单、未匹配买卖量等 Level-2 字段。
- 服务端单运行时刷新：09:15-09:25 为 2 秒，09:25-09:35 为 1 秒，09:35-10:30 为 4 秒，其他盘中为 20 秒，闭市为 300 秒；连续失败按 1/2/5/10 秒退避。
- 09:25 冻结正式信号，开盘后只更新执行状态、风险与结果；页面轮询读取内存快照，不直接访问免费上游。
- 胜率只属于整个策略版本（生产当前为 `auction-board-v1.5.0`），不是个股胜率；至少 30 个执行样本且覆盖 10 个交易日才展示正式结果，并同时保留基线、T+1/T+3/T+5 和最大回撤。
- 正式买入或已有模拟交易会在打板内容顶部生成持久提醒；支持同时显示多只股票，默认展示 3 条，可逐条关闭。关闭键为 `trade_date + signal.id`，只保存在当前浏览器；等待、挂单、观察池和预览不误报。

### 高倍潜力

- 面向 6-24 个月，深度财务 120，只展示前 100。
- 权重：行业空间 20、成长质量 20、财务安全 15、估值空间 15、竞争优势 10、催化 10、趋势确认 10。
- 缺失维度按 0 分；高负债、负经营现金流进入谨慎，亏损且收入下滑可阻断。
- 当前生产页可正常返回真实候选，不再处于“暂不可用”。

### 自选股、详情与日报

- 自选股以 `localStorage` 为第一存储，未授权也可完整使用；加入持仓即加入自选，支持数量、成本、现价、市值和按需五维诊股；授权后支持跨设备服务器同步。
- 设置页只有一个主要凭证入口；个人 API Key 只保存在当前浏览器，不写入服务器数据库。
- 个股详情将 1 分钟 K 改为 260 个交易日的日 K，默认观察约 120 日，支持缩放和六条均线。
- 公告支持列表和全文；风险数据包含龙虎榜、解禁、公告等证据。
- 日报只保留能映射到股票、指数或大宗商品的新闻；界面精简为政策宏观、产业公司、资本市场、大宗跨市 4 类。交易日 08:30 自动生成一次，页面进入只读取，其他时间仅手动生成。
- AI 支持 Codex OAuth/SDK 路径和 OpenAI-compatible 个人模型 API。Codex 路径消耗 Codex 账号额度，不能直接使用 ChatGPT 网页/移动端的独立消息额度。

## 5. 当前开发状态与下一步

### 当前状态

- 2026-08-13 已完成打板买入提醒、完整前后端回归、桌面/390px 移动端视觉验收和前端生产发布；竞价运行时使用 `auction-board-v1.5.0`。
- NOVAE News 翻译链已于 2026-08-02 修复阿里云 `FormatType` 参数，并为全失败批次增加 30-300 秒指数退避；生产最新 100 条新闻翻译缺失为 0。对应源码在 `E:\AI\项目\Tranding` 分支 `fix/novae-news-translation`，提交 `805a57f`、`6aa3609`。
- 金元证券 QMT/miniQMT Level-2 接入暂缓，等待客户经理确认权限、客户端版本、行情范围与接口申请方式；确认前不得把免费 Level-1 数据描述为逐笔撤单数据。
- 历史 `.tgz`、开发/预览日志、`.ruff_cache`、`.pytest_cache` 和旧后端 `build` 已清理；`novae/backend/.test-runtime` 是离线后端回归依赖，必须保留但不得提交。`novae/data/novae.db` 是本地运行数据，不得当测试垃圾删除。

### 下一步优先级

1. **P0 竞价影子运行**：在下一个交易日 09:15-10:30 核对候选刷新、09:25 正式信号冻结、09:30-09:35 执行事件、退避与数据时间戳；当天不据此自动下单，发现问题先补回归测试。
2. **P0 交易时段巡检**：在盘前、盘中、午间、收盘后分别核对趋势榜的 `trade_date`、`as_of`、价格、涨跌幅、稳定评分、盘中时机和 30 秒刷新。
3. **P0 数据真实性守门**：持续抽样与交易所/券商公开行情对照；上游失败时显示缓存时间或不可用，不得使用样例数据、随机值或无标签降级值。
4. **P1 策略复盘**：按策略版本累计正式信号、执行覆盖率、基线和 T+1/T+3/T+5；不足 30 个执行样本或 10 个交易日不得显示胜率。
5. **P1 日报持续巡检**：确认 `novae-daily-report.timer` 每个交易日 08:30 只触发一次；抽查中文正文、4 类筛选、新闻窗口、实体映射和历史版本。
6. **P2 性能与 Git 收口**：K 线 chunk 只有实测影响首屏时再拆包；稳定运行后再决定是否合并到 `main`。

## 6. 关键技术与运行流程

### 技术栈

- 后端：Python 3.11、FastAPI、Pydantic Settings、httpx、mootdx、SQLite、pytest。
- 前端：React 19、TypeScript、Vite、Vitest、Testing Library、TanStack Virtual、ECharts 6、Lucide React、Manrope。
- 生产：Nginx 静态前端 + FastAPI `127.0.0.1:8770` + systemd；公网只暴露 HTTPS 和 `/api/novae/`。

### 核心数据流

```text
浏览器
  -> Nginx 静态前端
  -> /api/novae/v1/*
  -> FastAPI services
  -> providers（腾讯/mootdx/新浪/东财/同花顺/巨潮/全球源/NOVAE News）
  -> SQLite 快照、榜单、自选和报告历史
```

### 数据源策略

- 围绕 `simonlin1212/a-stock-data` 的十层思路落地，但不是 Git 子模块；项目内实现了可测试的 provider/router。
- 行情优先 mootdx、腾讯；新浪用于市场板块、资金或全球补充；东财只用于独有数据并限制调用；巨潮用于公告；同花顺用于题材/热度补充。
- 全球市场当前主要由 Sina/FRED 和各市场行情提供器组成；Alpaca、J-Quants 有环境变量接口但默认可留空。
- 任何返回值都必须带来源、时间和质量状态；数据时间比页面渲染时间更重要。

### 缓存与刷新

- SQLite：生产库 `/var/lib/novae/novae.db`，发布代码不会覆盖。
- 市场总览：页面 30 秒请求，服务端先返回最近快照并后台刷新。
- 雷达：页面 30 秒轮询；后端盘中榜单超过 15 分钟视为需要重算，实时价格另行批量刷新。
- 页面重新可见时会立即拉取一次；用户手动刷新强制立即应用新结果。

### 权限与 AI

- 所有敏感值只放 `/etc/novae/novae.env` 或受控 token 文件，不提交 Git。
- 不得在页面、测试、日志或本文件写出授权码生成规则、真实授权码、API Key、Cookie、OAuth token。
- 浏览器个人模型设置位于 `localStorage` 键 `novae:connection:v1`；清理浏览器数据会删除。
- 生产 Codex token 由独立同步 service/timer 从受控源复制；切换 Codex 账号不会自动保证服务器凭证同步，使用 AI 前先检查 token 同步状态，严禁把 token 手工写进仓库。

## 7. 重要文件

| 文件 | 作用 |
|---|---|
| `novae/backend/src/novae_api/main.py` | API 入口和路由注册 |
| `novae/backend/src/novae_api/config.py` | 环境变量合同 |
| `novae/backend/src/novae_api/providers/astock/router.py` | A 股数据源优先级和降级路由 |
| `novae/backend/src/novae_api/services/global_observation.py` | 全球观察缓存、后台刷新和聚合 |
| `novae/backend/src/novae_api/data/industry_catalog.v1.json` | 22 个全球产业、8 个 AI 分类及成分配置 |
| `novae/backend/src/novae_api/scoring/radar.py` | 雷达评分和入场状态 |
| `novae/backend/src/novae_api/scoring/radar_timing.py` | 盘中时机评分、交易区间和风险收益比 |
| `novae/backend/src/novae_api/services/radar_timing_state.py` | 入场状态连续确认、迟滞、过期和失效重置 |
| `novae/backend/src/novae_api/scoring/confidence.py` | 确信度和历史胜率 |
| `novae/backend/src/novae_api/scoring/risk_gate.py` | 风险闸门 |
| `novae/backend/src/novae_api/scoring/auction_board.py` | 竞价五维评分、正式信号与风险门槛 |
| `novae/backend/src/novae_api/services/auction_pipeline.py` | 竞价候选、板块、龙虎榜和公告证据装配 |
| `novae/backend/src/novae_api/services/auction_runtime.py` | 竞价阶段、刷新节奏、退避和执行状态 |
| `novae/backend/src/novae_api/services/auction_performance.py` | 整套竞价策略样本和历史表现 |
| `novae/backend/src/novae_api/storage/auction_signals.py` | 竞价信号、执行事件和结果持久化 |
| `novae/backend/src/novae_api/scoring/multibagger.py` | 高倍潜力算法 |
| `novae/backend/src/novae_api/services/daily_report.py` | 新闻日报生成和版本保存 |
| `novae/backend/src/novae_api/services/scheduled_daily_report.py` | 交易日、08:30 窗口、当日去重和运行中守卫 |
| `novae/backend/src/novae_api/commands/daily_report.py` | systemd 调用的服务器 Codex 日报命令 |
| `novae/frontend/src/app/App.tsx` | 五个主页面入口 |
| `novae/frontend/src/pages/MarketOverview.tsx` | 市场总览和跨市场筛选 |
| `novae/frontend/src/pages/Radar.tsx` | 实时雷达 |
| `novae/frontend/src/pages/AuctionBoard.tsx` | 竞价打板工作区、轮询、筛选和详情 |
| `novae/frontend/src/pages/Multibagger.tsx` | 高倍潜力 |
| `novae/frontend/src/pages/Watchlist.tsx` | 自选股 |
| `novae/frontend/src/pages/DailyReport.tsx` | 每日日报与历史入口 |
| `novae/frontend/src/components/stock/KlineChart.tsx` | 日 K 和均线 |
| `novae/frontend/src/styles.css` | 统一桌面/移动端视觉规范 |
| `novae/deploy/` | 生产 systemd、日报 timer、Nginx、证书和 token 同步模板 |

## 8. 已知问题与事实边界

- 外部免费数据源会限流、断连或延迟；这是主要运营风险。修复时优先增强重试、备用源、时间戳和显式不可用状态，不要编造结果。
- 历史胜率目前经常显示“样本不足”，因为策略信号不足 30 个样本；这是正确行为，不得填默认胜率。
- 闭市观察池使用 `observation_rows`，正式竞价信号使用 `rows`；闭市时 `rows=0` 是正常状态，不能据此判断观察池为空。正式候选只在交易日竞价阶段冻结，仍需完成下一交易日影子运行后判断 09:15-09:35 的真实数据完整性。
- 匿名访问会收到服务器自选接口 401，前端自动转为本地自选；只有用户明确要求跨设备同步时才需要授权。
- NOVAE News 的原始英文标题可能保留英文；中文摘要和影响结论由分析层输出。不要未经证据翻译或改写原始事实。
- NOVAE News 当前可用翻译主通道是阿里云；DeepL 配额已满、百度通用余额不足、百度 AI 未授权、Worker 曾被限流。若再次缺译，先查 `news-web.service` 引擎计数和日志，不要在 NOVAE 日报层伪造译文。
- K 线 chunk 体积有构建警告，但已懒加载，不阻塞市场总览首屏。
- Codex 内置浏览器在本地静态预览和批量截图时稳定，但 2026-08-05 导航公网 IP HTTPS 时再次超时并重置控制通道；后续视觉 QA 按根目录 `AGENTS.md`：先做不超过 10 秒健康检查，仅恢复一次，失败则使用本地同构静态预览、接口/资源哈希或外部浏览器，不反复长时间等待。
- 生产公网是 IP HTTPS，证书由 `novae-ip-cert-renew.timer` 定时续期；不要因普通前端发布修改 Nginx 或证书。
- 本文件记录的生产版本是最后一次已验证基线；新会话仍需先查询线上 symlink、服务状态和接口 `as_of`，不能把文档时间当实时行情时间。

## 9. 不能改动/必须注意的约束

1. 不得恢复样例模式、随机数据或伪造价格、涨跌幅、胜率、产业指数。
2. 不得隐藏降级、缓存、缺失和数据时间；详情中必须能追溯来源与方法。
3. 不得泄露授权码规则、真实凭证或用户 API Key；个人 API Key 继续仅存浏览器。
4. 不得把 ChatGPT 网页额度描述成可供后端直接调用；Codex OAuth 和 API Key 是两条独立路径。
5. 不得在普通 NOVAE 发布中重启或修改 NOVAE News、Clash/夜煞云代理、Nginx、证书和旧 Berkshire 容器。
6. 不得覆盖 `/var/lib/novae/novae.db` 或 `/etc/novae/novae.env`。
7. 保持当前深绿/荧光绿高密度设计、中文界面和移动端兼容；后续系统产品设计需调用 Product Design 插件。
8. 本地视觉 QA 默认优先 Codex 内置浏览器，并先做不超过 10 秒的健康检查；用户明确指定 Chrome 或内置浏览器恢复失败时再切换。
9. 修改前先执行 `git status`；不回滚用户改动；较大开发建分支；测试后分阶段提交。

## 10. 开发、测试与部署速查

### 本地后端

```powershell
$python = "C:\Users\MaFangming\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$env:PYTHONPATH = (Resolve-Path "novae/backend/.test-runtime").Path + ";" + (Resolve-Path "novae/backend/src").Path
& $python -m uvicorn novae_api.main:app --host 127.0.0.1 --port 8770
```

### 本地前端

```powershell
$env:Path = "E:\AI\node.js;$env:Path"
& "E:\AI\node.js\npm.cmd" --prefix novae/frontend run dev -- --host 127.0.0.1 --port 4174
```

### 必跑验证

```powershell
$python = "C:\Users\MaFangming\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$env:PYTHONPATH = (Resolve-Path "novae/backend/.test-runtime").Path + ";" + (Resolve-Path "novae/backend/src").Path
& $python -m pytest novae/backend/tests -q
& "E:\AI\node.js\npm.cmd" --prefix novae/frontend test -- --run
& "E:\AI\node.js\npm.cmd" --prefix novae/frontend run build
```

最后一次完整验证结果（2026-08-13）：后端 `646 passed`；前端 `38` 个测试文件、`218 passed`；TypeScript 类型检查和生产构建成功。构建仅保留应用与 K 线 chunk 超过 500 KB 的既有警告。

### 生产环境

- 地址：<https://36.151.146.124/>
- SSH：`ssh -i "E:\AI\项目\miyao7.pem" root@36.151.146.124`，密钥别名 `miyao7`。
- API：`127.0.0.1:8770`；数据库：`/var/lib/novae/novae.db`。
- 当前前端发布：`/opt/novae/releases/20260813-8ad71a56/frontend/dist`；直接前端回滚点为 `/opt/novae/releases/20260812-04e9323d/frontend/dist`。当前后端发布保持 `/opt/novae/releases/20260812-6bcf6e01/backend`。
- 生产配置 `NOVAE_AUCTION_STRATEGY_VERSION=auction-board-v1.5.0`；不要覆盖其他环境变量。
- 发布前先读取三个线上 symlink；上一个回滚点以 `/opt/novae/releases/` 的实际目录为准，不使用本文旧路径猜测。
- 发布方式：前端在本机构建并上传为新 release；纯前端改动只原子切换 `/opt/novae/frontend`，不重启 API。后端改动才切换 `backend/deploy` 并重启 `novae-api.service`。

## 11. Git 交接信息

- 当前分支：`codex/auction-buy-alert`。
- 当前生产前端核心提交：`8ad71a56`；生产后端基线提交：`6bcf6e01`。
- 本轮核心提交：
  - `cbf9e184..039825da`：竞价策略规格、指标口径与实施计划。
  - `408f476b..4034a666`：竞价合同、存储、候选、评分、执行、绩效与 API。
  - `6794c0a9`：免费 Level-1 市场、板块、龙虎榜和公告证据装配。
  - `a106379c`：短线双模式竞价工作区和桌面/移动端交互。
  - `4e55e92d`：生产启用、Level-1 边界说明和轮询性能保护。
  - `83b8828`：稳定研究评分与交易区间。
  - `b1e1dfd`：连续盘中时机评分。
  - `2b01c60..6affff9`：入场状态迟滞、过期、指纹和失败失效。
  - `401fd92..eb0eed4`：前端盘中时机与交易计划表达。
  - `4db7f90..32db28e`：雷达/高倍潜力移动卡片统一与几何校正。
  - `f7082bb..2502515`：AI 产业链移动分类导航和稳定性。
  - `e49ce70`：指数截断、详情状态语义和自选股短列表修复。
  - `7549e84`：稳定雷达操作建议。
  - `e6ad878`：确定性的个股决策快照。
  - `f54117e`：移动端 24px 决策卡、自选持仓与操作建议。
  - `2312ea9`：4 类新闻日报与交易日 08:30 定时生成。
  - `b5cd795`：产业板块去重。
  - `19451cb`：过期行情降为等待确认，详情文案明确化。
  - `66304ae`：日报 timer 读取当前 release 源码路径。
  - `a02f8cdc..a246d1f7`：竞价观察池持久化、评分、冻结、运行时、API、阶段化页面、共享移动卡片与首轮视觉 QA。
  - `3bdb518c`：保留跨阶段旧快照、修复闭市卡片与盘中阶段映射、拆分超长模块、补齐文档和规范。
  - `77db1ca7`：核心池为空且储备池有数据时自动展示储备池，不抢占用户同阶段手动选择。
  - `25ad961f`：忽略本地运行、测试和部署临时产物。
  - `8ad71a56`：正式买入多标的置顶提醒、逐条关闭记忆、详情跳转和移动端适配。
- 不要只看计划文件的 checkbox；用 `git log`、测试和生产接口判断实际状态。

## 12. 新会话启动提示词

```text
请继续开发 E:\AI\项目\berkshire-auction-observation-recovery 中的 NOVAE 项目，当前工作分支为 codex/auction-buy-alert；不要在未处理主工作区脏改动前强行合并。

开始前必须：
1. 阅读 E:\AI\项目\berkshire-auction-observation-recovery\AGENTS.md。
2. 阅读 E:\AI\项目\berkshire-auction-observation-recovery\NOVAE_PROJECT_CONTEXT.md，并把它作为当前交接基线。
3. 执行 git status、git branch --show-current、git log -10 --oneline，确认现有改动，禁止覆盖或回滚不属于你的修改。
4. 活动产品目录是 novae/；agent/、frontend/、deploy/ 属于暂停维护的旧 Berkshire/Vibe 系统，除非任务明确要求，否则不要改。
5. 先核对线上 https://36.151.146.124/ 的服务版本、接口 as_of/trade_date 和真实数据，再开始修改；不要把交接文档中的历史验证值当成实时行情。

工作原则：
- 全程中文，站在产品经理、体验设计师和高级工程师视角说明方案、影响和验证证据；需要产品决策时给出明确建议。
- 数据真实性优先：禁止样例、随机值和无标签降级；缺失或缓存必须明确展示来源与时间。
- 个人 API Key 只保存在用户浏览器；不得泄露授权码规则、Cookie、OAuth token 或生产环境秘密。
- 涉及 UI/交互时调用 Product Design 插件，保持当前深绿荧光绿高密度风格并完成桌面、平板、移动端视觉回归；浏览器选择遵循根目录 `AGENTS.md` 的 10 秒健康检查规则。
- 修改前先写或补回归测试，完成后运行后端全量测试、前端全量测试和生产构建；分阶段 commit，并按现有 NOVAE release/symlink 流程部署，只重启 novae-api.service。

本次具体任务：<在这里填写新需求；若暂时没有，优先执行 NOVAE_PROJECT_CONTEXT.md 的“P0 竞价影子运行”，核对 09:15 候选、09:25 冻结、09:30 执行和策略样本记录，并报告真实数据证据。>
```
