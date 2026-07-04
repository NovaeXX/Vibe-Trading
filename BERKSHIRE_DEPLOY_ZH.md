# AI Berkshire 云服务器部署说明

本文档针对当前改造后的 AI Berkshire 版本，目标是把系统部署成多人可访问的中文网页系统/API 服务。

## 1. 这套系统是什么

当前项目基于 Vibe-Trading，已经新增 AI Berkshire 工作台：

- 网页主入口：`/berkshire`
- 8 个中文研究入口：
  - `/investment-research`
  - `/investment-team`
  - `/earnings-review`
  - `/industry-research`
  - `/industry-funnel`
  - `/portfolio-review`
  - `/thesis-tracker`
  - `/news-pulse`
- 后端接口：
  - `GET /berkshire/features`
  - `POST /berkshire/runs`

部署后的用户路径是：

1. 用户打开你的站点。
2. 用户在 `Settings` 中填写服务器访问密钥，也就是 `API_AUTH_KEY`。
3. 用户进入 `AI Berkshire` 页面。
4. 用户填写自己的模型 API Key 和研究参数。
5. 系统用用户自己的模型 API Key 生成报告。

也可以给小范围用户使用授权访问码：用户在模型 API Key 输入框填写 `mfm` + 当前北京时间日期，例如 `mfm20260704`。后端识别正确后，会使用服务器配置的模型 API Key 生成报告。

## 2. 两种 Key 的区别

这里有两个不同的密钥，不能混用。

| 密钥 | 在哪里配置 | 作用 | 谁来提供 |
| --- | --- | --- | --- |
| `API_AUTH_KEY` | 服务器 `agent/.env` 和用户浏览器 `Settings` | 保护你的系统接口，防止陌生人直接调用服务 | 你提供 |
| 用户模型 API Key | 用户浏览器的 AI Berkshire 页面 | 调用模型生成报告，费用走用户自己的模型账号 | 用户自己提供 |
| 授权访问码 | 用户浏览器的 AI Berkshire 页面 | 临时授权用户使用服务器模型 Key 生成报告 | 你提供 |

简单理解：

- `API_AUTH_KEY` 是进系统的门禁。
- 用户模型 API Key 是生成报告时调用模型的钱包。
- 授权访问码是你临时借给用户使用服务器模型额度的口令。

不设置 `API_AUTH_KEY` 的后果：

- 远程用户会被后端拒绝访问敏感接口。
- 如果你强行把后端裸露到公网，会增加被滥用的风险。

不用 HTTPS 的后果：

- 用户填写的模型 API Key 会通过 HTTP 明文传输。
- 用户填写的授权访问码也会通过 HTTP 明文传输。
- 多人访问场景不建议使用 `http://36.151.146.124/` 直接收集用户模型 Key。

## 3. 推荐部署结构

推荐结构：

```text
用户浏览器
  -> HTTPS / HTTP 80
  -> Nginx
  -> 127.0.0.1:8899
  -> Docker 容器里的 AI Berkshire 服务
```

为什么这样做：

- Nginx 负责对外访问、域名、HTTPS。
- Docker 容器只监听服务器本机 `127.0.0.1:8899`。
- 后端不直接暴露到公网，风险更低。

当前 `docker-compose.yml` 默认就是：

```yaml
ports:
  - "127.0.0.1:8899:8899"
```

这表示只有服务器本机可以访问容器端口，外部用户需要通过 Nginx 进入。

## 4. 云服务器准备

服务器需要：

- Linux 云服务器，推荐 Ubuntu 22.04 或 24.04。
- Docker 和 Docker Compose。
- Nginx。
- 能访问模型服务商 API，例如 OpenAI-compatible、DeepSeek、通义千问兼容接口、OpenRouter 等。

安装 Docker 和 Nginx 的方式取决于你的服务器系统。Ubuntu 示例：

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-plugin nginx
sudo systemctl enable --now docker nginx
```

## 5. 上传或拉取代码

进入你希望部署的位置，例如：

```bash
mkdir -p /opt/ai-berkshire
cd /opt/ai-berkshire
```

如果服务器能访问 GitHub，可以直接拉代码：

```bash
git clone <你的仓库地址> .
git switch feature/berkshire-web-entry
```

如果服务器不能访问 GitHub，可以从本机打包上传当前项目目录。

## 6. 配置服务器环境变量

复制生产环境示例：

```bash
cp deploy/agent.env.production.example agent/.env
```

然后编辑：

```bash
nano agent/.env
```

必须修改：

```env
API_AUTH_KEY=请换成一个很长的随机字符串
CORS_ORIGINS=http://36.151.146.124
BERKSHIRE_OWNER_PASSCODE_PREFIX=mfm
BERKSHIRE_OWNER_PASSCODE_TIMEZONE=Asia/Shanghai
```

如果后续上 HTTPS 和域名，例如 `https://example.com`，应改成：

```env
CORS_ORIGINS=https://example.com
```

`API_AUTH_KEY` 建议用 32 位以上随机字符串。它不是模型 Key，而是服务器访问门禁。

可以用下面命令生成：

```bash
openssl rand -hex 32
```

授权访问码规则默认是：

```text
mfm + 当前北京时间日期
```

例如 2026 年 7 月 4 日，对应：

```text
mfm20260704
```

这个访问码会消耗服务器自己的模型 Key 额度。它适合你给可信用户临时使用，不适合作为公开平台的长期权限系统。

## 7. 启动服务

构建并启动：

```bash
docker compose up --build -d
```

查看状态：

```bash
docker compose ps
```

查看日志：

```bash
docker compose logs -f vibe-trading
```

本机健康检查：

```bash
curl http://127.0.0.1:8899/health
```

如果健康检查失败，先看容器日志。

## 8. 配置 Nginx

复制示例配置：

```bash
sudo cp deploy/nginx-berkshire.conf.example /etc/nginx/sites-available/ai-berkshire
sudo ln -sf /etc/nginx/sites-available/ai-berkshire /etc/nginx/sites-enabled/ai-berkshire
```

如果你的服务器有默认站点，建议先禁用：

```bash
sudo rm -f /etc/nginx/sites-enabled/default
```

检查并重载：

```bash
sudo nginx -t
sudo systemctl reload nginx
```

访问：

```text
http://36.151.146.124/
```

如果已经有正式域名并准备上 HTTPS，可以参考：

```bash
sudo cp deploy/nginx-berkshire-https.conf.example /etc/nginx/sites-available/ai-berkshire
sudo nano /etc/nginx/sites-available/ai-berkshire
```

把 `your-domain.com` 替换成你的真实域名，再配置证书。

## 9. 首次使用

1. 打开 `http://36.151.146.124/settings`。
2. 在服务器 API 访问区域填写 `API_AUTH_KEY`。
3. 打开 `http://36.151.146.124/berkshire`。
4. 填写用户自己的模型服务商、模型名、基础 URL 和 API Key。
5. 如果用户没有自己的模型 API Key，也可以填写当天授权访问码，例如 `mfm20260704`。
6. 选择一个研究入口，填写参数，生成中文报告。

## 10. HTTPS 建议

多人使用时，强烈建议配置 HTTPS。

原因很直接：

- 用户会输入自己的模型 API Key。
- 你也可能让用户输入授权访问码来消耗服务器模型额度。
- HTTP 传输不是加密的。
- HTTPS 可以避免密钥在网络中明文传输。

如果暂时只有 IP，没有域名，可以先内部测试；正式给多人使用前，建议绑定域名并申请证书。

常见方式：

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d your-domain.com
```

然后把 `agent/.env` 里的 `CORS_ORIGINS` 改成 HTTPS 域名：

```env
CORS_ORIGINS=https://your-domain.com
```

并重启容器：

```bash
docker compose up -d
```

## 11. 更新代码

如果后续有新提交：

```bash
git pull
docker compose up --build -d
```

数据会保留在 Docker volume 中，不会因为重建镜像自动清空。

## 12. 回滚

只回到主分支：

```bash
git switch main
docker compose up --build -d
```

只撤销 AI Berkshire 功能提交：

```bash
git revert 126cc3b
docker compose up --build -d
```

连设计文档也撤销：

```bash
git revert 37f36a1
docker compose up --build -d
```

## 13. 常见问题

### 打开页面后接口 403

这通常表示浏览器没有配置服务器访问密钥。

处理方法：

1. 确认服务器 `agent/.env` 里配置了 `API_AUTH_KEY`。
2. 打开 `/settings`。
3. 填入同一个 `API_AUTH_KEY`。

### 生成报告时报模型 API Key 错误

这通常表示用户填写的模型 Key、模型名或基础 URL 不匹配。

处理方法：

1. 检查 provider 是否正确。
2. 检查 base URL 是否是 OpenAI-compatible 地址。
3. 检查模型名是否是服务商支持的真实模型名。

### 页面可以打开，但报告一直失败

先看容器日志：

```bash
docker compose logs -f vibe-trading
```

常见原因：

- 模型 API Key 错误。
- 服务器访问不了模型服务商。
- 模型不支持工具调用或长上下文。
- 数据源临时不可用。

### 是否可以让别人用我的 API Key

可以，但不推荐。

更合理的方式是：

- 你提供 `API_AUTH_KEY` 作为系统门禁。
- 普通用户在 AI Berkshire 页面填写自己的模型 API Key。
- 可信用户可以填写当天授权访问码，临时使用服务器模型额度。
- 长期公开使用时，应升级为账号、邀请码、额度限制和审计日志。
