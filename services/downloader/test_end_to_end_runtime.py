"""可选端到端测试：需要外部音频服务器与可用的 ASR 分段服务。

默认跳过。启用方式：

    RUN_DOWNLOADER_E2E=1 E2E_AUDIO_BASE=http://host.docker.internal:8765 \
      pytest test_end_to_end_runtime.py

音频服务器需提供 web-upload-75s.wav；识别请求发往 ASSISTED_ASR_URL。
"""

import asyncio
import json
import os

import pytest

import downloader

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_DOWNLOADER_E2E") != "1",
    reason="set RUN_DOWNLOADER_E2E=1 with a local audio server to run",
)

AUDIO_BASE = os.environ.get("E2E_AUDIO_BASE", "http://host.docker.internal:8765").rstrip("/")


def prepare(hosts):
    for host in hosts:
        downloader.ALLOWED_HOSTS.add(host)


def test_controlled_audio_transcription():
    prepare({"host.docker.internal", "127.0.0.1"})
    downloader.jobs["controlled-audio-e2e"] = {
        "id": "controlled-audio-e2e",
        "status": "queued",
        "phase": "queued",
        "created_at": 0,
        "current": 0,
        "total": 0,
    }

    asyncio.run(
        downloader.execute_job(
            "controlled-audio-e2e", f"{AUDIO_BASE}/web-upload-75s.wav", "auto", ""
        )
    )

    job = downloader.jobs["controlled-audio-e2e"]
    print(json.dumps(downloader.public_state(job), ensure_ascii=False))
    assert job["status"] == "completed", job.get("error")
    assert job["result"]["text"].strip(), "Expected a non-empty transcript"


def test_missing_link_is_reported():
    prepare({"host.docker.internal", "127.0.0.1"})
    downloader.jobs["controlled-failure"] = {
        "id": "controlled-failure",
        "status": "queued",
        "phase": "queued",
        "created_at": 0,
        "current": 0,
        "total": 0,
    }

    asyncio.run(
        downloader.execute_job(
            "controlled-failure", f"{AUDIO_BASE}/does-not-exist.wav", "auto", ""
        )
    )

    job = downloader.jobs["controlled-failure"]
    assert job["status"] == "failed", job
