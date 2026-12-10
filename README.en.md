# Qwen ASR Local

A self-hosted speech-to-text workbench that runs Qwen3-ASR-0.6B on a consumer GPU
(8GB VRAM works) behind Docker. Upload audio, or paste a video page URL and let the
stack download the audio, split it into chunks, transcribe locally, and return an
editable transcript.

This is a modified fork of [ASR Studio](https://github.com/yeahhe365/ASR-Studio) (MIT)
with a local deployment stack, a long-audio splitter and a yt-dlp based link service.

## Quick start

```bash
git clone https://github.com/<your-name>/qwen-asr-local.git
cd qwen-asr-local
cp .env.example .env
docker compose --env-file .env build
docker compose --env-file .env up -d
```

Open <http://127.0.0.1:8081>. First start downloads the model (~1.2GB) and takes
1–3 minutes on an 8GB card.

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
