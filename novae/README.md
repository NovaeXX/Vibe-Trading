# NOVAE A股投研观察台

NOVAE 是一个与现有 Berkshire/Vibe 运行时隔离的 A股投研网页系统。MVP 聚焦市场总览、实时雷达、高倍潜力、自选股和每日日报。

## 目录

- `backend/`：FastAPI API 服务，生产端口为 `8770`。
- `frontend/`：React + TypeScript + Vite 前端。
- `tests/`：后续端到端与性能测试。
- `deploy/`：后续 systemd、Nginx 和部署脚本。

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
