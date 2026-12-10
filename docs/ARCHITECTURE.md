# 架构与目录

```mermaid
flowchart LR
  B[浏览器 / ASR Studio] -->|/api/| N[nginx]
  B -->|/assisted/| N
  B -->|/links/| N
  N -->|/api| M[asr-backend<br/>vLLM + Qwen3-ASR]
  N -->|/assisted| S[asr-splitter<br/>ffmpeg 分段]
  N -->|/links| D[asr-downloader<br/>yt-dlp]
  S --> M
  D --> S
```

| 服务 | 作用 | 来源 |
| --- | --- | --- |
| `asr-studio` | 前端页面 + nginx 反向代理 | 本仓库构建 |
| `asr-backend` | 加载 Qwen3-ASR-0.6B 并提供 OpenAI 兼容接口 | 上游 GHCR 镜像（本项目只引用地址） |
| `asr-splitter` | 接收长音频，按 60 秒切片后转发给后端 | 本仓库构建 |
| `asr-downloader` | 接收网页链接，yt-dlp 下载音频后交给分段服务 | 本仓库构建 |

## 数据流

1. 链接转写：页面 `POST /links/v1/links` → 下载器解析页面、下载音频 → 调用
   `asr-splitter` → 逐段请求 `asr-backend` → 结果回传页面。
2. 本地上传：页面 `POST /assisted/v1/audio/transcriptions` → 分段服务 → 后端。
3. 短视频或已有音频也可以直接走 `/api/v1/audio/transcriptions` 调用模型。

## 目录

```
asr-studio/            前端源码（含 nginx.conf、测试）
services/backend/      模型服务启动脚本
services/splitter/     ffmpeg 分段服务
services/downloader/   yt-dlp 链接下载服务
docker/                三个自建镜像的 Dockerfile
scripts/               启动/停止脚本
docs/                  架构、暴露方式、FAQ
compose.yaml           编排文件
.env.example           全部可配置项
```

## 存储

| 路径 | 内容 | 清理方式 |
| --- | --- | --- |
| `.cache/huggingface` | 模型权重 | 手动删除后重新下载 |
| `data/downloads` | 文稿与临时音频 | 按 `DOWNLOADER_RESULT_TTL_SECONDS` 自动清理，或 `docker compose down -v` |
| `splitter-tmp` 卷 | 切片临时文件 | 随任务结束清理，`down -v` 可整体删除 |

## 端口

默认全部绑定 `127.0.0.1`：8081 网页、8000 模型 API、8080 分段服务、8090 下载服务。
只有 8081 是给普通用户用的，其余端口用于调试，可按需删除映射。
