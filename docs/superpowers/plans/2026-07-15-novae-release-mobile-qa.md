# NOVAE 发布、移动端与生产切换 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 对完整 NOVAE MVP 做产品设计、移动端、数据真实性、浏览器稳定性和生产部署验收，并将 `https://36.151.146.124/` 安全切换到新 NOVAE。

**Architecture:** 发布分为本地证据、服务器并行部署和根路径切换三道门。新构建先发布到版本目录并通过 loopback 健康检查；Nginx 配置通过 `nginx -t` 后原子切换软链接。旧站点和旧配置只归档，不删除。失败时恢复上一软链接和 Nginx 备份。

**Tech Stack:** Vitest、Playwright Chromium、Vite、pytest、systemd、Nginx、SSH、HTTPS、Bash。

## Release Gates

1. 后端、前端单元测试和生产构建全部通过。
2. 指定的 8 个桌面 / 移动视口无整页横向滚动、文字遮挡和不可触达操作。
3. 真实数据接口每个值都具备来源、时间和状态；无样例值。
4. API Key 不出现在 URL、服务端日志、SQLite、报告和构建产物。
5. 新服务在服务器本机健康检查通过，才允许切换根路径。
6. 根路径、API、HTTPS、刷新、深链接和回滚命令都验证。

---

### Task 1: 建立端到端和视觉回归基线

**Files:**
- Modify: `novae/frontend/package.json`
- Modify: `novae/frontend/package-lock.json`
- Create: `novae/frontend/playwright.config.ts`
- Create: `novae/frontend/e2e/fixtures.ts`
- Create: `novae/frontend/e2e/navigation.spec.ts`
- Create: `novae/frontend/e2e/mobile.spec.ts`
- Create: `novae/frontend/e2e/data-states.spec.ts`
- Create: `novae/frontend/e2e/settings-privacy.spec.ts`

- [ ] **Step 1: 调用 Product Design 的设计 QA 工作流**，把已确认参考和规格转成检查清单：视觉层级、字号、密度、无外边距、44px 触控、移动全屏详情和五项底部导航。
- [ ] **Step 2: 安装 `@playwright/test` 作为开发依赖**，仅安装 Chromium；记录依赖变更，不加入第二套 UI 测试框架。
- [ ] **Step 3: 先写失败 E2E**，覆盖五个工作区、全球观察双 Tab、排行筛选 / 排序 / 自选、日报历史、设置连接、浏览器前进后退。
- [ ] **Step 4: 参数化视口**：360x800、390x844、430x932、768x1024、1024x768、1366x768、1440x900、1920x1080。
- [ ] **Step 5: 自动断言**：`document.documentElement.scrollWidth <= innerWidth`、导航可见、按钮 bounding box 至少 44px、关键小字 computed font-size 不低于规范。
- [ ] **Step 6: 运行测试并提交测试基础设施**。

```powershell
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend run build
& 'E:\AI\node.js\npx.cmd' --prefix novae/frontend playwright test
& 'E:\AI\git\Git\cmd\git.exe' add novae/frontend/package.json novae/frontend/package-lock.json novae/frontend/playwright.config.ts novae/frontend/e2e
& 'E:\AI\git\Git\cmd\git.exe' diff --cached --name-only
& 'E:\AI\git\Git\cmd\git.exe' commit -m 'test: add NOVAE responsive end-to-end coverage'
```

### Task 2: Product Design 跨尺寸审查和可访问性修复

**Files:**
- Modify only verified UI defects in: `novae/frontend/src/**`
- Create: `docs/superpowers/qa/2026-07-15-novae-visual-qa.md`
- Create screenshots under ignored local artifact path, not Git.

- [ ] **Step 1: 启动本地后端和前端**，使用独立端口；不从 Codex 内置浏览器自动打开。
- [ ] **Step 2: 使用外部 Chrome / Playwright 截取全部视口**。这是因为当前 Codex 内置浏览器打开 localhost 会复现桌面应用闪退；网站验收不能依赖会导致宿主崩溃的工具。
- [ ] **Step 3: 逐屏执行 Product Design QA**：检查文字可读、对比度、焦点、滚动、加载 / 空 / 错误 / 过期状态、详情返回路径、数据时间和信息图标。
- [ ] **Step 4: 每发现一个问题先写最小测试，再修复**；不进行与证据无关的视觉大改。
- [ ] **Step 5: ECharts 组件验证 `dispose()` 和 ResizeObserver 清理，页面切换 50 次后 canvas 数量不增长；关闭动画或降低移动端动画，避免 Chromium WebView GPU / 内存压力。
- [ ] **Step 6: 在 QA 文档记录视口、截图路径、问题、修复 commit 和残余风险；强制暂存文档并提交。

### Task 3: 完整功能、数据与隐私验收

**Files:**
- Create: `novae/backend/tests/integration/test_mvp_smoke.py`
- Create: `novae/deploy/check-novae-mvp.sh`
- Modify verified defects only.

- [ ] **Step 1: 编写集成 smoke**：health、全球观察、雷达 Top100、高倍潜力 Top100、自选增删、日报 latest / history。外部 Provider 使用固定 fixture，生产 smoke 只读真实接口。
- [ ] **Step 2: 检查数据时间语义**：盘前使用上一收盘、盘中使用最新快照、午休保留上午最新、盘后使用当日收盘；非交易时段不能标记 live。
- [ ] **Step 3: 检查降级**：逐一禁用 A 股、全球宏观、跨市场、新闻和 AI Provider，确认局部状态可理解且没有样例回退。
- [ ] **Step 4: 用唯一测试密钥执行个人 API 流程**，随后用 Python 扫描 SQLite、日志和构建目录字节，断言密钥不存在；不使用 `Select-String` 直接解析 SQLite。
- [ ] **Step 5: 运行完整测试矩阵**。

```powershell
& 'novae\backend\.venv\Scripts\python.exe' -m pytest novae/backend/tests -q
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend test -- --run
& 'E:\AI\node.js\npm.cmd' --prefix novae/frontend run build
& 'E:\AI\node.js\npx.cmd' --prefix novae/frontend playwright test
```

- [ ] **Step 6: 提交 smoke 和已验证修复**，提交前展示 staged 文件列表。

### Task 4: 版本化服务器部署，不切根路径

**Files:**
- Create: `novae/deploy/deploy-novae-release.sh`
- Modify: `novae/deploy/novae-api.service`
- Modify: `novae/deploy/novae.env.production.example`
- Modify: `novae/deploy/check-novae-health.sh`
- Modify: `novae/deploy/nginx-novae-ip.conf`
- Modify: `novae/deploy/novae-potential-refresh.service`
- Modify: `novae/deploy/novae-potential-refresh.timer`

- [ ] **Step 1: 写部署脚本 dry-run 测试**：版本路径 `/opt/novae/releases/<commit>`、共享数据 `/var/lib/novae`、当前软链接 `/opt/novae/current`，禁止 `rm -rf` 旧版本。
- [ ] **Step 2: 生产环境校验**：HMAC 密钥、cookie Secure、CORS / host、新闻地址、Codex OAuth HOME、代理、跨市场凭据。缺失关键安全项时服务启动失败并给出明确日志。
- [ ] **Step 3: 使用 `E:\AI\项目\miyao7.pem` 和别名 `miyao7` 连接服务器，先读取现有 systemd、Nginx、端口和磁盘状态；不覆盖前先保存带时间戳备份。
- [ ] **Step 4: 上传新 release，服务器创建 venv、安装依赖、构建前端，启动 NOVAE API 和高倍潜力 timer；此时只访问 `127.0.0.1:8770` 和临时本机路径。
- [ ] **Step 5: 运行 `check-novae-mvp.sh`、检查 systemd journal、确认没有重启循环、没有密钥输出、报告任务可运行。
- [ ] **Step 6: 提交部署文件。生产生成的证书、环境文件、数据库和备份不得进 Git。

### Task 5: 根路径 HTTPS 切换和回滚演练

**Danger checkpoint:** 这是会改变用户访问入口的配置操作。执行前再次展示：当前 Nginx 配置备份路径、新 release commit、健康检查结果和单条回滚命令。用户已经确认目标，但仍不得跳过备份和 `nginx -t`。

- [ ] **Step 1: 验证证书**：`https://36.151.146.124/` 证书链、有效期、IP SAN 和自动续期 timer；若证书无效，保持现网，不强行切换。
- [ ] **Step 2: 将 Nginx root 指向 `/opt/novae/current/frontend`，API `/api/novae/` 代理到 8770；保留 ACME、缓存、安全头和 SPA fallback。
- [ ] **Step 3: 执行 `nginx -t` 后 reload，不 restart；立即从服务器 loopback 和外部网络检查根页、health、一个真实只读 API 和浏览器刷新。
- [ ] **Step 4: 执行生产 Playwright 关键路径，检查移动端、设置、全局观察、排行和日报历史。
- [ ] **Step 5: 回滚演练**：切回上一 release / 配置并验证，再切回新 release。演练只切软链接和 reload，不删除任何版本。
- [ ] **Step 6: 保留最近至少两个可用 release；旧系统在确认稳定前归档，不删除。

## Rollback Command Shape

```bash
sudo ln -sfn /opt/novae/releases/<previous-commit> /opt/novae/current
sudo cp /etc/nginx/backups/<timestamp>-novae.conf /etc/nginx/sites-enabled/novae.conf
sudo nginx -t && sudo systemctl reload nginx
sudo systemctl restart novae-api
```

实际路径必须以服务器检查结果为准；以上是合同形状，不允许猜测路径后直接执行。

### Task 6: 最终证据和交付提交

- [ ] 运行 `git status --short`，确认没有密钥、数据库、截图缓存、构建产物或用户无关改动。
- [ ] 展示拟提交文件列表，提交最终 QA / 部署修复。
- [ ] 记录分支、全部阶段 commit、测试数量、生产 release commit、URL、健康状态、数据源可用性和残余限制。
- [ ] 给出本地代码回滚和生产软链接回滚两种方法；不得只写 `git reset --hard`。
