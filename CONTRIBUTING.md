# 贡献指南

## 开发环境

- Node.js 22（前端）
- Python 3.12（分段与下载服务）
- Docker Desktop（可选，用于整栈验证）

```bash
cd asr-studio && npm ci
npm run typecheck && npm run test && npm run build

cd services/downloader && pip install -r requirements-dev.txt && pytest
```

## 提交前检查

1. `npm run typecheck`、`npm run test` 通过
2. Python 测试通过
3. `docker compose --env-file .env.example config -q` 无错误
4. 不提交 `.env`、Cookie、日志、模型缓存或个人网络地址

## 站点解析失效

先升级 yt-dlp 复现；仍然失败时，在 issue 中提供：站点、链接形态（可打码）、
yt-dlp 版本、错误信息。不要附带登录 Cookie。

## 代码风格

保持现有 TypeScript/React 与 Python 风格；新增配置一律通过环境变量暴露，
并在 `.env.example` 与 README 中说明。
