import asyncio
from pathlib import Path

import downloader


async def mock_transcribe(audio, job_id, language, prompt, state):
    assert audio.exists()
    state.update(status="processing", phase="transcribing", current=1, total=2)
    return {"text": "受控测试文稿", "segments": []}


async def mock_download(*command_args, **kwargs):
    command = list(command_args)
    template = Path(command[command.index("--output") + 1])
    staged = Path(str(template).replace("%(ext)s", "wav"))
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(b"temporary audio")

    class Process:
        returncode = 0
        pid = 0
        stdout = EmptyStream()

        def __init__(self):
            self.stdout = EmptyStream()

        async def wait(self):
            return 0

    return Process()


class EmptyStream:
    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration


def test_completed_and_cancelled_media_cleanup(tmp_path, monkeypatch):
    async def scenario():
        monkeypatch.setattr(downloader, "OUTPUT_DIR", tmp_path / "output")
        monkeypatch.setattr(downloader.tempfile, "mkdtemp", lambda prefix: str(tmp_path / prefix))
        monkeypatch.setattr(downloader.asyncio, "create_subprocess_exec", mock_download)
        monkeypatch.setattr(downloader, "transcribe_audio", mock_transcribe)

        downloader.jobs["complete-test"] = {
            "id": "complete-test", "status": "queued", "phase": "queued",
            "created_at": 0, "current": 0, "total": 0,
        }
        await downloader.execute_job("complete-test", "x", "auto", "")
        assert downloader.jobs["complete-test"]["status"] == "completed"
        assert not any(tmp_path.glob("qwen-link-*"))

        async def slow_download(*args, **kwargs):
            await asyncio.sleep(3600)

        monkeypatch.setattr(downloader.asyncio, "create_subprocess_exec", slow_download)
        downloader.jobs["cancel-test"] = {
            "id": "cancel-test", "status": "queued", "phase": "queued",
            "created_at": 0, "current": 0, "total": 0,
        }
        task = asyncio.create_task(
            downloader.execute_job("cancel-test", "x", "auto", "")
        )
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert downloader.jobs["cancel-test"]["status"] == "cancelled"
        assert not any(tmp_path.glob("qwen-link-*"))

    asyncio.run(scenario())
