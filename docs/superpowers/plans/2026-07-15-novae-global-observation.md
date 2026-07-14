# NOVAE 全球观察与 AI 产业链 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 交付“全球市场 / AI 产业链”双 Tab：前者展示全球宏观因子与全球产业指数，后者按八类 AI 产业链展示指数、主要市场和可加入自选的成分股。

**Architecture:** 页面只消费统一的 `GlobalObservationSnapshot`，不直接理解第三方数据格式。后端通过可替换 Provider 获取行情，`IndustryIndexEngine` 负责官方指数优先和 NOVAE 自建篮子回退；每条数据都携带来源、时间、时效和可用状态。临时源故障保留结构权重并显示缺失，不用剩余市场“补算”出虚假的完整指数。

**Tech Stack:** FastAPI、Pydantic v2、httpx、SQLite cache、pytest、React 19、TypeScript、Vitest、Lucide React、CSS。

## Global Constraints

- 复用基础阶段的 `MarketCode`、`InstrumentId` 和跨市场自选，不另建第二套股票身份。
- 全球宏观因子不做四市场权重合成，只展示其真实标的值。
- 全球产业指数与 AI 产业链指数使用同一计算引擎，但属于两个独立信息层级。
- AI 产业链不展示 DRAM、HBM、SSD 等设备现货价；这些名称仅可作为“板块指数”或子行业。
- 无成分股的市场不渲染；有成分股但源故障时显示“暂不可用”，不得静默删除。
- 任何样例、随机数、硬编码涨跌幅不得进入生产接口。
- 页面四周无外边距；移动端不得出现整页横向滚动。

---

## 稳定合同

```python
class DataAvailability(str, Enum):
    LIVE = "live"
    DELAYED = "delayed"
    STALE = "stale"
    UNAVAILABLE = "unavailable"

class DataStamp(ContractModel):
    source: str
    as_of: datetime | None
    availability: DataAvailability
    delay_minutes: int | None = None
    message: str | None = None

class ObservationValue(ContractModel):
    id: str
    name: str
    value: float | None
    change_pct: float | None
    unit: str | None = None
    stamp: DataStamp

class IndustryConstituent(ContractModel):
    instrument: InstrumentId
    name: str
    role: Literal["core", "secondary"]
    price: float | None
    change_pct: float | None
    weight: float | None
    stamp: DataStamp

class IndustryIndexSummary(ObservationValue):
    category: str
    method: Literal["official", "novae_basket"]
    markets: list[MarketCode]
```

```ts
export interface GlobalObservationSnapshot {
  generatedAt: string;
  macroFactors: ObservationValue[];
  globalIndustries: IndustryIndexSummary[];
  aiCategories: AiIndustryCategory[];
  warnings: DataWarning[];
}
```

八个一级分类固定为：算力芯片、存储系统、高速互联、服务器与网络、半导体制造、核心元件、数据中心基础设施、算力服务。二级指数由版本化目录配置，不能散落在 React 组件中。

---

### Task 1: 建立跨市场数据合同和版本化产业目录

**Files:**
- Create: `novae/backend/src/novae_api/models/global_observation.py`
- Create: `novae/backend/src/novae_api/services/industry_catalog.py`
- Create: `novae/backend/src/novae_api/data/industry_catalog.v1.json`
- Test: `novae/backend/tests/models/test_global_observation_contracts.py`
- Test: `novae/backend/tests/services/test_industry_catalog.py`

- [ ] **Step 1: 写失败测试**：验证八个一级分类、CPO / HBM 等二级指数、成分股 `(market, symbol)` 唯一，以及空市场不出现在 `markets`。
- [ ] **Step 2: 运行测试并确认失败**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/models/test_global_observation_contracts.py novae/backend/tests/services/test_industry_catalog.py -q
```

- [ ] **Step 3: 实现合同与目录加载器**：启动时校验重复代码、非法市场、空分类和缺失中文名；目录包含指数标识、分类、市场、核心 / 次要角色和可选官方指数代码。
- [ ] **Step 4: 运行测试并提交**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/models/global_observation.py novae/backend/src/novae_api/services/industry_catalog.py novae/backend/src/novae_api/data/industry_catalog.v1.json novae/backend/tests/models/test_global_observation_contracts.py novae/backend/tests/services/test_industry_catalog.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: define global observation contracts and industry catalog'
```

### Task 2: 接入可替换的全球行情 Provider

**Files:**
- Create: `novae/backend/src/novae_api/providers/global_market/__init__.py`
- Create: `novae/backend/src/novae_api/providers/global_market/base.py`
- Create: `novae/backend/src/novae_api/providers/global_market/macro.py`
- Create: `novae/backend/src/novae_api/providers/global_market/equities.py`
- Modify: `novae/backend/src/novae_api/config.py`
- Test: `novae/backend/tests/providers/test_global_macro.py`
- Test: `novae/backend/tests/providers/test_global_equities.py`

**Provider boundary:**

```python
class GlobalQuoteProvider(Protocol):
    async def quotes(self, instruments: Sequence[InstrumentId]) -> dict[InstrumentId, ObservationValue]: ...

class MacroProvider(Protocol):
    async def snapshot(self, factor_ids: Sequence[str]) -> dict[str, ObservationValue]: ...
```

- [ ] **Step 1: 写失败测试**：固定 HTTP fixture，覆盖 FRED 宏观序列、美股行情、韩股 / 日股不可用状态、超时和响应字段缺失。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 实现官方适配层**：宏观优先 FRED；美股优先已配置 Alpaca IEX；韩股使用 KRX 可获得的日线；日股使用 J-Quants。没有凭据或授权时返回 `UNAVAILABLE`，不生成替代值。所有密钥从环境变量读取且不进入日志。
- [ ] **Step 4: 添加配置校验**：生产环境仅启用实际配置成功的 Provider；明确延迟分钟和许可证提示。
- [ ] **Step 5: 运行测试并提交**。

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/providers/global_market novae/backend/src/novae_api/config.py novae/backend/tests/providers/test_global_macro.py novae/backend/tests/providers/test_global_equities.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: add replaceable global market data providers'
```

### Task 3: 实现官方指数优先和 NOVAE 篮子指数

**Files:**
- Create: `novae/backend/src/novae_api/services/industry_index.py`
- Test: `novae/backend/tests/services/test_industry_index.py`

- [ ] **Step 1: 写计算失败测试**，至少覆盖：
  - 官方指数有值时不执行篮子算法；
  - 普通板块基准市场权重 US 35%、A 30%、KR 20%、JP 15%；
  - 存储 / HBM 权重 US 35%、KR 30%、A 20%、JP 15%；
  - 单股上限 15%，核心相关系数 1、次要 0.5；
  - 结构性没有某市场时重分配；临时源故障时不重分配；
  - 基点 1000，涨跌幅以最近两个有效交易点计算。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 用纯函数实现引擎**，计算结果同时返回 `coverage_pct`、缺失市场和计算方法；覆盖率不足 60% 时指数状态为 `STALE` 或 `UNAVAILABLE`，不得显示成完整实时值。
- [ ] **Step 4: 运行测试、性质边界测试并提交**。

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_industry_index.py -q
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/services/industry_index.py novae/backend/tests/services/test_industry_index.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: calculate transparent NOVAE industry indices'
```

### Task 4: 聚合、缓存和全球观察 API

**Files:**
- Create: `novae/backend/src/novae_api/services/global_observation.py`
- Create: `novae/backend/src/novae_api/api/routes/global_observation.py`
- Modify: `novae/backend/src/novae_api/main.py`
- Modify: `novae/backend/src/novae_api/storage/cache.py`
- Test: `novae/backend/tests/services/test_global_observation.py`
- Test: `novae/backend/tests/api/test_global_observation_api.py`

- [ ] **Step 1: 写失败测试**：`GET /api/novae/v1/global-observation` 返回宏观、全球产业和 AI 分类；`GET /api/novae/v1/global-observation/industries/{id}` 返回成分股；局部 Provider 失败仍返回 200 和 scoped warning；缓存命中不重复打外部接口。
- [ ] **Step 2: 运行测试并确认失败**。
- [ ] **Step 3: 实现聚合服务**：宏观缓存 5 分钟；A 股盘中 30 秒；美股按 Provider 能力；韩日低频数据按交易日缓存。手动刷新使用 `refresh=true` 绕过短缓存但仍受单飞锁和最小请求间隔保护。
- [ ] **Step 4: 注册路由并运行 API 回归**。
- [ ] **Step 5: 提交**。

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/services/global_observation.py novae/backend/src/novae_api/api/routes/global_observation.py novae/backend/src/novae_api/main.py novae/backend/src/novae_api/storage/cache.py novae/backend/tests/services/test_global_observation.py novae/backend/tests/api/test_global_observation_api.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: expose cached global observation API'
```

### Task 5: 实现全球市场与 AI 产业链页面

**Files:**
- Create: `novae/frontend/src/pages/GlobalObservation.tsx`
- Create: `novae/frontend/src/pages/GlobalObservation.test.tsx`
- Create: `novae/frontend/src/components/global/ObservationTabs.tsx`
- Create: `novae/frontend/src/components/global/MetricGrid.tsx`
- Create: `novae/frontend/src/components/global/IndustrySection.tsx`
- Create: `novae/frontend/src/components/global/IndustryDetail.tsx`
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/app/App.tsx`
- Modify: `novae/frontend/src/styles.css`

- [ ] **Step 1: 调用 `product-design:image-to-code`**：以已确认的深青黑、荧光绿视觉为目标，先检查桌面和 360px 移动布局；不照搬参考图的数据卡堆叠密度。
- [ ] **Step 2: 写失败测试**：默认“全球市场”；宏观下方是“全球产业数据”；第二 Tab 才显示 AI 产业链；无结构性市场不展示；故障市场展示暂不可用；股票星标可加入自选；标题右侧没有面向新用户的长说明。
- [ ] **Step 3: 运行测试并确认失败**。
- [ ] **Step 4: 实现页面**：指数卡点击打开不嵌套卡片的详情区；公式和来源收口到 `Info` 图标，桌面 hover / focus、移动点击；刷新保留旧内容并显示局部加载状态。
- [ ] **Step 5: 完成移动端样式**：360px 单列或双列自适应，无横向滚动；详情全屏；正文 15px、辅助 13px、触控 44px。
- [ ] **Step 6: 运行测试、构建并提交**。

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run src/pages/GlobalObservation.test.tsx
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend run build
& 'E:\AI\git\Git\cmd\git.exe' add novae/frontend/src/pages/GlobalObservation.tsx novae/frontend/src/pages/GlobalObservation.test.tsx novae/frontend/src/components/global novae/frontend/src/lib/api.ts novae/frontend/src/app/App.tsx novae/frontend/src/styles.css
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: build responsive global observation workspace'
```

### Task 6: 数据真实性与阶段回归

- [ ] **Step 1:** 运行后端完整测试和前端完整测试 / 构建。
- [ ] **Step 2:** 使用真实配置启动服务，逐条核对 `source`、`as_of`、延迟和不可用状态；不比较“数值是否看起来合理”，而是比较原始响应和归一化结果。
- [ ] **Step 3:** 关闭每个跨市场凭据各测试一次，确认页面显示不可用而不是伪造回退。
- [ ] **Step 4:** 检查所有股票星标进入同一个跨市场自选上下文。
- [ ] **Step 5:** 记录验证结果到发布计划的证据表；此阶段不切换根域名。
