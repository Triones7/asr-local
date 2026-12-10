import assert from 'node:assert/strict';
import { afterEach, describe, test } from 'node:test';

import {
  getAudioProcessingFallbackReason,
  getEffectiveCompressionLevel,
  isLocalAssistedAudioConfig,
  trimSilenceFromAudio,
} from '../services/audioService.ts';
import { AsrProvider, CompressionLevel, MainstreamAsrModel } from '../types.ts';

const originalWindow = globalThis.window;

afterEach(() => {
  globalThis.window = originalWindow;
});

describe('audio processing fallbacks', () => {
  test('marks skipped silence trim when audio APIs are unavailable', async () => {
    globalThis.window = {} as Window & typeof globalThis;

    const file = new File(['not-audio'], 'meeting.webm', { type: 'audio/webm' });
    const result = await trimSilenceFromAudio(file);

    assert.equal(result, file);
    assert.match(getAudioProcessingFallbackReason(result) || '', /跳过静音裁剪/);
  });

  test('auto-converts unsupported Doubao local audio to WAV before submit', () => {
    const supportedFile = new File(['audio'], 'meeting.wav', { type: 'audio/wav' });
    const unsupportedFile = new File(['audio'], 'meeting.webm', { type: 'audio/webm' });

    assert.equal(
      getEffectiveCompressionLevel(AsrProvider.DOUBAO, supportedFile, CompressionLevel.ORIGINAL),
      CompressionLevel.ORIGINAL,
    );
    assert.equal(
      getEffectiveCompressionLevel(AsrProvider.DOUBAO, unsupportedFile, CompressionLevel.ORIGINAL),
      CompressionLevel.MEDIUM,
    );
  });

  test('recognizes only the same-origin local assisted endpoint for server-side chunking', () => {
    globalThis.window = { location: { origin: 'http://127.0.0.1:8081' } } as Window & typeof globalThis;
    const config = {
      provider: AsrProvider.MAINSTREAM,
      mainstreamAsrModel: MainstreamAsrModel.CUSTOM_OPENAI_COMPATIBLE,
      mainstreamAsrCustomModelName: 'Qwen/Qwen3-ASR-0.6B',
      mainstreamAsrBaseUrl: 'http://127.0.0.1:8081/assisted/v1/audio/transcriptions',
    } as Parameters<typeof isLocalAssistedAudioConfig>[0];
    assert.equal(isLocalAssistedAudioConfig(config), true);
    assert.equal(
      isLocalAssistedAudioConfig({ ...config, mainstreamAsrBaseUrl: 'http://remote.example/v1/audio/transcriptions' }),
      false,
    );
  });
});
