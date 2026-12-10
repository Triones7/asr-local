export type LinkJobState = {
  id: string;
  status: 'queued' | 'downloading' | 'transcribing' | 'completed' | 'failed' | 'cancelled';
  phase: string;
  source_url?: string;
  current?: number;
  total?: number;
  download_percent?: number;
  download_bytes?: number;
  audio_bytes?: number;
  created_at?: number;
  finished_at?: number;
  output_path?: string;
  output_error?: string;
  error?: string;
};

export type LinkTranscript = {
  text: string;
  language?: string;
  segments?: Array<{
    id?: string;
    text: string;
    start?: number;
    end?: number;
  }>;
  duration?: number;
};

type StreamEvent = {
  state?: LinkJobState;
  text?: string;
  language?: string;
  segments?: LinkTranscript['segments'];
};

const JOB_STORAGE_KEY = 'asr-studio-link-job';

export const saveActiveLinkJob = (jobId: string) => {
  window.sessionStorage.setItem(JOB_STORAGE_KEY, jobId);
};

export const loadActiveLinkJob = () => {
  return window.sessionStorage.getItem(JOB_STORAGE_KEY);
};

export const clearActiveLinkJob = () => {
  window.sessionStorage.removeItem(JOB_STORAGE_KEY);
};

const parseNdjson = (buffer: string) => {
  const lines = buffer.split('\n');
  return {
    remainder: lines.pop() ?? '',
    records: lines
      .filter((line) => line.trim())
      .map((line) => JSON.parse(line) as StreamEvent),
  };
};

const fetchJson = async (path: string, options?: RequestInit) => {
  const response = await fetch(path, { ...options, cache: 'no-store' });
  if (!response.ok) {
    let message = `服务返回 HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) {
        message = body.detail;
      }
    } catch {
      // Keep the HTTP status when the backend does not return JSON.
    }
    throw new Error(message);
  }
  return response;
};

export const getLinkJob = async (jobId: string) => {
  const response = await fetchJson(`/links/v1/links/${encodeURIComponent(jobId)}`);
  return (await response.json()) as LinkJobState;
};

export const getLinkResult = async (jobId: string) => {
  const response = await fetchJson(`/links/v1/links/${encodeURIComponent(jobId)}/result`);
  return (await response.json()) as { state: LinkJobState; result: LinkTranscript };
};

export async function* streamLinkEvents(
  path: string,
  options?: RequestInit,
  isCancelled?: () => boolean,
): AsyncGenerator<StreamEvent> {
  const response = await fetchJson(path, options);
  if (!response.body) {
    throw new Error('浏览器无法读取链接任务进度');
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (!isCancelled?.()) {
      const { done, value } = await reader.read();
      if (done) {
        buffer += decoder.decode();
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const parsed = parseNdjson(buffer);
      buffer = parsed.remainder;
      for (const event of parsed.records) {
        yield event;
      }
    }
    const last = parseNdjson(`${buffer}\n`);
    for (const event of last.records) {
      yield event;
    }
  } finally {
    reader.releaseLock();
  }
}

export const createLinkJob = (
  input: { url: string; language: string; prompt: string },
  isCancelled: () => boolean,
) => {
  return streamLinkEvents(
    '/links/v1/links',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    },
    isCancelled,
  );
};

export const resumeLinkJob = (jobId: string, isCancelled: () => boolean) => {
  return streamLinkEvents(`/links/v1/links/${encodeURIComponent(jobId)}/events`, {}, isCancelled);
};

export const cancelLinkJob = async (jobId: string) => {
  const response = await fetchJson(`/links/v1/links/${encodeURIComponent(jobId)}`, { method: 'DELETE' });
  return (await response.json()) as LinkJobState;
};

export const describeLinkState = (state: LinkJobState | null) => {
  if (!state) {
    return '等待输入可访问的视频链接';
  }
  if (state.status === 'queued') {
    return '排队等待本地下载器';
  }
  if (state.phase === 'extracting') {
    return '下载完成，正在提取音频';
  }
  if (state.status === 'downloading') {
    return typeof state.download_percent === 'number'
      ? `正在下载音视频 · ${state.download_percent.toFixed(1)}%`
      : '正在解析和下载音视频';
  }
  if (state.status === 'transcribing') {
    return state.total
      ? `正在本地识别 · 第 ${state.current ?? 0}/${state.total} 段`
      : '下载完成，准备切片识别';
  }
  if (state.status === 'completed') {
    return '下载和本地识别已完成';
  }
  if (state.status === 'cancelled') {
    return '任务已取消';
  }
  if (state.status === 'failed') {
    return state.error || '链接任务失败';
  }
  return '正在处理链接任务';
};
