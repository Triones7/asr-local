# ASR Local

在 Windows（WSL2 + Docker）或任意 Docker 主机上搭建一套可替换后端的语音识别工作台：
上传音频、或者直接粘贴视频链接，自动下载音频、切片、识别，得到可编辑的文字稿。
后端既可以是本地模型容器（Qwen3-ASR、Whisper、faster-whisper 等），也可以是
云端订阅 API（DashScope、豆包、Gemini、OpenAI 等），由你按机器配置和预算选择。

本项目是 [ASR Studio](https://github.com/yeahhe365/ASR-Studio)（MIT）的本地化衍生版本，
额外提供：

- 可替换的 ASR 后端：默认 Qwen3-ASR-0.6B（8GB 显存可用），也可换成 Whisper 等
- 长音频自动分段（默认 60 秒一段），避免长音频 OOM
- 独立的链接下载服务：把视频页地址变成文字稿，支持 yt-dlp 能解析的站点
- 中文优先的网页界面，支持 TXT / Markdown / JSON / SRT / VTT 导出

> 本项目不附带模型权重，也不分发 ASR 服务镜像。所有镜像、模型都需要你在安装时
> 自行拉取或构建。请先阅读文末的[合规使用](#合规使用)说明。

## 它能做什么

1. 打开网页，上传本地音频/视频，得到带时间轴的文字。
2. 粘贴小红书、B 站或其他 yt-dlp 支持的视频页链接，页面显示下载与识别进度，完成后可直接编辑、导出。
3. 长音频（数小时）由后台自动切成 60 秒片段顺序识别，失败片段会报告具体位置。
4. 所有识别在本机 GPU 上完成，音频与文稿不上传到第三方服务器。

## 选择识别模型

默认编排使用 Qwen3-ASR-0.6B，但后端的接口是标准 OpenAI 兼容格式，可以按需替换。
下表列出常用方案，详细切换步骤见 [docs/MODELS.md](docs/MODELS.md)。

| 方案 | 获取地址 | 显存 / 内存建议 | 适用场景 |
| --- | --- | --- | --- |
| Qwen3-ASR-0.6B | `ghcr.io/hsiang-han/qwen3-asr-api` | 8GB 显存 / 16GB 内存 | 中英日韩等多语种，中文效果优先，本项目默认 |
| Qwen3-ASR-1.7B | 同上，改 `MODEL_ID=Qwen/Qwen3-ASR-1.7B` | 12–16GB 显存 / 16GB 内存 | 更高准确率，8GB 卡不推荐 |
| Whisper large-v3 / turbo | `docker.io/onerahmet/openai-whisper-asr-webservice` | 8GB 显存（large-v3-turbo 更低） | 多语种通用，生态成熟；接口为 `/asr`，需要适配 |
| Speaches / faster-whisper | `ghcr.io/speaches-ai/speaches` | 6–8GB 显存或纯 CPU | OpenAI 兼容接口，支持模型按需下载 |
| 任意 OpenAI 兼容端点 | 你自己的 vLLM / whisper.cpp / LocalAI | 取决于模型 | 已有推理服务，直接在当前界面里填写地址 |
| 云端订阅 API | 见 [docs/SUBSCRIPTIONS.md](docs/SUBSCRIPTIONS.md) | 无本地显存要求 | 低配机器、临时使用、需要高并发 |

> 以上镜像均由各自上游维护，本项目只提供地址与接入说明，不重新分发。第三方镜像的
> 许可证、架构支持和更新节奏请以其发布页为准。

## 环境要求

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Windows 10 21H2+ / Windows 11，或 Linux |
| 虚拟化 | WSL2（Windows 下 Docker GPU 加速的前提） |
| Docker | Docker Desktop 4.30+（Compose v2.30+，支持 `gpus: all`） |
| 显卡 | NVIDIA，支持 CUDA；8GB 显存可运行 0.6B 模型；其他模型见上方表格 |
| 驱动 | Windows 侧安装较新的 NVIDIA 驱动（含 WSL2 GPU 支持） |
| 内存 | 建议 16GB，最低 8GB |
| 磁盘 | 约 15–25GB（镜像 + 模型缓存 + 临时音频） |

验证 GPU 直通：

```bash
docker run --rm --gpus all nvidia/cuda:12.4.0-base-ubuntu22.04 nvidia-smi
```

能打印出显卡信息才算真正打通。若失败，依次检查：NVIDIA 驱动 → WSL2 → Docker Desktop 的
WSL2 引擎 → `wsl -d docker-desktop nvidia-smi` → 容器内 `--gpus all`。

## 快速开始

### 1. 准备配置

```bash
git clone https://github.com/triones7/asr-local.git
cd asr-local
cp .env.example .env
```

打开 `.env`，先选择模型（默认 Qwen3-ASR-0.6B；其他方案见上方表格与
[docs/MODELS.md](docs/MODELS.md)），再确认这几项：

```dotenv
ASR_GPU_MEMORY_UTILIZATION=0.40   # 8GB 显卡建议 0.40
ASR_MAX_MODEL_LEN=4096            # 长音频靠切片解决，不需要更大的上下文
HF_HUB_OFFLINE=0                  # 首次启动允许下载模型
```

### 2. 选择安装方式

**方式 A：直接拉取已发布镜像（推荐给普通用户）**

把 `.env` 里的 `ASR_STUDIO_IMAGE`、`ASR_SPLITTER_IMAGE`、`ASR_DOWNLOADER_IMAGE`
改成你信任的发布地址（例如作者发布的 GHCR 仓库），然后：

```bash
docker compose --env-file .env pull
docker compose --env-file .env up -d
```

**方式 B：本地构建（适合想审计代码或修改功能的人）**

```bash
docker compose --env-file .env build
docker compose --env-file .env up -d
```

**发布自己的镜像**：打 `v*` 标签推送后，GitHub Actions 会把三个镜像发布到
`ghcr.io/<你的用户名>/asr-local-{studio,splitter,downloader}:<版本>`。
然后把 `.env` 里对应的镜像地址改成你自己的 GHCR 路径即可。

模型服务镜像 `asr-backend` 始终来自上游
[hsiang-han/qwen3-asr-api](https://github.com/hsiang-han/qwen3-asr-api)，
本项目只引用它的地址，不重新分发镜像本身。

### 3. 打开页面

浏览器访问 <http://127.0.0.1:8081>。首次启动需要下载模型（约 1.2GB）并加载到显存，
8GB 显卡上通常需要 1–3 分钟；之后重启在 30 秒左右。

Windows 用户也可以直接运行：

```powershell
.\scripts\start.cmd          # 双击或命令行启动
.\scripts\start.ps1 -Build   # 改了代码后重新构建
```

停止：`.\scripts\stop.cmd` 或 `docker compose down`。

## 配置项

全部配置都在 `.env` 中，常用项：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `ASR_GPU_MEMORY_UTILIZATION` | `0.40` | vLLM 显存预留比例。8GB 卡建议 0.40；12GB 可试 0.55；16GB 以上 0.7 |
| `ASR_MAX_MODEL_LEN` | `4096` | 单次上下文长度。长音频由切片处理，不建议盲目调大 |
| `ASR_CHUNK_SECONDS` | `60` | 分段长度。太长会 OOM，太短会增加边界误差 |
| `BIND_ADDR` | `127.0.0.1` | 监听地址。默认只允许本机访问 |
| `STUDIO_PORT` | `8081` | 网页端口 |
| `API_PORT` | `8000` | 模型 API 端口（OpenAI 兼容） |
| `DOWNLOADER_PROXY` | 空 | 下载器访问外网时的代理，例如 `http://host.docker.internal:7890` |
| `DOWNLOADER_ALLOW_ANY_EXTRACTOR` | `1` | 1 允许 yt-dlp 支持的所有站点；0 仅小红书 |
| `DOWNLOADER_RESULT_TTL_SECONDS` | `604800` | 文稿结果在服务端保留时间，过期自动清理 |
| `HF_HUB_OFFLINE` | `0` | 已缓存模型后可改为 1，启动时不再联网 |

显存占用参考（BF16 权重约 1.6GB）：

- 0.40 × 8GB ≈ 3.2GB 预算，实际常驻约 2–3GB，留出桌面与浏览器余量
- 若日志出现 `out of memory`，先降到 0.32–0.35，再考虑缩短分段

## 远程访问（可选）

服务默认只监听 `127.0.0.1`，这是有意的安全默认值。**本项目没有内置登录鉴权**，
任何能访问端口的人都可以上传音频、提交链接、读取任务结果。需要远程使用时，请先阅读
[docs/EXPOSURE.md](docs/EXPOSURE.md)，推荐二选一：

- **Tailscale**：私有组网，不开放公网端口，适合同步多台自己的设备；注意用 ACL 限制
  哪些设备能访问 8081。
- **Cloudflare Tunnel + Cloudflare Access**：可以暴露公网域名，但必须配置 Access
  策略（邮箱验证或 SSO）。另外 Cloudflare 免费套餐对单次上传体积有限制（约 100MB），
  大音频建议优先走 Tailscale 或局域网。

无论选哪种，都不要把 8081 直接映射到公网，也不要在没有访问控制的情况下暴露下载接口，
否则可能被人当作免费转写/下载代理。

## 常见问题

见 [docs/FAQ.md](docs/FAQ.md)：显存不足、模型下载失败、WSL2 报错、长音频 OOM、
时间戳、缓存清理、端口冲突等。

## 开发

前端：

```bash
cd asr-studio
npm ci
npm run typecheck
npm run test
npm run build
```

下载器与分段服务：

```bash
cd services/downloader
pip install -r requirements-dev.txt
pytest
```

目录结构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 合规使用

- 本工具只做“链接 → 音频 → 本地转写”。它不含破解 DRM 的代码，不内置他人 Cookie，
  不提供会员/付费内容绕过，也不内置代理池或批量抓取功能。
- yt-dlp 支持大量公开站点，但**平台条款与著作权仍然适用**。请只下载你拥有版权、
  已获授权，或法律允许用于个人学习研究的内容；不要把转写稿公开传播他人作品。
- 链接下载功能使用服务端网络访问目标站点。请自行遵守目标站点的 robots、频率限制与
  用户协议；不要用它做批量采集。
- 模型、镜像与依赖的许可证见 [NOTICE](NOTICE)。本项目基于 MIT 许可的 ASR Studio 修改，
  保留原版权声明。

## 许可证

[MIT](LICENSE)。第三方组件许可见 [NOTICE](NOTICE)。
