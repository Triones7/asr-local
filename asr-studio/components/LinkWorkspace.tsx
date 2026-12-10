import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { DownloadIcon } from './icons/DownloadIcon';
import { LoaderIcon } from './icons/LoaderIcon';
import { ResultDisplay } from './ResultDisplay';
import {
  cancelLinkJob,
  clearActiveLinkJob,
  createLinkJob,
  describeLinkState,
  getLinkJob,
  getLinkResult,
  loadActiveLinkJob,
  resumeLinkJob,
  saveActiveLinkJob,
  type LinkJobState,
  type LinkTranscript,
} from '../services/linkDownloader';
import {
  downloadTranscriptExport,
  type TranscriptExportFormat,
} from '../services/transcriptionExport';
import { AsrProvider, type Language } from '../types';

type LinkWorkspaceProps = {
  language: Language;
  context: string;
  disabled?: boolean;
  notify: (message: string, type: 'error' | 'success') => void;
};

const isRunning = (status: LinkJobState['status'] | undefined) =>
  status === 'queued' || status === 'downloading' || status === 'transcribing';

const sourceName = (url: string) => {
  try {
    const host = new URL(url).hostname.replace(/^www\./, '');
    return `${host}-link`;
  } catch {
    return 'link-audio';
  }
};

const formatBytes = (bytes?: number) => {
  if (!bytes) return '';
  return bytes >= 1024 ** 2
    ? `${(bytes / 1024 ** 2).toFixed(1)} MiB`
    : `${Math.round(bytes / 1024)} KiB`;
};

const formatDuration = (seconds?: number) => {
  if (!seconds) return '';
  const total = Math.round(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  return hours ? `${hours} 小时 ${minutes} 分钟` : `${minutes} 分 ${total % 60} 秒`;
};

export const LinkWorkspace: React.FC<LinkWorkspaceProps> = ({
  language,
  context,
  disabled = false,
  notify,
}) => {
  const [url, setUrl] = useState('');
  const [jobId, setJobId] = useState<string | null>(() => loadActiveLinkJob());
  const [jobState, setJobState] = useState<LinkJobState | null>(null);
  const [transcript, setTranscript] = useState<LinkTranscript | null>(null);
  const [editedText, setEditedText] = useState('');
  const [finishedSeconds, setFinishedSeconds] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [savedJobId, setSavedJobId] = useState<string | null>(null);
  const transcriptRef = useRef<LinkTranscript | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);
  const cancelledRef = useRef(false);
  const wasRunningRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      cancelledRef.current = true;
    };
  }, []);

  const applyFinalResult = useCallback((result: LinkTranscript, state: LinkJobState) => {
    transcriptRef.current = result;
    setTranscript(result);
    setEditedText(result.text || '');
    setJobState(state);
    setError('');
    setFinishedSeconds(
      state.finished_at && state.created_at
        ? Math.max(0, state.finished_at - state.created_at)
        : null,
    );
    saveActiveLinkJob(state.id);
  }, []);

  const followJob = useCallback(
    async (id: string) => {
      cancelledRef.current = false;
      setIsConnecting(true);
      try {
        for await (const event of resumeLinkJob(id, () => cancelledRef.current)) {
          if (!mountedRef.current) return;
          if (event.state) {
            setJobState(event.state);
            if (event.state.status === 'failed') {
              setError(event.state.error || '链接任务失败');
            }
            wasRunningRef.current = isRunning(event.state.status);
          }
          if (typeof event.text === 'string') {
            const state = event.state ?? (await getLinkJob(id));
            applyFinalResult({ text: event.text, language: event.language, segments: event.segments }, state);
            if (wasRunningRef.current) {
              notify('链接音频已完成本地转写', 'success');
            }
          }
        }
        if (mountedRef.current) {
          const state = await getLinkJob(id);
          setJobState(state);
          if (state.status === 'completed' && !transcriptRef.current) {
            const saved = await getLinkResult(id);
            applyFinalResult(saved.result, saved.state);
          }
          if (state.status === 'failed') {
            setError(state.error || '链接任务失败');
          }
        }
      } catch (reason) {
        if (!mountedRef.current || cancelledRef.current) return;
        setError(reason instanceof Error ? reason.message : '无法连接下载服务');
      } finally {
        if (mountedRef.current) setIsConnecting(false);
      }
    },
    [applyFinalResult, notify],
  );

  useEffect(() => {
    if (!jobId) return undefined;
    void followJob(jobId);
    return () => {
      cancelledRef.current = true;
    };
    // The stored task is resumed only when the page opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const save = () => {
      if (jobState?.source_url) {
        sessionStorage.setItem(`asr-link-draft:${jobState.id}`, editedText);
      }
    };
    save();
    window.addEventListener('pagehide', save);
    return () => window.removeEventListener('pagehide', save);
  }, [editedText, jobState?.id, jobState?.source_url]);

  useEffect(() => {
    const saved = jobId ? sessionStorage.getItem(`asr-link-draft:${jobId}`) : null;
    if (saved) {
      setEditedText(saved);
    }
  }, [jobId]);

  const start = async () => {
    const candidate = url.trim();
    if (!candidate) {
      notify('请先粘贴视频页面链接', 'error');
      return;
    }
    cancelledRef.current = true;
    setError('');
    setTranscript(null);
    transcriptRef.current = null;
    setEditedText('');
    setFinishedSeconds(null);
    setJobState(null);
    setSavedJobId(null);
    setJobState({ id: '', status: 'queued', phase: 'queued' });
    setIsConnecting(true);
    let newJobId: string | null = null;
    try {
      for await (const event of createLinkJob({ url: candidate, language, prompt: context }, () => false)) {
        if (!mountedRef.current) return;
        if (event.state) {
          setJobState(event.state);
          if (!newJobId) {
            newJobId = event.state.id;
            setJobId(newJobId);
            saveActiveLinkJob(newJobId);
          }
        }
        if (typeof event.text === 'string' && newJobId) {
          const state = event.state ?? (await getLinkJob(newJobId));
          applyFinalResult({ text: event.text, language: event.language, segments: event.segments }, state);
          notify('链接音频已完成本地转写', 'success');
        }
      }
    } catch (reason) {
      if (!mountedRef.current) return;
      const message = reason instanceof Error ? reason.message : '链接任务失败';
      setError(message);
    } finally {
      if (mountedRef.current) setIsConnecting(false);
    }
  };

  const stop = async () => {
    if (!jobId) return;
    try {
      const state = await cancelLinkJob(jobId);
      setJobState(state);
      notify('已请求取消链接任务', 'success');
    } catch (reason) {
      notify(reason instanceof Error ? reason.message : '取消任务失败', 'error');
    }
  };

  const reset = () => {
    cancelledRef.current = true;
    clearActiveLinkJob();
    setJobId(null);
    setJobState(null);
    setTranscript(null);
    transcriptRef.current = null;
    setEditedText('');
    setFinishedSeconds(null);
    setError('');
    setSavedJobId(null);
    setUrl('');
  };

  const statusText = useMemo(() => describeLinkState(jobState), [jobState]);
  const busy = isRunning(jobState?.status) || isConnecting;
  const downloadPercent = jobState?.download_percent;
  const transcribePercent = jobState?.total ? ((jobState.current ?? 0) / jobState.total) * 100 : null;
  const percent = jobState?.status === 'transcribing' ? transcribePercent : downloadPercent;
  const canExport = Boolean(editedText) && !busy;
  const [exportFormat, setExportFormat] = useState<TranscriptExportFormat>('txt');

  const exportText = () => {
    if (!canExport) return;
    if (!editedText) return;
    const saved = jobId && jobId === savedJobId;
    const segmentPrefix = editedText.startsWith(transcriptRef.current?.text || '') ? '' : 'edited-';
    downloadTranscriptExport(exportFormat, {
      transcription: editedText,
      detectedLanguage: transcript?.language || 'auto',
      segments: transcript?.segments?.map((segment, index) => ({
        id: `${segmentPrefix}${segment.id || `link-${index + 1}`}`,
        text: segment.text,
        startTime: segment.start,
        endTime: segment.end,
      })),
      fileName: sourceName(jobState?.source_url || url || 'link'),
      provider: AsrProvider.QWEN,
      createdAt: jobState?.finished_at ? jobState.finished_at * 1000 : Date.now(),
    });
    setSavedJobId(jobId);
  };

  return (
    <main className="custom-scrollbar min-h-0 w-full min-w-0 flex-1 overflow-y-auto py-3">
      <div className="mx-auto grid min-w-0 max-w-[1200px] grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1fr)_22rem] xl:gap-4">
        <section className="flex min-w-0 flex-col gap-3">
          <div className="surface-panel min-w-0 p-4 sm:p-5">
            <div className="flex items-center gap-2 text-content-100">
              <span className="flex h-9 w-9 items-center justify-center rounded-md bg-brand-primary/10 text-brand-primary">
                <DownloadIcon className="h-5 w-5" />
              </span>
              <div>
                <h1 className="text-base font-semibold">视频链接转写</h1>
                <p className="text-xs text-content-200">下载在本机完成，音频送入现有 Qwen3-ASR 切片服务。</p>
              </div>
            </div>
            <label className="mt-4 block text-sm font-semibold text-content-100" htmlFor="video-link">
              视频链接
            </label>
            <div className="mt-2 flex flex-col gap-2 sm:flex-row">
              <input
                id="video-link"
                type="url"
                value={url}
                onChange={(event) => setUrl(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !busy && !disabled) void start();
                }}
                disabled={busy || disabled}
                placeholder="粘贴小红书、B 站或其他 yt-dlp 支持的视频链接"
                autoComplete="off"
                className="surface-inset min-h-10 min-w-0 flex-1 px-3 text-sm text-content-100 outline-none focus:ring-2 focus:ring-brand-primary/25 disabled:cursor-not-allowed disabled:opacity-60"
              />
              <button
                type="button"
                onClick={() => void start()}
                disabled={busy || disabled}
                className="min-h-10 rounded-md bg-brand-primary px-4 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-60"
              >
                下载并转写
              </button>
            </div>
            <p className="mt-2 text-xs leading-5 text-content-200">
              支持小红书、B 站及 yt-dlp 可识别的其他视频页面；普通网页和内网地址会被拒绝。不会读取浏览器 Cookie。
            </p>
          </div>
          <ResultDisplay
            transcription={editedText}
            detectedLanguage={transcript?.language || ''}
            isLoading={busy}
            loadingStatus={statusText}
            elapsedTime={finishedSeconds}
            segments={transcript?.segments?.map((segment, index) => ({
              id: segment.id || `link-${index + 1}`,
              text: segment.text,
              startTime: segment.start,
              endTime: segment.end,
            }))}
            sourceFileName={sourceName(url)}
            provider={AsrProvider.QWEN}
            disabled={busy}
            onTranscriptionChange={setEditedText}
            onSaveTranscription={async () => false}
          />
        </section>
        <aside className="flex min-w-0 flex-col gap-3">
          <div className="surface-panel p-4">
            <div className="flex items-center justify-between gap-3">
              <p className="eyebrow">任务进度</p>
              {isConnecting ? <LoaderIcon color="var(--color-brand-primary)" className="h-5" /> : null}
            </div>
            <p className="mt-3 text-sm font-semibold leading-6 text-content-100">
              {jobState?.status === 'failed'
                ? '链接处理失败'
                : jobState?.status === 'completed'
                  ? '下载和识别已完成'
                  : statusText}
            </p>
            {jobId ? <p className="mt-1 font-mono text-[11px] text-content-200">任务 {jobId.slice(0, 8)}</p> : null}
            {percent != null && (
              <div className="mt-3">
                <div className="h-2 overflow-hidden rounded-full bg-base-300">
                  <div className="h-full rounded-full bg-brand-primary transition-all" style={{ width: `${Math.min(100, percent)}%` }} />
                </div>
                <p className="mt-1 text-right font-mono text-xs text-content-200">{percent.toFixed(1)}%</p>
              </div>
            )}
            <dl className="mt-3 grid grid-cols-2 gap-2 text-xs">
              <div className="rounded-md bg-base-100 p-2">
                <dt className="text-content-200">下载量</dt>
                <dd className="mt-1 font-mono text-content-100">{formatBytes(jobState?.download_bytes || jobState?.audio_bytes) || '—'}</dd>
              </div>
              <div className="rounded-md bg-base-100 p-2">
                <dt className="text-content-200">识别分段</dt>
                <dd className="mt-1 font-mono text-content-100">
                  {jobState?.total ? `${jobState.current ?? 0} / ${jobState.total}` : '—'}
                </dd>
              </div>
            </dl>
            {transcript?.duration ? (
              <p className="mt-3 text-xs text-content-200">音频时长：{formatDuration(transcript.duration)}</p>
            ) : null}
            {error ? (
              <div className="mt-3 rounded-md border border-red-300/50 bg-red-500/10 p-2 text-xs leading-5 text-red-700 dark:text-red-300">
                {error}
              </div>
            ) : null}
            {jobState?.output_error ? (
              <p className="mt-2 text-xs text-content-200">识别已完成，但文稿文件保存失败；可以继续在页面编辑并导出。</p>
            ) : null}
            <div className="mt-4 flex flex-wrap gap-2">
              {busy && jobId ? (
                <button type="button" onClick={() => void stop()} className="surface-inset px-3 py-2 text-xs font-semibold text-content-100">
                  取消任务
                </button>
              ) : null}
              {jobId && !busy ? (
                <button type="button" onClick={reset} className="surface-inset px-3 py-2 text-xs font-semibold text-content-100">
                  新建任务
                </button>
              ) : null}
            </div>
          </div>
          <div className="surface-panel p-4">
            <p className="eyebrow">导出文稿</p>
            <div className="mt-3 flex gap-2">
              <select
                value={exportFormat}
                onChange={(event) => setExportFormat(event.target.value as TranscriptExportFormat)}
                disabled={!canExport}
                className="surface-inset min-w-0 flex-1 px-2 py-2 text-xs text-content-100"
              >
                <option value="txt">TXT</option>
                <option value="md">Markdown</option>
                <option value="json">JSON</option>
                <option value="srt">SRT</option>
                <option value="vtt">VTT</option>
              </select>
              <button
                type="button"
                onClick={exportText}
                disabled={!canExport}
                className="rounded-md bg-content-100 px-3 py-2 text-xs font-semibold text-base-200 disabled:cursor-not-allowed disabled:opacity-50"
              >
                导出
              </button>
            </div>
            <p className="mt-2 text-xs leading-5 text-content-200">
              文稿可在左侧直接编辑；字幕时间戳来自 60 秒切片边界。
            </p>
          </div>
          <div className="surface-panel p-4 text-xs leading-6 text-content-200">
            <p className="font-semibold text-content-100">运行方式</p>
            <p>下载器随 ASR 一键启动和停止，不占用 GPU。</p>
            <p>任务在下载完成后直接进入本地切片模型，临时音频会自动清理。</p>
          </div>
        </aside>
      </div>
    </main>
  );
};
