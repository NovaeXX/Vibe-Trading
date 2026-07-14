# NOVAE 基础壳、统一连接与跨市场自选 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立后续五个工作区共用的连接会话、跨市场自选、浏览器历史和桌面 / 移动响应式外壳。

**Architecture:** 后端把会话分为 `owner` 与 `member` 两个范围，个人 API 只用于验证并通过服务端 HMAC 生成不可逆用户标识，原始密钥不落库。自选项统一使用 `(market, symbol)`；前端先本地写入再异步同步，并把旧 A 股本地数据迁移到 v2。页面导航继续使用轻量 History API，不引入新的路由依赖。

**Tech Stack:** Python 3.11+、FastAPI、Pydantic v2、SQLite、httpx、pytest、React 19、TypeScript、Vitest、Lucide React、CSS。

## Global Constraints

- 正式 UI 修改前必须调用 `product-design:image-to-code`，完成后调用 Product Design 的设计 QA 流程。
- 页面四周无外边距；卡片圆角不超过 8px。
- 桌面正文 14 至 15px、辅助文字至少 12px；移动正文 15px、辅助文字至少 13px。
- 触控目标至少 44 x 44px；移动端最小宽度 360px。
- 页面不得出现动态授权码的规则、前缀或日期示例。
- API Key 只持久化在浏览器，服务器数据库和日志不得保存原始值。
- `NOVAE_MEMBER_IDENTITY_SECRET` 必须是生产环境显式配置的持久随机值；缺失时禁用个人 API 会话，不能使用代码默认值。
- 使用现有依赖，不加入 React Router 或新的状态管理库。
- 每个任务严格执行测试先行，提交前只暂存任务列出的文件。

---

## 文件结构

### 后端新增

- `novae/backend/src/novae_api/models/instruments.py`：跨市场代码和市场枚举。
- `novae/backend/src/novae_api/security/member_identity.py`：使用服务端 HMAC 派生个人 API 用户标识。
- `novae/backend/src/novae_api/services/model_connection.py`：验证 OpenAI 兼容模型连接，不保存密钥。
- `novae/backend/tests/security/test_member_identity.py`：HMAC 稳定性和脱敏测试。
- `novae/backend/tests/services/test_model_connection.py`：接口白名单、验证和异常测试。

### 后端修改

- `novae/backend/src/novae_api/config.py`：连接验证、HMAC 和允许的模型域名配置。
- `novae/backend/src/novae_api/storage/schema.py`：会话范围和跨市场自选迁移。
- `novae/backend/src/novae_api/security/sessions.py`：会话增加 `scope`。
- `novae/backend/src/novae_api/api/routes/auth.py`：统一连接接口和能力状态。
- `novae/backend/src/novae_api/storage/watchlists.py`：按市场和代码读写。
- `novae/backend/src/novae_api/api/routes/watchlists.py`：跨市场合同和校验。
- `novae/backend/tests/security/test_sessions.py`
- `novae/backend/tests/api/test_watchlists_api.py`
- `novae/backend/tests/storage/test_database.py`

### 前端新增

- `novae/frontend/src/lib/connectionSettings.ts`：个人模型配置的浏览器存储和迁移。
- `novae/frontend/src/hooks/useWorkspaceHistory.ts`：菜单、详情和弹窗的浏览器历史。
- `novae/frontend/src/components/navigation/WorkspaceNavigation.tsx`：桌面侧栏和平板 / 手机导航。
- `novae/frontend/src/components/ranking/MobileRankingList.tsx`：后续榜单共用的移动卡片容器。
- `novae/frontend/src/lib/connectionSettings.test.ts`
- `novae/frontend/src/hooks/useWorkspaceHistory.test.tsx`

### 前端修改

- `novae/frontend/src/lib/api.ts`：连接状态与跨市场自选合同。
- `novae/frontend/src/components/settings/SettingsDialog.tsx`：单输入连接页面。
- `novae/frontend/src/components/settings/SettingsDialog.test.tsx`
- `novae/frontend/src/components/watchlist/WatchlistContext.tsx`：v1 到 v2 本地迁移。
- `novae/frontend/src/components/watchlist/WatchlistContext.test.tsx`
- `novae/frontend/src/components/watchlist/WatchButton.tsx`
- `novae/frontend/src/app/App.tsx`
- `novae/frontend/src/app/App.test.tsx`
- `novae/frontend/src/styles.css`

## 稳定接口

```python
class MarketCode(str, Enum):
    A = "A"
    US = "US"
    KR = "KR"
    JP = "JP"


class InstrumentId(ContractModel):
    market: MarketCode
    symbol: str = Field(min_length=1, max_length=24)


class SessionScope(str, Enum):
    OWNER = "owner"
    MEMBER = "member"
```

```ts
export type MarketCode = "A" | "US" | "KR" | "JP";

export interface InstrumentId {
  market: MarketCode;
  symbol: string;
}

export type WorkspaceId = "overview" | "radar" | "potential" | "watchlist" | "daily";
```

---

### Task 1: 数据库迁移和有范围的会话

**Files:**
- Create: `novae/backend/src/novae_api/models/instruments.py`
- Modify: `novae/backend/src/novae_api/storage/schema.py`
- Modify: `novae/backend/src/novae_api/security/sessions.py`
- Modify: `novae/backend/src/novae_api/storage/watchlists.py`
- Test: `novae/backend/tests/storage/test_database.py`
- Test: `novae/backend/tests/security/test_sessions.py`
- Test: `novae/backend/tests/api/test_watchlists_api.py`

**Interfaces:**
- Consumes: 现有 `Database.initialize()` 和 `auth_sessions`、`watchlist_items` 表。
- Produces: `MarketCode`、`InstrumentId`、`SessionScope`、`SessionManager.create(owner_id, scope=...)`，以及迁移期间继续可用的旧 A 股自选 Store 合同。

- [ ] **Step 1: 写出迁移和范围失败测试**

```python
def test_schema_migrates_a_share_watchlist_items_to_market_symbol(tmp_path) -> None:
    database = database_at_version_two(tmp_path)
    database.initialize()
    with database.connection() as connection:
        row = connection.execute(
            "SELECT market, symbol, name FROM watchlist_items"
        ).fetchone()
    assert dict(row) == {"market": "A", "symbol": "600000", "name": "浦发银行"}


def test_session_round_trip_keeps_scope(tmp_path) -> None:
    manager = session_manager(tmp_path)
    created = manager.create("api:abc", scope=SessionScope.MEMBER)
    resolved = manager.resolve(created.token)
    assert resolved is not None
    assert resolved.owner_id == "api:abc"
    assert resolved.scope is SessionScope.MEMBER
```

- [ ] **Step 2: 运行测试并确认失败**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/storage/test_database.py novae/backend/tests/security/test_sessions.py -q
```

Expected: `market`、`symbol` 或 `scope` 字段不存在。

- [ ] **Step 3: 实现版本 3 和版本 4 迁移**

```python
SCHEMA_VERSION = 4

MIGRATIONS[3] = (
    "ALTER TABLE auth_sessions ADD COLUMN scope TEXT NOT NULL DEFAULT 'owner'",
)

MIGRATIONS[4] = (
    """
    CREATE TABLE watchlist_items_v4 (
        watchlist_id TEXT NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
        market TEXT NOT NULL CHECK (market IN ('A', 'US', 'KR', 'JP')),
        symbol TEXT NOT NULL,
        name TEXT NOT NULL,
        added_at TEXT NOT NULL,
        PRIMARY KEY (watchlist_id, market, symbol)
    )
    """,
    """
    INSERT INTO watchlist_items_v4 (watchlist_id, market, symbol, name, added_at)
    SELECT watchlist_id, 'A', code, name, added_at FROM watchlist_items
    """,
    "DROP TABLE watchlist_items",
    "ALTER TABLE watchlist_items_v4 RENAME TO watchlist_items",
)
```

`SessionManager.create()` 默认 `OWNER`，保证旧调用不变；解析未知 scope 时拒绝会话，不回退为 owner。

同步把现有 `WatchlistStore` 的内部 SQL 从旧 `code` 列改为固定 `market='A'` 的 `symbol` 列，但对现有路由仍返回 `code`。这一步只保证迁移提交可运行，不提前增加跨市场 API；Task 3 再扩展公开合同。

- [ ] **Step 4: 运行测试并确认通过**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/storage/test_database.py novae/backend/tests/security/test_sessions.py novae/backend/tests/api/test_watchlists_api.py -q
```

Expected: 全部通过，旧 A 股记录迁移后不丢失。

- [ ] **Step 5: 提交**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/models/instruments.py novae/backend/src/novae_api/storage/schema.py novae/backend/src/novae_api/security/sessions.py novae/backend/src/novae_api/storage/watchlists.py novae/backend/tests/storage/test_database.py novae/backend/tests/security/test_sessions.py novae/backend/tests/api/test_watchlists_api.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: add scoped sessions and market-aware instruments'
```

### Task 2: 个人 API 验证与统一连接

**Files:**
- Create: `novae/backend/src/novae_api/security/member_identity.py`
- Create: `novae/backend/src/novae_api/services/model_connection.py`
- Modify: `novae/backend/src/novae_api/config.py`
- Modify: `novae/backend/src/novae_api/api/routes/auth.py`
- Test: `novae/backend/tests/security/test_member_identity.py`
- Test: `novae/backend/tests/services/test_model_connection.py`
- Create: `novae/backend/tests/api/test_auth_api.py`
- Modify: `novae/backend/tests/test_config.py`

**Interfaces:**
- Consumes: Task 1 的 `SessionScope` 和 `SessionManager.create()`。
- Produces: `POST /auth/connect`、扩展后的 `AuthStatus`、`require_connected()`。

- [ ] **Step 1: 写出不落库身份和连接验证测试**

```python
def test_member_id_is_stable_hmac_without_key_fragment() -> None:
    identity = derive_member_id("sk-secret-value", secret="server-secret")
    assert identity == derive_member_id("sk-secret-value", secret="server-secret")
    assert "sk-secret-value" not in identity
    assert identity.startswith("api:")


def test_personal_connection_creates_member_session(client, model_validator) -> None:
    response = client.post("/api/novae/v1/auth/connect", json={
        "credential": "sk-valid",
        "provider": "openai",
        "model": "gpt-5-mini",
        "base_url": "https://api.openai.com/v1",
    })
    assert response.status_code == 200
    assert response.json()["scope"] == "member"
    assert model_validator.seen_key == "sk-valid"
    assert "sk-valid" not in database_dump(client)
```

同时增加配置测试：生产环境缺少 `NOVAE_MEMBER_IDENTITY_SECRET` 时个人 API 能力为禁用；配置持久密钥后能力启用，且状态响应不返回密钥内容。

- [ ] **Step 2: 运行测试并确认失败**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/security/test_member_identity.py novae/backend/tests/services/test_model_connection.py novae/backend/tests/api/test_auth_api.py novae/backend/tests/test_config.py -q
```

Expected: 新服务和 `/auth/connect` 不存在。

- [ ] **Step 3: 实现 HMAC、域名限制和连接接口**

```python
def derive_member_id(api_key: str, *, secret: str) -> str:
    digest = hmac.new(secret.encode(), api_key.encode(), hashlib.sha256).hexdigest()
    return f"api:{digest[:32]}"


class ConnectRequest(ContractModel):
    credential: SecretStr
    provider: str | None = None
    model: str | None = None
    base_url: AnyHttpUrl | None = None
```

接口先用常量时间比较校验授权码；未命中时再按高级选项中的服务商（默认 OpenAI）执行真实 API 验证。这样不依赖 `sk-` 等不完整的前缀猜测，也不向页面泄露授权码规则。`ModelConnectionValidator.validate()` 只允许配置中的 HTTPS 主机，拒绝 localhost、环回、私网和非 HTTPS 地址；OpenAI 兼容验证调用服务商的最小只读端点，请求和异常中都不拼接密钥。成功后使用 HMAC 身份创建 `MEMBER` 会话，授权码继续创建 `OWNER` 会话。生产环境未配置 `NOVAE_MEMBER_IDENTITY_SECRET` 时返回明确的服务能力不可用，不得临时生成导致重启后身份变化的密钥。

- [ ] **Step 4: 运行连接、安全和授权回归**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/security novae/backend/tests/services/test_model_connection.py novae/backend/tests/api/test_auth_api.py novae/backend/tests/test_config.py -q
```

Expected: 全部通过；私网 URL 返回 422，错误正文不含 credential。

- [ ] **Step 5: 提交**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/security/member_identity.py novae/backend/src/novae_api/services/model_connection.py novae/backend/src/novae_api/config.py novae/backend/src/novae_api/api/routes/auth.py novae/backend/tests/security/test_member_identity.py novae/backend/tests/services/test_model_connection.py novae/backend/tests/api/test_auth_api.py novae/backend/tests/test_config.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: add unified owner and personal API connection'
```

### Task 3: 跨市场服务器自选

**Files:**
- Modify: `novae/backend/src/novae_api/storage/watchlists.py`
- Modify: `novae/backend/src/novae_api/api/routes/watchlists.py`
- Modify: `novae/backend/tests/api/test_watchlists_api.py`

**Interfaces:**
- Consumes: Task 1 的 `MarketCode`、`InstrumentId` 和迁移后表结构；Task 2 的 `require_connected()`。
- Produces: `WatchlistStore.add(owner_id, market, symbol, name)` 和跨市场自选 API。

- [ ] **Step 1: 写出同代码跨市场和删除测试**

```python
def test_watchlist_distinguishes_same_symbol_across_markets(connected_client) -> None:
    for market in ("US", "JP"):
        response = connected_client.post("/api/novae/v1/watchlists/items", json={
            "market": market, "symbol": "7203", "name": f"Toyota {market}"
        })
        assert response.status_code == 200
    items = connected_client.get("/api/novae/v1/watchlists").json()["items"]
    assert {(row["market"], row["symbol"]) for row in items} == {("US", "7203"), ("JP", "7203")}


def test_delete_requires_market_and_symbol(connected_client) -> None:
    response = connected_client.delete("/api/novae/v1/watchlists/items/US/COHR")
    assert response.status_code == 204
```

- [ ] **Step 2: 运行测试并确认合同失败**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/api/test_watchlists_api.py -q
```

Expected: 旧接口只接受六位 A 股代码。

- [ ] **Step 3: 实现市场规范化和复合唯一键**

```python
class WatchlistItemCreate(InstrumentId):
    name: str = Field(min_length=1, max_length=80)


def normalize_watch_symbol(market: MarketCode, symbol: str) -> str:
    value = symbol.strip().upper()
    if market is MarketCode.A:
        return _validate_a_equity(value)
    if not re.fullmatch(r"[A-Z0-9.\-]{1,24}", value):
        raise HTTPException(status_code=422, detail="股票代码格式不正确")
    return value
```

`GET /watchlists` 返回一个列表而不是单一 `market`；删除路径固定为 `/watchlists/items/{market}/{symbol}`。

- [ ] **Step 4: 运行 API 和数据库测试**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/api/test_watchlists_api.py novae/backend/tests/storage/test_database.py -q
```

Expected: 全部通过，A 股旧合同通过迁移数据继续可读。

- [ ] **Step 5: 提交**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/storage/watchlists.py novae/backend/src/novae_api/api/routes/watchlists.py novae/backend/tests/api/test_watchlists_api.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: support cross-market server watchlists'
```

### Task 4: 浏览器连接设置和本地自选迁移

**Files:**
- Create: `novae/frontend/src/lib/connectionSettings.ts`
- Create: `novae/frontend/src/lib/connectionSettings.test.ts`
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/components/settings/SettingsDialog.tsx`
- Modify: `novae/frontend/src/components/settings/SettingsDialog.test.tsx`
- Modify: `novae/frontend/src/components/watchlist/WatchlistContext.tsx`
- Modify: `novae/frontend/src/components/watchlist/WatchlistContext.test.tsx`
- Modify: `novae/frontend/src/components/watchlist/WatchButton.tsx`

**Interfaces:**
- Consumes: Task 2 的 `/auth/connect` 和 Task 3 的跨市场自选 API。
- Produces: `loadConnectionSettings()`、`connect()`、`isWatched({market,symbol})`、`toggle(stock, source)`。

- [ ] **Step 1: 写出浏览器密钥和 v1 自选迁移测试**

```ts
it("stores a personal key only in browser settings", () => {
  saveConnectionSettings({ provider: "openai", model: "gpt-5-mini", baseUrl: "https://api.openai.com/v1", apiKey: "sk-local" });
  expect(loadConnectionSettings()?.apiKey).toBe("sk-local");
});

it("migrates A-share v1 entries to market-symbol v2", () => {
  localStorage.setItem("novae:watchlist:v1", JSON.stringify([{ code: "600000", exchange: "SH", name: "浦发银行", addedAt: "2026-07-15T00:00:00Z" }]));
  expect(readWatchlistV2()[0]).toMatchObject({ market: "A", symbol: "600000", name: "浦发银行" });
});
```

- [ ] **Step 2: 运行前端测试并确认失败**

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run src/lib/connectionSettings.test.ts src/components/watchlist/WatchlistContext.test.tsx
```

Expected: 新模块不存在，旧上下文没有 market / symbol。

- [ ] **Step 3: 实现单输入连接和本地 v2 数据**

```ts
export const CONNECTION_STORAGE_KEY = "novae:connection:v1";
export const WATCHLIST_STORAGE_KEY = "novae:watchlist:v2";

export function instrumentKey(id: InstrumentId): string {
  return `${id.market}:${id.symbol.toUpperCase()}`;
}
```

设置页只显示“授权码或 API 密钥”、显示 / 隐藏、连接、能力状态和折叠高级选项。前端不猜凭据类型；后端成功响应为 `owner` 时不写 localStorage，为 `member` 时才保存服务商、模型、base URL 和密钥。失败提示不说明授权码格式。

- [ ] **Step 4: 运行设置、自选和 API 类型测试**

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run src/lib/connectionSettings.test.ts src/components/settings/SettingsDialog.test.tsx src/components/watchlist/WatchlistContext.test.tsx
```

Expected: 全部通过；同一 symbol 的 US 与 JP 项可同时存在。

- [ ] **Step 5: 提交**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/frontend/src/lib/connectionSettings.ts novae/frontend/src/lib/connectionSettings.test.ts novae/frontend/src/lib/api.ts novae/frontend/src/components/settings/SettingsDialog.tsx novae/frontend/src/components/settings/SettingsDialog.test.tsx novae/frontend/src/components/watchlist/WatchlistContext.tsx novae/frontend/src/components/watchlist/WatchlistContext.test.tsx novae/frontend/src/components/watchlist/WatchButton.tsx
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: unify browser connection and cross-market watchlist state'
```

### Task 5: 浏览器历史和响应式应用壳

**Files:**
- Create: `novae/frontend/src/hooks/useWorkspaceHistory.ts`
- Create: `novae/frontend/src/hooks/useWorkspaceHistory.test.tsx`
- Create: `novae/frontend/src/components/navigation/WorkspaceNavigation.tsx`
- Create: `novae/frontend/src/components/ranking/MobileRankingList.tsx`
- Modify: `novae/frontend/src/app/App.tsx`
- Modify: `novae/frontend/src/app/App.test.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Consumes: `WorkspaceId` 和现有五个页面组件。
- Produces: `useWorkspaceHistory(defaultWorkspace)`、桌面 / 手机导航和移动榜单容器。

- [ ] **Step 1: 调用 Product Design 工作流并固定视觉目标**

加载 `product-design:image-to-code`，使用已确认的深青黑 / 荧光绿参考图和移动端关键路径稿。检查目标中正文、辅助文字、44px 触控和无外边距规则，再开始写测试。

- [ ] **Step 2: 写出返回键、刷新恢复和移动导航测试**

```tsx
it("restores the workspace from the URL and handles browser back", async () => {
  history.replaceState({}, "", "/?view=radar");
  render(<App />);
  expect(screen.getByRole("heading", { name: "实时雷达" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "自选股" }));
  history.back();
  window.dispatchEvent(new PopStateEvent("popstate"));
  expect(screen.getByRole("heading", { name: "实时雷达" })).toBeInTheDocument();
});

it("renders five mobile navigation targets", () => {
  render(<App />);
  expect(screen.getByRole("navigation", { name: "移动端主导航" }).querySelectorAll("button")).toHaveLength(5);
});
```

- [ ] **Step 3: 运行测试并确认失败**

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run src/hooks/useWorkspaceHistory.test.tsx src/app/App.test.tsx
```

Expected: History hook 和独立导航组件不存在。

- [ ] **Step 4: 实现 History API 与三档响应式壳**

```ts
export function readWorkspace(search = location.search): WorkspaceId {
  const value = new URLSearchParams(search).get("view");
  return isWorkspaceId(value) ? value : "overview";
}

export function pushWorkspace(workspace: WorkspaceId): void {
  const url = new URL(location.href);
  url.searchParams.set("view", workspace);
  history.pushState({ workspace }, "", url);
}
```

CSS 使用 `>=1280px` 完整侧栏、`768-1279px` 图标侧栏、`<=767px` 五项底部导航。手机底部导航文字至少 12px，页面使用 `100dvh` 并提供 `100vh` 回退；不隐藏数据时间，只压缩为一行状态。

- [ ] **Step 5: 运行前端回归和构建**

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend run build
```

Expected: 所有测试通过，构建成功，不新增依赖。

- [ ] **Step 6: 提交**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/frontend/src/hooks/useWorkspaceHistory.ts novae/frontend/src/hooks/useWorkspaceHistory.test.tsx novae/frontend/src/components/navigation/WorkspaceNavigation.tsx novae/frontend/src/components/ranking/MobileRankingList.tsx novae/frontend/src/app/App.tsx novae/frontend/src/app/App.test.tsx novae/frontend/src/styles.css
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: add responsive NOVAE shell and browser history'
```

### Task 6: 第一阶段完整回归

**Files:**
- Modify only when a verified defect is found in files listed above.

**Interfaces:**
- Consumes: Tasks 1 至 5 的稳定接口。
- Produces: 可供全球观察、排行和日报阶段复用的基础版本。

- [ ] **Step 1: 运行后端完整测试**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests -q
```

Expected: 全部通过。

- [ ] **Step 2: 运行前端完整测试和构建**

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend run build
```

Expected: 全部通过，生产构建成功。

- [ ] **Step 3: 检查数据库不包含测试密钥**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -c "from pathlib import Path; p=Path('novae/data/novae.db'); assert not p.exists() or b'sk-private-regression-key' not in p.read_bytes()"
```

Expected: 退出码为 0。测试使用唯一完整密钥 `sk-private-regression-key`，避免只搜索通用前缀造成误判；若生产数据库不存在，使用测试数据库执行同一检查。

- [ ] **Step 4: 检查提交边界**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' status --short
& 'E:\AI\git\Git\cmd\git.exe' log --oneline -6
```

Expected: 工作区干净，最近提交与六个任务对应；无生产密钥、构建目录或无关文件。
