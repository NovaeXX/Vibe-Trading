# NOVAE 新闻驱动每日日报 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把每日日报改造成新闻优先的结构化研究：覆盖上一交易日 15:00 至当前时间，展示与股票、行业、大宗商品或指数有关的新闻，以及看涨 / 看跌 / 中性 / 无法判断结论、期限、强度和证据。

**Architecture:** 流程分成四层：真实新闻窗口 -> 规则去重聚类与实体候选 -> AI 结构化判断 -> 严格校验和 Markdown 渲染。AI 不直接读取网页，也不创造实体；它只能引用输入事件 ID 和已知标的。个人 API 凭据只存在于浏览器和任务内存；服务器 Codex OAuth 与 OpenAI 兼容 API 共用 `AnalysisModel` 协议。任何 AI 失败都回退为“事实已收集、尚未分析”，旧报告继续展示。

**Tech Stack:** FastAPI、Pydantic v2、httpx、oauth-cli-kit、SQLite、pytest、React 19、TypeScript、Vitest、React Markdown、Lucide React、CSS。

## Stable Contracts

```python
class NewsCategory(str, Enum):
    POLICY_MACRO = "policy_macro"
    INDUSTRY_TECH = "industry_tech"
    COMPANY = "company"
    CAPITAL_REGULATORY = "capital_regulatory"
    COMMODITY = "commodity"
    INDEX = "index"

class ImpactDirection(str, Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"
    UNKNOWN = "unknown"

class ImpactTarget(ContractModel):
    kind: Literal["stock", "industry", "commodity", "index"]
    id: str
    name: str
    market: MarketCode | None = None

class NewsEventAnalysis(ContractModel):
    event_id: str
    title: str
    category: NewsCategory
    published_at: datetime
    source_names: list[str]
    summary: str
    targets: list[ImpactTarget]
    direction: ImpactDirection
    strength: Literal["low", "medium", "high"] | None
    horizon: Literal["intraday", "short", "medium", "long"] | None
    evidence_event_ids: list[str]
    caveat: str | None = None
```

结构化报告是事实源，Markdown 只是可读渲染。`ReportVersion` 同时保存 `content_json` 和 `content_markdown`，历史详情直接读取已保存版本，不重新调用 AI。

---

### Task 1: 建立新闻事件、分类和映射合同

**Files:**
- Create: `novae/backend/src/novae_api/models/news_report.py`
- Create: `novae/backend/src/novae_api/services/news_events.py`
- Modify: `novae/backend/src/novae_api/services/news_analysis.py`
- Test: `novae/backend/tests/models/test_news_report_contracts.py`
- Create: `novae/backend/tests/services/test_news_events.py`
- Modify: `novae/backend/tests/services/test_news_analysis.py`

- [ ] **Step 1: 写失败测试**，覆盖：标题 / 正文归一化去重、相似新闻聚类、六类新闻分类、股票优先于行业、行业优先于商品 / 指数、完全无关新闻被丢弃、同一事件保留多个来源。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 实现确定性预处理**：`event_id` 来自规范化标题、时间桶和核心实体哈希；聚类不依赖 AI，保证模型不可用时仍有事实结果。
- [ ] **Step 4: 映射只生成候选，不提前断言涨跌方向；股票候选必须在股票主数据中存在。
- [ ] **Step 5: 运行测试并提交**。

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/models/test_news_report_contracts.py novae/backend/tests/services/test_news_events.py novae/backend/tests/services/test_news_analysis.py -q
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/models/news_report.py novae/backend/src/novae_api/services/news_events.py novae/backend/src/novae_api/services/news_analysis.py novae/backend/tests/models/test_news_report_contracts.py novae/backend/tests/services/test_news_events.py novae/backend/tests/services/test_news_analysis.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: normalize and map investable news events'
```

### Task 2: 提供 Codex OAuth 与个人 API 的统一模型协议

**Files:**
- Create: `novae/backend/src/novae_api/providers/ai/__init__.py`
- Create: `novae/backend/src/novae_api/providers/ai/base.py`
- Create: `novae/backend/src/novae_api/providers/ai/openai_compatible.py`
- Create: `novae/backend/src/novae_api/providers/ai/codex_oauth.py`
- Create: `novae/backend/src/novae_api/services/model_runtime.py`
- Modify: `novae/backend/pyproject.toml`
- Modify: `novae/backend/src/novae_api/config.py`
- Create: `novae/backend/tests/providers/test_openai_compatible_ai.py`
- Create: `novae/backend/tests/providers/test_codex_oauth_ai.py`
- Create: `novae/backend/tests/services/test_model_runtime.py`

**Interface:**

```python
class AnalysisModel(Protocol):
    async def generate_json(self, *, system: str, payload: dict, schema: dict) -> dict: ...

class TransientModelConfig(ContractModel):
    kind: Literal["server_codex", "personal_api"]
    provider: str | None = None
    model: str | None = None
    base_url: AnyHttpUrl | None = None
    api_key: SecretStr | None = None
```

- [ ] **Step 1: 写失败测试**：标准 OpenAI 兼容 JSON 响应、Codex SSE 响应、超时、401、非 JSON、Schema 不匹配；断言错误和日志不含 API Key / OAuth token。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 实现 OpenAI 兼容适配器**：复用基础阶段 URL 白名单和私网阻断；凭据仅作为当前请求参数，不写全局环境变量。
- [ ] **Step 4: 实现 Codex OAuth 适配器**：复用项目现有 `oauth-cli-kit>=0.1.3` 登录令牌格式和固定 `chatgpt.com/backend-api/codex/responses` 地址；正式服务只读取服务器已登录令牌，网页不暴露 OAuth token。
- [ ] **Step 5: `ModelRuntime` 根据会话能力选择适配器**：owner 可用 server Codex；member 必须随生成请求提供个人配置；健康状态与“已连接”状态分开返回。
- [ ] **Step 6: 运行测试、更新锁定依赖并提交**。

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/providers/test_openai_compatible_ai.py novae/backend/tests/providers/test_codex_oauth_ai.py novae/backend/tests/services/test_model_runtime.py -q
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/providers/ai novae/backend/src/novae_api/services/model_runtime.py novae/backend/src/novae_api/config.py novae/backend/pyproject.toml novae/backend/tests/providers/test_openai_compatible_ai.py novae/backend/tests/providers/test_codex_oauth_ai.py novae/backend/tests/services/test_model_runtime.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: add transient Codex and API analysis runtime'
```

### Task 3: 实现结构化 AI 分析与证据校验

**Files:**
- Create: `novae/backend/src/novae_api/services/news_ai_analysis.py`
- Create: `novae/backend/src/novae_api/services/news_report_renderer.py`
- Test: `novae/backend/tests/services/test_news_ai_analysis.py`
- Test: `novae/backend/tests/services/test_news_report_renderer.py`

- [ ] **Step 1: 写失败测试**：模型引用不存在事件、虚构股票、删除重要事实、返回冲突方向、输出无法解析时全部被拒绝；首次错误携带校验问题重试一次；第二次失败返回事实版，不生成伪结论。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 提示词只给结构化事件、候选标的和允许枚举**；禁止模型补充未提供价格、财务或新闻事实。
- [ ] **Step 4: 校验器执行引用完整性**：每个 `evidence_event_id` 必须存在；stock target 必须命中候选标的；商品 / 指数必须命中白名单；`unknown` 不允许伪造 strength。
- [ ] **Step 5: 渲染顺序为“今日重点 -> 分类新闻 -> 个股影响 -> 行业 / 商品 / 指数影响 -> 无法判断与风险提示”，完全移除市场行情章节。
- [ ] **Step 6: 运行测试并提交**。

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_news_ai_analysis.py novae/backend/tests/services/test_news_report_renderer.py -q
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/services/news_ai_analysis.py novae/backend/src/novae_api/services/news_report_renderer.py novae/backend/tests/services/test_news_ai_analysis.py novae/backend/tests/services/test_news_report_renderer.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: validate evidence-backed news impact analysis'
```

### Task 4: 改造日报生成、存储和自动刷新

**Files:**
- Modify: `novae/backend/src/novae_api/models/report.py`
- Modify: `novae/backend/src/novae_api/storage/schema.py`
- Modify: `novae/backend/src/novae_api/storage/reports.py`
- Modify: `novae/backend/src/novae_api/services/daily_report.py`
- Modify: `novae/backend/src/novae_api/api/routes/reports.py`
- Modify: `novae/backend/tests/storage/test_database.py`
- Modify: `novae/backend/tests/services/test_daily_report.py`
- Modify: `novae/backend/tests/api/test_reports_api.py`

- [ ] **Step 1: 写失败测试**：窗口为上一交易日 15:00 到当前；`content_json` 可持久化；同一新闻指纹不重复生成；新闻变化后 `ensure` 创建任务；生成中继续返回上一版本；member 历史隔离；个人 key 不在 SQLite、report metadata 或 job error 中。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 增加 schema v5 `report_versions.content_json`**，旧报告读取时为 `None`；不破坏历史 Markdown。
- [ ] **Step 4: 删除 `market_loader` 和 `_market_section()` 依赖**；content hash 只由新闻窗口、聚类和分析版本构成。
- [ ] **Step 5: `POST /api/novae/v1/reports/daily/ensure` 接收 `TransientModelConfig`**：个人凭据放进进程内、带 TTL 的一次性任务上下文，任务结束立即删除；重启导致该任务失败但旧报告可读。owner server Codex 不需要浏览器传密钥。
- [ ] **Step 6: 未登录 GET 读取共享 owner 最新版；已连接用户读取自己的最新 / 历史；生成必须连接。
- [ ] **Step 7: 运行测试并提交**。

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/storage/test_database.py novae/backend/tests/services/test_daily_report.py novae/backend/tests/api/test_reports_api.py -q
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/models/report.py novae/backend/src/novae_api/storage/schema.py novae/backend/src/novae_api/storage/reports.py novae/backend/src/novae_api/services/daily_report.py novae/backend/src/novae_api/api/routes/reports.py novae/backend/tests/storage/test_database.py novae/backend/tests/services/test_daily_report.py novae/backend/tests/api/test_reports_api.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: persist structured news-first daily reports'
```

### Task 5: 新闻优先日报页面和历史阅读器

**Files:**
- Create: `novae/frontend/src/components/report/NewsEventCard.tsx`
- Create: `novae/frontend/src/components/report/NewsCategorySection.tsx`
- Create: `novae/frontend/src/components/report/ImpactBadge.tsx`
- Modify: `novae/frontend/src/pages/DailyReport.tsx`
- Modify: `novae/frontend/src/pages/DailyReport.test.tsx`
- Modify: `novae/frontend/src/components/report/ReportBody.tsx`
- Modify: `novae/frontend/src/components/report/ReportHistoryDialog.tsx`
- Modify: `novae/frontend/src/components/report/ReportHistoryDialog.test.tsx`
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/styles.css`

- [ ] **Step 1: 调用 `product-design:image-to-code`**：检查新闻扫读层级、方向颜色不能只靠颜色、移动详情和历史全屏。
- [ ] **Step 2: 写失败测试**：页面无市场行情；按六类新闻展示；股票 / 行业 / 商品 / 指数目标可区分；方向有文字和图标；生成时保留旧报告；AI 失败显示事实与“尚未分析”；历史按钮打开单独阅读页面 / 全屏弹层。
- [ ] **Step 3: 运行测试并确认失败**。
- [ ] **Step 4: 优先渲染 `content_json`**，旧历史没有 JSON 时回退 `ReportBody` Markdown；事件卡显示时间、来源、摘要、影响对象、方向、期限和证据，不显示无关新闻。
- [ ] **Step 5: 进入页面调用 `ensure`**：owner 使用 server Codex；personal API 从 `connectionSettings` 读取并仅随本次 HTTPS POST 发送。不可把 key 写进 URL、错误文本或 analytics。
- [ ] **Step 6: 移动端 360px 单列；历史和报告详情全屏；正文 15px、辅助 13px；操作按钮至少 44px。
- [ ] **Step 7: 运行测试、构建并提交**。

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run src/pages/DailyReport.test.tsx src/components/report/ReportHistoryDialog.test.tsx
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend run build
& 'E:\AI\git\Git\cmd\git.exe' add novae/frontend/src/components/report/NewsEventCard.tsx novae/frontend/src/components/report/NewsCategorySection.tsx novae/frontend/src/components/report/ImpactBadge.tsx novae/frontend/src/pages/DailyReport.tsx novae/frontend/src/pages/DailyReport.test.tsx novae/frontend/src/components/report/ReportBody.tsx novae/frontend/src/components/report/ReportHistoryDialog.tsx novae/frontend/src/components/report/ReportHistoryDialog.test.tsx novae/frontend/src/lib/api.ts novae/frontend/src/styles.css
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: present news-first daily analysis and history'
```

### Task 6: 隐私、事实和失败回归

- [ ] 使用 fixture 和真实新闻源分别生成一份报告，核对事件数、去重数、时间窗口和原始链接。
- [ ] 注入一个带明显虚构股票的模型响应，确认被校验器拒绝并回退事实版。
- [ ] 搜索测试数据库、日志、报告 JSON、job error 和浏览器网络 URL，确认不含测试 API Key。
- [ ] 断开 Codex 登录、让个人 API 返回 401、让新闻源超时，各验证旧报告仍显示且状态可理解。
- [ ] 后端完整测试；前端完整测试和生产构建。
