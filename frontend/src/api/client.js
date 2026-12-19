/**
 * Centralized API client for TestSphere.
 * All requests go through here — auth token is injected automatically.
 */

import { runDefaults } from './preferences';

const configuredApi = import.meta.env.VITE_API_URL || '';
// Local development uses Vite's /api and /ws proxies on the page's own origin.
const BASE_URL = import.meta.env.DEV && configuredApi === 'http://localhost:8000' ? '' : configuredApi;

class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

async function request(path, options = {}) {
  const { timeoutMs, ...fetchOptions } = options;
  const token = localStorage.getItem('ts_token');
  const headers = {
    ...(fetchOptions.body && !(fetchOptions.body instanceof FormData)
      ? { 'Content-Type': 'application/json' }
      : {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...fetchOptions.headers,
  };

  let controller;
  let timerId;
  let timedOut = false;
  let signal = fetchOptions.signal;

  if (timeoutMs && timeoutMs > 0) {
    controller = new AbortController();
    if (fetchOptions.signal) {
      if (fetchOptions.signal.aborted) {
        controller.abort();
      } else {
        fetchOptions.signal.addEventListener('abort', () => controller.abort(), { once: true });
      }
    }
    signal = controller.signal;
    timerId = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
  }

  let response;
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      ...fetchOptions,
      headers,
      signal,
      body: fetchOptions.body instanceof FormData
        ? fetchOptions.body
        : fetchOptions.body
        ? JSON.stringify(fetchOptions.body)
        : undefined,
    });
  } catch (err) {
    if (err?.name === 'AbortError' && timedOut) {
      throw new ApiError(
        'Test plan generation timed out on the client (HTTP 504). Try narrowing your requirements or retrying shortly.',
        504,
        null
      );
    }
    throw err;
  } finally {
    if (timerId) clearTimeout(timerId);
  }

  if (response.status === 204) return null;
  let data;
  const ct = response.headers.get('Content-Type') || '';
  if (ct.includes('application/json')) {
    data = await response.json();
  } else {
    data = await response.text();
  }

  if (!response.ok) {
    const msg = data?.detail || data?.message || `HTTP ${response.status}`;
    const retryAfter = response.headers.get('Retry-After');
    const errText = typeof msg === 'string' ? msg : JSON.stringify(msg);
    const fullMsg =
      response.status === 429 && retryAfter && !errText.includes(retryAfter)
        ? `${errText} (Retry after ~${retryAfter}s)`
        : errText;
    throw new ApiError(fullMsg, response.status, data);
  }

  return data;
}

const get  = (path, options)  => request(path, { ...options, method: 'GET' });
const post = (path, body, options) => request(path, { ...options, method: 'POST', body });
const patch = (path, body, options) => request(path, { ...options, method: 'PATCH', body });
const del  = (path, options)  => request(path, { ...options, method: 'DELETE' });

// ── Auth ────────────────────────────────────────────────────────────────────
export const authApi = {
  register: (data) => post('/api/auth/register', data),
  login:    (data) => post('/api/auth/login', data),
  me:       ()     => get('/api/auth/me'),
};

// ── Projects ────────────────────────────────────────────────────────────────
export const projectsApi = {
  list:      (search) => get(`/api/projects${search ? `?search=${encodeURIComponent(search)}` : ''}`),
  create:    (data)   => post('/api/projects', data),
  get:       (id)     => get(`/api/projects/${id}`),
  update:    (id, d)  => patch(`/api/projects/${id}`, d),
  delete:    (id)     => del(`/api/projects/${id}`),
  dashboard: ()       => get('/api/projects/dashboard'),
};

// ── Project Analysis (Phase 1) ──────────────────────────────────────────────
export const projectAnalysisApi = {
  analyzeAndCreate: (data) =>
    post('/api/projects/analyze-and-create', data, { timeoutMs: 120000 }),
  analyzeExisting: (projectId, data = {}) =>
    post(`/api/projects/${projectId}/analyze`, data, { timeoutMs: 120000 }),
  getLatest: (projectId) =>
    get(`/api/projects/${projectId}/analysis`),
  history: (projectId) =>
    get(`/api/projects/${projectId}/analysis/history`),
  downloadUrl: (projectId, fmt) =>
    `${BASE_URL}/api/projects/${projectId}/analysis/download/${fmt}`,
  async download(projectId, fmt) {
    const response = await fetch(this.downloadUrl(projectId, fmt), {
      headers: { Authorization: `Bearer ${localStorage.getItem('ts_token') || ''}` },
    });
    if (!response.ok) {
      throw new Error((await response.json().catch(() => ({}))).detail || `Failed to download ${fmt.toUpperCase()} report`);
    }
    return response.blob();
  },
};

// ── Uploads ─────────────────────────────────────────────────────────────────
export const uploadsApi = {
  upload: (file, onProgress) => {
    const formData = new FormData();
    formData.append('file', file);
    // Use XMLHttpRequest for progress tracking
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const token = localStorage.getItem('ts_token');
      xhr.open('POST', `${BASE_URL}/api/uploads`);
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && onProgress) {
          onProgress(Math.round((e.loaded / e.total) * 100));
        }
      };
      xhr.onload = () => {
        try {
          const data = JSON.parse(xhr.responseText);
          if (xhr.status >= 200 && xhr.status < 300) resolve(data);
          else reject(new ApiError(data.detail || `HTTP ${xhr.status}`, xhr.status, data));
        } catch {
          reject(new ApiError('Parse error', xhr.status, xhr.responseText));
        }
      };
      xhr.onerror = () => reject(new ApiError('Network error', 0));
      xhr.send(formData);
    });
  },
  get: (id) => get(`/api/uploads/${id}`),
};

// ── Test Plans ───────────────────────────────────────────────────────────────
export const plansApi = {
  listForProject: (projectId) => get(`/api/test-plans/project/${projectId}`),
  create:         (data)      => post('/api/test-plans', data),
  generate:       (data)      => post('/api/test-plans/generate', data, { timeoutMs: 130000 }),
  get:            (id)        => get(`/api/test-plans/${id}`),
  approve:        (id)        => patch(`/api/test-plans/${id}/approve`),
  updateStep:     (planId, stepId, data) => patch(`/api/test-plans/${planId}/steps/${stepId}`, data),
  generateCode:   (planId)    => post(`/api/test-plans/${planId}/generate-code`),
  delete:         (id)        => del(`/api/test-plans/${id}`),
};

// ── Test Runs ────────────────────────────────────────────────────────────────
export const runsApi = {
  securityCategories: () => get('/api/test-runs/security/categories'),
  listForProject: (projectId, limit = 20, offset = 0) =>
    get(`/api/test-runs/project/${projectId}?limit=${limit}&offset=${offset}`),
  create:  (data) => post('/api/test-runs', { ...runDefaults(), ...data }),
  get:     (id)   => get(`/api/test-runs/${id}`),
  cancel:  (id)   => post(`/api/test-runs/${id}/cancel`),
};

// ── Artifacts ────────────────────────────────────────────────────────────────
export const artifactsApi = {
  listForRun:  (runId) => get(`/api/artifacts/run/${runId}`),
  get:         (id)    => get(`/api/artifacts/${id}`),
  downloadUrl: (id)    => `${BASE_URL}/api/artifacts/${id}/download`,
  async download(id) {
    const response = await fetch(this.downloadUrl(id), {headers:{Authorization:'Bearer '+localStorage.getItem('ts_token')}});
    if (!response.ok) throw new Error((await response.json().catch(()=>({}))).detail || 'Download failed');
    return response.blob();
  },
};

// ── WebSocket ────────────────────────────────────────────────────────────────
export function connectRunSocket(runId, onMessage, onClose) {
  const token = localStorage.getItem('ts_token');
  let wsUrl;
  if (BASE_URL.startsWith('http')) {
    wsUrl = `${BASE_URL.replace(/^http/, 'ws')}/ws/run/${runId}?token=${token || ''}`;
  } else if (typeof window !== 'undefined' && window.location?.host) {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    wsUrl = `${proto}//${window.location.host}${BASE_URL}/ws/run/${runId}?token=${token || ''}`;
  } else {
    wsUrl = `ws://localhost:8000/ws/run/${runId}?token=${token || ''}`;
  }

  let ws;
  try {
    ws = new WebSocket(wsUrl);
  } catch {
    onClose?.();
    return { close: () => {} };
  }

  ws.onmessage = (e) => {
    try {
      onMessage(JSON.parse(e.data));
    } catch {
      // ignore parse errors
    }
  };

  ws.onclose = () => onClose?.();
  ws.onerror = () => {
    try { ws.close(); } catch {
      /* ignore close errors on teardown */
    }
  };

  return ws;
}

export { ApiError };
export default { authApi, projectsApi, uploadsApi, plansApi, runsApi, artifactsApi };

export const autonomousApi = {
  latest: project => get(`/api/projects/${project}/strategies/latest`),
  generate: project => post(`/api/projects/${project}/strategies`, {}, { timeoutMs: 150000 }),
  review: (project, strategy, action, data) =>
    post(`/api/projects/${project}/strategies/${strategy}/${action}`, data),
};
