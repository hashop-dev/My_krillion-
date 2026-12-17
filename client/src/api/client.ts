import type {
  AdvanceResponse,
  AnonymousPlayerResponse,
  ApiErrorPayload,
  CurrentSessionResponse,
  DailyChallengeResponse,
  GameMode,
  HistoryResponse,
  SessionCreateResponse,
  SubmissionResponse
} from './types';

export class RocketApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  readonly details?: Record<string, unknown>;

  constructor(status: number, payload: ApiErrorPayload) {
    super(payload.message || `Request failed (${status})`);
    this.name = 'RocketApiError';
    this.status = status;
    this.code = payload.code || 'UNKNOWN_ERROR';
    this.requestId = payload.request_id;
    this.details = payload.details;
  }
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '';

export function generateIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  // Fallback RFC4122 v4 UUID
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

async function requestJson<T>(
  path: string,
  options: {
    method?: 'GET' | 'POST';
    token?: string;
    idempotencyKey?: string;
    body?: Record<string, unknown>;
  } = {}
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json'
  };
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (options.token) {
    headers['Authorization'] = `Bearer ${options.token}`;
  }
  if (options.idempotencyKey) {
    headers['Idempotency-Key'] = options.idempotencyKey;
  }

  const response = await fetch(`${API_BASE}${path}`, {
    method: options.method ?? 'GET',
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined
  });

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }

  if (!response.ok) {
    const errPayload: ApiErrorPayload =
      parsed && typeof parsed === 'object' && 'code' in parsed
        ? (parsed as ApiErrorPayload)
        : {
            code: 'HTTP_ERROR',
            message: response.statusText || 'Unexpected server error'
          };
    throw new RocketApiError(response.status, errPayload);
  }

  return parsed as T;
}

export const rocketApi = {
  createAnonymousPlayer(): Promise<AnonymousPlayerResponse> {
    return requestJson<AnonymousPlayerResponse>('/api/v1/players/anonymous', {
      method: 'POST',
      body: {}
    });
  },

  getDailyChallenge(date?: string): Promise<DailyChallengeResponse> {
    const qs = date ? `?date=${encodeURIComponent(date)}` : '';
    return requestJson<DailyChallengeResponse>(`/api/v1/daily${qs}`);
  },

  startUnlimitedSession(token: string, idempotencyKey = generateIdempotencyKey()): Promise<SessionCreateResponse> {
    return requestJson<SessionCreateResponse>('/api/v1/sessions', {
      method: 'POST',
      token,
      idempotencyKey,
      body: { mode: 'unlimited', locale: 'en' }
    });
  },

  startDailySession(
    token: string,
    date?: string,
    idempotencyKey = generateIdempotencyKey()
  ): Promise<SessionCreateResponse> {
    return requestJson<SessionCreateResponse>('/api/v1/daily/sessions', {
      method: 'POST',
      token,
      idempotencyKey,
      body: date ? { date } : {}
    });
  },

  getCurrentSession(token: string, sessionId: string): Promise<CurrentSessionResponse> {
    return requestJson<CurrentSessionResponse>(`/api/v1/sessions/${encodeURIComponent(sessionId)}/current`, {
      method: 'GET',
      token
    });
  },

  submitAnswer(
    token: string,
    sessionId: string,
    position: number,
    answer: string,
    idempotencyKey = generateIdempotencyKey()
  ): Promise<SubmissionResponse> {
    return requestJson<SubmissionResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/questions/${position}/submissions`,
      {
        method: 'POST',
        token,
        idempotencyKey,
        body: { answer }
      }
    );
  },

  advanceSession(
    token: string,
    sessionId: string,
    expectedPosition: number,
    idempotencyKey = generateIdempotencyKey()
  ): Promise<AdvanceResponse> {
    return requestJson<AdvanceResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/advance`,
      {
        method: 'POST',
        token,
        idempotencyKey,
        body: { expected_position: expectedPosition }
      }
    );
  },

  getHistory(token: string, mode?: GameMode, limit = 10): Promise<HistoryResponse> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (mode) {
      params.set('mode', mode);
    }
    return requestJson<HistoryResponse>(`/api/v1/history?${params.toString()}`, {
      method: 'GET',
      token
    });
  }
};
