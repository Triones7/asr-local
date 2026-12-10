import type { Theme } from '../types';

export const parsePersistedBooleanDefaultFalse = (storedValue: string | null) => storedValue === 'true';

export const parsePersistedBooleanDefaultTrue = (storedValue: string | null) => storedValue !== 'false';

export const parseTheme = (storedValue: string | null): Theme => {
  return storedValue === 'dark' ? 'dark' : 'light';
};

export const parsePersistedLocalApiUrl = (storedValue: string | null, pageOrigin: string) => {
  try {
    const stored = new URL(storedValue || '', pageOrigin);
    const isLocalEndpoint =
      stored.origin === pageOrigin &&
      (stored.pathname === '/api/v1/audio/transcriptions' ||
        stored.pathname === '/assisted/v1/audio/transcriptions');
    if (!isLocalEndpoint) {
      return storedValue || '';
    }
    const next = new URL('/assisted/v1/audio/transcriptions', pageOrigin);
    for (const key of ['model', 'base_url', 'baseURL']) {
      if (stored.searchParams.has(key)) {
        next.searchParams.set(key, stored.searchParams.get(key) || '');
      }
    }
    return next.toString();
  } catch {
    return storedValue || '';
  }
};

export const createEnumParser = <T extends Record<string, string>>(values: T, fallback: T[keyof T]) => {
  return (storedValue: string | null) =>
    Object.values(values).includes(storedValue as T[keyof T]) ? (storedValue as T[keyof T]) : fallback;
};
