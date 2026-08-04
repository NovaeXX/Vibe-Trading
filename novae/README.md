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

## 竞价打板运行与边界

短线页的“竞价打板”使用免费 Level-1 行情、涨停池、板块、龙虎榜和公告等公开数据。系统不会把 Level-1 数据描述为逐笔成交、精确撤单或未匹配买卖量；这些能力只有后续接入合规的券商 Level-2 后才能启用。

- 闭市后根据上一交易日证据生成下一交易日观察池；09:15-09:25 叠加实时行情形成竞价预览；09:25 冻结正式信号；09:30 后只更新执行状态，不倒改正式信号。
- 09:15-09:25 每 2 秒刷新候选，09:25-09:35 每 1 秒刷新，09:35-10:30 每 4 秒刷新，其他盘中每 20 秒刷新，闭市后每 300 秒检查一次。
- 连续失败时按 1/2/5/10 秒退避，恢复稳定后逐级回到当前交易阶段的刷新频率。
- 浏览器轮询只读取 FastAPI 内存快照，不直接请求外部数据源；只有授权后的手动刷新会触发服务端立即更新。
- `GET /api/novae/v1/radar/auction` 返回当前阶段快照。上游异常时保留最后有效数据和原 `updated_at`；跨阶段旧快照通过 `data.stale_from_phase` 与 `data.warnings` 明示来源，且 `degraded=true`。
- `GET /api/novae/v1/radar/auction/observations/{code}` 返回个股最近的竞价观察证据；`GET /api/novae/v1/radar/auction/performance` 返回策略级样本进度与胜率。
- 胜率只统计整个 `auction-board-v1.1.0` 策略，不展示个股打板胜率。至少覆盖 10 个交易日且有 30 个执行样本后才展示正式胜率。

生产环境必须显式配置：

```bash
NOVAE_AUCTION_RUNTIME_ENABLED=true
NOVAE_AUCTION_STRATEGY_VERSION=auction-board-v1.1.0
NOVAE_AUCTION_CANDIDATE_LIMIT=80
```

首次启用或升级竞价表结构前，先备份 `/var/lib/novae/novae.db`。发布后检查：

```bash
curl -fsS http://127.0.0.1:8770/api/novae/v1/radar/auction
curl -fsS http://127.0.0.1:8770/api/novae/v1/radar/auction/performance
journalctl -u novae-api.service -n 100 --no-pager
```

IP 证书要求 Certbot 5.4 或更高版本。服务器使用 `/opt/novae/certbot-ip` 独立虚拟环境，避免影响系统 Certbot；首次签发使用 webroot `/var/www/html`，续期成功后由 Certbot deploy hook 重载 Nginx。
