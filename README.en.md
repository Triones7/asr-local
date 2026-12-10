# ASR Local

A self-hosted speech-to-text workbench with a replaceable ASR backend. The default
stack runs Qwen3-ASR-0.6B on a consumer GPU (8GB VRAM works), but you can also point
it at Whisper, faster-whisper, any OpenAI-compatible local server, or a subscription
API. Upload audio, or paste a video page URL and let the stack download the audio,
split it into chunks, transcribe, and return an editable transcript.

This is a modified fork of [ASR Studio](https://github.com/yeahhe365/ASR-Studio) (MIT)
with a local deployment stack, a long-audio splitter and a yt-dlp based link service.

## Quick start

```bash
git clone https://github.com/triones7/asr-local.git
cd asr-local
cp .env.example .env
docker compose --env-file .env build
docker compose --env-file .env up -d
```

Open <http://127.0.0.1:8081>. First start downloads the model (~1.2GB) and takes
1–3 minutes on an 8GB card.

### Model options

| Model | Source | VRAM | Notes |
| --- | --- | --- | --- |
| Qwen3-ASR-0.6B | `ghcr.io/hsiang-han/qwen3-asr-api` | 8GB | default |
| Qwen3-ASR-1.7B | same image, change `ASR_MODEL_ID` | 12–16GB | higher accuracy |
| Whisper large-v3 / turbo | `docker.io/onerahmet/openai-whisper-asr-webservice` | 6–8GB | own `/asr` API |
| Speaches / faster-whisper | `ghcr.io/speaches-ai/speaches` | 6–8GB or CPU | OpenAI-compatible |

See [docs/MODELS.md](docs/MODELS.md) for switching instructions and
[docs/SUBSCRIPTIONS.md](docs/SUBSCRIPTIONS.md) for cloud providers.

The ASR backend image is pulled from
[hsiang-han/qwen3-asr-api](https://github.com/hsiang-han/qwen3-asr-api); this
repository does not redistribute it and does not bundle model weights.

## Remote access

The service binds to `127.0.0.1` by default and has **no built-in authentication**.
Read [docs/EXPOSURE.md](docs/EXPOSURE.md) before exposing it. Tailscale (private mesh)
or Cloudflare Tunnel with Cloudflare Access are the supported options. Keep in mind
that Cloudflare's free plan limits request bodies to roughly 100MB, so large audio
files are better served over Tailscale or LAN.

## Responsible use

Download only content you own, have permission for, or may use under applicable law.
The project contains no DRM circumvention, no bundled cookies, no paywall bypass and
no proxy pool. You are responsible for complying with the terms of service of the
sites you access.

## License

[MIT](LICENSE). Third-party notices are in [NOTICE](NOTICE).
