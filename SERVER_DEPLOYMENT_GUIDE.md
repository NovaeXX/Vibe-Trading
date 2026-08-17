# 36.151.146.124 项目部署交接手册

> 用途：供其他 Codex 会话或新项目直接读取并部署。禁止把真实密钥、Token、Cookie 写入仓库。

## 1. 当前目标

- 现阶段不办理备案，不改变现有 NOVAE 入口。
- 当前 NOVAE：`https://36.151.146.124/`
- 新项目临时验收入口：`http://36.151.146.124:8080/`
- 正式备案后：新项目使用 `novae.org.cn`，当前 NOVAE 使用 `research.novae.org.cn`。
- `www.novae.org.cn` 建议 301 跳转到 `novae.org.cn`。

IP 加端口仅用于技术验收。它不等同于完成中国大陆互联网信息服务备案；公开运营前应按工信部规则完成备案，并核对云厂商接入要求。

## 2. SSH 与服务器清单

```text
SSH alias: miyao7
Host: 36.151.146.124
User: root
Port: 22
IdentityFile: E:/AI/项目/miyao7.pem
OS: Ubuntu 24.04 LTS x86_64
Timezone: Asia/Shanghai
```

```powershell
ssh -i "E:\AI\项目\miyao7.pem" root@36.151.146.124
```

已占用入口和端口：

| 服务 | 入口/监听 | 关键路径 |
|---|---|---|
| NOVAE 前端 | 80/443，IP HTTPS | `/opt/novae/frontend` |
| NOVAE API | `127.0.0.1:8770` | `/opt/novae/backend` |
| NOVAE 数据 | 本机文件 | `/var/lib/novae` |
| NOVAE 环境变量 | systemd 读取 | `/etc/novae/novae.env` |
| news-web | `8000/8001` | `/opt/news-web/dist` |
| 本机代理 | `127.0.0.1:9090` 等 | 不得让 localhost 请求经过代理 |

新项目推荐使用：后端 `127.0.0.1:8780`，临时 Nginx 入口 `8080`。部署前必须再次执行 `ss -lntp`，不要只依赖本表。

## 3. 服务器目录约定

将 `<slug>` 替换为全小写短项目名。

```text
/opt/<slug>/releases/<YYYYMMDD-HHMMSS>/backend/.venv
/opt/<slug>/releases/<YYYYMMDD-HHMMSS>/frontend/dist
/opt/<slug>/backend -> 当前后端 release（包含本 release 的 .venv）
/opt/<slug>/frontend -> 当前前端 dist
/var/lib/<slug>
/etc/<slug>/<slug>.env
/var/log/<slug>
```

发布使用不可变 release + 原子软链接。不要直接覆盖当前目录，这样才能秒级回滚。

## 4. 新项目临时部署（不影响 NOVAE）

### 4.1 部署前检查

```bash
ss -lntp
df -h
systemctl --failed
nginx -t
```

前端在本机完成生产构建，再上传 `dist`；后端上传源码和锁文件。不要把 `.env`、数据库、用户上传内容打进发布包。

### 4.2 初始化目录

```bash
adduser --system --group --no-create-home <slug>
install -d -m 755 /opt/<slug>/releases
install -d -o <slug> -g <slug> -m 750 /var/lib/<slug> /var/log/<slug>
install -d -o root -g root -m 700 /var/backups/<slug>
install -d -o root -g <slug> -m 750 /etc/<slug>
```

环境变量以 `deploy/server-templates/app.env.example` 为清单，在服务器创建 `/etc/<slug>/<slug>.env`。文件由 root 管理，专用运行用户只读：

```bash
chown root:<slug> /etc/<slug>/<slug>.env
chmod 640 /etc/<slug>/<slug>.env
```

每个 release 在上传后独立创建虚拟环境，禁止复用跨 release 的 `/opt/<slug>/venv`：

```bash
python3 -m venv /opt/<slug>/releases/<release>/backend/.venv
/opt/<slug>/releases/<release>/backend/.venv/bin/pip install --no-cache-dir /opt/<slug>/releases/<release>/backend
```

### 4.3 安装服务

1. 复制 `deploy/server-templates/app-api.service.template` 到 `/etc/systemd/system/<slug>-api.service` 并替换占位符。
2. 安装 Basic Auth 工具、创建独立验收账号，并生成仅用于短期验收的自签名证书。口令和私钥只保存在服务器：

```bash
apt-get update && apt-get install -y apache2-utils openssl
htpasswd -c /etc/<slug>/.htpasswd <review-user>
chown root:www-data /etc/<slug>/.htpasswd
chmod 640 /etc/<slug>/.htpasswd
openssl req -x509 -nodes -newkey rsa:3072 -sha256 -days 30 \
  -keyout /etc/<slug>/preview-tls.key \
  -out /etc/<slug>/preview-tls.crt \
  -subj "/CN=36.151.146.124" \
  -addext "subjectAltName=IP:36.151.146.124"
chown root:root /etc/<slug>/preview-tls.key /etc/<slug>/preview-tls.crt
chmod 600 /etc/<slug>/preview-tls.key
chmod 644 /etc/<slug>/preview-tls.crt
openssl x509 -in /etc/<slug>/preview-tls.crt -noout -sha256 -fingerprint
```

3. 复制 `deploy/server-templates/app-preview-ip.conf.template` 到 `/etc/nginx/sites-available/<slug>-preview`，替换占位符并创建到 `/etc/nginx/sites-enabled/` 的软链接。`8080` 只做 HTTPS 重定向；`8443` 才启用 TLS 与 Basic Auth，不得把认证移回明文 HTTP。
4. 验证后启动：

```bash
systemctl daemon-reload
systemctl enable --now <slug>-api.service
nginx -t
systemctl reload nginx
curl -fsS http://127.0.0.1:8780/health
test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/)" = 308
test "$(curl --cacert /etc/<slug>/preview-tls.crt -s -o /dev/null -w '%{http_code}' https://36.151.146.124:8443/)" = 401
```

云服务器安全组在外网验收期间开放 TCP 8443；需要支持旧地址自动跳转时才同时开放 8080。访问 `https://36.151.146.124:8443/`，先核对浏览器展示的 SHA-256 指纹与服务器命令输出一致，再输入 Basic Auth 账号。来源 IP 固定时应叠加白名单；验收结束立即关闭 8080/8443，并删除验收账号与短期证书。

## 5. 正式域名切换（备案后执行）

目标路由：

```text
novae.org.cn             -> 新项目
www.novae.org.cn         -> 301 到 novae.org.cn
research.novae.org.cn    -> 当前 NOVAE
```

切换顺序：

1. 先备份 `/etc/nginx/sites-enabled` 与当前软链接目标。
2. 新增 `research.novae.org.cn` 配置并验证 NOVAE。
3. 将 `novae.org.cn` 从现有 news-web 配置中移除，改由新项目接管。
4. DNS 先使用较低 TTL；确认源站可达后再开启 Cloudflare 代理。
5. 分域名签发证书，不复用当前 IP 证书；`novae.org.cn` 证书必须同时包含 `www.novae.org.cn`。
6. 完成 `nginx -t`、API 健康检查、PC/移动端主流程检查后再切换流量。

模板见 `deploy/server-templates/app-domain.conf.template`。

## 6. 发布与回滚

发布前必须先创建 SQLite 一致性快照并验证。`DB` 必须与服务环境变量中的实际数据库路径一致；下面以 `/var/lib/<slug>/novae.db` 为例：

以下命令必须由 root 执行；/var/backups/<slug> 归 root 且权限为 0700，不得授予应用用户写权限，也不得加入 systemd 的 ReadWritePaths。

```bash
set -eu
DB=/var/lib/<slug>/novae.db
SNAPSHOT=/var/backups/<slug>/novae-$(date +%Y%m%d-%H%M%S)-pre-v15.db
test -f "$DB"
test "$(sqlite3 "$DB" "SELECT CAST(value AS INTEGER) FROM schema_meta WHERE key='schema_version';")" -lt 15
install -d -o root -g root -m 700 /var/backups/<slug>
sqlite3 "$DB" "PRAGMA busy_timeout=5000; PRAGMA wal_checkpoint(FULL);"
sqlite3 "$DB" ".timeout 5000" ".backup '$SNAPSHOT'"
test "$(sqlite3 "$SNAPSHOT" 'PRAGMA integrity_check;')" = ok
chown root:root "$SNAPSHOT"
chmod 600 "$SNAPSHOT"
printf '%s\n' "$SNAPSHOT"
```

只有快照路径已记录且一致性检查返回 `ok` 后才能发布：

```bash
python3 -m venv /opt/<slug>/releases/<release>/backend/.venv
/opt/<slug>/releases/<release>/backend/.venv/bin/pip install --no-cache-dir /opt/<slug>/releases/<release>/backend
ln -sfn /opt/<slug>/releases/<release>/backend /opt/<slug>/backend
ln -sfn /opt/<slug>/releases/<release>/frontend/dist /opt/<slug>/frontend
systemctl restart <slug>-api.service
nginx -t && systemctl reload nginx
```

v15 会增加持仓估值列并把 `schema_version` 提升到 15。迁移完成后，旧代码会拒绝打开较新的数据库，因此不得只把后端软链接切回不支持 v15 的旧 release。优先回滚到明确兼容 schema v15 的 release：

```bash
ln -sfn /opt/<slug>/releases/<compatible-v15>/backend /opt/<slug>/backend
ln -sfn /opt/<slug>/releases/<compatible-v15>/frontend/dist /opt/<slug>/frontend
systemctl restart <slug>-api.service
```

若必须回滚到不支持 v15 的旧 release，必须同时恢复与该 release 匹配的迁移前快照。先停止服务，把当前数据库及 WAL/SHM 移入隔离目录，再安装已验证的快照；不要覆盖或删除当前数据库：

```bash
set -eu
DB=/var/lib/<slug>/novae.db
SNAPSHOT=/var/backups/<slug>/<recorded-pre-v15-snapshot>.db
QUARANTINE=/var/backups/<slug>/rollback-$(date +%Y%m%d-%H%M%S)
test -f "$SNAPSHOT"
test "$(sqlite3 "$SNAPSHOT" 'PRAGMA integrity_check;')" = ok
test "$(sqlite3 "$SNAPSHOT" "SELECT CAST(value AS INTEGER) FROM schema_meta WHERE key='schema_version';")" -lt 15
systemctl stop <slug>-api.service
install -d -o root -g root -m 700 "$QUARANTINE"
for FILE in "$DB" "$DB-wal" "$DB-shm"; do
  test ! -e "$FILE" || mv -- "$FILE" "$QUARANTINE"/
done
install -o <slug> -g <slug> -m 600 "$SNAPSHOT" "$DB"
test "$(sqlite3 "$DB" 'PRAGMA integrity_check;')" = ok
ln -sfn /opt/<slug>/releases/<previous>/backend /opt/<slug>/backend
ln -sfn /opt/<slug>/releases/<previous>/frontend/dist /opt/<slug>/frontend
systemctl start <slug>-api.service
```

数据库迁移必须向前兼容。不允许用 `git reset --hard`、直接覆盖数据库，或在未恢复匹配快照时启动旧代码。

## 7. 验收清单

- `systemctl is-active <slug>-api.service` 返回 `active`。
- `curl http://127.0.0.1:8780/health` 成功。
- `nginx -t` 成功，Nginx error log 无新增 5xx。
- 临时入口只指向新项目，`https://36.151.146.124/` 仍为 NOVAE。
- 刷新 SPA 子路由不返回 404。
- API、WebSocket、上传大小和超时符合项目需求。
- PC 与移动端至少完成登录/设置、核心查询、写操作和错误态验证。
- 回滚命令已记录，上一个 release 未删除。

## 8. 已知安全事项

- 当前服务器 UFW 未启用，必须依赖云安全组并限制新增端口。
- 已发现旧 news-web systemd drop-in 曾直接保存第三方凭据。不得复制该做法；应迁移到 `root:<slug>`、权限 `640` 的环境文件并轮换旧凭据。
- `8000/8001/7890` 等端口存在宽监听历史配置，新项目不得继续扩大公网暴露面。
- `localhost`、`127.0.0.1`、`::1` 必须加入 `NO_PROXY`，避免内部健康检查走代理。

## 9. 新会话提示词

```text
请先读取 E:\AI\项目\berkshire\SERVER_DEPLOYMENT_GUIDE.md 和 deploy/server-templates/ 下的模板。
目标服务器是 36.151.146.124，SSH 密钥 E:\AI\项目\miyao7.pem。当前不备案，不修改 https://36.151.146.124/ 的 NOVAE；新项目先部署到 http://36.151.146.124:8080/，后端优先用 127.0.0.1:8780。部署前核查端口、git 状态和现有 Nginx/systemd，使用 release + 原子软链接，并准备回滚。不要读取或输出任何现有密钥值。
```

## 10. 官方参考

- 工信部《非经营性互联网信息服务备案管理办法》：<https://www.miit.gov.cn/gyhxxhb/jgsj/cyzcyfgs/bmgz/xxtxl/art/2024/art_84a0cfa0ebd049bbbe751dca9a008e56.html>
- 工信部备案办事指南：<https://www.miit.gov.cn/jgsj/xgj/bszn/art/2008/art_0740df6dde6e4d1fb6626066f4787c33.html>
