import asyncio
import contextlib
import ipaddress
import json
import logging
import os
import re
import shutil
import signal
import socket
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse, urlsplit, urlunsplit

import httpx
import yt_dlp
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field


UPSTREAM_URL = os.environ.get(
    "ASSISTED_ASR_URL", "http://asr-splitter:8080/v1/audio/transcriptions"
)
OUTPUT_DIR = Path(os.environ.get("DOWNLOADER_OUTPUT_DIR", "/data"))
MAX_UPLOAD_BYTES = int(os.environ.get("DOWNLOADER_MAX_MEDIA_BYTES", "2147483648"))
ALLOW_CUSTOM_HOSTS = os.environ.get("DOWNLOADER_ALLOW_CUSTOM_HOSTS", "0") == "1"
ALLOWED_HOSTS = {
    "www.xiaohongshu.com", "xiaohongshu.com", "xhslink.com",
}
ALLOWED_WEBSITE_URLS = os.environ.get("DOWNLOADER_ALLOW_ANY_EXTRACTOR", "0") == "1"
if ALLOW_CUSTOM_HOSTS:
    ALLOWED_HOSTS.update({"127.0.0.1", "localhost", "host.docker.internal"})
MODEL = os.environ.get("MODEL_ID", "Qwen/Qwen3-ASR-0.6B")
MAX_ACTIVE_JOBS = max(1, int(os.environ.get("DOWNLOADER_MAX_ACTIVE_JOBS", "1")))
RESULT_TTL_SECONDS = max(300, int(os.environ.get("DOWNLOADER_RESULT_TTL_SECONDS", "604800")))
RESULT_LIMIT = max(1, int(os.environ.get("DOWNLOADER_RESULT_LIMIT", "50")))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("local-downloader")
jobs: dict[str, dict] = {}
jobs_lock = asyncio.Lock()
job_semaphore = asyncio.Semaphore(MAX_ACTIVE_JOBS)
app = FastAPI(title="Qwen ASR link downloader", docs_url=None, redoc_url=None)
shutdown_event = asyncio.Event()


class LinkRequest(BaseModel):
    url: str = Field(min_length=12, max_length=2048)
    language: str = Field(default="auto", max_length=16)
    prompt: str = Field(default="", max_length=4000)


def public_state(job: dict) -> dict:
    return {
        key: value for key, value in job.items()
        if key not in ("result", "task", "workdir", "error_detail", "process")
    }


def result_path(job_id: str, extension: str) -> Path:
    return OUTPUT_DIR / job_id / f"transcript.{extension}"


def persist_result(job_id: str, state: dict, result: dict) -> Path:
    folder = OUTPUT_DIR / job_id
    folder.mkdir(parents=True, exist_ok=True)
    text = result.get("text") if isinstance(result.get("text"), str) else ""
    (folder / "transcript.txt").write_text(text, encoding="utf-8")
    (folder / "transcript.json").write_text(
        json.dumps(
            {
                "sourceUrl": state.get("source_url"),
                "finishedAt": state.get("finished_at"),
                "language": result.get("language"),
                "text": text,
                "segments": result.get("segments", []),
            },
            ensure_ascii=False, indent=2,
        ),
        encoding="utf-8",
    )
    return folder


def error_message(error: str) -> str:
    if "No video formats found" in error:
        return (
            "该网页未解析到音视频；它可能是图文笔记、登录受限，或需要登录 Cookie。"
        )
    if "HTTP Error 404" in error:
        return "链接页面不存在，请检查分享链接是否完整。"
    if "HTTP Error 403" in error:
        return "下载页面拒绝访问；该公开页面可能需要 Cookie，当前没有读取浏览器登录状态。"
    if "Unsupported URL" in error:
        return "该网址没有 yt-dlp 支持的视频站点解析器。"
    if "Fresh cookies" in error:
        return "下载站点要求登录 Cookie；当前未读取或注入浏览器 Cookie。"
    if "Playlists are not supported" in error:
        return "当前只支持单个视频或单集，不支持播放列表。"
    if "Requested format is not available" in error:
        return "页面中未找到可下载的音频格式；请确认视频不是图文笔记。"
    if "File is larger than max-filesize" in error:
        return "视频超过本地下载上限 2 GiB。"
    if "Timed out" in error:
        return "下载或识别等待超时；请检查网络和本地 ASR 服务。"
    if "SSL" in error or "UNEXPECTED_EOF" in error:
        return (
            "网页连接在建立加密连接时被中断；请先检查站点网络可访问性。"
        )
    return error[:1000] or "链接任务失败"


def prune_finished_jobs() -> None:
    current = time.time()
    expired = [
        job_id for job_id, job in jobs.items()
        if job["status"] in ("completed", "failed", "cancelled")
        and current - job.get("finished_at", current) > RESULT_TTL_SECONDS
    ]
    for job_id in expired:
        shutil.rmtree(OUTPUT_DIR / job_id, ignore_errors=True)
        jobs.pop(job_id, None)
    finished = sorted(
        [
            (job.get("finished_at", 0), job_id)
            for job_id, job in jobs.items()
            if job["status"] in ("completed", "failed", "cancelled")
        ]
    )
    for _, job_id in finished[:-RESULT_LIMIT]:
        shutil.rmtree(OUTPUT_DIR / job_id, ignore_errors=True)
        jobs.pop(job_id, None)


def validate_youtube_url(raw: str) -> str:
    for network in ("", "https://m.youtube.com", "http://www.youtube.com"):
        prefix = "https://www.youtube.com/watch?v=" if not network else f"{network}/watch?v="
        if raw.startswith(prefix):
            video_id = raw[len(prefix):].split("&", 1)[0]
            if re.fullmatch(r"[A-Za-z0-9_-]{6,20}", video_id):
                return f"https://www.youtube.com/watch?v={video_id}"
    raise ValueError("只允许指定的公开测试视频")


def normalize_supported_url(raw: str) -> str:
    parsed = urlsplit(raw.strip())
    host = (parsed.hostname or "").lower().rstrip(".")
    if host in ALLOWED_HOSTS:
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))
    return raw.strip()


def ensure_bilibili_video_path(url: str) -> None:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    path = parsed.path
    if host in ("b23.tv", "www.b23.tv"):
        return
    if re.fullmatch(r"/video/(BV[0-9A-Za-z]{10}|av\d+)/?", path, re.IGNORECASE):
        query = dict(
            value.split("=", 1) if "=" in value else (value, "")
            for value in parsed.query.split("&") if value
        )
        page = query.get("p", "1")
        if page not in ("", "1"):
            raise ValueError("播放列表只支持单集，请选择单集链接或 p=1")
        return
    raise ValueError("请粘贴 B 站单个视频、短链（b23.tv）或视频分享链接")


def validate_url(raw: str) -> str:
    if len(raw) > 2048 or any(ord(character) < 32 for character in raw):
        raise ValueError("链接格式无效")
    try:
        parsed = urlparse(raw.strip())
    except ValueError as error:
        raise ValueError("链接格式无效") from error
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("只支持 http/https 页面链接")
    host = parsed.hostname.lower().rstrip(".")
    if host not in ALLOWED_HOSTS and not ALLOWED_WEBSITE_URLS:
        raise ValueError("当前只允许小红书、B 站和 yt-dlp 可识别的视频页面")
    if parsed.username or parsed.password or (parsed.port and parsed.port != 8765):
        raise ValueError("链接不能包含账号或自定义端口")
    if parsed.fragment:
        raise ValueError("链接不能包含网页锚点（# 后的文字），请重新复制分享链接")
    return normalize_supported_url(raw)


def validate_source_url(raw: str) -> str:
    if not raw.strip():
        raise ValueError("链接不能为空")
    if os.environ.get("DOWNLOADER_TEST_YOUTUBE", "0") == "1":
        return validate_youtube_url(raw.strip())
    candidate = validate_url(raw)
    if not ALLOW_CUSTOM_HOSTS:
        ensure_public_dns(urlsplit(candidate).hostname or "")
    host = (urlsplit(candidate).hostname or "").lower().rstrip(".")
    if host.endswith("bilibili.com") or host in ("b23.tv", "www.b23.tv"):
        ensure_bilibili_video_path(candidate)
    return candidate


def ensure_public_dns(hostname: str) -> None:
    """Prevent an arbitrary URL from using a redirect to a local service."""
    hostname = hostname.rstrip(".").lower()
    if (
        hostname in ("localhost", "localhost.localdomain")
        or hostname.startswith("localhost.")
        or "." not in hostname
        or hostname.isdigit()
    ):
        raise ValueError("链接域名解析到内网或本机地址，已拒绝下载")
    try:
        addresses = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except OSError as error:
        raise ValueError("无法解析链接域名，请检查网络") from error
    parsed_addresses = []
    for address in addresses:
        raw_ip = address[4][0].split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            continue
        parsed_addresses.append(ip)
    if not parsed_addresses:
        raise ValueError("链接域名解析失败或地址未经验证，已拒绝下载")
    if not any(ip.is_global for ip in parsed_addresses):
        raise ValueError("链接域名解析到内网或本机地址，已拒绝下载")
    if any(
        ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified
        for ip in parsed_addresses
    ):
        raise ValueError("链接域名包含本机或链路地址，已拒绝下载")


def ensure_single_active_job() -> None:
    if sum(
        job["status"] not in ("completed", "failed", "cancelled") for job in jobs.values()
    ) >= MAX_ACTIVE_JOBS:
        raise ValueError("已有链接任务在处理中，请等待完成或取消后再提交")


def ensure_supported_extractor(url: str) -> str:
    if ALLOW_CUSTOM_HOSTS:
        return "controlled-test-host"
    ensure_public_dns(urlparse(url).hostname or "")
    def matches(reference) -> bool:
        patterns = reference if isinstance(reference, (list, tuple)) else (reference,)
        return any(
            isinstance(pattern, str) and bool(re.search(pattern, url))
            for pattern in patterns
        )

    from yt_dlp.extractor import gen_extractor_classes
    supported = [
        cls.IE_NAME for cls in gen_extractor_classes()
        if getattr(cls, "_VALID_URL", None) and matches(cls._VALID_URL)
    ]
    supported = sorted(set(supported))
    specific = [name for name in supported if name != "generic"]
    if not specific:
        raise ValueError("该网址没有 yt-dlp 支持的视频站点解析器")
    return specific[0]


def terminate_process_group(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return


def kill_process_group(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        return


@app.on_event("startup")
async def start_background_cleanup() -> None:
    app.state.cleanup_task = asyncio.create_task(periodic_cleanup())
    threading.Thread(
        target=run_startup_cleanup, name="stale-media-cleanup", daemon=True
    ).start()


@app.on_event("shutdown")
async def stop_download_jobs() -> None:
    shutdown_event.set()
    cleanup_task = getattr(app.state, "cleanup_task", None)
    if cleanup_task is not None:
        cleanup_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await cleanup_task
    tasks = [
        job.get("task") for job in jobs.values()
        if isinstance(job.get("task"), asyncio.Task)
    ]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for job_id, job in list(jobs.items()):
        if job["status"] != "completed":
            shutil.rmtree(OUTPUT_DIR / job_id, ignore_errors=True)
    run_startup_cleanup()


async def periodic_cleanup() -> None:
    while True:
        await asyncio.sleep(60)
        for root in {OUTPUT_DIR, Path(tempfile.gettempdir())}:
            for job_dir in root.glob("qwen-link-*"):
                if (
                    job_dir.is_dir() and job_dir.name in jobs and
                    time.time() - job_dir.stat().st_mtime > RESULT_TTL_SECONDS
                ):
                    shutil.rmtree(job_dir, ignore_errors=True)


def run_startup_cleanup() -> None:
    temp_root = Path(tempfile.gettempdir())
    for media_dir in temp_root.glob("qwen-link-*"):
        shutil.rmtree(media_dir, ignore_errors=True)
    for media_dir in (temp_root / "media-cleanup-test").glob("qwen-link-*"):
        shutil.rmtree(media_dir, ignore_errors=True)
    for output_dir in OUTPUT_DIR.glob("*"):
        if not output_dir.is_dir():
            continue
        transcripts = output_dir / "transcript.json"
        if transcripts.exists():
            try:
                source = json.loads(transcripts.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(source, dict) and not source.get("finishedAt"):
                shutil.rmtree(transcripts.parent, ignore_errors=True)


def parse_ytdlp_progress(line: str) -> dict:
    plain = re.sub(r"\x1b\[[0-9;]*m", "", line).strip()
    state = {}
    percent = re.search(r"\[download\]\s+([0-9.]+)%", plain)
    size = re.search(r"\bof\s+~?\s*([0-9.]+)(GiB|MiB|KiB|B)\b", plain)
    if percent:
        state["download_percent"] = float(percent.group(1))
    if size:
        factor = {"GiB": 1024**3, "MiB": 1024**2, "KiB": 1024, "B": 1}[size.group(2)]
        state["download_bytes"] = int(float(size.group(1)) * factor)
    if "[ExtractAudio]" in plain:
        state["phase"] = "extracting"
    return state


async def transcribe_audio(
    audio: Path, job_id: str, language: str, prompt: str, state: dict
) -> dict:
    data = {"model": MODEL, "response_format": "json", "language": language}
    if prompt.strip():
        data["prompt"] = prompt.strip()
    timeout = httpx.Timeout(7200.0, connect=15.0)
    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
        with audio.open("rb") as source:
            request = client.build_request(
                "POST", UPSTREAM_URL, data=data,
                files={"file": (audio.name, source, "audio/wav")},
                headers={"Authorization": "Bearer local"},
            )
            response = await client.send(request, stream=True)
            try:
                if response.status_code >= 400:
                    body = (await response.aread()).decode(errors="replace")[:500]
                    raise RuntimeError(f"本地识别服务返回 HTTP {response.status_code}: {body}")
                content_type = response.headers.get("content-type", "").lower()
                if "x-ndjson" in content_type:
                    result = None
                    upstream_events = 0
                    try:
                        async for line in response.aiter_lines():
                            if not line.strip():
                                continue
                            event = json.loads(line)
                            upstream = event.get("state")
                            if isinstance(upstream, dict):
                                upstream_events += 1
                                state["upstream"] = upstream
                                state["current"] = upstream.get("current", 0)
                                state["total"] = upstream.get("total", 0)
                                state["phase"] = "transcribing"
                                chunk = upstream.get("chunk")
                                if isinstance(chunk, dict):
                                    state.pop("current_chunk_preview", None)
                                    state["current_chunk"] = {
                                        "index": chunk.get("current"),
                                        "total": chunk.get("total"),
                                        "duration_seconds": chunk.get("duration_seconds"),
                                        "elapsed_seconds": chunk.get("elapsed_seconds"),
                                    }
                            elif isinstance(event, dict):
                                if "detail" in event and not event.get("text"):
                                    raise RuntimeError(f"本地识别失败：{event['detail']}")
                                result = event
                    except httpx.HTTPError as error:
                        raise RuntimeError(
                            "与本地切片服务的进度连接中断；模型识别可能仍在继续，"
                            "请检查 ASR 服务状态后重新提交链接"
                        ) from error
                    if result is None and upstream_events == 0:
                        raise RuntimeError("本地识别返回了空进度，请检查切片和模型服务日志")
                    if not isinstance(result, dict):
                        raise RuntimeError("本地识别已结束但未返回文稿")
                    return result
                return response.json()
            finally:
                await response.aclose()


async def execute_job(job_id: str, url: str, language: str, prompt: str) -> None:
    job = jobs[job_id]
    job["task"] = asyncio.current_task()
    workdir = Path(tempfile.mkdtemp(prefix="qwen-link-"))
    job["workdir"] = str(workdir)
    try:
        async with job_semaphore:
            job.update(status="processing", phase="downloading")
            template = str(workdir / "source.%(ext)s")
            command = [
                "yt-dlp", "--no-playlist", "--no-cache-dir",
                "--extract-audio", "--audio-format", "wav",
                "--format", f"bestaudio/best[filesize<{MAX_UPLOAD_BYTES}]/best",
                "--max-filesize", str(MAX_UPLOAD_BYTES),
                "--newline", "--output", template, url,
            ]
            if os.environ.get("DOWNLOADER_PROXY", "").strip():
                command[1:1] = ["--proxy", os.environ["DOWNLOADER_PROXY"].strip()]
            logger.info("Starting download for job %s", job_id)
            process = await asyncio.create_subprocess_exec(
                *command, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
                start_new_session=True,
            )
            job["process"] = process
            tail = []
            assert process.stdout is not None
            try:
                async for raw in process.stdout:
                    line = raw.decode(errors="replace").strip()
                    if line:
                        tail.append(line)
                        tail = tail[-20:]
                        job.update(parse_ytdlp_progress(line))
                        if "[ExtractAudio]" in line:
                            job["phase"] = "extracting"
            except asyncio.CancelledError:
                terminate_process_group(process)
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(process.wait(), timeout=5)
                kill_process_group(process)
                raise
            exit_code = await process.wait()
            job.pop("process", None)
            if exit_code != 0:
                detail = "\n".join(tail[-8:])[-1000:]
                if "No video formats found" in detail:
                    raise RuntimeError("No video formats found")
                if "HTTP Error 404" in detail:
                    raise RuntimeError("HTTP Error 404")
                if "HTTP Error 403" in detail:
                    raise RuntimeError("HTTP Error 403")
                if "File is larger than max-filesize" in detail:
                    raise RuntimeError("File is larger than max-filesize")
                if "SSL" in detail or "UNEXPECTED_EOF" in detail:
                    raise RuntimeError("SSL UNEXPECTED_EOF_WHILE_READING")
                raise RuntimeError(f"下载器退出码 {exit_code}: {detail}")
            audio_files = list(workdir.glob("source.*"))
            if len(audio_files) != 1 or audio_files[0].stat().st_size == 0:
                raise RuntimeError("下载成功但没有找到可用音频")
            audio = audio_files[0]
            job.update(
                phase="transcribing", download_percent=100.0,
                audio_bytes=audio.stat().st_size,
            )
            logger.info("Transcribing job %s (%d bytes audio)", job_id, audio.stat().st_size)
            result = await transcribe_audio(audio, job_id, language, prompt, job)
            job.update(
                status="completed", phase="finished", finished_at=time.time(),
                result=result,
            )
            try:
                job["output_path"] = str(await run_in_threadpool(
                    persist_result, job_id, job, result,
                ))
            except OSError as error:
                logger.exception("Could not save transcript for %s", job_id)
                job["output_error"] = str(error)
            shutil.rmtree(workdir, ignore_errors=True)
            prune_finished_jobs()
            logger.info("Completed job %s", job_id)
    except asyncio.CancelledError:
        job.update(status="cancelled", phase="finished", finished_at=time.time())
        raise
    except Exception as error:
        logger.exception("Link job %s failed", job_id)
        job.update(
            status="failed", phase="finished", finished_at=time.time(),
            error=error_message(str(error)), error_detail=str(error),
        )
        prune_finished_jobs()
    finally:
        process = job.pop("process", None)
        if process is not None and process.returncode is None:
            terminate_process_group(process)
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except asyncio.TimeoutError:
                kill_process_group(process)
                await process.wait()
        shutil.rmtree(workdir, ignore_errors=True)
        job.pop("workdir", None)
        job.pop("task", None)


async def wait_for_job(job_id: str, request: Request, progress_only: bool = False):
    last = None
    last_update = 0.0
    while True:
        if await request.is_disconnected():
            return
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="找不到链接任务")
        state = public_state(job)
        if state != last or time.monotonic() - last_update >= 2:
            last = state
            last_update = time.monotonic()
            yield json.dumps({"state": state}, ensure_ascii=False).encode() + b"\n"
        if job["status"] in ("completed", "failed", "cancelled"):
            if job["status"] == "failed":
                raise HTTPException(status_code=422, detail=job.get("error", "链接任务失败"))
            if not progress_only:
                yield json.dumps(job.get("result") or {"error": job["status"]}, ensure_ascii=False).encode()
            return
        await asyncio.sleep(0.4)


@app.get("/health")
async def health():
    return {
        "status": "ok", "active_jobs": MAX_ACTIVE_JOBS,
        "staged_media_persistence": "temporary; removed on finish, cancel, or shutdown",
        "website_allowlist": os.environ.get("DOWNLOADER_ALLOW_ANY_EXTRACTOR", "0"),
        "proxy_configured": bool(os.environ.get("DOWNLOADER_PROXY", "").strip()),
        "cookie_required": False, "result_persistence": "memory",
        "result_ttl_seconds": RESULT_TTL_SECONDS,
        "output_dir": str(OUTPUT_DIR),
    }


@app.post("/v1/links")
async def create_link_job(payload: LinkRequest, request: Request):
    try:
        extractor = None
        async with jobs_lock:
            ensure_single_active_job()
        url = validate_source_url(payload.url)
        if urlparse(url).hostname not in ALLOWED_HOSTS:
            extractor = await run_in_threadpool(ensure_supported_extractor, url)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    job_id = uuid.uuid4().hex
    job = {
        "id": job_id, "status": "queued", "phase": "queued",
        "source_url": url, "created_at": time.time(),
        "current": 0, "total": 0, "extractor": extractor,
    }
    async with jobs_lock:
        ensure_single_active_job()
        prune_finished_jobs()
        jobs[job_id] = job
        task = asyncio.create_task(execute_job(job_id, url, payload.language, payload.prompt))
        job["task"] = task
    return StreamingResponse(
        wait_for_job(job_id, request),
        media_type="application/x-ndjson",
        headers={"X-ASR-Job-ID": job_id},
    )


@app.get("/v1/links/{job_id}")
async def get_link_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到链接任务")
    return public_state(job)


@app.get("/v1/links/{job_id}/result")
async def get_link_result(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到链接任务")
    if job["status"] == "failed":
        return JSONResponse(
            {"state": public_state(job), "detail": job.get("error", "链接任务失败")},
            status_code=422,
        )
    if job["status"] != "completed":
        raise HTTPException(status_code=409, detail="链接任务尚未完成")
    return {"state": public_state(job), "result": job["result"]}


@app.get("/v1/links/{job_id}/download/{extension}")
async def download_link_transcript(job_id: str, extension: str):
    if extension not in ("txt", "json"):
        raise HTTPException(status_code=404, detail="只支持下载 TXT 或 JSON")
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到链接任务")
    path = result_path(job_id, extension)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="任务文稿文件不存在")
    return FileResponse(
        path, media_type="application/octet-stream",
        filename=f"transcript.{extension}",
    )


@app.get("/v1/links/{job_id}/events")
async def link_events(job_id: str, request: Request):
    return StreamingResponse(
        wait_for_job(job_id, request, progress_only=True),
        media_type="application/x-ndjson",
    )


@app.delete("/v1/links/{job_id}")
async def cancel_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到链接任务")
    if job["status"] in ("completed", "failed", "cancelled"):
        return public_state(job)
    job["status"] = "cancelled"
    job["phase"] = "cancelling"
    task = job.get("task")
    if task:
        task.cancel()
    return public_state(job)
