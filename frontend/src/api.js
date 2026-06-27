// Single API client for the backend. All calls go through here.

const BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000';

export function getSessionId() {
  let id = localStorage.getItem('iw_session_id');
  if (!id) {
    id = crypto.randomUUID();
    localStorage.setItem('iw_session_id', id);
  }
  return id;
}

async function req(path, opts) {
  const r = await fetch(`${BASE}${path}`, opts);
  if (!r.ok) {
    const body = await r.text().catch(() => '');
    throw new Error(`${r.status} ${r.statusText}${body ? ` — ${body}` : ''}`);
  }
  return r.status === 204 ? null : r.json();
}

const json = (method, body) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

export const api = {
  base: BASE,
  startResearch: (topic) => req('/api/research', json('POST', { topic })),
  researchStatus: (jobId) =>
    req(`/api/research/status${jobId ? `?job_id=${encodeURIComponent(jobId)}` : ''}`),
  researchResults: (topic) =>
    req(`/api/research/results?topic=${encodeURIComponent(topic)}`),
  chat: (message) => req('/api/chat', json('POST', { message, session_id: getSessionId() })),
  uploadFile: (file) => {
    const fd = new FormData();
    fd.append('file', file);
    return req('/api/upload', { method: 'POST', body: fd });
  },
  uploadUrl: (url) => req('/api/upload', json('POST', { url })),
  graph: () => req('/api/graph'),
  node: (id) => req(`/api/graph/node/${encodeURIComponent(id)}`),
  contradictions: () => req('/api/graph/contradictions'),
  memory: () => req('/api/memory'),
  trace: (rid) => req(`/api/knowledge/trace/${encodeURIComponent(rid)}`),
  health: () => req('/health'),
};
