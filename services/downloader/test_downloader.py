import asyncio
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("downloader", Path(__file__).with_name("downloader.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.ALLOWED_WEBSITE_URLS = True


class FakeRequest:
    async def is_disconnected(self):
        return False


def test_blocks_non_xhs_and_private_hosts():
    for url in [
        "http://127.0.0.1/private", "http://localhost/file",
        "file:///tmp/video", "http://www.xiaohongshu.com:8000/video",
    ]:
        try:
            module.validate_source_url(url)
        except ValueError:
            continue
        raise AssertionError(f"unsafe link accepted: {url}")


def test_accepts_xiaohongshu_and_bilibili_links():
    assert module.validate_url("https://www.xiaohongshu.com/explore/test")
    assert module.validate_url("https://xhslink.com/a/test")
    assert module.validate_url("https://www.bilibili.com/video/BV1xx411c7mD")
    assert module.validate_url("https://b23.tv/xxxxxxxx")


def test_non_video_pages_are_rejected(monkeypatch):
    monkeypatch.setattr(module, "ensure_public_dns", lambda hostname: None)
    try:
        module.ensure_supported_extractor("https://example.com/private/page")
    except ValueError:
        return
    raise AssertionError("unsupported page accepted")


def test_other_ytdlp_extractors_are_supported(monkeypatch):
    monkeypatch.setattr(module, "ensure_public_dns", lambda hostname: None)
    extractor = module.ensure_supported_extractor("https://vimeo.com/76979871")
    assert extractor and extractor != "generic"


def test_bilibili_page_must_be_a_video_not_a_playlist():
    assert module.validate_source_url("https://www.bilibili.com/video/BV1xx411c7mD/?p=1")
    try:
        module.validate_source_url("https://www.bilibili.com/video/BV1xx411c7mD/?p=2")
    except ValueError:
        return
    raise AssertionError("playlist page accepted")


def test_progress_extracts_percent_and_size():
    state = module.parse_ytdlp_progress("[download]  42.1% of  12.5MiB at 3MiB/s")
    assert state["download_percent"] == 42.1
    assert state["download_bytes"] == int(12.5 * 1024**2)


def test_ndjson_reports_async_download_and_transcription_stages():
    async def scenario():
        job_id = "test-state-machine"
        jobs = module.jobs
        jobs[job_id] = {
            "status": "queued", "phase": "queued", "current": 0, "total": 0,
            "download_percent": 10.0, "download_bytes": 5000,
        }
        request = FakeRequest()
        stream = module.wait_for_job(job_id, request)
        event_1 = await anext(stream)
        assert '"download_percent": 10.0' in event_1.decode()
        jobs[job_id].update(
            status="processing", phase="transcribing", current=2, total=5,
        )
        event_2 = await asyncio.wait_for(anext(stream), timeout=3)
        assert '"current": 2' in event_2.decode()
        assert '"total": 5' in event_2.decode()
        assert "result" not in event_2.decode()
        jobs[job_id].update(
            status="completed", phase="finished", result={
                "text": "本地识别完成", "segments": [{"start": 0, "end": 5}],
            },
        )
        event_3 = await asyncio.wait_for(anext(stream), timeout=3)
        assert '"text": "本地识别完成"' in event_3.decode()
        assert "result" in jobs[job_id]
        jobs.pop(job_id, None)

    asyncio.run(scenario())


def test_result_survives_stream_reconnection():
    async def scenario():
        job_id = "test-reconnect"
        module.jobs[job_id] = {
            "id": job_id, "status": "completed", "phase": "finished",
            "created_at": 0, "finished_at": 0,
            "result": {"text": "断线后仍能取回"},
        }
        request = FakeRequest()
        stream = module.wait_for_job(job_id, request, progress_only=True)
        event = await anext(stream)
        assert '"status": "completed"' in event.decode()
        result = await module.get_link_result(job_id)
        assert result["result"]["text"] == "断线后仍能取回"
        module.jobs.pop(job_id, None)

    asyncio.run(scenario())


def test_failed_job_exposes_actionable_message():
    assert "图文" in module.error_message("ERROR: No video formats found")
    assert "2 GiB" in module.error_message("File is larger than max-filesize")


def test_downloader_shutdown_removes_temporary_media(tmp_path, monkeypatch):
    async def scenario():
        monkeypatch.setattr(module.tempfile, "gettempdir", lambda: str(tmp_path))
        monkeypatch.setattr(module, "OUTPUT_DIR", tmp_path / "output")
        module.OUTPUT_DIR.mkdir()
        media_dir = module.Path(module.tempfile.mkdtemp(prefix="qwen-link-"))
        media = media_dir / "source.wav"
        media.write_bytes(b"temporary media")
        running_task = asyncio.create_task(asyncio.sleep(3600))
        module.jobs["shutdown-test"] = {
            "status": "processing", "phase": "downloading", "task": running_task,
        }
        cleanup = asyncio.create_task(asyncio.sleep(3600))
        module.app.state.cleanup_task = cleanup
        await module.stop_download_jobs()
        assert running_task.cancelled()
        assert cleanup.cancelled()
        assert not media_dir.exists()
        assert not (module.OUTPUT_DIR / "shutdown-test").exists()
        module.jobs.pop("shutdown-test", None)

    asyncio.run(scenario())
