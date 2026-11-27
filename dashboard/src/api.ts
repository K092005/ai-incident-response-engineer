import type { CaseMeta, GraphData, Health, IncidentDetail, IncidentSummary, LiveEvent, LiveState, LiveTimeline, SessionInfo, Timeline } from './types'

/** Error from an API call. status 0 = the server could not be reached. */
export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// The CSRF token is kept in memory only; after a reload it is fetched again from /api/auth/me.
let csrfToken: string | null = null
export const setCsrfToken = (t: string | null) => { csrfToken = t }

// Called on any 401 so the app can return to the sign-in page (set by AuthProvider).
let onUnauthorized: ((message: string) => void) | null = null
export const setUnauthorizedHandler = (fn: ((message: string) => void) | null) => { onUnauthorized = fn }

const FALLBACK: Record<number, string> = {
  400: 'The request was not accepted.',
  403: 'You do not have permission to do this.',
  404: 'Not found.',
  413: 'The request is too large.',
  429: 'Too many requests. Please wait and try again.',
  500: 'The server hit an unexpected error. Please try again.',
  502: 'The server is not reachable right now. Check that the API is running.',
  503: 'The server is temporarily unavailable. Please try again shortly.',
  504: 'The server took too long to answer. Please try again.',
}

function detailMessage(detail: unknown): string | null {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {   // FastAPI validation errors
    return detail.map(d => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : String(d))).join('; ')
  }
  return null
}

async function req<T>(path: string, init: RequestInit & { authRedirect?: boolean } = {}): Promise<T> {
  const { authRedirect = true, ...rest } = init
  const method = (rest.method ?? 'GET').toUpperCase()
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (rest.body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET' && csrfToken) headers['X-CSRF-Token'] = csrfToken
  let r: Response
  try {
    r = await fetch(path, { ...rest, method, headers, credentials: 'same-origin' })
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Check your connection and that the API is running, then try again.')
  }
  if (!r.ok) {
    let msg: string | null = null
    let fromApi = true
    try { msg = detailMessage((await r.json())?.detail) } catch { fromApi = false /* not JSON: a proxy answered, not the API */ }
    if (!fromApi && r.status >= 500) msg = 'Cannot reach the API server. Check that it is running, then try again.'
    msg = msg || FALLBACK[r.status] || `Request failed (${r.status}).`
    if (r.status === 401 && authRedirect) onUnauthorized?.(msg)
    throw new ApiError(r.status, msg)
  }
  const text = await r.text()
  return (text ? JSON.parse(text) : null) as T
}

export const errorMessage = (e: unknown) => (e instanceof Error ? e.message : String(e))
export const isNotFound = (e: unknown) => e instanceof ApiError && e.status === 404

const enc = encodeURIComponent

export const api = {
  // authentication: 401 here is an expected answer, not an expired session
  login: (email: string, password: string) =>
    req<SessionInfo>('/api/auth/login', { method: 'POST', body: JSON.stringify({ email, password }), authRedirect: false }),
  me: () => req<SessionInfo>('/api/auth/me', { authRedirect: false }),
  logout: () => req<{ signed_out: boolean }>('/api/auth/logout', { method: 'POST', authRedirect: false }),

  health: () => req<Health>('/api/health'),
  cases: (split?: string) => req<CaseMeta[]>(`/api/cases${split ? `?split=${enc(split)}` : ''}`),
  replay: (caseId: string) =>
    req<{ case_id: string; incident_ids: string[] }>(`/api/cases/${enc(caseId)}/replay`, { method: 'POST' }),
  incidents: () => req<IncidentSummary[]>('/api/incidents'),
  incident: (id: string) => req<IncidentDetail>(`/api/incidents/${enc(id)}`),
  timeline: (id: string) => req<Timeline>(`/api/incidents/${enc(id)}/timeline`),
  graph: (id: string) => req<GraphData>(`/api/incidents/${enc(id)}/graph`),
  groundTruth: (caseId: string) =>
    req<{ root_cause_service: string; fault_type: string; fault_start_time: number; split: string }>(
      `/api/cases/${enc(caseId)}/ground_truth`),
  decide: (recId: string, decision: 'approve' | 'reject', comment: string) =>
    req<{ status: string; incident_status: string }>(`/api/recommendations/${enc(recId)}/decision`, {
      method: 'POST',
      body: JSON.stringify({ decision, comment }),
    }),
  evalSummary: () => req<Record<string, unknown>>('/api/eval/summary'),
  liveStart: (caseId: string, speed: number, rcaDelaySec: number) =>
    req<LiveState>('/api/live/sessions', { method: 'POST', body: JSON.stringify({ case_id: caseId, speed, rca_delay_sec: rcaDelaySec }) }),
  liveList: () => req<LiveState[]>('/api/live/sessions'),
  liveState: (id: string) => req<LiveState>(`/api/live/sessions/${enc(id)}`),
  liveEvents: (id: string, after = -1) => req<LiveEvent[]>(`/api/live/sessions/${enc(id)}/events?after=${after}`),
  liveTimeline: (id: string) => req<LiveTimeline>(`/api/live/sessions/${enc(id)}/timeline`),
  liveStop: (id: string) => req<{ status: string }>(`/api/live/sessions/${enc(id)}/stop`, { method: 'POST' }),
  liveStreamUrl: (id: string) => `/api/live/sessions/${enc(id)}/stream`,
}

export const fmtTime = (t: number) => new Date(t * 1000).toLocaleString()
export const fmtClock = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
export const pct = (x: number | null | undefined, digits = 0) => (x == null ? '–' : `${(x * 100).toFixed(digits)}%`)
