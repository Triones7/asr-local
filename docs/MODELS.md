# 模型与镜像选择

本项目的工作流是固定的：**音频/链接 → 下载 → 60 秒切片 → OpenAI 兼容转写接口 → 文稿**。
后端只要能提供 `POST /v1/audio/transcriptions`（multipart，字段含 `file`、`model`、
`language`、`prompt`、`response_format`），就可以替换。

## 一、本地模型镜像

| 模型 | 镜像 | 接口形态 | 建议配置 | 备注 |
| --- | --- | --- | --- | --- |
| Qwen3-ASR-0.6B | [ghcr.io/hsiang-han/qwen3-asr-api](https://github.com/hsiang-han/qwen3-asr-api) | OpenAI 兼容（本项目 `backend-start.sh`） | RTX 3060/4060 Ti 8GB；`GPU_MEMORY_UTILIZATION=0.40` | 默认方案，本项目已按此验证 |
| Qwen3-ASR-1.7B | 同镜像，`ASR_MODEL_ID=Qwen/Qwen3-ASR-1.7B` | 同上 | 12GB 显存起，建议 16GB；`GPU_MEMORY_UTILIZATION=0.70` | 8GB 卡通常无法容纳权重 |
| Whisper large-v3 | [onerahmet/openai-whisper-asr-webservice](https://hub.docker.com/r/onerahmet/openai-whisper-asr-webservice) | 自有 `/asr` 接口 + Web UI | 8GB 显存；`ASR_MODEL=large-v3` | 不直接兼容，需要适配层或单独使用其页面 |
| Whisper large-v3-turbo | 同上 | 同上 | 6–8GB 显存 | 更快，短文本精度略有下降 |
| Speaches（faster-whisper） | [ghcr.io/speaches-ai/speaches](https://github.com/speaches-ai/speaches) | OpenAI 兼容 | 6–8GB 显存或纯 CPU | 支持自动下载 Hugging Face 模型 |
| whisper.cpp server | [ghcr.io/ggerganov/whisper.cpp](https://github.com/ggerganov/whisper.cpp) | OpenAI 兼容（`--host` 启动 server） | 纯 CPU 可用；GPU 可选 | 适合无 NVIDIA 显卡的机器 |

### 显存与速度的取舍

- 0.6B 级别模型（Qwen3-ASR-0.6B、distil-whisper 等）：8GB 显存绰绰有余，速度快。
- 1.7B / large-v3 级别：权重 3–3.5GB，加 KV Cache 与运行时，建议 12GB 以上。
- 纯 CPU 也能跑 Whisper tiny/base/small，但 1 小时音频可能需要十几分钟以上。
- 分段长度（`ASR_CHUNK_SECONDS`）越大越省边界开销，但显存峰值越高；8GB 建议 60 秒。

## 二、切换到其他 OpenAI 兼容后端

以 Speaches 为例（示例配置，具体参数以其上游文档为准）：

1. 在 `compose.yaml` 中把 `asr-backend` 服务的镜像、入口和环境换成该后端的说明；
2. 确认容器内部端口是 8000（或按镜像调整映射），且提供 `/v1/audio/transcriptions`；
3. 修改 `.env` 中的 `ASR_MODEL_ID` 为对方要求的模型名；
4. 如果你不使用自带的分段服务，把 `services/downloader` 的 `ASSISTED_ASR_URL` 指向新后端，
   或者继续让 `asr-splitter` 作为统一入口（`UPSTREAM_URL` 指向新后端）。

示例（仅示意结构，镜像名以对方发布页为准）：

```yaml
services:
  asr-backend:
    image: ghcr.io/speaches-ai/speaches:latest-cuda
    ports:
      - "127.0.0.1:8000:8000"
    environment:
      WHISPER__MODEL: Systran/faster-whisper-large-v3
    gpus: all
```

如果镜像不是 OpenAI 兼容接口（例如 Whisper ASR Webservice 的 `/asr`），有两种办法：

- 在 `asr-splitter` 与后端之间加一个几十行的适配器，把 multipart 请求转换成对方格式；
- 或者直接把 ASR Studio 的“主流模型 → 自定义 OpenAI Compatible”指向一个兼容包装。

## 三、只在网页端切换到订阅 API

不需要改任何容器：打开网页 → 设置 → API，选择对应服务商，填入密钥即可。
具体步骤与各服务商文档链接见 [SUBSCRIPTIONS.md](SUBSCRIPTIONS.md)。

## 四、如何选择

| 你的情况 | 建议 |
| --- | --- |
| 有 8GB NVIDIA 显卡，想全本地 | Qwen3-ASR-0.6B（默认） |
| 有 12–16GB 显卡，追求中文准确率 | Qwen3-ASR-1.7B |
| 没有显卡，只有 16GB 内存 | whisper.cpp 的 base/small 模型，或订阅 API |
| 需要临时使用、电脑配置低 | DashScope / Groq / OpenAI 等订阅服务 |
| 需要批量处理长会议、追求成本可控 | 本地 Qwen3-ASR + 60 秒切片 |

切换模型后请做一次基准测试：用同一段 1–2 分钟音频分别跑一遍，记录耗时与准确率，
再决定是否长期使用。
