import asyncio
import importlib.util
import os
from pathlib import Path

from fastapi import Request

os.environ["DOWNLOADER_ALLOW_CUSTOM_HOSTS"] = "1"
spec = importlib.util.spec_from_file_location(
    "downloader", Path(__file__).with_name("downloader.py")
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_validate_urls():
    for url in [
        "https://www.xiaohongshu.com/explore/test",
        "https://xhslink.com/a/test",
        "http://127.0.0.1/sample.wav",
    ]:
        module.validate_url(url)
    for url in [
        "https://example.com/video",
        "http://www.xiaohongshu.com:8000/video",
        "https://credentials@" "www.xiaohongshu.com/private",
    ]:
        try:
            module.validate_url(url)
        except ValueError:
            continue
        raise AssertionError(f"Unsafe URL accepted: {url}")


def test_progress_reporting_and_recovery():
    progress = module.parse_ytdlp_progress(
        "[download]  42.1% of 12.5MiB at 3MiB/s"
    )
    assert progress["download_percent"] == 42.1
    assert progress["download_bytes"] == int(12.5 * 1024**2)

    async def scenario():
        job_id = "runtime-reconnect"
        module.jobs[job_id] = {
            "id": job_id,
            "status": "completed",
            "phase": "finished",
            "created_at": 0,
            "finished_at": 1,
            "result": {"text": "断线后仍能取回"},
        }
        async def receive():
            await asyncio.sleep(3600)
            return {"type": "http.disconnect"}

        request = Request({"type": "http", "headers": []}, receive=receive)
        stream = module.wait_for_job(job_id, request, progress_only=True)
        event = await anext(stream)
        assert b'"status": "completed"' in event

    asyncio.run(scenario())
    print("Runtime downloader state and reconnect tests passed")


def test_error_messages():
    assert "图文笔记" in module.error_message("ERROR: No video formats found")
    assert "2 GiB" in module.error_message("File is larger than max-filesize")
    print("Downloader error handling test passed")
