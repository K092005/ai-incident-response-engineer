import type {
  CaseMeta, DatasetCategory, DetectionConfig, DocRevision, HistoryEntry, IncidentFilters, IncidentStats, InvestigationHistory,
  Lifecycle, ProjectAnomalies, ProjectInvestigation, ProjectRca, RcaView, KnowledgeHit, ProjectAnalysis, ProjectTopology, FilePreview, GraphData, Health, IncidentDetail, IncidentSummary, LiveEvent, LiveState,
  LiveTimeline, Member, Recommendation, Project, ProjectDoc, ProjectFile, ProjectInput, ProjectOptions, SessionInfo, Task, TaskSummary, Technology, Timeline,
} from './types'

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

/** Uploads one file as the raw request body (XHR, so progress can be shown and the upload cancelled). */
function uploadRaw<T>(method: 'POST' | 'PUT', path: string, file: File,
  opts: { onProgress?: (fraction: number) => void; signal?: AbortSignal } = {}): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open(method, path)
    xhr.setRequestHeader('Content-Type', 'application/octet-stream')
    xhr.setRequestHeader('X-File-Name', encodeURIComponent(file.name))
    xhr.setRequestHeader('Accept', 'application/json')
    if (csrfToken) xhr.setRequestHeader('X-CSRF-Token', csrfToken)
    xhr.upload.onprogress = e => { if (e.lengthComputable) opts.onProgress?.(e.loaded / e.total) }
    xhr.onload = () => {
      let body: { detail?: unknown } | null = null
      try { body = xhr.responseText ? JSON.parse(xhr.responseText) : null } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(body as T)
      let msg = detailMessage(body?.detail)
      if (!msg && xhr.status >= 500) msg = 'Cannot reach the API server. Check that it is running, then try again.'
      msg = msg || FALLBACK[xhr.status] || `Upload failed (${xhr.status}).`
      if (xhr.status === 401) onUnauthorized?.(msg)
      reject(new ApiError(xhr.status, msg))
    }
    xhr.onerror = () => reject(new ApiError(0, 'The connection was lost during the upload. Nothing was saved; try again.'))
    xhr.onabort = () => reject(new ApiError(-1, 'Upload cancelled.'))
    opts.signal?.addEventListener('abort', () => xhr.abort())
    xhr.send(file)
  })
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
  changePassword: (currentPassword: string, newPassword: string) =>
    req<{ changed: boolean; other_sessions_signed_out: boolean }>('/api/auth/password',
      { method: 'POST', body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }) }),

  health: () => req<Health>('/api/health'),
  cases: (split?: string) => req<CaseMeta[]>(`/api/cases${split ? `?split=${enc(split)}` : ''}`),
  replay: (caseId: string) =>
    req<{ case_id: string; incident_ids: string[] }>(`/api/cases/${enc(caseId)}/replay`, { method: 'POST' }),
  incidents: (projectId?: string) => req<IncidentSummary[]>(`/api/incidents${projectId ? `?project_id=${enc(projectId)}` : ''}`),
  incident: (id: string, projectId?: string) =>
    req<IncidentDetail>(`/api/incidents/${enc(id)}${projectId ? `?project_id=${enc(projectId)}` : ''}`),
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

const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) })
const P = (pid: string) => `/api/projects/${enc(pid)}`

/** Projects workspace (aiops/api/projects.py). */
export const projectsApi = {
  options: () => req<ProjectOptions>('/api/projects/options'),
  list: (trash = false) => req<Project[]>(`/api/projects${trash ? '?trash=true' : ''}`),
  get: (pid: string) => req<Project>(P(pid)),
  create: (body: ProjectInput) => req<Project>('/api/projects', json('POST', body)),
  update: (pid: string, body: ProjectInput) => req<Project>(P(pid), json('PATCH', body)),
  trash: (pid: string) => req<{ status: string }>(P(pid), json('DELETE')),
  restore: (pid: string) => req<Project>(`${P(pid)}/restore`, json('POST')),
  purge: (pid: string, confirmName: string) =>
    req<{ status: string; warnings: string[] }>(`${P(pid)}/purge`, json('POST', { confirm_name: confirmName })),
  imageUrl: (pid: string, version: number) => `${P(pid)}/image?v=${version}`,
  putImage: (pid: string, file: File) => uploadRaw<{ has_image: boolean }>('PUT', `${P(pid)}/image`, file),
  deleteImage: (pid: string) => req<{ has_image: boolean }>(`${P(pid)}/image`, json('DELETE')),

  members: (pid: string) => req<Member[]>(`${P(pid)}/members`),
  addMember: (pid: string, email: string, role: string) => req<Member[]>(`${P(pid)}/members`, json('POST', { email, role })),
  changeMember: (pid: string, userId: number, role: string) => req<Member[]>(`${P(pid)}/members/${userId}`, json('PATCH', { role })),
  removeMember: (pid: string, userId: number) => req<{ removed: number }>(`${P(pid)}/members/${userId}`, json('DELETE')),

  categories: (pid: string) => req<DatasetCategory[]>(`${P(pid)}/categories`),
  addCategory: (pid: string, name: string, description = '') => req<DatasetCategory>(`${P(pid)}/categories`, json('POST', { name, description })),
  updateCategory: (pid: string, cid: string, body: { name?: string; description?: string }) =>
    req<DatasetCategory>(`${P(pid)}/categories/${enc(cid)}`, json('PATCH', body)),
  deleteCategory: (pid: string, cid: string) => req<{ deleted: string }>(`${P(pid)}/categories/${enc(cid)}`, json('DELETE')),

  files: (pid: string, kind: 'dataset' | 'resource', trash = false) =>
    req<ProjectFile[]>(`${P(pid)}/files?kind=${kind}${trash ? '&trash=true' : ''}`),
  upload: (pid: string, file: File, params: { kind: 'dataset' | 'resource'; category_id?: string; resource_type?: string; allow_duplicate?: boolean },
    opts: { onProgress?: (f: number) => void; signal?: AbortSignal } = {}) => {
    const q = new URLSearchParams({ kind: params.kind })
    if (params.category_id) q.set('category_id', params.category_id)
    if (params.resource_type) q.set('resource_type', params.resource_type)
    if (params.allow_duplicate) q.set('allow_duplicate', 'true')
    return uploadRaw<{ file: ProjectFile; warnings: string[] }>('POST', `${P(pid)}/files?${q}`, file, opts)
  },
  replace: (pid: string, fid: string, file: File, opts: { onProgress?: (f: number) => void } = {}) =>
    uploadRaw<{ file: ProjectFile; warnings: string[] }>('PUT', `${P(pid)}/files/${enc(fid)}/content`, file, opts),
  addLink: (pid: string, body: { title: string; url: string; resource_type?: string; description?: string; labels?: string[] }) =>
    req<ProjectFile>(`${P(pid)}/links`, json('POST', body)),
  updateFile: (pid: string, fid: string, body: { name?: string; description?: string; labels?: string[]; category_id?: string | null; resource_type?: string; url?: string }) =>
    req<{ file: ProjectFile; warnings: string[] }>(`${P(pid)}/files/${enc(fid)}`, json('PATCH', body)),
  trashFile: (pid: string, fid: string) => req<{ status: string }>(`${P(pid)}/files/${enc(fid)}`, json('DELETE')),
  restoreFile: (pid: string, fid: string) => req<{ file: ProjectFile; warnings: string[] }>(`${P(pid)}/files/${enc(fid)}/restore`, json('POST')),
  purgeFile: (pid: string, fid: string) => req<{ status: string }>(`${P(pid)}/files/${enc(fid)}/permanent`, json('DELETE')),
  preview: (pid: string, fid: string, rows = 50, sheet?: string) =>
    req<FilePreview>(`${P(pid)}/files/${enc(fid)}/preview?rows=${rows}${sheet ? `&sheet=${enc(sheet)}` : ''}`),
  downloadUrl: (pid: string, fid: string) => `${P(pid)}/files/${enc(fid)}/download`,
  rawUrl: (pid: string, fid: string) => `${P(pid)}/files/${enc(fid)}/raw`,

  technologies: (pid: string) => req<Technology[]>(`${P(pid)}/technologies`),
  addTechnology: (pid: string, body: Partial<Technology>) => req<Technology>(`${P(pid)}/technologies`, json('POST', body)),
  updateTechnology: (pid: string, tid: string, body: Partial<Technology>) => req<Technology>(`${P(pid)}/technologies/${enc(tid)}`, json('PATCH', body)),
  deleteTechnology: (pid: string, tid: string) => req<{ deleted: string }>(`${P(pid)}/technologies/${enc(tid)}`, json('DELETE')),

  tasks: (pid: string) => req<{ tasks: Task[]; summary: TaskSummary }>(`${P(pid)}/tasks`),
  addTask: (pid: string, body: Partial<Task>) => req<Task>(`${P(pid)}/tasks`, json('POST', body)),
  updateTask: (pid: string, tid: string, body: Partial<Task>) => req<Task>(`${P(pid)}/tasks/${enc(tid)}`, json('PATCH', body)),
  deleteTask: (pid: string, tid: string) => req<{ deleted: string }>(`${P(pid)}/tasks/${enc(tid)}`, json('DELETE')),

  docs: (pid: string, trash = false) => req<ProjectDoc[]>(`${P(pid)}/docs${trash ? '?trash=true' : ''}`),
  doc: (pid: string, did: string) => req<ProjectDoc>(`${P(pid)}/docs/${enc(did)}`),
  addDoc: (pid: string, title: string, content = '') => req<ProjectDoc>(`${P(pid)}/docs`, json('POST', { title, content })),
  saveDoc: (pid: string, did: string, body: { title?: string; content?: string; base_version: number }) =>
    req<ProjectDoc>(`${P(pid)}/docs/${enc(did)}`, json('PATCH', body)),
  trashDoc: (pid: string, did: string) => req<{ status: string }>(`${P(pid)}/docs/${enc(did)}`, json('DELETE')),
  restoreDoc: (pid: string, did: string) => req<ProjectDoc>(`${P(pid)}/docs/${enc(did)}/restore`, json('POST')),
  revisions: (pid: string, did: string) => req<DocRevision[]>(`${P(pid)}/docs/${enc(did)}/revisions`),
  restoreRevision: (pid: string, did: string, rid: string) =>
    req<ProjectDoc>(`${P(pid)}/docs/${enc(did)}/revisions/${enc(rid)}/restore`, json('POST')),
  docDownloadUrl: (pid: string, did: string) => `${P(pid)}/docs/${enc(did)}/download`,

  // P14: dataset-variant analysis (only this project's cases, incidents and knowledge)
  analysis: (pid: string) => req<ProjectAnalysis>(`${P(pid)}/analysis`),
  replayCase: (pid: string, caseId: string) =>
    req<{ case_id: string; incident_ids: string[]; seconds: number }>(`${P(pid)}/analysis/cases/${enc(caseId)}/replay`, json('POST')),
  topology: (pid: string, application?: string) => req<ProjectTopology>(`${P(pid)}/topology${application ? `?application=${enc(application)}` : ''}`),
  knowledge: (pid: string, q: string) => req<KnowledgeHit[]>(`${P(pid)}/knowledge?q=${enc(q)}&k=6`),
  history: (pid: string) => req<HistoryEntry[]>(`${P(pid)}/history`),
}

const qs = (f: object) => {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== null && v !== '') p.set(k, String(v))
  const t = p.toString()
  return t ? `?${t}` : ''
}

/** P15 incident management (aiops/api/incidents.py). */
export const incidentsApi = {
  /** One page of incidents plus the total (X-Total-Count). */
  page: async (f: IncidentFilters) => {
    let r: Response
    try { r = await fetch(`/api/incidents${qs(f)}`, { headers: { Accept: 'application/json' }, credentials: 'same-origin' }) }
    catch { throw new ApiError(0, 'Cannot reach the server. Check your connection and that the API is running, then try again.') }
    if (!r.ok) {
      let msg: string | null = null
      try { msg = detailMessage((await r.json())?.detail) } catch { /* not JSON */ }
      msg = msg || FALLBACK[r.status] || `Request failed (${r.status}).`
      if (r.status === 401) onUnauthorized?.(msg)
      throw new ApiError(r.status, msg)
    }
    return { items: (await r.json()) as IncidentSummary[], total: Number(r.headers.get('X-Total-Count') ?? 0) }
  },
  stats: (f: IncidentFilters) => req<IncidentStats>(`/api/incidents/stats${qs({ ...f, sort: undefined, order: undefined, limit: undefined, offset: undefined })}`),
  lifecycle: (id: string) => req<Lifecycle>(`/api/incidents/${enc(id)}/lifecycle`),
  anomalies: (id: string) => req<{ items: IncidentDetail['events']; detection: DetectionConfig }>(`/api/incidents/${enc(id)}/anomalies`),
  rca: (id: string) => req<RcaView>(`/api/incidents/${enc(id)}/rca`),
  investigations: (id: string) => req<InvestigationHistory>(`/api/incidents/${enc(id)}/investigations`),
  investigate: (id: string) => req<{ rca_status: string; top: string | null; recommendation: string; seconds: number }>(`/api/incidents/${enc(id)}/investigate`, json('POST')),
  setStatus: (id: string, status: string, note: string) => req<{ status: string }>(`/api/incidents/${enc(id)}/status`, json('POST', { status, note })),
  comment: (id: string, text: string) => req<{ incident_id: string }>(`/api/incidents/${enc(id)}/comments`, json('POST', { text })),
  setOwner: (id: string, email: string | null) => req<{ owner: string | null }>(`/api/incidents/${enc(id)}/owner`, json('POST', { email })),
  propose: (id: string, action_id: string, target: string, rationale: string) =>
    req<Recommendation>(`/api/incidents/${enc(id)}/recommendations`, json('POST', { action_id, target, rationale })),
  projectAnomalies: (pid: string) => req<ProjectAnomalies>(`/api/projects/${enc(pid)}/incident-views/anomalies`),
  projectRca: (pid: string) => req<ProjectRca>(`/api/projects/${enc(pid)}/incident-views/rca`),
  projectInvestigations: (pid: string) => req<ProjectInvestigation[]>(`/api/projects/${enc(pid)}/incident-views/investigations`),
  reportText: (pid: string) => fetch(`/api/projects/${enc(pid)}/report`, { credentials: 'same-origin' }).then(r => {
    if (!r.ok) throw new ApiError(r.status, FALLBACK[r.status] ?? `Request failed (${r.status}).`)
    return r.text()
  }),
  reportUrl: (pid: string, format: 'md' | 'csv') => `/api/projects/${enc(pid)}/report?format=${format}`,
}

export const fmtBytes = (n: number) => {
  if (n < 1024) return `${n} B`
  const u = ['KB', 'MB', 'GB', 'TB']
  let v = n / 1024, i = 0
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++ }
  return `${v.toFixed(v < 10 ? 1 : 0)} ${u[i]}`
}
export const fmtDate = (t: number) => new Date(t * 1000).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })

export const fmtTime = (t: number) => new Date(t * 1000).toLocaleString()
export const fmtClock = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
export const pct = (x: number | null | undefined, digits = 0) => (x == null ? '–' : `${(x * 100).toFixed(digits)}%`)
