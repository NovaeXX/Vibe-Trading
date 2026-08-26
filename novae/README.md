# NOVAE A股投研观察台

NOVAE 是一个与现有 Berkshire/Vibe 运行时隔离的 A股投研网页系统。MVP 聚焦市场总览、实时雷达、高倍潜力、自选股和每日日报。

## 目录

- `backend/`：FastAPI API 服务，生产端口为 `8770`。
- `frontend/`：React + TypeScript + Vite 前端。
- `backend/tests/`：接口、数据源、评分、存储与性能测试。
- `deploy/`：systemd、Nginx、生产环境和健康检查模板。

## 本地启动

后端：

```powershell
E:\AI\python\python.exe -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -e "backend[dev]"
backend\.venv\Scripts\python.exe -m uvicorn novae_api.main:app --host 127.0.0.1 --port 8770 --reload
```

前端：

```powershell
$env:Path = "E:\AI\node.js;$env:Path"
& "E:\AI\node.js\npm.cmd" --prefix frontend install
& "E:\AI\node.js\npm.cmd" --prefix frontend run dev
```

开发环境前端地址为 `http://127.0.0.1:5173/`，`/api/novae` 会代理到本地后端。

## 生产结构

- Nginx 直接提供 `frontend/dist` 的静态文件，页面刷新不会经过 Node.js。
- FastAPI 仅监听服务器本机 `127.0.0.1:8770`，公网只通过 `/api/novae/` 访问。
- SQLite 数据库存放在 `/var/lib/novae/novae.db`，代码升级不会覆盖自选股和报告历史。
- 每日日报通过内网读取 NOVAE News 的 `http://127.0.0.1:8000/api/latest`，不直接读取新闻数据库。
- `novae-daily-report.timer` 在 A 股交易日 08:30 触发一次日报；08:30-09:30 内支持重启补偿，当天已有日报或任务运行中会自动跳过。
- `novae-api.service` 使用独立的 `novae` 系统用户，并限制可写目录为 `/var/lib/novae`。
- 公网 IP 使用 Let's Encrypt `shortlived` 证书，证书有效期约 6 天；独立的 `novae-ip-cert-renew.timer` 每 12 小时检查续期。

生产模板位于 `deploy/`。首次部署时，把生产环境文件保存为 `/etc/novae/novae.env`，只允许 root 与 `novae` 用户读取；授权码规则不得写入前端代码或页面文案。

部署后的检查命令：

```bash
bash /opt/novae/deploy/check-novae-health.sh \
  http://127.0.0.1:8770/api/novae/v1/health \
  http://127.0.0.1/
```

日报定时器安装与检查：

```bash
install -m 0644 /opt/novae/deploy/novae-daily-report.service /etc/systemd/system/
install -m 0644 /opt/novae/deploy/novae-daily-report.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now novae-daily-report.timer
systemctl list-timers novae-daily-report.timer
journalctl -u novae-daily-report.service -n 50 --no-pager
```

页面进入只读取最新日报，不会自动消耗 Codex；除 08:30 定时任务外，仅用户点击“生成最新日报”时才会生成。

## A股增强量化：插件采集、影子运行与回滚

量化模块只运行模拟账本，不连接券商，也不会提交真实订单。同花顺插件负责本机可用时的股票目录、行情、竞价和 Level2 数据；问财只增强候选因子，不替代股票目录。电脑关机、睡眠或同花顺退出后，云端仍可使用已有公共备用源完成普通行情逻辑，但竞价、Level2 等插件独有因子会明确停用，绝不会合成数据冒充插件结果。

Windows 采集器需要独立虚拟环境和只保存在本机的环境文件。环境文件至少包含以下两项，云端地址必须是 HTTPS：

```dotenv
NOVAE_COLLECTOR_CLOUD_BASE_URL=https://你的-NOVAE-地址
NOVAE_COLLECTOR_CLOUD_SECRET=与云端-collector.secret-内容一致
```

安装和检查当前用户任务：

```powershell
.\deploy\windows\install-collector.ps1 `
  -CollectorRoot 'E:\path\to\novae\collector' `
  -CollectorVenvPath 'E:\path\to\novae\collector\.venv' `
  -EnvFile 'E:\secure\novae-collector.env'
Get-ScheduledTask -TaskName 'NOVAE-Tonghuasun-Collector'
Get-ScheduledTaskInfo -TaskName 'NOVAE-Tonghuasun-Collector'
```

采集任务在用户登录时启动，异常后每分钟重启。日志位于 `%LOCALAPPDATA%\NOVAECollector\logs`。Windows 睡眠时进程和网络都会暂停，同花顺连接会中断；唤醒后任务可以重启采集器，但仍需同花顺客户端保持登录。卸载只注销这一项任务，不删除日志或待上传队列：

```powershell
.\deploy\windows\uninstall-collector.ps1
```

首次启用量化前先备份数据库，再安装云端定时器：

```bash
install -d -m 0750 -o novae -g novae /var/lib/novae/backups
sqlite3 /var/lib/novae/novae.db ".backup '/var/lib/novae/backups/novae-before-quant.db'"
install -m 0644 /opt/novae/deploy/novae-quant-open.service /etc/systemd/system/
install -m 0644 /opt/novae/deploy/novae-quant-open.timer /etc/systemd/system/
install -m 0644 /opt/novae/deploy/novae-quant-close.service /etc/systemd/system/
install -m 0644 /opt/novae/deploy/novae-quant-close.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now novae-quant-open.timer novae-quant-close.timer
```

`09:29` 任务只启动开盘阶段；买入成交仍要求 `09:30-09:35` 内的新鲜证据。错过窗口的补跑只记录未成交，不使用午后价格倒填开盘成交。`15:10` 任务先完成 T+1、持有天数、退出和净值结算，再生成当日收盘候选。两个命令都会检查 `ChinaTradingCalendar`，周末和法定休市日会成功跳过。重复执行采用同一交易日幂等键，不会重复生成成交。

运行状态与数据新鲜度检查：

```bash
curl -fsS http://127.0.0.1:8770/api/novae/v1/quant/health
curl -fsS http://127.0.0.1:8770/api/novae/v1/quant
systemctl list-timers novae-quant-open.timer novae-quant-close.timer
journalctl -u novae-quant-open.service -u novae-quant-close.service -n 100 --no-pager
```

重点查看 `pluginLastBatchAt`（最近插件批次）、`wsLastEventAt`（最近 WS 事件）、`restBackfillRequired`（丢包后是否仍在补洞）和 `fallbackActive`（是否已经使用备用行情）。补洞完成前不会模拟成交；`fallbackActive=true` 时普通行情仍可运行，竞价和 Level2 因子不可用。

回滚顺序如下。它会停止新量化任务，但保留模拟账本、采集队列和日志，方便审计或再次启用：

```bash
systemctl disable --now novae-quant-close.timer novae-quant-open.timer
# 将 /etc/novae/novae.env 中 NOVAE_QUANT_RUNTIME_ENABLED 改为 false 后：
systemctl restart novae-api.service
# 按现有 release/symlink 流程切回上一个代码版本，再重启 novae-api.service。
```

Windows 端同时运行 `.\deploy\windows\uninstall-collector.ps1`。不要删除 `simulation_*`、`quant_*` 表或本机 spool；恢复代码通常不需要恢复数据库。只有确认新结构造成数据问题时，才在服务停止后使用上线前备份恢复。

正式展示收益指标前，必须至少完成 10 个 A股交易日的影子运行，并核对 T+1、涨跌停/停牌不成交、跌停退出顺延、100 股整数倍、ATR 止损止盈、30 日最长持有、三账户与数据来源证据。影子期通过不等于授权真实交易，本系统仍只支持模拟模式。

## 竞价打板运行与边界

短线页的“竞价打板”使用免费 Level-1 行情、涨停池、板块、龙虎榜和公告等公开数据。系统不会把 Level-1 数据描述为逐笔成交、精确撤单或未匹配买卖量；这些能力只有后续接入合规的券商 Level-2 后才能启用。

- 09:15-09:25 每 2 秒刷新候选，09:25-09:35 每 1 秒刷新，09:35-10:30 每 4 秒刷新，其他盘中每 20 秒刷新，闭市后每 300 秒检查一次。
- 连续失败时按 1/2/5/10 秒退避，恢复稳定后逐级回到当前交易阶段的刷新频率。
- 09:25 形成并冻结正式信号；开盘后的成交状态、风险提示和结果继续更新，但不会倒改正式信号。
- 浏览器轮询只读取 FastAPI 内存快照，不直接请求外部数据源；只有授权后的手动刷新会触发服务端立即更新。
- 胜率只统计整个 `auction-board-v1.0.0` 策略，不展示个股打板胜率。至少覆盖 10 个交易日且有 30 个执行样本后才展示正式胜率。

生产环境必须显式配置：

```bash
NOVAE_AUCTION_RUNTIME_ENABLED=true
NOVAE_AUCTION_STRATEGY_VERSION=auction-board-v1.0.0
NOVAE_AUCTION_CANDIDATE_LIMIT=80
```

首次启用或升级竞价表结构前，先备份 `/var/lib/novae/novae.db`。发布后检查：

```bash
curl -fsS http://127.0.0.1:8770/api/novae/v1/radar/auction
curl -fsS http://127.0.0.1:8770/api/novae/v1/radar/auction/performance
journalctl -u novae-api.service -n 100 --no-pager
```

IP 证书要求 Certbot 5.4 或更高版本。服务器使用 `/opt/novae/certbot-ip` 独立虚拟环境，避免影响系统 Certbot；首次签发使用 webroot `/var/www/html`，续期成功后由 Certbot deploy hook 重载 Nginx。
