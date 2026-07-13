# NOVAE 雷达真实信号与风险闸门 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用批量真实数据补齐实时雷达的行业、板块强度、资金流、龙虎榜、解禁和公告风险，并让页面准确解释每个维度的数据质量。

**Architecture:** 高频行情继续使用腾讯和 mootdx；东财只承担批量资金流、行业、龙虎榜和解禁等独有数据，全部复用现有限流客户端。雷达分成“全市场轻量信号”和“候选股风险证据”两阶段，避免对全市场逐股请求；巨潮公告元数据按风险关键词批量检索，PDF 全文只在风险确认或用户打开时下载解析。

**Tech Stack:** Python 3.13、FastAPI、Pydantic v2、httpx、pypdf、pytest、React 19、TypeScript、Vitest。

---

## 文件结构

### 后端新增文件

- `novae/backend/src/novae_api/models/signals.py`：资金、板块、龙虎榜、解禁、公告和数据质量的稳定数据合同。
- `novae/backend/src/novae_api/providers/astock/eastmoney_signals.py`：东财批量信号、龙虎榜和解禁适配，不包含评分规则。
- `novae/backend/src/novae_api/services/radar_enrichment.py`：把东财、同花顺、巨潮结果合并成雷达维度和风险证据。
- `novae/backend/src/novae_api/services/announcement_content.py`：限制 PDF 大小、提取文本、缓存解析状态。
- `novae/backend/src/novae_api/api/routes/announcements.py`：公告列表与全文接口。
- `novae/backend/tests/providers/test_eastmoney_signals.py`：第三方字段映射、分页和异常测试。
- `novae/backend/tests/services/test_radar_enrichment.py`：评分归一化、来源合并和风险证据测试。
- `novae/backend/tests/services/test_announcement_content.py`：可解析、扫描版、超限 PDF 测试。
- `novae/backend/tests/api/test_announcements_api.py`：公告接口合同测试。

### 后端修改文件

- `novae/backend/src/novae_api/models/radar.py`：雷达行增加风险摘要，排行增加结构化数据质量。
- `novae/backend/src/novae_api/providers/astock/cninfo.py`：公告元数据增加 PDF 原文地址和批量风险检索。
- `novae/backend/src/novae_api/services/radar_service.py`：增加候选风险阶段，评分版本升为 `radar-v1.1.0`。
- `novae/backend/src/novae_api/api/routes/radar.py`：组装新的批量信号和风险服务。
- `novae/backend/src/novae_api/main.py`：注册公告路由。
- `novae/backend/pyproject.toml`：把运行期已使用的 `httpx` 放入正式依赖，并增加 `pypdf`。
- `novae/backend/tests/services/test_radar_service.py`：验证真实维度计分、风险闸门和覆盖率。
- `novae/backend/tests/api/test_radar_api.py`：验证 `radar-v1.1.0` 和 `data_quality` 合同。

### 前端修改文件

- `novae/frontend/src/lib/api.ts`：增加数据质量、龙虎榜、解禁和公告类型及请求函数。
- `novae/frontend/src/pages/Radar.tsx`：用可展开的数据质量条替换笼统警告。
- `novae/frontend/src/pages/Multibagger.tsx`：沿用同一数据质量提示，不再把工程告警说成评分缺失。
- `novae/frontend/src/components/stock/StockDrawer.tsx`：风险页展示龙虎榜、解禁、公告和按需全文。
- `novae/frontend/src/styles.css`：补充紧凑的数据质量条和公告阅读状态。
- `novae/frontend/src/pages/Radar.test.tsx`：验证具体缺失原因和风险摘要。
- `novae/frontend/src/components/stock/StockDrawer.test.tsx`：验证公告全文成功与不可解析状态。

## 数据合同

```python
class SignalSnapshot(ContractModel):
    code: str
    exchange: Literal["SH", "SZ"]
    name: str
    industry: str | None = None
    price: float | None = None
    pct: float | None = None
    main_net_inflow: float | None = None
    main_net_ratio: float | None = None


class DragonTigerSummary(ContractModel):
    latest_date: date
    appearances_20d: int
    net_buy: float
    turnover: float | None = None
    reasons: list[str]
    institutional_net: float | None = None
    anomaly: bool = False


class UnlockSummary(ContractModel):
    next_date: date
    ratio: float
    shares: float | None = None
    stock_type: str | None = None


class AnnouncementRiskSummary(ContractModel):
    id: str
    title: str
    published_at: datetime
    category: str | None = None
    url: str
    pdf_url: str | None = None
    risk_level: Literal["info", "caution", "blocked"]
    parse_status: Literal["metadata", "ready", "unparseable", "failed"]


class DimensionQuality(ContractModel):
    available_count: int
    total_count: int
    coverage_pct: float
    source: str
    as_of: datetime | None = None
    degraded: bool = False
    reason: str | None = None


class RadarDataQuality(ContractModel):
    dimensions: dict[str, DimensionQuality]
    complete_dimensions: list[str]
    missing_dimensions: list[str]
    stale_dimensions: list[str]
```

`RadarRow` 新增 `dragon_tiger: DragonTigerSummary | None`、`unlock: UnlockSummary | None` 和 `announcements: list[AnnouncementRiskSummary]`；`RadarRanking` 新增 `data_quality: RadarDataQuality`。字段名在后端、前端和测试中保持一致。

`warnings` 保留工程异常原文；页面默认只读取 `data_quality`。缺失字段保持 `null`，评分不补平均值，也不生成样例数据。

---

### Task 1: 批量资金流与行业信号

**Files:**
- Create: `novae/backend/src/novae_api/models/signals.py`
- Create: `novae/backend/src/novae_api/providers/astock/eastmoney_signals.py`
- Test: `novae/backend/tests/providers/test_eastmoney_signals.py`

- [ ] **Step 1: 写出分页与字段映射失败测试**

```python
def test_signal_snapshot_fetches_all_pages_and_maps_real_fields() -> None:
    client = StubEastmoneyClient([page(total=3, rows=[raw("600000")]), page(total=3, rows=[raw("000001"), raw("300750")])])
    result = EastmoneySignalSnapshotProvider(client=client, page_size=2).fetch()

    assert set(result.data) == {"600000.SH", "000001.SZ", "300750.SZ"}
    assert result.data["600000.SH"].industry == "银行"
    assert result.data["600000.SH"].main_net_inflow == 120_000_000
    assert result.data["600000.SH"].main_net_ratio == 6.2
    assert len(client.calls) == 2


def test_signal_snapshot_keeps_missing_values_null() -> None:
    result = provider_with_row({"f12": "600000", "f14": "浦发银行", "f62": "-", "f184": None}).fetch()
    row = result.data["600000.SH"]
    assert row.main_net_inflow is None
    assert row.main_net_ratio is None
```

- [ ] **Step 2: 运行测试并确认因模块尚不存在而失败**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/providers/test_eastmoney_signals.py -q
```

Expected: `ModuleNotFoundError: novae_api.providers.astock.eastmoney_signals`。

- [ ] **Step 3: 实现批量快照与内存 TTL 缓存**

```python
SIGNAL_FIELDS = "f2,f3,f12,f14,f62,f100,f184"
ASTOCK_FILTER = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"

def fetch(self, *, force_refresh: bool = False) -> ProviderResult[dict[str, SignalSnapshot]]:
    if not force_refresh and self._cache_is_fresh():
        return self._cached_result
    rows = self._fetch_pages(
        EASTMONEY_BOARD_URL,
        params={"fs": ASTOCK_FILTER, "fields": SIGNAL_FIELDS, "pz": self._page_size},
    )
    mapped = {item.qualified: item for raw in rows if (item := self._map_row(raw)) is not None}
    if not mapped:
        raise SourceUnavailable("eastmoney returned no signal snapshot")
    return self._store_cache(mapped)
```

请求必须走现有 `EastmoneyClient.get_json()`，分页串行执行；缓存命中时不发 HTTP 请求。

- [ ] **Step 4: 运行提供者测试**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/providers/test_eastmoney_signals.py -q
```

Expected: 全部通过，且分页测试只记录两次串行请求。

- [ ] **Step 5: 提交稳定阶段**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/models/signals.py novae/backend/src/novae_api/providers/astock/eastmoney_signals.py novae/backend/tests/providers/test_eastmoney_signals.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: add batched A-share signal snapshot'
```

Expected staged files: 以上 3 个文件，无其他文件。

### Task 2: 板块强度、资金分和候选阶段合并

**Files:**
- Create: `novae/backend/src/novae_api/services/radar_enrichment.py`
- Modify: `novae/backend/src/novae_api/services/radar_service.py`
- Test: `novae/backend/tests/services/test_radar_enrichment.py`
- Test: `novae/backend/tests/services/test_radar_service.py`

- [ ] **Step 1: 写出归一化和候选阶段失败测试**

```python
def test_signal_enrichment_scores_sector_and_fund_flow_without_fabrication() -> None:
    rows = build_signal_enrichment(signals(), boards())
    assert rows["600000.SH"].sector == "银行"
    assert rows["600000.SH"].sector_strength == 100.0
    assert rows["600000.SH"].fund_flow == 100.0
    assert rows["000001.SZ"].fund_flow == 50.0
    assert rows["300750.SZ"].fund_flow is None


def test_radar_fetches_deep_risk_only_for_light_candidates() -> None:
    service = RadarService(candidate_limit=2, risk_enrichment=recording_risk, **dependencies())
    service.generate()
    assert recording_risk.codes == ["600000.SH", "000001.SZ"]
```

- [ ] **Step 2: 运行测试并确认缺少合并服务和风险阶段**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_radar_enrichment.py novae/backend/tests/services/test_radar_service.py -q
```

Expected: 导入或构造参数失败。

- [ ] **Step 3: 实现无虚构值的评分合并**

```python
def percentile_scores(values: Mapping[str, float | None]) -> dict[str, float | None]:
    valid = sorted((value, key) for key, value in values.items() if value is not None)
    if not valid:
        return {key: None for key in values}
    denominator = max(1, len(valid) - 1)
    scores = {key: round(index / denominator * 100, 1) for index, (_, key) in enumerate(valid)}
    return {key: scores.get(key) for key in values}


def fund_flow_scores(rows: Mapping[str, SignalSnapshot]) -> dict[str, float | None]:
    amount = percentile_scores({key: row.main_net_inflow for key, row in rows.items()})
    ratio = percentile_scores({key: row.main_net_ratio for key, row in rows.items()})
    return {
        key: None if amount[key] is None or ratio[key] is None else round(amount[key] * 0.6 + ratio[key] * 0.4, 1)
        for key in rows
    }
```

板块强度使用板块涨跌幅 50%、上涨家数占比 30%、领涨集中度 20%；任一股票无法映射行业时保持 `None`。`RadarService.generate()` 先生成轻量候选，再只把 `candidate_limit` 个代码交给风险提供者。

- [ ] **Step 4: 验证维度进入原有权重且版本升级**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_radar_enrichment.py novae/backend/tests/services/test_radar_service.py novae/backend/tests/scoring/test_radar.py -q
```

Expected: 通过；断言 `score_version == "radar-v1.1.0"`，原有权重数值不变。

- [ ] **Step 5: 提交稳定阶段**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/services/radar_enrichment.py novae/backend/src/novae_api/services/radar_service.py novae/backend/tests/services/test_radar_enrichment.py novae/backend/tests/services/test_radar_service.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: enrich radar with sector and fund signals'
```

Expected staged files: 以上 4 个文件。

### Task 3: 龙虎榜与解禁风险快照

**Files:**
- Modify: `novae/backend/src/novae_api/models/signals.py`
- Modify: `novae/backend/src/novae_api/providers/astock/eastmoney_signals.py`
- Modify: `novae/backend/src/novae_api/services/radar_enrichment.py`
- Test: `novae/backend/tests/providers/test_eastmoney_signals.py`
- Test: `novae/backend/tests/services/test_radar_enrichment.py`
- Test: `novae/backend/tests/scoring/test_risk_gate.py`

- [ ] **Step 1: 写出龙虎榜分页、重复上榜和解禁阈值测试**

```python
def test_dragon_tiger_snapshot_groups_twenty_trade_days() -> None:
    result = provider_with_datacenter_pages(dragon_rows()).fetch_dragon_tiger(start_date, trade_date)
    summary = result.data["600000.SH"]
    assert summary.appearances_20d == 3
    assert summary.latest_date == trade_date
    assert summary.net_buy == -80_000_000
    assert summary.anomaly is True


def test_unlock_snapshot_uses_max_upcoming_ratio() -> None:
    result = provider_with_unlock_rows([unlock("600000", ratio=6.0), unlock("600000", ratio=22.0)]).fetch_unlocks(trade_date)
    assert result.data["600000.SH"].ratio == 22.0
```

- [ ] **Step 2: 运行测试并确认新方法不存在**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/providers/test_eastmoney_signals.py novae/backend/tests/services/test_radar_enrichment.py novae/backend/tests/scoring/test_risk_gate.py -q
```

Expected: `fetch_dragon_tiger` 或 `fetch_unlocks` 缺失。

- [ ] **Step 3: 实现按日期范围分页和交易日缓存**

```python
DRAGON_REPORT = "RPT_DAILYBILLBOARD_DETAILSNEW"
UNLOCK_REPORT = "RPT_LIFT_STAGE"

dragon_filter = f"(TRADE_DATE>='{start_date}')(TRADE_DATE<='{trade_date}')"
unlock_filter = f"(FREE_DATE>='{trade_date}')(FREE_DATE<='{trade_date + timedelta(days=90)}')"
```

龙虎榜异常规则固定为：20 个交易日内上榜至少 3 次，并且累计净卖出，或最近一次净卖出且换手率至少 20%。该异常只设置 `dragon_tiger_anomaly=True`，由现有风险闸门产生 `caution`，不得直接 `blocked`。解禁比例 5% 进入 `caution`，20% 及以上进入 `blocked`。

- [ ] **Step 4: 运行风险相关测试**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/providers/test_eastmoney_signals.py novae/backend/tests/services/test_radar_enrichment.py novae/backend/tests/scoring/test_risk_gate.py -q
```

Expected: 全部通过；单次龙虎榜记录不会阻断股票。

- [ ] **Step 5: 提交稳定阶段**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/models/signals.py novae/backend/src/novae_api/providers/astock/eastmoney_signals.py novae/backend/src/novae_api/services/radar_enrichment.py novae/backend/tests/providers/test_eastmoney_signals.py novae/backend/tests/services/test_radar_enrichment.py novae/backend/tests/scoring/test_risk_gate.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: add dragon tiger and unlock risk snapshots'
```

Expected staged files: 以上 6 个文件。

### Task 4: 巨潮公告元数据与按需 PDF 全文

**Files:**
- Modify: `novae/backend/src/novae_api/providers/astock/cninfo.py`
- Create: `novae/backend/src/novae_api/services/announcement_content.py`
- Create: `novae/backend/tests/services/test_announcement_content.py`
- Modify: `novae/backend/pyproject.toml`

- [ ] **Step 1: 写出 PDF 地址、文本解析与失败状态测试**

```python
def test_cninfo_maps_pdf_url() -> None:
    announcement = provider_with_announcement({"adjunctUrl": "finalpage/2026-07-10/123.PDF"}).fetch_announcements(symbol).data[0]
    assert announcement.pdf_url == "https://static.cninfo.com.cn/finalpage/2026-07-10/123.PDF"


def test_extracts_text_pdf_and_reuses_cache(tmp_path) -> None:
    service = AnnouncementContentService(client=pdf_client(text_pdf()), cache_dir=tmp_path)
    first = service.read(announcement())
    second = service.read(announcement())
    assert first.status == "ready"
    assert "减持比例" in first.text
    assert second == first
    assert service.client_calls == 1


def test_scanned_pdf_keeps_original_link_without_ocr(tmp_path) -> None:
    result = AnnouncementContentService(client=pdf_client(image_only_pdf()), cache_dir=tmp_path).read(announcement())
    assert result.status == "unparseable"
    assert result.text is None
```

- [ ] **Step 2: 添加依赖后先运行测试并确认服务尚不存在**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pip install 'pypdf>=5.0,<6.0'
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_announcement_content.py -q
```

Expected: 导入 `AnnouncementContentService` 失败。

- [ ] **Step 3: 实现有上限的按需解析**

```python
MAX_PDF_BYTES = 15 * 1024 * 1024

def read(self, announcement: Announcement) -> AnnouncementContent:
    cached = self._read_cache(announcement.id)
    if cached is not None:
        return cached
    payload = self._download_with_limit(announcement.pdf_url, MAX_PDF_BYTES)
    text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(payload)).pages).strip()
    status = "ready" if text else "unparseable"
    return self._write_cache(announcement, status=status, text=text or None)
```

PDF 原文不得写入通用日志。网络失败返回 `failed`，扫描版返回 `unparseable`，两种状态都保留巨潮原文链接。缓存文件名只使用公告 ID，拒绝路径分隔符。

- [ ] **Step 4: 运行公告服务与现有巨潮测试**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_announcement_content.py novae/backend/tests/providers/test_secondary_sources.py -q
```

Expected: 全部通过。

- [ ] **Step 5: 提交稳定阶段**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/providers/astock/cninfo.py novae/backend/src/novae_api/services/announcement_content.py novae/backend/tests/services/test_announcement_content.py novae/backend/pyproject.toml
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: add on-demand announcement full text'
```

Expected staged files: 以上 4 个文件。

### Task 5: 公告风险规则、API 与结构化数据质量

**Files:**
- Modify: `novae/backend/src/novae_api/models/radar.py`
- Modify: `novae/backend/src/novae_api/services/radar_enrichment.py`
- Create: `novae/backend/src/novae_api/api/routes/announcements.py`
- Modify: `novae/backend/src/novae_api/api/routes/radar.py`
- Modify: `novae/backend/src/novae_api/main.py`
- Modify: `novae/backend/tests/services/test_radar_service.py`
- Modify: `novae/backend/tests/api/test_radar_api.py`
- Create: `novae/backend/tests/api/test_announcements_api.py`

- [ ] **Step 1: 写出风险等级和接口合同失败测试**

```python
def test_title_keyword_only_marks_caution() -> None:
    evidence = classify_announcement(title="股东减持计划公告", content=None)
    assert evidence.risk_level == "caution"
    assert evidence.major_reduction is None


def test_confirmed_large_reduction_can_block() -> None:
    evidence = classify_announcement(title="减持公告", content="拟减持公司总股本的 12.5%")
    assert evidence.major_reduction is True


def test_radar_contract_reports_dimension_coverage() -> None:
    payload = client.get("/api/novae/v1/radar").json()["data"]
    assert payload["score_version"] == "radar-v1.1.0"
    assert payload["data_quality"]["dimensions"]["fund_flow"]["coverage_pct"] >= 0
```

- [ ] **Step 2: 运行服务和 API 测试并确认合同尚未实现**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests/services/test_radar_service.py novae/backend/tests/api/test_radar_api.py novae/backend/tests/api/test_announcements_api.py -q
```

Expected: `data_quality`、公告路由或分类函数缺失。

- [ ] **Step 3: 实现风险证据和数据质量聚合**

```python
def dimension_quality(rows: Sequence[RadarRow], field: str, *, source: str, as_of: datetime | None) -> DimensionQuality:
    total = len(rows)
    available = sum(row.dimension_scores.get(field) is not None for row in rows)
    return DimensionQuality(
        available_count=available,
        total_count=total,
        coverage_pct=round(available / total * 100, 1) if total else 0.0,
        source=source,
        as_of=as_of,
        degraded=available < total,
        reason=None if available == total else f"{total - available} 只股票缺少该维度",
    )
```

公告标题命中减持、监管、立案、处罚、财务更正或解禁时只标 `caution`；只有全文明确给出重大减持、重大监管结论，或结构化解禁比例达到 20% 时才允许 `blocked`。公告列表接口返回元数据，公告详情接口按需调用全文服务。

- [ ] **Step 4: 运行全部后端测试**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests -q
```

Expected: 全部通过；旧缓存合同不兼容时 API 返回“需要重新生成”，不抛出 500。

- [ ] **Step 5: 提交稳定阶段**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/models/radar.py novae/backend/src/novae_api/services/radar_enrichment.py novae/backend/src/novae_api/api/routes/announcements.py novae/backend/src/novae_api/api/routes/radar.py novae/backend/src/novae_api/main.py novae/backend/tests/services/test_radar_service.py novae/backend/tests/api/test_radar_api.py novae/backend/tests/api/test_announcements_api.py
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: connect risk evidence to radar contract'
```

Expected staged files: 以上 8 个文件。

### Task 6: 前端数据质量与风险证据阅读

**Files:**
- Modify: `novae/frontend/src/lib/api.ts`
- Modify: `novae/frontend/src/pages/Radar.tsx`
- Modify: `novae/frontend/src/pages/Multibagger.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Modify: `novae/frontend/src/styles.css`
- Modify: `novae/frontend/src/pages/Radar.test.tsx`
- Modify: `novae/frontend/src/components/stock/StockDrawer.test.tsx`

- [ ] **Step 1: 写出具体数据质量与公告状态失败测试**

```tsx
it("shows exact missing dimensions instead of a generic warning", async () => {
  render(<RadarPage loadRanking={rankingWithQuality({ fund_flow: 96, sector_strength: 100 })} />);
  expect(await screen.findByText("数据质量 6/7")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "查看数据质量详情" }));
  expect(screen.getByText("资金流：96/100，只缺少 4 只"));
  expect(screen.queryByText("部分维度缺失或使用降级数据")).not.toBeInTheDocument();
});


it("keeps the source link when a PDF cannot be parsed", async () => {
  render(<StockDrawer row={rowWithAnnouncement()} loadAnnouncement={unparseableAnnouncement} />);
  await userEvent.click(screen.getByRole("button", { name: "读取公告全文" }));
  expect(await screen.findByText("该公告为扫描版，暂不能提取文字"));
  expect(screen.getByRole("link", { name: "在巨潮资讯查看原文" })).toBeInTheDocument();
});
```

- [ ] **Step 2: 运行前端测试并确认新合同和控件不存在**

```powershell
$env:PATH='E:\AI\node.js;' + $env:PATH
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run --reporter=dot
```

Expected: 新断言失败。

- [ ] **Step 3: 实现可展开质量条和风险页**

```tsx
<button className="data-quality-summary" type="button" aria-expanded={qualityOpen} onClick={() => setQualityOpen(!qualityOpen)}>
  <Database aria-hidden="true" size={15} />
  <span>数据质量 {quality.complete_dimensions.length}/{Object.keys(quality.dimensions).length}</span>
  <small>{quality.missing_dimensions.length ? `${quality.missing_dimensions.length} 个维度需注意` : "维度完整"}</small>
</button>
```

抽屉风险页按“风险结论、龙虎榜、未来解禁、近期公告”排列。公告全文按钮只在点击后请求；请求中、成功、扫描版不可解析和网络失败各有独立状态，不让抽屉布局跳动。

- [ ] **Step 4: 运行前端测试和生产构建**

```powershell
$env:PATH='E:\AI\node.js;' + $env:PATH
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run --reporter=dot
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend run build
```

Expected: 测试通过，TypeScript 和 Vite 构建无错误。

- [ ] **Step 5: 提交稳定阶段**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' add novae/frontend/src/lib/api.ts novae/frontend/src/pages/Radar.tsx novae/frontend/src/pages/Multibagger.tsx novae/frontend/src/components/stock/StockDrawer.tsx novae/frontend/src/styles.css novae/frontend/src/pages/Radar.test.tsx novae/frontend/src/components/stock/StockDrawer.test.tsx
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'feat: explain radar data quality and risk evidence'
```

Expected staged files: 以上 7 个文件。

### Task 7: 真实数据冒烟与回归收口

**Files:**
- Modify only if a verified defect is found in files listed above.

- [ ] **Step 1: 跑完整自动化回归**

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests -q
$env:PATH='E:\AI\node.js;' + $env:PATH
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run --reporter=dot
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend run build
```

Expected: 后端、前端测试全部通过，生产构建成功。

- [ ] **Step 2: 运行不打开浏览器的本地 API 冒烟**

```powershell
$env:PYTHONPATH='novae/backend/src'
& 'novae\backend\.venv\Scripts\python.exe' -c "from novae_api.api.routes.radar import create_radar_service; r=create_radar_service().generate(); print(r.score_version, len(r.rows), r.data_quality.model_dump_json())"
```

Expected: 输出 `radar-v1.1.0`、非零行数和数据质量 JSON；不存在样例股票或固定假数据。

- [ ] **Step 3: 抽查可追溯证据**

```powershell
$env:PYTHONPATH='novae/backend/src'
& 'novae\backend\.venv\Scripts\python.exe' -c "from novae_api.api.routes.radar import create_radar_service; r=create_radar_service().generate(); x=r.rows[0]; print(x.code, x.sector, x.dimension_scores.get('fund_flow'), x.dragon_tiger, x.unlock, [a.url for a in x.announcements])"
```

Expected: 股票代码、行业、资金分及可用风险证据来自真实接口；缺失项为 `None`，不是填充值。

- [ ] **Step 4: 用普通 Chrome/Edge 验收，不调用 Codex 内置浏览器**

```powershell
Start-Process 'http://127.0.0.1:5173/'
```

验收 1440×900 与 1920×1080：数据质量可展开、表头排序可用、抽屉风险证据不重叠、公告全文状态清晰、控制台无未处理错误。

- [ ] **Step 5: 提交必要的回归修复**

```powershell
& 'E:\AI\git\Git\cmd\git.exe' status --short
& 'E:\AI\git\Git\cmd\git.exe' diff --name-only
& 'E:\AI\git\Git\cmd\git.exe' add novae/backend/src/novae_api/models/signals.py novae/backend/src/novae_api/models/radar.py novae/backend/src/novae_api/providers/astock/eastmoney_signals.py novae/backend/src/novae_api/providers/astock/cninfo.py novae/backend/src/novae_api/services/radar_enrichment.py novae/backend/src/novae_api/services/radar_service.py novae/backend/src/novae_api/services/announcement_content.py novae/backend/src/novae_api/api/routes/announcements.py novae/backend/src/novae_api/api/routes/radar.py novae/backend/src/novae_api/main.py novae/backend/pyproject.toml novae/backend/tests/providers/test_eastmoney_signals.py novae/backend/tests/services/test_radar_enrichment.py novae/backend/tests/services/test_radar_service.py novae/backend/tests/services/test_announcement_content.py novae/backend/tests/scoring/test_risk_gate.py novae/backend/tests/api/test_radar_api.py novae/backend/tests/api/test_announcements_api.py novae/frontend/src/lib/api.ts novae/frontend/src/pages/Radar.tsx novae/frontend/src/pages/Multibagger.tsx novae/frontend/src/components/stock/StockDrawer.tsx novae/frontend/src/styles.css novae/frontend/src/pages/Radar.test.tsx novae/frontend/src/components/stock/StockDrawer.test.tsx
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'test: verify NOVAE radar risk data flow'
```

仅当冒烟验收确实产生修复时执行该提交；没有文件变化时不创建空提交。

## 验收口径

1. Top 100 的行业和资金流覆盖率目标为 90% 以上，未达到时展示真实数量、来源和原因。
2. 实时价格仍以腾讯为主；东财价格只用于交叉核验，不覆盖主行情。
3. 龙虎榜异常最多进入谨慎状态，单次上榜不能阻断。
4. 解禁比例达到 20% 或公告全文确认重大风险时才允许阻断。
5. 公告全文只在需要时下载；扫描版不做 OCR，但始终可打开巨潮原文。
6. 页面不再把任意后端 warning 统一显示成“部分维度缺失”。
7. 所有第三方失败都降级为 `null` 和明确说明，雷达基础行情仍可读取。
