# 常见问题

### 8GB 显存应该怎么设置？

`ASR_GPU_MEMORY_UTILIZATION=0.40`，`ASR_MAX_MODEL_LEN=4096`，`ASR_CHUNK_SECONDS=60`。
0.6B 模型 BF16 权重约 1.6GB，加上 KV Cache 与运行时通常占 2–3GB，留出桌面与浏览器的余量。
如果仍然 OOM，先降到 0.32–0.35，再缩短分段。

### 首次启动很慢 / 卡在下载模型

首次启动需要按所选模型下载权重（Qwen3-ASR-0.6B 约 1.2GB，Whisper large-v3 约
3GB）。国内网络可以在宿主机配好代理后，用
`HF_ENDPOINT=https://hf-mirror.com` 之类的镜像（自行确认可信度），或手动把模型放进
`.cache/huggingface` 后设置 `HF_HUB_OFFLINE=1`。下载完成后重启会快很多。

### `docker run --gpus all` 失败，但 WSL 里能看到显卡

按顺序排查：NVIDIA 驱动 → `wsl --status` → Docker Desktop 使用 WSL2 引擎 →
`wsl -d docker-desktop nvidia-smi` → 容器内 `nvidia-smi`。Docker Desktop 需要重启
才能识别新装的驱动。

### 长音频报 OOM

30 分钟以内通常没问题；2 小时以上的音频如果不分段会撑爆 KV Cache。本项目默认按
60 秒切片，避免这个问题。切片会让时间轴在段落边界略有偏差，属于已知取舍。

### 时间戳（forced aligner）为什么默认关闭？

时间戳需要额外加载对齐模型，增加显存占用和启动时间。8GB 显卡上建议先关闭；
需要精确逐字时间轴时再单独评估。

### 上传大文件失败

检查 `ASR_MAX_UPLOAD_BYTES` 与 nginx 的 `client_max_body_size`（默认 2g），
以及是否经过 Cloudflare（免费套餐约 100MB 限制）。浏览器端也会先做体积检查。

### 链接下载提示需要 Cookie

本项目不内置任何 Cookie。公开视频通常可以直接解析；需要登录的内容请自行判断是否有权
访问，项目不提供登录态注入功能。

### 端口被占用

改 `.env` 里的 `STUDIO_PORT` / `API_PORT` / `SPLITTER_PORT` / `DOWNLOADER_PORT`。

### 为什么镜像里没有模型？

模型权重受各自许可证约束，且体积大、更新频繁。首次启动时由模型服务自行下载，
缓存在 `MODEL_CACHE_DIR`。

### 支持哪些链接？

yt-dlp 支持的公开视频页面，例如小红书、B 站、YouTube 等。站点解析会随平台改版失效，
遇到问题请先升级 `yt-dlp` 版本再反馈。
