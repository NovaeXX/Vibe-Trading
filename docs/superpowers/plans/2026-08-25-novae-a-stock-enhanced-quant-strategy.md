# NOVAE A 股增强量化模拟系统 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 NOVAE 中交付同花顺插件优先、云端可降级、遵守 A 股真实成交规则的三账户量化模拟系统。

**Architecture:** Windows 本地采集器只通过回环地址读取同花顺 REST/WS，并以 HMAC 签名批次主动上传到 Linux 云端 NOVAE；插件令牌永不离开本机。云端以不可变数据批次驱动证券主目录、候选生成、三账户模拟账本和前端量化工作区；本机离线时仅对通用行情启用现有备选源，插件独占因子明确标记不可用。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLite WAL、httpx、websockets、React 19、TypeScript、Vitest、pytest、Windows Task Scheduler、systemd/Nginx。

**Spec:** `docs/superpowers/specs/2026-08-25-novae-a-stock-enhanced-quant-strategy-design.md`

## Global Constraints

- 策略版本固定为 `a-stock-enhanced-v1.0.0`；参数变更必须产生新版本，不能改写历史结果。
- 同花顺插件只允许 Windows 本机 `127.0.0.1` 访问；不得向公网暴露 `17180`、本机访问令牌或插件配置文件。
- 本机采集器使用主动上传；云端不反向连接用户电脑。
- 生产上传地址必须使用 HTTPS；只有自动化测试可使用进程内 mock URL，本机插件连接仍限定为 HTTP 回环地址。
- 同花顺数据有效时为首选；现有数据源只补缺，不能覆盖同一时点已经验证有效的插件值。
- 证券主目录来自同花顺市场目录；问财仅是可关闭的候选增强。
- 信号日收盘后冻结候选，下一交易日尝试买入，数量为 100 股整数倍。
- 停牌、涨停封死、跌停封死或数据过期时不得虚构成交。
- 买入当日遵守 T+1；退出受阻时顺延到首个可成交日。
- 止损为 `entryPrice - 1.5 × signalATR`；RSI 账户止盈为 `+3 × signalATR`，另两个账户为 `+2.5 × signalATR`。
- 最长持有 30 个交易日；日线同日触发止盈止损时采用止损优先。
- 三账户默认各 100,000 元、最多 10 个持仓、每天最多 2 个新增、同行业最多 4 个、单笔目标为账户权益 10%。
- 不同账户允许持有同一证券，但总览必须显示跨账户集中风险。
- 所有浏览器接口只读取云端标准化数据，不接触插件令牌。
- 生产数据库迁移前必须备份 `/var/lib/novae/novae.db`；实际部署、注册 Windows 计划任务和修改 systemd 前再次获得用户确认。

---

## File Structure

### Windows 本地采集器

- `novae/collector/pyproject.toml`：独立采集器依赖与测试配置。
- `novae/collector/src/novae_collector/config.py`：读取本地插件发现信息和云端上传凭据。
- `novae/collector/src/novae_collector/ths_client.py`：同花顺 REST 请求、响应信封和字段标准化。
- `novae/collector/src/novae_collector/catalog.py`：市场分区分页、循环检测与完整性报告。
- `novae/collector/src/novae_collector/realtime.py`：WS 连接、订阅、去重、批量上传与 REST 补洞。
- `novae/collector/src/novae_collector/spool.py`：断网时的本机 SQLite 待上传队列。
- `novae/collector/src/novae_collector/uploader.py`：HMAC 请求签名、上传与退避。
- `novae/collector/src/novae_collector/main.py`：命令入口和运行模式。

### NOVAE 云端后端

- `novae/backend/src/novae_api/models/collector.py`：采集批次、来源证据和健康状态契约。
- `novae/backend/src/novae_api/security/collector_signatures.py`：签名、时钟窗口和防重放校验。
- `novae/backend/src/novae_api/storage/collector_batches.py`：不可变批次、nonce 与来源游标存储。
- `novae/backend/src/novae_api/api/routes/collector.py`：采集器专用上传入口。
- `novae/backend/src/novae_api/storage/security_master.py`：完整目录快照的原子发布和读取。
- `novae/backend/src/novae_api/services/security_master.py`：主目录完整性与上一完整快照回退。
- `novae/backend/src/novae_api/services/quant_data.py`：插件优先、现有源补缺的数据选择器。
- `novae/backend/src/novae_api/models/quant_strategy.py`：三账户候选、评分和问财快照契约。
- `novae/backend/src/novae_api/scoring/quant_strategy.py`：RSI、大盘企稳和 69 复合评分纯函数。
- `novae/backend/src/novae_api/storage/quant_candidates.py`：冻结候选、问财查询和输入版本。
- `novae/backend/src/novae_api/services/quant_candidates.py`：收盘后候选生成与稳定排序。
- `novae/backend/src/novae_api/models/simulation.py`：账户、意向、持仓批次、成交和退出状态。
- `novae/backend/src/novae_api/storage/simulation.py`：三账户模拟账本持久化。
- `novae/backend/src/novae_api/services/a_share_execution.py`：100 股、T+1、涨跌停和顺延退出纯规则。
- `novae/backend/src/novae_api/services/quant_runtime.py`：收盘、开盘、盘中和日终状态推进。
- `novae/backend/src/novae_api/services/quant_performance.py`：净值、回撤、胜率和来源覆盖率。
- `novae/backend/src/novae_api/models/quant_api.py`：量化工作区响应契约。
- `novae/backend/src/novae_api/api/routes/quant.py`：量化工作区只读与授权操作接口。

### NOVAE 前端与部署

- `novae/frontend/src/pages/QuantStrategy.tsx`：量化模拟工作区。
- `novae/frontend/src/components/quant/SourceHealth.tsx`：插件、WS 与备选源状态。
- `novae/frontend/src/components/quant/AccountSummary.tsx`：三账户摘要和集中风险。
- `novae/frontend/src/components/quant/StrategyTable.tsx`：候选、意向、持仓和成交列表。
- `novae/deploy/windows/install-collector.ps1`：经用户确认后注册登录自启和失败重启。
- `novae/deploy/novae-quant-close.service` 与 `.timer`：云端收盘任务。
- `novae/deploy/novae-quant-open.service` 与 `.timer`：云端开盘任务。
- `novae/deploy/novae.env.production.example`：云端非秘密配置示例。
- `novae/README.md`：运行边界、备份、启停、健康检查和回滚。

---

### Task 1: 建立采集批次契约与云端安全接收入口

**Files:**
- Create: `novae/backend/src/novae_api/models/collector.py`
- Create: `novae/backend/src/novae_api/security/collector_signatures.py`
- Create: `novae/backend/src/novae_api/storage/collector_batches.py`
- Create: `novae/backend/src/novae_api/api/routes/collector.py`
- Modify: `novae/backend/src/novae_api/storage/schema.py`
- Modify: `novae/backend/src/novae_api/config.py`
- Modify: `novae/backend/src/novae_api/main.py`
- Modify: `novae/backend/.env.example`
- Test: `novae/backend/tests/models/test_collector_contracts.py`
- Test: `novae/backend/tests/security/test_collector_signatures.py`
- Test: `novae/backend/tests/storage/test_collector_batches.py`
- Test: `novae/backend/tests/api/test_collector_api.py`

**Interfaces:**
- Consumes: HTTP body bytes and headers `X-NOVAE-Collector-Id`, `X-NOVAE-Timestamp`, `X-NOVAE-Nonce`, `X-NOVAE-Signature`.
- Produces: `CollectorBatch`, `CollectorBatchStore.insert_once(batch: CollectorBatch) -> CollectorBatch`, `verify_collector_request(headers: Mapping[str, str], body: bytes, *, secret: str, nonce_store: CollectorBatchStore, now: datetime) -> None` and `POST /api/novae/v1/collector/batches`.

- [ ] **Step 1: Write failing contract and signature tests**

```python
def test_signature_rejects_replayed_nonce(tmp_path):
    store = CollectorBatchStore(database(tmp_path))
    body = b'{"batchId":"batch-1"}'
    headers = signed_headers(body, timestamp=NOW, nonce="nonce-1")

    verify_collector_request(headers, body, secret="secret", nonce_store=store, now=NOW)
    with pytest.raises(CollectorReplayError):
        verify_collector_request(headers, body, secret="secret", nonce_store=store, now=NOW)


def test_collector_batch_never_accepts_plugin_token():
    with pytest.raises(ValidationError):
        CollectorBatch.model_validate({**valid_batch(), "pluginToken": "forbidden"})
```

- [ ] **Step 2: Run focused tests and verify failure**

Run from `novae/backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/models/test_collector_contracts.py tests/security/test_collector_signatures.py -q
```

Expected: collection fails because `novae_api.models.collector` and `collector_signatures` do not exist.

- [ ] **Step 3: Define exact batch and provenance models**

```python
class CollectorDataset(str, Enum):
    SECURITY_MASTER = "security_master"
    QUOTE = "quote"
    CANDLE = "candle"
    WENCAI = "wencai"
    AUCTION = "auction"
    REALTIME = "realtime"


class SourceProvenance(ContractModel):
    source: Literal["tonghuasun_plugin", "fallback"]
    source_timestamp: datetime
    received_at: datetime
    freshness: Literal["fresh", "stale", "unknown"]
    fallback_used: bool = False
    trace_id: str = Field(min_length=1, max_length=128)


class CollectorBatch(ContractModel):
    schema_version: Literal[1] = 1
    batch_id: str = Field(alias="batchId", pattern=r"^[a-f0-9-]{16,64}$")
    collector_id: str = Field(alias="collectorId", min_length=3, max_length=64)
    dataset: CollectorDataset
    captured_at: datetime = Field(alias="capturedAt")
    plugin_version: str = Field(alias="pluginVersion", max_length=32)
    group_id: str | None = Field(default=None, alias="groupId", pattern=r"^[a-f0-9-]{16,64}$")
    partition: str | None = Field(default=None, max_length=32)
    part_index: int = Field(default=0, alias="partIndex", ge=0)
    part_count: int = Field(default=1, alias="partCount", ge=1, le=100)
    provenance: SourceProvenance
    items: list[dict[str, Any]] = Field(max_length=5000)
```

Model validation requires `part_index < part_count`; `security_master` batches require `group_id` and `partition` so a full run can span bounded parts without publishing a partial directory. Models use `extra="forbid"`; `pluginToken` and unknown fields therefore fail validation. `X-NOVAE-Timestamp` is a decimal Unix epoch second; the receiver accepts only values within configured ±300 seconds. Nonce is 32 lowercase hexadecimal characters. Signature canonical value is `timestamp + "\n" + nonce + "\n" + sha256(body).hexdigest()`，签名使用 `hmac.new(secret, canonical, sha256).hexdigest()` 并传输 64 位小写十六进制值。

- [ ] **Step 4: Add schema migration 9 and immutable storage**

Migration 9 creates:

```sql
CREATE TABLE collector_nonces (
    collector_id TEXT NOT NULL,
    nonce TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    PRIMARY KEY (collector_id, nonce)
);
CREATE TABLE collector_batches (
    batch_id TEXT PRIMARY KEY,
    collector_id TEXT NOT NULL,
    dataset TEXT NOT NULL CHECK (dataset IN ('security_master','quote','candle','wencai','auction','realtime')),
    captured_at TEXT NOT NULL,
    plugin_version TEXT NOT NULL,
    group_id TEXT,
    partition_name TEXT,
    part_index INTEGER NOT NULL,
    part_count INTEGER NOT NULL,
    trace_id TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    received_at TEXT NOT NULL
);
CREATE INDEX ix_collector_batches_dataset_captured
ON collector_batches(dataset, captured_at DESC);
```

`insert_once` accepts identical `batch_id + payload_sha256` idempotently and raises `CollectorBatchConflict` when the same ID carries different bytes.

- [ ] **Step 5: Implement authenticated API and configuration**

Add settings `collector_enabled: bool = False`, `collector_id: str = "novae-windows-1"`, `collector_hmac_secret: SecretStr | None = None`, `collector_hmac_secret_file: Path | None = None`, `collector_clock_skew_seconds: int = Field(default=300, ge=30, le=900)`。Exactly one secret source is allowed; production uses a root/novae-readable secret file. Signature bytes are verified with `hmac.compare_digest` before the nonce is inserted, preventing an invalid request from consuming nonce space. Endpoint returns `202 {"accepted": true, "batchId": "12345678-1234-4234-8234-1234567890ab"}`; invalid signature returns 401, expired timestamp returns 401, replay returns 409, disabled receiver returns 503. Error responses and logs contain collector ID and batch ID but never contain secret, signature or request body.

```python
@router.post("/collector/batches", status_code=202)
async def ingest_collector_batch(request: Request, store: CollectorBatchStore = Depends(get_collector_store)):
    body = await request.body()
    verify_collector_request(request.headers, body, secret=collector_secret(), nonce_store=store, now=utc_now())
    batch = CollectorBatch.model_validate_json(body)
    stored = store.insert_once(batch)
    return {"accepted": True, "batchId": stored.batch_id}
```

- [ ] **Step 6: Run task tests and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/models/test_collector_contracts.py tests/security/test_collector_signatures.py tests/storage/test_collector_batches.py tests/api/test_collector_api.py -q
git add src/novae_api/models/collector.py src/novae_api/security/collector_signatures.py src/novae_api/storage/collector_batches.py src/novae_api/api/routes/collector.py src/novae_api/storage/schema.py src/novae_api/config.py src/novae_api/main.py .env.example tests/models/test_collector_contracts.py tests/security/test_collector_signatures.py tests/storage/test_collector_batches.py tests/api/test_collector_api.py
git commit -m "feat(novae): accept signed collector batches"
```

Expected: all focused tests pass; schema upgrades from version 8 to 9.

---

### Task 2: 建立 Windows 本地采集器、断网队列与签名上传

**Files:**
- Create: `novae/collector/pyproject.toml`
- Create: `novae/collector/src/novae_collector/__init__.py`
- Create: `novae/collector/src/novae_collector/config.py`
- Create: `novae/collector/src/novae_collector/models.py`
- Create: `novae/collector/src/novae_collector/ths_client.py`
- Create: `novae/collector/src/novae_collector/spool.py`
- Create: `novae/collector/src/novae_collector/uploader.py`
- Create: `novae/collector/src/novae_collector/main.py`
- Test: `novae/collector/tests/test_config.py`
- Test: `novae/collector/tests/test_ths_client.py`
- Test: `novae/collector/tests/test_spool.py`
- Test: `novae/collector/tests/test_uploader.py`

**Interfaces:**
- Consumes: `%LOCALAPPDATA%\TonghuasunCodex\config.json`、`runtime\endpoint.json` and collector environment variables.
- Produces: `TonghuasunClient.request(path, payload) -> PluginResponse`, `Spool.enqueue(batch)`, `BatchUploader.flush()` and CLI `novae-collector run|once|health`.

- [ ] **Step 1: Write failing discovery and secret-boundary tests**

```python
def test_discovery_keeps_plugin_token_out_of_batch(tmp_path):
    write_plugin_config(tmp_path, token="plugin-local-token", base_url="http://127.0.0.1:17180")
    config = CollectorSettings(plugin_home=tmp_path, cloud_secret="cloud-secret")
    batch = build_health_batch(config, plugin_version="0.2.5")

    assert config.plugin_token.get_secret_value() == "plugin-local-token"
    assert "plugin-local-token" not in batch.model_dump_json()


def test_rejects_non_loopback_plugin_url(tmp_path):
    write_plugin_config(tmp_path, token="token", base_url="http://192.168.1.20:17180")
    with pytest.raises(ValueError, match="loopback"):
        CollectorSettings(plugin_home=tmp_path, cloud_secret="cloud-secret")
```

- [ ] **Step 2: Run tests and verify missing package failure**

```powershell
python -m pytest novae\collector\tests\test_config.py -q
```

Expected: import fails because `novae_collector` does not exist.

- [ ] **Step 3: Implement isolated package and configuration**

`pyproject.toml` declares Python `>=3.11`, `httpx>=0.25,<0.26`, `pydantic-settings>=2.6,<3.0`, `websockets>=12,<16`, and pytest dev dependency. Settings require:

```python
class CollectorSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NOVAE_COLLECTOR_")
    collector_id: str = "novae-windows-1"
    cloud_base_url: AnyHttpUrl
    cloud_secret: SecretStr
    plugin_home: Path | None = None
    spool_path: Path = Path("data/collector-spool.db")
    upload_timeout_seconds: float = 15.0
    max_batch_items: int = 500
    allow_insecure_cloud: bool = False
```

Discovery accepts only `http://127.0.0.1:<port>` or `http://localhost:<port>` and reads the header `X-Tonghuasun-Codex-Token` only inside `TonghuasunClient`. Cloud URL must be HTTPS unless `allow_insecure_cloud=True`; that override is permitted only in automated tests and the configuration test asserts production mode rejects it.

- [ ] **Step 4: Implement plugin envelope parsing and local spool**

```python
@dataclass(frozen=True, slots=True)
class PluginResponse:
    trace_id: str
    data: dict[str, Any]


class TonghuasunClient:
    def request(self, path: str, payload: dict[str, Any]) -> PluginResponse:
        response = self._client.post(path, json=payload, headers=self._headers)
        response.raise_for_status()
        envelope = response.json()
        if envelope.get("ok") is not True:
            error = envelope.get("error") or {}
            raise PluginApiError(str(error.get("code") or "api_error"), str(envelope.get("traceId") or ""))
        return PluginResponse(trace_id=str(envelope["traceId"]), data=dict(envelope.get("data") or {}))
```

Spool table uses `batch_id` primary key, `payload_json`, `attempt_count`, `next_attempt_at`, `created_at`; `ack(batch_id)` deletes only after cloud returns 202。退避为 1、2、5、10、30、60 秒并封顶 60 秒。

- [ ] **Step 5: Implement HMAC uploader and idempotent retry tests**

The uploader signs exact UTF-8 bytes, reuses the same body and `batchId` across retries, creates a new nonce per HTTP attempt, and treats HTTP 202 as success, 409 replay as retryable with a new nonce, 401 as terminal configuration failure, 5xx/network errors as spooled retry.

```python
def test_retry_keeps_batch_id_but_rotates_nonce(fake_cloud, spool):
    fake_cloud.respond(503, 202)
    uploader = BatchUploader(settings(), client=fake_cloud.client, spool=spool)
    uploader.send(batch("12345678-1234-4234-8234-1234567890ab"))
    uploader.flush()

    first, second = fake_cloud.requests
    assert json.loads(first.content)["batchId"] == json.loads(second.content)["batchId"]
    assert first.headers["X-NOVAE-Nonce"] != second.headers["X-NOVAE-Nonce"]
```

- [ ] **Step 6: Run collector tests and commit**

```powershell
python -m pytest novae\collector\tests -q
git add novae/collector
git commit -m "feat(novae): add secure Windows market collector"
```

Expected: collector tests pass without a running plugin or cloud server.

---

### Task 3: 同步同花顺证券主目录并原子发布完整快照

**Files:**
- Create: `novae/collector/src/novae_collector/catalog.py`
- Create: `novae/collector/tests/test_catalog.py`
- Modify: `novae/backend/src/novae_api/models/universe.py`
- Create: `novae/backend/src/novae_api/storage/security_master.py`
- Create: `novae/backend/src/novae_api/services/security_master.py`
- Modify: `novae/backend/src/novae_api/storage/schema.py`
- Test: `novae/backend/tests/storage/test_security_master.py`
- Test: `novae/backend/tests/services/test_security_master.py`

**Interfaces:**
- Consumes: plugin `POST /api/v2/markets/catalog` batches with partitions `USHA`, `USZA`, `USTA`, `USTM` marked unverified until reconciliation passes.
- Produces: `CatalogSyncResult`, `SecurityMasterStore.publish_complete(snapshot)`, `SecurityMasterService.current() -> ProviderResult[list[StockMaster]]`.

- [ ] **Step 1: Write pagination-cycle and atomic-publication tests**

```python
def test_catalog_stops_on_repeated_page_even_when_has_more_is_false(plugin):
    plugin.pages("USHA", [page(["600000.SH"], has_more=False), page(["600000.SH"], has_more=False)])
    result = CatalogCollector(plugin, page_size=200, max_pages=50).collect_partition("USHA")

    assert result.complete is False
    assert "repeated_page" in result.errors


def test_incomplete_snapshot_does_not_replace_last_complete(tmp_path):
    store = SecurityMasterStore(database(tmp_path))
    store.publish_complete(snapshot("complete-1", [stock("600000.SH")]))

    with pytest.raises(IncompleteCatalogError):
        store.publish_complete(snapshot("partial-2", [stock("000001.SZ")], complete=False))

    assert store.current().snapshot_id == "complete-1"


def test_missing_catalog_batch_part_never_publishes(tmp_path):
    service = security_master_service(tmp_path)
    service.accept(catalog_batch(group_id=GROUP_ID, part_index=0, part_count=2))
    assert service.current_or_none() is None
    assert service.group_state(GROUP_ID) == "waiting_for_parts"
```

- [ ] **Step 2: Verify tests fail before implementation**

```powershell
python -m pytest novae\collector\tests\test_catalog.py -q
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\storage\test_security_master.py novae\backend\tests\services\test_security_master.py -q
```

Expected: missing collector and backend modules.

- [ ] **Step 3: Implement bounded partition traversal**

For every page calculate `pageFingerprint = sha256(sorted(fullCode + hostMarketCode))`; stop incomplete on repeated fingerprint, empty page before a stable end, offset regression, more than 50 pages, or duplicate `fullCode` with conflicting exchange/name. Do not trust `hasMore` alone: continue forced offsets until a short page, then issue one verification page; a verification page containing new unique codes means the partition is incomplete and requires user review. Only after all partitions finish locally does the collector assign one `groupId`, split records into parts of at most 5,000 items and upload them; cloud publication waits for every declared part and verifies their combined hash.

```python
while page_number < self._max_pages:
    page = self._client.market_catalog(partition, offset=offset, limit=self._page_size)
    fingerprint = page_fingerprint(page.items)
    if fingerprint in fingerprints:
        return incomplete("repeated_page", records)
    fingerprints.add(fingerprint)
    records = merge_without_conflicts(records, page.items)
    offset += self._page_size
    if len(page.items) < self._page_size:
        verification = self._client.market_catalog(partition, offset=offset, limit=self._page_size)
        return verify_terminal_page(records, verification.items)
return incomplete("page_limit_exceeded", records)
```

- [ ] **Step 4: Add schema migration 10 and snapshot store**

Migration 10 creates `security_master_snapshots` and `security_master_records`. Snapshot fields include `snapshot_id`, `captured_at`, `source`, `plugin_version`, `complete`, `partition_report_json`, `record_count`, `content_sha256`; records use `(snapshot_id, full_code)` primary key. Publication uses one `BEGIN IMMEDIATE` transaction and sets `published_at` only after all records and the content hash validate.

```sql
CREATE TABLE security_master_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    captured_at TEXT NOT NULL,
    source TEXT NOT NULL,
    plugin_version TEXT NOT NULL,
    complete INTEGER NOT NULL CHECK (complete IN (0, 1)),
    partition_report_json TEXT NOT NULL,
    record_count INTEGER NOT NULL,
    content_sha256 TEXT NOT NULL,
    published_at TEXT
);
CREATE TABLE security_master_records (
    snapshot_id TEXT NOT NULL REFERENCES security_master_snapshots(snapshot_id),
    full_code TEXT NOT NULL,
    name TEXT NOT NULL,
    host_market_code TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, full_code)
);
```

- [ ] **Step 5: Map plugin records without guessing exchange**

Accept only `security.fullCode` ending `.SH`, `.SZ`, or `.BJ`; use suffix as exchange, not numeric prefix. Preserve `hostMarketCode` in `StockMaster.host_market_code`; set board/kind through existing `normalize_symbol` only after the suffix validates. Unknown or conflicting records go to the partition report and prevent completeness.

```python
match = re.fullmatch(r"(\d{6})\.(SH|SZ|BJ)", full_code)
if match is None:
    raise CatalogRecordError("invalid_full_code")
symbol = normalize_symbol(full_code)
return StockMaster(
    code=symbol.code,
    exchange=symbol.exchange.value,
    name=security_name,
    board=symbol.board.value,
    kind=symbol.kind.value,
    host_market_code=host_market_code,
)
```

- [ ] **Step 6: Reconcile two stable runs and commit**

`SecurityMasterService` marks partition mapping verified only after two consecutive complete snapshots have equal content hash or record-count drift no greater than 0.5% with no exchange disappearance. Until then it serves the last complete snapshot and exposes `verification_state="pending"`.

```powershell
python -m pytest novae\collector\tests\test_catalog.py novae\backend\tests\storage\test_security_master.py novae\backend\tests\services\test_security_master.py -q
git add novae/collector/src/novae_collector/catalog.py novae/collector/tests/test_catalog.py novae/backend/src/novae_api/models/universe.py novae/backend/src/novae_api/storage/security_master.py novae/backend/src/novae_api/services/security_master.py novae/backend/src/novae_api/storage/schema.py novae/backend/tests/storage/test_security_master.py novae/backend/tests/services/test_security_master.py
git commit -m "feat(novae): publish verified plugin security master"
```

---

### Task 4: 接入插件行情、K 线、问财与插件优先数据选择

**Files:**
- Create: `novae/collector/src/novae_collector/market_data.py`
- Test: `novae/collector/tests/test_market_data.py`
- Modify: `novae/backend/src/novae_api/models/common.py`
- Modify: `novae/backend/src/novae_api/models/market.py`
- Create: `novae/backend/src/novae_api/services/quant_data.py`
- Modify: `novae/backend/src/novae_api/providers/astock/router.py`
- Test: `novae/backend/tests/services/test_quant_data.py`
- Modify: `novae/backend/tests/providers/test_router.py`

**Interfaces:**
- Consumes: collector datasets `quote`, `candle`, `wencai`, `auction` and existing `QuoteProvider`/history providers.
- Produces: `DataProvenance`, `QuantDataService.quotes(symbols: Sequence[AStockSymbol], *, at: datetime) -> ProviderResult[dict[str, Quote]]`, `.daily_bars(symbol: AStockSymbol, *, end_date: date, limit: int) -> ProviderResult[list[KlineBar]]`, `.wencai_snapshot(query_text: str, *, signal_date: date) -> WencaiSnapshot`, `.auction_snapshot(symbols: Sequence[AStockSymbol], *, at: datetime) -> ProviderResult[dict[str, FinalAuctionSnapshot]]`.

- [ ] **Step 1: Write plugin-first and no-overwrite tests**

```python
def test_fallback_fills_only_missing_plugin_quote():
    plugin = quote_batch({"600000.SH": quote(10.0, source="tonghuasun_plugin")})
    fallback = static_quotes({"600000.SH": quote(9.8), "000001.SZ": quote(11.0)})
    result = QuantDataService(plugin_batches(plugin), fallback_quotes=fallback).quotes(
        [symbol("600000.SH"), symbol("000001.SZ")]
    )

    assert result.data["600000.SH"].price == 10.0
    assert result.data["000001.SZ"].price == 11.0
    assert result.data["600000.SH"].provenance.fallback_used is False
    assert result.data["000001.SZ"].provenance.fallback_used is True


def test_missing_plugin_auction_is_unavailable_not_synthetic():
    result = QuantDataService(empty_batches(), fallback_quotes=static_quotes({})).auction_snapshot([symbol("600000.SH")])
    assert result.data == {}
    assert "plugin-exclusive auction unavailable" in result.warnings


def test_conflicting_trade_state_cannot_prove_fill():
    plugin = quote_batch({"600000.SH": quote(10.0, suspended=False)})
    fallback = static_quotes({"600000.SH": quote(10.0, suspended=True)})
    result = QuantDataService(plugin_batches(plugin), fallback_quotes=fallback).execution_evidence(symbol("600000.SH"))
    assert result.trade_state_conflict is True
    assert result.can_prove_fill is False
```

- [ ] **Step 2: Run focused tests and verify failure**

```powershell
python -m pytest novae\collector\tests\test_market_data.py -q
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\services\test_quant_data.py novae\backend\tests\providers\test_router.py -q
```

- [ ] **Step 3: Implement collector calls using verified plugin fields**

- Snapshot uses `/api/v2/quotes/snapshot` with `full_code,security_name,latest,prev_close,open,high,low,transaction_volume,transaction_amount,date_time`。
- Daily candle uses `/api/v2/quotes/candle`, `period=7`, and the same OHLCV field aliases.
- Wencai uses `/api/v2/wencai/query` with persisted `queryText`; normalize identity from `security.fullCode` and preserve `values.rank` and `values.source`.
- Auction uses `/api/v2/auction/call` with `indicative_price,matched_volume,unmatched_bid_volume,unmatched_ask_volume,date_time`。

Every item receives source timestamp, collector receipt timestamp, plugin trace ID and plugin version. Rows without a timezone-aware timestamp are marked `freshness="unknown"` and cannot prove a simulated fill.

```python
def collect_snapshot(self, codes: list[str]) -> CollectorBatch:
    response = self._client.request(
        "/api/v2/quotes/snapshot",
        {"market": 1, "codes": codes, "fields": list(SNAPSHOT_FIELDS)},
    )
    return market_batch(
        dataset="quote",
        trace_id=response.trace_id,
        items=normalize_dynamic_items(response.data),
        captured_at=self._clock(),
    )
```

- [ ] **Step 4: Add provenance to normalized market models**

```python
class DataProvenance(ContractModel):
    source: str = Field(min_length=1)
    source_timestamp: datetime
    received_at: datetime
    freshness: Literal["fresh", "stale", "unknown"]
    fallback_used: bool = False
    trace_id: str | None = Field(default=None, max_length=128)


class Quote(ContractModel):
    # Existing fields remain unchanged.
    provenance: DataProvenance | None = None
```

Add the same optional field to `KlineBar`; scheme C services require it, while existing pages remain backward-compatible.

- [ ] **Step 5: Implement deterministic source selection**

Plugin data is accepted only when schema-valid and within dataset freshness: realtime/quote 30 seconds during trading, auction 5 seconds in its execution window, daily K line through the expected completed session, Wencai from the exact signal date. Fallback fills missing common fields and sets `fallback_used=True`; it never supplies `indicative_price` or Level2 fields. If two sources used in the same decision disagree on suspension, limit state or trading date, return `trade_state_conflict=True` and prohibit the simulated fill instead of choosing the more favorable source.

```python
def choose_value(plugin_value, fallback_value):
    if plugin_value is not None and plugin_value.is_valid:
        return plugin_value
    if fallback_value is not None and fallback_value.is_valid:
        return fallback_value.with_fallback_used(True)
    return None


def execution_evidence(plugin_quote, fallback_quote):
    conflict = trade_state(plugin_quote) != trade_state(fallback_quote)
    return ExecutionEvidence.from_quotes(plugin_quote, fallback_quote, can_prove_fill=not conflict)
```

- [ ] **Step 6: Run tests and commit**

```powershell
python -m pytest novae\collector\tests\test_market_data.py novae\backend\tests\services\test_quant_data.py novae\backend\tests\providers\test_router.py -q
git add novae/collector/src/novae_collector/market_data.py novae/collector/tests/test_market_data.py novae/backend/src/novae_api/models/common.py novae/backend/src/novae_api/models/market.py novae/backend/src/novae_api/services/quant_data.py novae/backend/src/novae_api/providers/astock/router.py novae/backend/tests/services/test_quant_data.py novae/backend/tests/providers/test_router.py
git commit -m "feat(novae): prefer verified plugin market data"
```

---

### Task 5: 冻结三账户候选、问财快照和确定性评分

**Files:**
- Create: `novae/backend/src/novae_api/models/quant_strategy.py`
- Create: `novae/backend/src/novae_api/scoring/quant_strategy.py`
- Create: `novae/backend/src/novae_api/storage/quant_candidates.py`
- Create: `novae/backend/src/novae_api/services/quant_candidates.py`
- Modify: `novae/backend/src/novae_api/storage/schema.py`
- Test: `novae/backend/tests/models/test_quant_strategy_contracts.py`
- Test: `novae/backend/tests/scoring/test_quant_strategy.py`
- Test: `novae/backend/tests/storage/test_quant_candidates.py`
- Test: `novae/backend/tests/services/test_quant_candidates.py`

**Interfaces:**
- Consumes: `SecurityMasterService.current()`, `UniverseService`, `QuantDataService`, completed daily bars and optional frozen Wencai result.
- Produces: `StrategyAccountKind`, `QuantCandidate`, `WencaiSnapshot`, `QuantCandidateService.generate(signal_date) -> list[QuantCandidate]`.

- [ ] **Step 1: Write future-leakage, Wencai-boundary and stable-sort tests**

```python
def test_candidate_uses_only_bars_completed_on_signal_date():
    data = recording_quant_data(bars=[bar("2026-08-24"), bar("2026-08-25")])
    service = candidate_service(data=data, clock="2026-08-24T15:30:00+08:00")
    service.generate(date(2026, 8, 24))
    assert data.requested_end_date == date(2026, 8, 24)


def test_wencai_cannot_bypass_risk_exclusion():
    result = candidate_service(
        universe=[member("600001.SH", eligible=False, reason="risk_warning")],
        wencai=["600001.SH"],
    ).generate(date(2026, 8, 24))
    assert result == []


def test_equal_scores_sort_by_amount_then_full_code():
    rows = rank_candidates([candidate("000002.SZ", 80, 2e8), candidate("600000.SH", 80, 3e8)])
    assert [row.full_code for row in rows] == ["600000.SH", "000002.SZ"]
```

- [ ] **Step 2: Verify focused tests fail**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/models/test_quant_strategy_contracts.py tests/scoring/test_quant_strategy.py tests/storage/test_quant_candidates.py tests/services/test_quant_candidates.py -q
```

- [ ] **Step 3: Define account and candidate contracts**

```python
class StrategyAccountKind(str, Enum):
    RSI = "rsi"
    MARKET_STABILIZATION = "market_stabilization"
    COMPOSITE_69 = "composite_69"


class QuantCandidate(ContractModel):
    id: str
    strategy_version: Literal["a-stock-enhanced-v1.0.0"]
    account: StrategyAccountKind
    signal_date: date
    full_code: str = Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")
    name: str
    industry: str | None = None
    score: float = Field(ge=0, le=100)
    amount: float = Field(ge=0)
    signal_atr: float = Field(gt=0)
    reasons: list[str] = Field(min_length=1)
    wencai_enhanced: bool = False
    input_snapshot_id: str
    created_at: datetime
```

- [ ] **Step 4: Implement transparent score functions**

All components return both points and reasons. RSI account uses RSI recovery 35 points, trend 25, liquidity 20, sector 10, Wencai bonus at most 10. Market-stabilization account uses market regime 35, individual trend 25, liquidity 20, sector 10, Wencai at most 10. Composite-69 uses ATR structure 25, RSI 20, trend 20, Fibonacci proximity 15, liquidity 10, plugin auction/sector/Wencai combined at most 10. A candidate requires base score excluding Wencai at least 60 and final score at least 70.

```python
def score_rsi(inputs: RsiSignalInputs) -> QuantScore:
    components = {
        "rsi_recovery": scale(inputs.rsi_recovery, maximum=35),
        "trend": scale(inputs.trend, maximum=25),
        "liquidity": scale(inputs.liquidity, maximum=20),
        "sector": scale(inputs.sector, maximum=10),
        "wencai": min(10, inputs.wencai_bonus),
    }
    base = sum(value for key, value in components.items() if key != "wencai")
    total = sum(components.values())
    return QuantScore(eligible=base >= 60 and total >= 70, total=total, components=components)
```

- [ ] **Step 5: Add schema migration 11 and freeze inputs**

Create `wencai_snapshots`, `quant_candidate_runs`, `quant_candidates`. Uniqueness is `(strategy_version, account, signal_date, full_code)`. `quant_candidate_runs` stores security-master snapshot ID, bar content hash, market-regime inputs, Wencai snapshot ID or explicit `wencai_unavailable`, and configuration JSON. Re-running the same version/date returns the first frozen run.

```sql
CREATE TABLE quant_candidate_runs (
    id TEXT PRIMARY KEY,
    strategy_version TEXT NOT NULL,
    signal_date TEXT NOT NULL,
    security_master_snapshot_id TEXT NOT NULL,
    bar_content_sha256 TEXT NOT NULL,
    wencai_snapshot_id TEXT,
    wencai_state TEXT NOT NULL CHECK (wencai_state IN ('available','unavailable','disabled')),
    inputs_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(strategy_version, signal_date)
);
```

- [ ] **Step 6: Run task tests and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/models/test_quant_strategy_contracts.py tests/scoring/test_quant_strategy.py tests/storage/test_quant_candidates.py tests/services/test_quant_candidates.py -q
git add src/novae_api/models/quant_strategy.py src/novae_api/scoring/quant_strategy.py src/novae_api/storage/quant_candidates.py src/novae_api/services/quant_candidates.py src/novae_api/storage/schema.py tests/models/test_quant_strategy_contracts.py tests/scoring/test_quant_strategy.py tests/storage/test_quant_candidates.py tests/services/test_quant_candidates.py
git commit -m "feat(novae): freeze three-account quant candidates"
```

---

### Task 6: 建立三账户模拟账本和不可变成交记录

**Files:**
- Create: `novae/backend/src/novae_api/models/simulation.py`
- Create: `novae/backend/src/novae_api/storage/simulation.py`
- Modify: `novae/backend/src/novae_api/storage/schema.py`
- Test: `novae/backend/tests/models/test_simulation_contracts.py`
- Test: `novae/backend/tests/storage/test_simulation.py`

**Interfaces:**
- Consumes: frozen `QuantCandidate` and versioned `SimulationConfig`.
- Produces: `SimulationStore.seed_accounts`, `.create_intent`, `.record_fill`, `.settle_t1`, `.request_exit`, `.record_exit_fill`.

- [ ] **Step 1: Write independent-account and immutable-fill tests**

```python
def test_three_accounts_do_not_share_cash(tmp_path):
    store = simulation_store(tmp_path)
    store.seed_accounts(default_config())
    store.debit("rsi", Decimal("10000.00"))

    assert store.account("rsi").cash == Decimal("90000.00")
    assert store.account("market_stabilization").cash == Decimal("100000.00")


def test_fill_cannot_be_repriced(tmp_path):
    store = simulation_store(tmp_path)
    store.record_fill(fill("fill-1", price="10.00"))
    with pytest.raises(ImmutableFillConflict):
        store.record_fill(fill("fill-1", price="10.01"))
```

- [ ] **Step 2: Run focused tests and verify missing models**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/models/test_simulation_contracts.py tests/storage/test_simulation.py -q
```

- [ ] **Step 3: Define exact states and money types**

```python
class IntentState(str, Enum):
    PENDING = "pending"
    FILLED = "filled"
    BLOCKED = "blocked"
    EXPIRED = "expired"
    DEFERRED_EXIT = "deferred_exit"


class ExitReason(str, Enum):
    STOP_LOSS = "stop_loss"
    TAKE_PROFIT = "take_profit"
    MAX_HOLD = "max_hold"


class StrategyAccount(ContractModel):
    account: StrategyAccountKind
    strategy_version: str
    cash: Decimal = Field(ge=0)
    initial_cash: Decimal = Field(gt=0)
    max_positions: int = 10
    max_daily_entries: int = 2
    max_industry_positions: int = 4
    target_weight: Decimal = Decimal("0.10")
```

Use `Decimal` quantized to 0.01 for money and integer shares for quantities. Never reuse manual `portfolio_positions`; simulation tables are separate.

- [ ] **Step 4: Add schema migration 12**

Create `strategy_accounts`, `simulation_intents`, `simulation_lots`, `simulation_fills`, `simulation_adjustments`, `simulation_daily_equity`. Lots store `quantity`, `sellable_quantity`, `entry_trade_date`, `signal_atr`, `stop_price`, `target_price`, `holding_sessions`; intents store original trigger time/reason and current state. `simulation_adjustments` stores the source event, old/new quantity, old/new reference prices and content hash. Foreign keys connect candidates → intents → fills → lots.

```sql
CREATE TABLE strategy_accounts (
    account TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    cash_cents INTEGER NOT NULL CHECK (cash_cents >= 0),
    initial_cash_cents INTEGER NOT NULL CHECK (initial_cash_cents > 0),
    config_json TEXT NOT NULL,
    PRIMARY KEY (account, strategy_version)
);
CREATE TABLE simulation_fills (
    id TEXT PRIMARY KEY,
    intent_id TEXT NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('buy','sell')),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    price_micros INTEGER NOT NULL CHECK (price_micros > 0),
    fee_cents INTEGER NOT NULL CHECK (fee_cents >= 0),
    source_timestamp TEXT NOT NULL,
    provenance_json TEXT NOT NULL,
    content_sha256 TEXT NOT NULL
);
```

- [ ] **Step 5: Implement transactional ledger operations**

Every fill transaction validates available cash, integer quantity, positive price, fee, and unique fill ID; a buy fill additionally requires `quantity % 100 == 0`，while a sell may close an odd-lot remainder created by a verified corporate action. The transaction then inserts fill, changes cash and creates/updates the exact lot atomically. Exit fill validates `quantity <= sellable_quantity`, credits net proceeds and never alters the original entry fill.

```python
with self._database.transaction(immediate=True) as connection:
    account = self._account_for_update(connection, fill.account)
    required = fill.gross_amount + fill.fee
    if fill.side is Side.BUY and required > account.cash:
        raise InsufficientSimulationCash()
    self._insert_immutable_fill(connection, fill)
    self._apply_cash_delta(connection, fill)
    self._apply_lot_delta(connection, fill)
```

- [ ] **Step 6: Run task tests and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/models/test_simulation_contracts.py tests/storage/test_simulation.py -q
git add src/novae_api/models/simulation.py src/novae_api/storage/simulation.py src/novae_api/storage/schema.py tests/models/test_simulation_contracts.py tests/storage/test_simulation.py
git commit -m "feat(novae): add isolated strategy account ledger"
```

---

### Task 7: 实现 A 股真实成交决策和顺延退出状态机

**Files:**
- Create: `novae/backend/src/novae_api/services/a_share_execution.py`
- Test: `novae/backend/tests/services/test_a_share_execution.py`

**Interfaces:**
- Consumes: `QuantCandidate`, `StrategyAccount`, `ExecutionEvidence`, `SimulationLot`, trading date and effective fee schedule.
- Produces: `BuyDecision`, `ExitDecision`, `calculate_lot_quantity(target_cash: Decimal, price: Decimal, fee_schedule: FeeSchedule) -> int`, `evaluate_buy(candidate: QuantCandidate, account: StrategyAccount, evidence: ExecutionEvidence, *, trade_date: date) -> BuyDecision`, `expire_buy_intent(decision: BuyDecision, *, at_trade_date: date) -> BuyDecision`, `evaluate_exit(lot: SimulationLot, evidence: ExecutionEvidence, *, trade_date: date) -> ExitDecision`, `apply_corporate_action(lot: SimulationLot, action: CorporateActionEvidence) -> SimulationAdjustment`.

- [ ] **Step 1: Write the complete rule matrix as failing parameterized tests**

```python
@pytest.mark.parametrize(
    ("evidence", "reason"),
    [
        (evidence(suspended=True), "SUSPENDED"),
        (evidence(limit_up_locked=True), "LIMIT_UP_LOCKED"),
        (evidence(freshness="stale"), "STALE_DATA"),
        (evidence(price=None), "NO_TRADE_EVIDENCE"),
    ],
)
def test_buy_blocks_without_real_execution_evidence(evidence, reason):
    decision = evaluate_buy(candidate(), account(), evidence, trade_date=NEXT_DAY)
    assert decision.state is IntentState.BLOCKED
    assert decision.reason_code == reason


def test_buy_quantity_rounds_down_to_hundred_shares():
    assert calculate_lot_quantity(Decimal("10000"), Decimal("10.23"), fees()) == 900


def test_t1_blocks_same_day_exit_even_after_stop():
    decision = evaluate_exit(lot(entry_date=TODAY, sellable=0), evidence(price=8.0), trade_date=TODAY)
    assert decision.state is IntentState.DEFERRED_EXIT
    assert decision.reason_code == "T1_UNSETTLED"


def test_limit_down_exit_remains_pending_until_first_tradable_session():
    first = evaluate_exit(lot(), evidence(limit_down_locked=True), trade_date=DAY_30)
    second = evaluate_exit(lot(), evidence(price=8.8, limit_down_locked=False), trade_date=DAY_31)
    assert first.state is IntentState.DEFERRED_EXIT
    assert second.state is IntentState.FILLED


def test_blocked_buy_expires_after_its_single_execution_session():
    first = evaluate_buy(candidate(), account(), evidence(limit_up_locked=True), trade_date=NEXT_DAY)
    second = expire_buy_intent(first, at_trade_date=DAY_AFTER_NEXT)
    assert first.state is IntentState.BLOCKED
    assert second.state is IntentState.EXPIRED


def test_unresolved_corporate_action_blocks_automatic_fill():
    decision = evaluate_exit(lot(), evidence(price=9.0, corporate_action_verified=False), trade_date=DAY_30)
    assert decision.state is IntentState.DEFERRED_EXIT
    assert decision.reason_code == "CORPORATE_ACTION_UNVERIFIED"
```

- [ ] **Step 2: Run the focused test and verify failure**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/services/test_a_share_execution.py -q
```

- [ ] **Step 3: Implement buy sizing and account gates**

Target amount is `equity × 0.10`; quantity is `floor((target_amount - estimated_fees) / price / 100) × 100`. Return blocked when quantity < 100, account already has the symbol, position count is 10, daily filled entries is 2, or industry count is 4. v1 is full-fill-or-skip.

```python
def calculate_lot_quantity(target_cash: Decimal, price: Decimal, fee_schedule: FeeSchedule) -> int:
    affordable = target_cash - fee_schedule.estimate_buy(target_cash)
    return max(0, int(affordable / price / 100) * 100)


def account_gate(account: StrategyAccount, candidate: QuantCandidate) -> str | None:
    if account.has_symbol(candidate.full_code):
        return "DUPLICATE_SYMBOL"
    if account.position_count >= account.max_positions:
        return "POSITION_LIMIT"
    if account.daily_entry_count >= account.max_daily_entries:
        return "DAILY_ENTRY_LIMIT"
    if account.industry_count(candidate.industry) >= account.max_industry_positions:
        return "INDUSTRY_LIMIT"
    return None
```

- [ ] **Step 4: Implement ATR and exit rules**

On fill freeze `stop = entry - 1.5 × signalATR`; target multiplier is 3 for RSI and 2.5 for other accounts. Entry day is holding session 1. Session 30 produces `MAX_HOLD` exit intent. A blocked exit preserves original trigger time/reason and increments deferred sessions; it never backdates the later fill.

```python
def risk_prices(candidate: QuantCandidate, entry_price: Decimal) -> tuple[Decimal, Decimal]:
    stop = entry_price - Decimal("1.5") * candidate.signal_atr
    multiplier = Decimal("3") if candidate.account is StrategyAccountKind.RSI else Decimal("2.5")
    target = entry_price + multiplier * candidate.signal_atr
    return money(stop), money(target)
```

- [ ] **Step 5: Implement conservative daily replay behavior**

For daily bars: if low <= stop and high >= target, choose stop; gap through stop fills at open when open < stop, otherwise at stop; gap above target fills at open when open > target, otherwise at target. Every path still checks suspension, limit lock, freshness and T+1. An unresolved split, dividend, allotment, merger, delisting or adjustment conflict blocks automatic fills and raises `CORPORATE_ACTION_UNVERIFIED`; verified events adjust lot quantity and reference prices through an immutable adjustment record.

```python
if bar.low <= lot.stop_price and bar.high >= lot.target_price:
    return stop_fill(price=min(bar.open, lot.stop_price), reason=ExitReason.STOP_LOSS)
if bar.low <= lot.stop_price:
    return stop_fill(price=min(bar.open, lot.stop_price), reason=ExitReason.STOP_LOSS)
if bar.high >= lot.target_price:
    return target_fill(price=max(bar.open, lot.target_price), reason=ExitReason.TAKE_PROFIT)
return no_exit()
```

- [ ] **Step 6: Run tests and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/services/test_a_share_execution.py -q
git add src/novae_api/services/a_share_execution.py tests/services/test_a_share_execution.py
git commit -m "feat(novae): enforce real A-share simulation rules"
```

---

### Task 8: 编排收盘、开盘、盘中、日终与确定性回放

**Files:**
- Create: `novae/backend/src/novae_api/services/quant_runtime.py`
- Create: `novae/backend/src/novae_api/services/quant_performance.py`
- Modify: `novae/backend/src/novae_api/config.py`
- Modify: `novae/backend/src/novae_api/main.py`
- Test: `novae/backend/tests/services/test_quant_runtime.py`
- Test: `novae/backend/tests/services/test_quant_performance.py`
- Test: `novae/backend/tests/integration/test_quant_replay.py`

**Interfaces:**
- Consumes: candidate service, quant data, simulation store, trading calendar and execution policy.
- Produces: `QuantRuntime.run_close`, `.run_open`, `.consume_realtime`, `.run_day_end`, `.replay` and `QuantPerformanceService.summarize`.

- [ ] **Step 1: Write timeline and restart-idempotency tests**

```python
def test_close_signal_becomes_next_session_buy_intent(runtime):
    runtime.run_close(date(2026, 8, 24))
    assert runtime.store.list_intents(execute_date=date(2026, 8, 25))[0].state is IntentState.PENDING


def test_restarting_open_cycle_does_not_duplicate_fill(runtime):
    runtime.run_close(date(2026, 8, 24))
    runtime.run_open(date(2026, 8, 25))
    runtime.run_open(date(2026, 8, 25))
    assert len(runtime.store.list_fills()) == 1


def test_same_frozen_inputs_replay_to_same_hash(runtime):
    first = runtime.replay(REPLAY_RANGE).result_hash
    second = runtime.replay(REPLAY_RANGE).result_hash
    assert first == second


def test_conflicting_trading_calendars_stop_phase(runtime):
    runtime.primary_calendar.set_trade_day(date(2026, 8, 25), True)
    runtime.fallback_calendar.set_trade_day(date(2026, 8, 25), False)
    result = runtime.run_open(date(2026, 8, 25))
    assert result.degraded is True
    assert result.created_fills == 0
```

- [ ] **Step 2: Run tests and verify failure**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/services/test_quant_runtime.py tests/services/test_quant_performance.py tests/integration/test_quant_replay.py -q
```

- [ ] **Step 3: Implement four explicit runtime commands**

`run_close` freezes candidates and creates next-session intents; `run_open` evaluates only intents for that session; `consume_realtime` evaluates open intents and risk exits with source timestamps; `run_day_end` settles T+1, advances holding sessions, expires unfilled buy intents, requests session-30 exits and records account equity. Each operation has a deterministic operation key `(strategy_version, phase, trade_date)` stored before side effects. Primary and fallback trading calendars are reconciled before phase work; disagreement records a degraded operation with zero fills and requires review.

```python
def run_open(self, trade_date: date) -> RuntimeResult:
    operation = self._operations.begin_once(self._version, "open", trade_date)
    if operation.already_completed:
        return operation.result
    if not self._calendars.agree(trade_date):
        return self._operations.complete_degraded(operation, "CALENDAR_CONFLICT")
    decisions = [self._evaluate_buy(intent, trade_date) for intent in self._store.pending_buys(trade_date)]
    return self._operations.complete(operation, self._store.apply_decisions(decisions))
```

- [ ] **Step 4: Implement effective-dated fees and performance**

Fee schedules are configuration records with `effective_from`, commission rate/minimum, stamp-duty rate and transfer fee. Performance uses recorded net fills and daily equity only; return metrics include net value, max drawdown, realized win rate, pending-exit count, plugin data coverage and fallback coverage.

```python
class FeeSchedule(ContractModel):
    effective_from: date
    commission_rate: Decimal
    minimum_commission: Decimal
    stamp_duty_rate: Decimal
    transfer_fee_rate: Decimal


def select_fee_schedule(schedules: Sequence[FeeSchedule], trade_date: date) -> FeeSchedule:
    return max((item for item in schedules if item.effective_from <= trade_date), key=lambda item: item.effective_from)
```

- [ ] **Step 5: Wire disabled-by-default runtime configuration**

Add `quant_runtime_enabled=False`, `quant_strategy_version="a-stock-enhanced-v1.0.0"`, `quant_shadow_mode=True`. Lifespan creates runtime only when enabled; shadow mode writes candidates and simulated ledger but has no broker interface. No code path imports or calls a real-order API.

```python
if settings.quant_runtime_enabled:
    application.state.quant_runtime = create_quant_runtime(
        database_path=settings.database_path,
        strategy_version=settings.quant_strategy_version,
        shadow_mode=settings.quant_shadow_mode,
    )
```

- [ ] **Step 6: Run task tests and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/services/test_quant_runtime.py tests/services/test_quant_performance.py tests/integration/test_quant_replay.py -q
git add src/novae_api/services/quant_runtime.py src/novae_api/services/quant_performance.py src/novae_api/config.py src/novae_api/main.py tests/services/test_quant_runtime.py tests/services/test_quant_performance.py tests/integration/test_quant_replay.py
git commit -m "feat(novae): orchestrate quant simulation lifecycle"
```

---

### Task 9: 建立 WS 订阅、事件去重、批量上传与断线补洞

**Files:**
- Create: `novae/collector/src/novae_collector/realtime.py`
- Modify: `novae/collector/src/novae_collector/main.py`
- Test: `novae/collector/tests/test_realtime.py`
- Create: `novae/backend/src/novae_api/services/realtime_feed.py`
- Test: `novae/backend/tests/services/test_realtime_feed.py`

**Interfaces:**
- Consumes: plugin `ws://127.0.0.1:17180/api/v2/realtime/ws`, candidate/position/pending-exit subscription set and realtime collector batches.
- Produces: `RealtimeCollector.stream`, `SubscriptionPlanner.plan`, `RealtimeFeed.ingest` and feed health.

- [ ] **Step 1: Write subscription-budget, dedupe and dropped-event tests**

```python
def test_subscription_priority_is_exit_then_position_then_candidate():
    plan = SubscriptionPlanner(max_codes=80).plan(
        exits=["600000.SH"], positions=["000001.SZ"], candidates=[f"600{i:03d}.SH" for i in range(100)]
    )
    assert plan.codes[:2] == ["600000.SH", "000001.SZ"]
    assert len(plan.codes) == 80


def test_duplicate_event_is_consumed_once(feed):
    event = realtime_event(sequence_no="42")
    assert feed.ingest(event) is True
    assert feed.ingest(event) is False


def test_dropped_count_requires_rest_backfill(collector):
    collector.handle_message(poll_message(dropped_count=3))
    assert collector.rest_backfill_requested is True
```

- [ ] **Step 2: Run tests and verify failure**

```powershell
python -m pytest novae\collector\tests\test_realtime.py -q
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\services\test_realtime_feed.py -q
```

- [ ] **Step 3: Implement author-published WS protocol**

Connect with header `X-Tonghuasun-Codex-Token`; send action `subscribe`, unique request ID, market `cn-a`, selected codes, explicit fields, `capture=false`, `maxItems=100`, `waitTimeoutMs=15000`, `heartbeatMs=15000`. Consume only messages with `type="data"`; `type="error"` raises a typed error without logging token or full payload.

```python
request = {
    "action": "subscribe",
    "requestId": uuid.uuid4().hex,
    "kind": "realtime",
    "market": "cn-a",
    "codes": plan.codes,
    "fields": list(REALTIME_FIELDS),
    "capture": False,
    "maxItems": 100,
    "waitTimeoutMs": 15_000,
    "heartbeatMs": 15_000,
}
await socket.send(json.dumps(request, ensure_ascii=False))
```

- [ ] **Step 4: Implement reconnect and REST reconciliation**

Reconnect delays are 1、2、5、10、30 seconds. After reconnect, recompute subscriptions and request REST snapshots for every subscribed code. Event dedupe key is `source_tick_id`, else `sequence_no`, else hash of `(full_code, timestamp, price, volume, side)`. `droppedCount > 0`, timestamp regression, or heartbeat gap > 30 seconds marks feed degraded and requires REST backfill before events can prove a fill.

```python
def event_key(event: RealtimeEvent) -> str:
    if event.source_tick_id:
        return f"tick:{event.source_tick_id}"
    if event.sequence_no:
        return f"seq:{event.full_code}:{event.sequence_no}"
    raw = f"{event.full_code}|{event.timestamp.isoformat()}|{event.price}|{event.volume}|{event.side}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
```

- [ ] **Step 5: Batch events without delaying risk handling**

Collector uploads at 100 events or 1 second, whichever occurs first. Cloud writes the batch, updates latest-by-symbol cache, then calls `QuantRuntime.consume_realtime` in source-time order. Candidate events may be dropped first when subscription limit is reached; exits and positions are never displaced by page-only symbols.

```python
if len(buffer) >= 100 or self._clock() - batch_started_at >= timedelta(seconds=1):
    self._spool.enqueue(realtime_batch(sorted(buffer, key=lambda event: event.timestamp)))
    buffer.clear()
    self._uploader.flush()
```

- [ ] **Step 6: Run tests and commit**

```powershell
python -m pytest novae\collector\tests\test_realtime.py novae\backend\tests\services\test_realtime_feed.py -q
git add novae/collector/src/novae_collector/realtime.py novae/collector/src/novae_collector/main.py novae/collector/tests/test_realtime.py novae/backend/src/novae_api/services/realtime_feed.py novae/backend/tests/services/test_realtime_feed.py
git commit -m "feat(novae): stream plugin events into simulation"
```

---

### Task 10: 提供量化工作区 API 与来源健康状态

**Files:**
- Create: `novae/backend/src/novae_api/models/quant_api.py`
- Create: `novae/backend/src/novae_api/api/routes/quant.py`
- Modify: `novae/backend/src/novae_api/main.py`
- Test: `novae/backend/tests/models/test_quant_api_contracts.py`
- Test: `novae/backend/tests/api/test_quant_api.py`

**Interfaces:**
- Consumes: simulation store, candidate store, performance service, collector batch store and runtime snapshot.
- Produces: `GET /api/novae/v1/quant`, `GET /api/novae/v1/quant/health`, protected phase-run endpoints.

- [ ] **Step 1: Write dashboard and authorization tests**

```python
def test_quant_dashboard_distinguishes_trigger_from_fill(client):
    response = client.get("/api/novae/v1/quant")
    assert response.status_code == 200
    body = response.json()
    assert body["simulation"] is True
    assert body["pendingExits"][0]["state"] == "deferred_exit"
    assert body["trades"] == []


def test_manual_phase_run_requires_owner_authorization(client):
    response = client.post("/api/novae/v1/quant/run/close", json={"tradeDate": "2026-08-25"})
    assert response.status_code == 403
```

- [ ] **Step 2: Run focused tests and verify failure**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/models/test_quant_api_contracts.py tests/api/test_quant_api.py -q
```

- [ ] **Step 3: Define one cohesive dashboard response**

`QuantDashboardResponse` contains `simulation=true`, strategy version, three account summaries, candidates, buy intents, positions, pending exits, recent trades, performance, source health and `updatedAt`. Source health contains plugin last batch, WS last event, dropped count, fallback active, security-master snapshot ID and Wencai availability.

```python
class QuantDashboardResponse(ContractModel):
    simulation: Literal[True] = True
    strategy_version: str
    accounts: list[QuantAccountSummary]
    candidates: list[QuantCandidateView]
    buy_intents: list[SimulationIntentView]
    positions: list[SimulationPositionView]
    pending_exits: list[SimulationIntentView]
    trades: list[SimulationFillView]
    performance: QuantPerformanceView
    source_health: QuantSourceHealth
    updated_at: datetime
```

- [ ] **Step 4: Implement read-only and authorized operation routes**

`GET /quant` and `/quant/health` never call external providers. `POST /quant/run/close`, `/open`, `/day-end` use the existing owner authorization mechanism and call idempotent runtime operations. Unknown strategy version returns 404; runtime disabled returns 409; upstream missing evidence returns a recorded degraded result, not an HTTP 500.

```python
@router.get("/quant", response_model=QuantDashboardResponse)
def read_quant_dashboard(service: QuantDashboardService = Depends(get_quant_dashboard_service)):
    return service.read()


@router.post("/quant/run/{phase}")
async def run_quant_phase(phase: QuantPhase, request: Request, command: QuantPhaseCommand):
    if not await is_job_authorized(request):
        raise HTTPException(status_code=403, detail="需要所有者授权")
    return get_quant_runtime(request).run_phase(phase, command.trade_date)
```

- [ ] **Step 5: Register router and run tests**

```powershell
.\.venv\Scripts\python.exe -m pytest tests/models/test_quant_api_contracts.py tests/api/test_quant_api.py tests/test_health.py -q
git add src/novae_api/models/quant_api.py src/novae_api/api/routes/quant.py src/novae_api/main.py tests/models/test_quant_api_contracts.py tests/api/test_quant_api.py
git commit -m "feat(novae): expose quant simulation workspace API"
```

---

### Task 11: 增加前端“量化模拟”工作区

**Files:**
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/hooks/useWorkspaceHistory.ts`
- Modify: `novae/frontend/src/components/navigation/WorkspaceNavigation.tsx`
- Modify: `novae/frontend/src/app/App.tsx`
- Create: `novae/frontend/src/pages/QuantStrategy.tsx`
- Create: `novae/frontend/src/pages/QuantStrategy.test.tsx`
- Create: `novae/frontend/src/components/quant/SourceHealth.tsx`
- Create: `novae/frontend/src/components/quant/SourceHealth.test.tsx`
- Create: `novae/frontend/src/components/quant/AccountSummary.tsx`
- Create: `novae/frontend/src/components/quant/StrategyTable.tsx`
- Modify: `novae/frontend/src/styles.css`
- Modify: `novae/frontend/src/app/App.test.tsx`
- Modify: `novae/frontend/src/components/navigation/WorkspaceNavigation.test.tsx`

**Interfaces:**
- Consumes: `getQuantDashboard()` response matching backend camelCase contract.
- Produces: workspace ID `quant`, desktop label “量化模拟”, mobile label “策略”, and accessible dashboard states.

- [ ] **Step 1: Write failing page-state tests**

```tsx
it("shows simulation, source and deferred-exit states without calling them trades", async () => {
  render(<QuantStrategyPage loadDashboard={() => Promise.resolve(fixture)} />);
  expect(await screen.findByRole("heading", { name: "A股量化模拟" })).toBeInTheDocument();
  expect(screen.getByText("模拟交易，不代表真实持仓")).toBeInTheDocument();
  expect(screen.getByText("同花顺插件已连接")).toBeInTheDocument();
  expect(screen.getByText("跌停受阻，等待可成交日")).toBeInTheDocument();
  expect(screen.queryByText("已卖出")).not.toBeInTheDocument();
});


it("shows fallback without pretending plugin-only factors are live", async () => {
  render(<QuantStrategyPage loadDashboard={() => Promise.resolve(degradedFixture)} />);
  expect(await screen.findByText("当前使用备用行情")).toBeInTheDocument();
  expect(screen.getByText("竞价 / Level2 暂不可用")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run focused frontend tests and verify failure**

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend test -- --run QuantStrategy SourceHealth App WorkspaceNavigation
```

- [ ] **Step 3: Add API types and loader**

Define literal unions for account, intent and source-health states; add `QuantDashboardLoader` and `getQuantDashboard(request)` using existing `readJson` with `/api/novae/v1/quant`. Do not derive T+1, fill state or fallback state in React.

```tsx
export type QuantIntentState = "pending" | "filled" | "blocked" | "expired" | "deferred_exit";
export type QuantAccountKind = "rsi" | "market_stabilization" | "composite_69";
export type QuantDashboardLoader = (request?: ApiRequest) => Promise<QuantDashboard>;

export function getQuantDashboard(request: ApiRequest = {}): Promise<QuantDashboard> {
  return readJson("/api/novae/v1/quant", "量化模拟数据读取失败", request);
}
```

- [ ] **Step 4: Implement information hierarchy**

Page order is: simulation notice → source health → three account summaries → tabs `候选/待处理/持仓/成交记录` → performance. Every row shows strategy account, date, source/freshness and reason. `deferred_exit` is rendered as “退出已触发，等待成交”; `blocked` shows its exact reason; empty trade log never reuses candidate rows.

```tsx
return (
  <main className="quant-workspace">
    <header><h1>A股量化模拟</h1><p>模拟交易，不代表真实持仓</p></header>
    <SourceHealth health={dashboard.sourceHealth} />
    <section aria-label="策略账户">{dashboard.accounts.map((account) => <AccountSummary key={account.account} account={account} />)}</section>
    <StrategyTable activeTab={activeTab} dashboard={dashboard} />
    <section aria-label="策略表现"><QuantPerformance performance={dashboard.performance} /></section>
  </main>
);
```

- [ ] **Step 5: Add responsive navigation and visual states**

Desktop navigation adds “量化模拟” after “实时雷达”. Mobile dock adds a sixth “策略” target and keeps the existing five entries; update the responsive test to assert no horizontal overflow at 320 px viewport width. Source colors are semantic: plugin fresh uses normal accent, fallback uses amber, stale/unavailable uses warning red; color is always paired with text and icon.

```css
.quant-source-health[data-state="fallback"] { color: var(--warning-amber); }
.quant-source-health[data-state="stale"],
.quant-source-health[data-state="unavailable"] { color: var(--warning-red); }
@media (max-width: 767px) {
  .workspace-navigation .navigation-item { min-width: 0; }
  .workspace-navigation .navigation-item span { font-size: 10px; }
}
```

- [ ] **Step 6: Run frontend tests/build and commit**

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend test -- --run
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend run build
git add novae/frontend/src/lib/api.ts novae/frontend/src/hooks/useWorkspaceHistory.ts novae/frontend/src/components/navigation/WorkspaceNavigation.tsx novae/frontend/src/app/App.tsx novae/frontend/src/pages/QuantStrategy.tsx novae/frontend/src/pages/QuantStrategy.test.tsx novae/frontend/src/components/quant novae/frontend/src/styles.css novae/frontend/src/app/App.test.tsx novae/frontend/src/components/navigation/WorkspaceNavigation.test.tsx
git commit -m "feat(novae): add quant simulation workspace"
```

---

### Task 12: 部署脚本、影子运行与最终验收

**Files:**
- Create: `novae/deploy/windows/install-collector.ps1`
- Create: `novae/deploy/windows/uninstall-collector.ps1`
- Create: `novae/deploy/novae-quant-close.service`
- Create: `novae/deploy/novae-quant-close.timer`
- Create: `novae/deploy/novae-quant-open.service`
- Create: `novae/deploy/novae-quant-open.timer`
- Modify: `novae/deploy/novae.env.production.example`
- Modify: `novae/deploy/check-novae-health.sh`
- Modify: `novae/README.md`
- Create: `novae/backend/tests/integration/test_quant_shadow_days.py`
- Create: `novae/backend/tests/integration/test_collector_degradation.py`

**Interfaces:**
- Consumes: completed backend, collector, frontend and user-approved deployment credentials.
- Produces: repeatable install/uninstall commands, cloud timers, 10-session shadow evidence and rollback instructions.

- [ ] **Step 1: Write degradation and shadow acceptance tests**

```python
def test_collector_offline_keeps_common_quotes_but_disables_plugin_factors(system):
    system.expire_plugin_batches()
    system.install_complete_fallback_execution_evidence()
    dashboard = system.dashboard()
    assert dashboard.source_health.fallback_active is True
    assert dashboard.source_health.auction_available is False
    system.runtime.run_open(date(2026, 8, 25))
    assert system.runtime.plugin_factor_fills == []
    assert system.runtime.common_signal_fills[0].provenance.fallback_used is True


def test_ten_session_shadow_report_contains_required_evidence(shadow_report):
    assert shadow_report.covered_trade_days >= 10
    assert shadow_report.rule_samples["t1"] > 0
    assert shadow_report.rule_samples["blocked_fill"] > 0
    assert shadow_report.deterministic_replay is True
```

- [ ] **Step 2: Run full local verification before deployment files**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests -q
python -m pytest novae\collector\tests -q
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend test -- --run
& 'E:\AI\node.js\npm.cmd' --prefix novae\frontend run build
```

Expected: all suites pass; no test requires the live plugin or public network.

- [ ] **Step 3: Create reversible Windows Task Scheduler scripts**

Install script validates explicit collector venv path and env file, registers task `NOVAE-Tonghuasun-Collector` for current user at logon, sets restart every 1 minute up to 999 times, and writes logs under `%LOCALAPPDATA%\NOVAECollector\logs`。Uninstall script stops and unregisters only that exact task; it preserves spool and logs unless the user separately authorizes deletion.

```powershell
$taskName = 'NOVAE-Tonghuasun-Collector'
$action = New-ScheduledTaskAction -Execute $pythonPath -Argument '-m novae_collector.main run' -WorkingDirectory $collectorRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -User $env:USERNAME
```

- [ ] **Step 4: Add cloud timers and environment contract**

Close timer runs weekdays at 15:10 Asia/Shanghai and calls the idempotent close command; open timer runs weekdays at 09:29 and starts open monitoring. Both commands consult `ChinaTradingCalendar`, so holidays exit successfully without work. Environment example includes collector ID, secret-file path, quant runtime switch, strategy version and shadow mode; it contains no real secret.

```ini
[Timer]
OnCalendar=Mon..Fri *-*-* 15:10:00 Asia/Shanghai
Persistent=true
Unit=novae-quant-close.service
```

```dotenv
NOVAE_COLLECTOR_ENABLED=true
NOVAE_COLLECTOR_ID=novae-windows-1
NOVAE_COLLECTOR_HMAC_SECRET_FILE=/etc/novae/collector.secret
NOVAE_QUANT_RUNTIME_ENABLED=true
NOVAE_QUANT_STRATEGY_VERSION=a-stock-enhanced-v1.0.0
NOVAE_QUANT_SHADOW_MODE=true
```

- [ ] **Step 5: Document backup, health, fallback and rollback**

README must include: database backup command, collector health command, cloud batch age check, WS last-event check, source fallback meaning, device sleep/offline impact, plugin-exclusive factor behavior, timer status commands, and rollback sequence. Rollback stops quant timers/runtime and collector task, deploys previous code, and preserves database tables and collector spool.

```bash
sqlite3 /var/lib/novae/novae.db ".backup '/var/lib/novae/backups/novae-before-quant.db'"
systemctl disable --now novae-quant-close.timer novae-quant-open.timer
curl -fsS http://127.0.0.1:8770/api/novae/v1/quant/health
```

- [ ] **Step 6: Run static deployment checks and commit**

```powershell
novae\backend\.venv\Scripts\python.exe -m pytest novae\backend\tests\integration\test_quant_shadow_days.py novae\backend\tests\integration\test_collector_degradation.py -q
git diff --check
git add novae/deploy/windows novae/deploy/novae-quant-close.service novae/deploy/novae-quant-close.timer novae/deploy/novae-quant-open.service novae/deploy/novae-quant-open.timer novae/deploy/novae.env.production.example novae/deploy/check-novae-health.sh novae/README.md novae/backend/tests/integration/test_quant_shadow_days.py novae/backend/tests/integration/test_collector_degradation.py
git commit -m "docs(novae): add quant rollout and rollback workflow"
```

- [ ] **Step 7: Pause for explicit deployment approval**

Before any of the following actions, show the exact target files/services and obtain user confirmation: back up and migrate `/var/lib/novae/novae.db`, set the cloud collector secret, enable systemd timers, register the Windows scheduled task, or enable `NOVAE_QUANT_RUNTIME_ENABLED=true`。After approval, deploy in shadow mode for at least 10 A 股交易 sessions; only then present the evidence report for a separate production-display decision.

---

## Final Verification Matrix

| Spec requirement | Primary evidence |
| --- | --- |
| Plugin market catalog is primary | Tasks 3–4 catalog snapshot and source-selection tests |
| Wencai does not replace stock directory | Task 5 candidate service tests |
| Plugin token remains local | Tasks 1–2 contract and discovery tests |
| Cloud works while PC is offline | Tasks 4 and 12 fallback tests |
| Plugin-exclusive data is never fabricated | Tasks 4, 9 and 12 degradation tests |
| Signal after close, buy next session | Tasks 5 and 8 timeline tests |
| 100-share lots and position limits | Tasks 6–7 rule tests |
| T+1 and deferred limit-down exit | Task 7 state-machine tests |
| ATR stops/targets and 30 sessions | Tasks 7–8 execution tests |
| Three independent accounts | Task 6 ledger tests |
| Deterministic replay | Task 8 replay hash test |
| UI distinguishes trigger from fill | Tasks 10–11 API and React tests |
| Ten-session shadow gate | Task 12 acceptance test and deployment pause |
