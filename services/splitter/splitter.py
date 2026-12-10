import asyncio
import html
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, Response, StreamingResponse


UPSTREAM_URL = os.environ.get("UPSTREAM_URL", "http://asr-backend:80/v1/audio/transcriptions").rstrip("/")
MODEL = os.environ.get("MODEL_ID", "Qwen/Qwen3-ASR-0.6B")
CHUNK_SECONDS = max(1.0, float(os.environ.get("SPLITTER_CHUNK_SECONDS", "60")))
BOUNDARY_SEARCH_SECONDS = max(0.0, float(os.environ.get("SPLITTER_BOUNDARY_SEARCH_SECONDS", "5")))
MIN_CHUNK_SECONDS = 10.0
UPSTREAM_TIMEOUT = max(600.0, float(os.environ.get("SPLITTER_CHUNK_TIMEOUT_SECONDS", "1200")))
MAX_UPLOAD_BYTES = int(os.environ.get("SPLITTER_MAX_UPLOAD_BYTES", str(2 * 1024**3)))
ALLOWED_EXTENSIONS = {
    ".wav", ".mp3", ".m4a", ".mp4", ".flac", ".ogg", ".opus", ".aac", ".webm", ".mov",
}
LANGUAGE_CODES = {
    "zh": "zh", "en": "en", "ja": "ja", "ko": "ko", "es": "es",
    "fr": "fr", "de": "de", "ar": "ar", "it": "it", "ru": "ru", "pt": "pt",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("assisted-splitter")
semaphore = asyncio.Semaphore(1)
job_lock = asyncio.Lock()
jobs: dict[str, dict] = {}
app = FastAPI(title="Qwen ASR assisted audio splitter", docs_url=None, redoc_url=None)


def probe_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=True,
    )
    duration = float(result.stdout.strip())
    if not duration or duration <= 0:
        raise ValueError("音频时长无效")
    return duration


def transcode_chunk(source: Path, output: Path, start: float, duration: float) -> None:
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source),
            "-map", "0:a:0", "-vn",
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-y", str(output),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )


async def wait_for_job(job_id: str, request: Request, progress_only: bool = False) -> dict:
    last = None
    last_update = time.monotonic()
    while True:
        if await request.is_disconnected():
            raise HTTPException(status_code=499, detail="客户端已断开；后台任务仍在继续，可稍后继续等待")
        async with job_lock:
            job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="找不到该后台任务")
        state = {key: value for key, value in job.items() if key not in ("result", "workdir", "task")}
        if state != last or time.monotonic() - last_update >= 2:
            last = state
            last_update = time.monotonic()
            yield json.dumps({"state": state}, ensure_ascii=False).encode() + b"\n"
        if job["status"] in ("completed", "failed"):
            if job["status"] == "failed":
                raise HTTPException(status_code=422, detail=job.get("error", "识别失败"))
            if not progress_only:
                yield json.dumps(job["result"], ensure_ascii=False).encode()
            return
        await asyncio.sleep(0.4)


def page_with_result(job: dict, page_url: str = "#") -> str:
    message = "后台识别已完成，返回 ASR Studio 查看结果。"
    if job["status"] == "failed":
        message = "后台识别失败，返回 ASR Studio 查看原因或继续查询。"
    return (
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
        "<title>Qwen ASR 后台任务</title><style>body{font-family:system-ui;max-width:620px;margin:12vh auto;"
        "padding:1rem;line-height:1.65}a{display:inline-block;background:#0f766e;color:#fff;padding:.7rem 1rem;"
        "border-radius:8px;text-decoration:none}</style><h1>Qwen ASR 后台任务</h1>"
        f"<p>{html.escape(message)}</p><a href='{html.escape(page_url, quote=True)}'>返回 ASR Studio</a>"
    )


def chunk_ranges(duration: float) -> list[tuple[float, float]]:
    ranges = []
    start = 0.0
    while start < duration - 0.01:
        end = min(duration, start + CHUNK_SECONDS)
        ranges.append((start, end))
        start = end
    return ranges


async def transcribe_chunks(source: Path, workdir: Path, context: str, language: str, job: dict) -> dict:
    try:
        duration = await run_in_threadpool(probe_duration, source)
        job["duration"] = duration
        timings = chunk_ranges(duration)
        job.update(total=len(timings), phase="transcribing")

        results = []
        detected_languages = []
        for index, (start, end) in enumerate(timings, 1):
            job["current"] = index
            job["phase"] = "transcribing"
            chunk_path = workdir / f"chunk-{index:03d}.wav"
            try:
                await run_in_threadpool(transcode_chunk, source, chunk_path, start, end - start)
                actual_duration = await run_in_threadpool(probe_duration, chunk_path)
                actual_end = end if end >= duration - 0.1 else start + actual_duration
                data = {"model": MODEL, "response_format": "json"}
                api_language = LANGUAGE_CODES.get(language)
                if api_language:
                    data["language"] = api_language
                if context.strip():
                    data["prompt"] = context.strip()
                logger.info("Assisted job chunk %d/%d: %0.1fs-%0.1fs", index, len(timings), start, actual_end)
                timeout = httpx.Timeout(UPSTREAM_TIMEOUT, connect=10.0, write=60.0)
                try:
                    with httpx.Client(timeout=timeout, proxy=None, trust_env=False) as client:
                        audio = chunk_path.read_bytes()
                        for attempt in range(3):
                            response = client.post(
                                UPSTREAM_URL, data=data,
                                files={"file": (chunk_path.name, audio, "audio/wav")},
                                headers={"Authorization": "Bearer local"},
                            )
                            if response.status_code < 500 or attempt == 2:
                                break
                            response.close()
                            time.sleep(1)
                except httpx.HTTPError as error:
                    raise RuntimeError(f"第 {index}/{len(timings)} 段无法连接本地模型：{error}") from error
                if response.status_code >= 400:
                    if "HAVE_NO_WORDS" in response.text:
                        results.append({"text": "", "language": "auto", "end": actual_end})
                        continue
                    reason = f"第 {index}/{len(timings)} 段识别失败（HTTP {response.status_code}）"
                    try:
                        body = response.json()
                        if isinstance(body, dict) and isinstance(body.get("detail"), str):
                            reason += f"：{body['detail']}"
                    except ValueError:
                        pass
                    raise RuntimeError(reason)
                try:
                    body = response.json()
                except ValueError as error:
                    raise RuntimeError(f"第 {index}/{len(timings)} 段返回了无效响应") from error
                text = body.get("text", "") if isinstance(body, dict) else ""
                text = re.sub(r"language\s+[^<]+<asr_text>", " ", text) if "<asr_text>" in text else text
                result = {
                    "text": text.strip() if isinstance(text, str) else "",
                    "language": str(body.get("language", "auto")) if isinstance(body, dict) else "auto",
                    "end": actual_end,
                }
                results.append(result)
                if result["language"] not in ("", "auto"):
                    detected_languages.append(result["language"])
            finally:
                chunk_path.unlink(missing_ok=True)

        segments = []
        for index, (start, end), result in zip(
            range(1, len(timings) + 1), timings, results
        ):
            if result["text"]:
                segments.append({
                    "id": f"chunk-{index}",
                    "text": result["text"],
                    "start": start,
                    "end": result["end"],
                })
        if not segments:
            return {
                "missing_speech": True,
                "body": {"text": "", "language": "auto", "segments": []},
            }
        return {
            "missing_speech": False,
            "body": {
                "text": "\n\n".join(result["text"] for result in results if result["text"]),
                "language": detected_languages[0] if detected_languages else "auto",
                "segments": segments,
                "duration": duration,
            },
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


async def run_job(job_id: str, source: Path, workdir: Path, prompt: str, language: str) -> None:
    job = jobs[job_id]
    job["task"] = asyncio.current_task()
    try:
        async with semaphore:
            job["phase"] = "transcribing"
            result = await transcribe_chunks(source, workdir, prompt, language, job)
        job.update(
            status="failed" if result["missing_speech"] else "completed",
            phase="finished",
            finished_at=time.time(),
            result=result["body"],
        )
        trim_finished_jobs()
        logger.info("Assisted job %s completed", job_id)
    except Exception as error:
        logger.exception("Assisted job %s failed", job_id)
        job.update(status="failed", phase="finished", finished_at=time.time(), error=str(error) or "后台识别失败")
        shutil.rmtree(workdir, ignore_errors=True)


def trim_finished_jobs() -> None:
    finished = [(job.get("finished_at") or 0, job_id) for job_id, job in jobs.items()
                if job["status"] in ("completed", "failed")]
    for _, job_id in sorted(finished)[:-20]:
        jobs.pop(job_id, None)


@app.get("/health")
async def health():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise HTTPException(status_code=503, detail="FFmpeg unavailable")
    return {"status": "ok", "chunk_seconds": CHUNK_SECONDS, "upstream": UPSTREAM_URL}


@app.post("/v1/audio/transcriptions")
async def transcribe_with_splitter(
    request: Request,
    file: UploadFile = File(...),
    model: str = Form(MODEL),
    language: str = Form("auto"),
    prompt: str = Form(""),
    response_format: str = Form("json"),
):
    requested_job_id = request.query_params.get("job_id")
    if requested_job_id:
        job = jobs.get(requested_job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="找不到该后台任务")
        if job["status"] == "failed":
            raise HTTPException(status_code=422, detail=job.get("error", "识别失败"))
        if job["status"] == "completed":
            return Response(
                json.dumps(job["result"], ensure_ascii=False),
                media_type="application/json",
            )
        return StreamingResponse(
            wait_for_job(requested_job_id, request),
            media_type="application/x-ndjson",
            headers={"X-ASR-Job-ID": requested_job_id, "Access-Control-Expose-Headers": "X-ASR-Job-ID"},
        )
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="不支持该音频格式")

    workdir = Path(tempfile.mkdtemp(prefix="qwen-assisted-"))
    uploaded = workdir / f"source{suffix}"
    job_id = uuid.uuid4().hex
    job = {
        "status": "processing",
        "current": 0,
        "total": 0,
        "model": model,
        "chunk_seconds": CHUNK_SECONDS,
    }
    async with job_lock:
        jobs[job_id] = job
    try:
        try:
            with uploaded.open("wb") as output:
                size = 0
                while data := await file.read(1024 * 1024):
                    size += len(data)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="音频超过后台切片上限")
                    output.write(data)
        finally:
            await file.close()
        job.update(phase="starting")
        logger.info("Request received: file=%r bytes=%d model=%r", file.filename, size, model)
        asyncio.create_task(run_job(job_id, uploaded, workdir, prompt, language))
        logger.info("Request completed")
        return StreamingResponse(
            wait_for_job(job_id, request),
            media_type="application/x-ndjson",
            headers={"X-ASR-Job-ID": job_id, "Access-Control-Expose-Headers": "X-ASR-Job-ID"},
        )
    except HTTPException:
        job.update(status="failed", error="音频无法处理")
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    except (subprocess.CalledProcessError, ValueError, OSError) as error:
        job.update(status="failed", error="无法读取音频")
        shutil.rmtree(workdir, ignore_errors=True)
        message = "无法读取音频；请确认文件未损坏且包含音轨"
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            message += f"（FFmpeg：{error.stderr.decode(errors='replace').strip()[:300]}）"
        raise HTTPException(status_code=422, detail=message) from error
    except RuntimeError as error:
        job.update(status="failed", error=str(error))
        shutil.rmtree(workdir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=str(error)) from error


async def wait_for_job_result(job_id: str) -> dict:
    return await run_in_threadpool(lambda: asyncio.run(_wait_for_job_result(job_id)))


async def _wait_for_job_result(job_id: str) -> dict:
    while True:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="找不到该后台任务")
        if job["status"] == "failed":
            raise HTTPException(status_code=422, detail=job.get("error", "识别失败"))
        if job["status"] == "completed":
            return job["result"]
        await asyncio.sleep(1)


@app.get("/v1/jobs/{job_id}")
async def get_job(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到该后台任务")
    return {key: value for key, value in job.items() if key not in ("result", "workdir", "task")}


@app.get("/v1/jobs/{job_id}/events")
async def get_job_events(job_id: str, request: Request):
    return StreamingResponse(wait_for_job(job_id, request, progress_only=True), media_type="application/x-ndjson")


@app.get("/v1/jobs/{job_id}/page", response_class=HTMLResponse)
async def get_job_page(job_id: str, page: str = ""):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到该后台任务或任务记录已过期")
    return HTMLResponse(page_with_result(job, page or "#"), headers={"Cache-Control": "no-store"})


@app.get("/v1/jobs/{job_id}/result")
async def get_job_result(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到该后台任务")
    if job["status"] == "failed":
        raise HTTPException(status_code=422, detail=job.get("error", "识别失败"))
    if job["status"] != "completed":
        raise HTTPException(status_code=409, detail="后台任务尚未完成")
    return job["result"]


