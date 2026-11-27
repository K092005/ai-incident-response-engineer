import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage, fmtTime, incidentsApi } from '../api'
import type { IncidentFilters, IncidentStats, IncidentSummary } from '../types'
import { SeverityBadge, StatusBadge } from './Badges'
import { Icon } from './Icon'
import { Empty, ErrorState, Loading } from './States'

const STATUS_OPTIONS: [string, string][] = [
  ['OPEN', 'Open'], ['INVESTIGATING', 'Investigating'], ['ROOT_CAUSE_IDENTIFIED', 'Root cause identified'],
  ['AWAITING_APPROVAL', 'Awaiting approval'], ['REMEDIATING', 'Remediating'], ['RESOLVED', 'Resolved'],
  ['FALSE_POSITIVE', 'False positive'], ['REOPENED', 'Reopened'], ['CLOSED', 'Closed'],
]
const PAGE = 25

/** Incident summary cards + filters + table + pagination.
 *  projectId given: only that project's incidents (enforced by the API, not just here). */
export function IncidentList({ projectId, refreshKey = 0, emptyHint }: { projectId?: string; refreshKey?: number; emptyHint?: string }) {
  const global = !projectId
  const [f, setF] = useState<IncidentFilters>({ sort: 'detected', order: 'desc', min_severity: 'warning' })
  const [page, setPage] = useState(0)
  const [items, setItems] = useState<IncidentSummary[] | null>(null)
  const [total, setTotal] = useState(0)
  const [stats, setStats] = useState<IncidentStats | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [projects, setProjects] = useState<{ id: string; name: string; family: string | null; variant: string | null }[]>([])

  const base = useMemo(() => ({ ...f, project_id: projectId ?? f.project_id }), [f, projectId])
  const load = useCallback(async () => {
    setError(null)
    try {
      const [p, st] = await Promise.all([incidentsApi.page({ ...base, limit: PAGE, offset: page * PAGE }), incidentsApi.stats(base)])
      setItems(p.items); setTotal(p.total); setStats(st)
    } catch (e) { setError(errorMessage(e)) }
  }, [base, page])
  useEffect(() => { load() }, [load, refreshKey])

  // project filter options come from the incidents the user can see (no extra API)
  useEffect(() => {
    if (!global) return
    incidentsApi.page({ limit: 1000 }).then(r => {
      const m = new Map<string, { id: string; name: string; family: string | null; variant: string | null }>()
      for (const i of r.items) m.set(i.project_kind === 'original' ? 'original' : i.project_id!, {
        id: i.project_kind === 'original' ? 'original' : i.project_id!, name: i.project_name, family: i.dataset_family, variant: i.dataset_variant })
      setProjects([...m.values()].sort((a, b) => (a.id === 'original' ? -1 : b.id === 'original' ? 1 : a.name.localeCompare(b.name))))
    }).catch(() => {})
  }, [global, refreshKey])

  const set = (patch: Partial<IncidentFilters>) => { setPage(0); setF(x => ({ ...x, ...patch })) }
  const families = [...new Set(projects.map(p => p.family).filter(Boolean) as string[])].sort()
  const variants = [...new Set(projects.map(p => p.variant).filter(Boolean) as string[])].filter(v => !f.family || v.startsWith(f.family)).sort()
  const filtered = Object.entries(f).some(([k, v]) => !['sort', 'order', 'min_severity'].includes(k) && v)
  const pages = Math.max(1, Math.ceil(total / PAGE))
  const link = (i: IncidentSummary) => (projectId ? `/projects/${projectId}/incidents/${i.id}` : `/incidents/${i.id}`)

  return (
    <div className="stack">
      {stats && (
        <div className="kpis" aria-label="Incident summary">
          <Kpi v={stats.total} l="total incidents" />
          <Kpi v={stats.open} l="open (not resolved/closed)" />
          <Kpi v={stats.critical} l="critical" cls={stats.critical ? 'error-text' : ''} />
          <Kpi v={stats.warning} l="warning severity" title="The documented severity rules have critical, warning and info; there is no separate 'high' level." />
          <Kpi v={stats.investigating} l="investigating" />
          <Kpi v={stats.awaiting_approval} l="awaiting approval" />
          <Kpi v={stats.resolved} l="resolved or closed" />
        </div>
      )}
      <div className="toolbar" role="search">
        <label className="search"><Icon name="search" />
          <input value={f.q ?? ''} onChange={e => set({ q: e.target.value })} placeholder="Search ID, title, service, case…" aria-label="Search incidents" /></label>
        {global && projects.length > 0 && (
          <select value={f.project_id ?? ''} onChange={e => set({ project_id: e.target.value || undefined })} aria-label="Filter by project">
            <option value="">All projects</option>{projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        )}
        {global && families.length > 0 && (
          <select value={f.family ?? ''} onChange={e => set({ family: e.target.value || undefined, variant: undefined })} aria-label="Filter by dataset family">
            <option value="">All families</option>{families.map(x => <option key={x}>{x}</option>)}
          </select>
        )}
        {global && variants.length > 0 && (
          <select value={f.variant ?? ''} onChange={e => set({ variant: e.target.value || undefined })} aria-label="Filter by dataset variant">
            <option value="">All variants</option>{variants.map(x => <option key={x}>{x}</option>)}
          </select>
        )}
        <select value={f.severity ?? ''} onChange={e => set({ severity: e.target.value || undefined })} aria-label="Filter by severity">
          <option value="">Any severity</option><option value="critical">Critical</option><option value="warning">Warning</option><option value="info">Info</option>
        </select>
        <select value={f.status ?? ''} onChange={e => set({ status: e.target.value || undefined })} aria-label="Filter by status">
          <option value="">Any status</option>{STATUS_OPTIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        {stats && stats.services.length > 0 && (
          <select value={f.service ?? ''} onChange={e => set({ service: e.target.value || undefined })} aria-label="Filter by affected service">
            <option value="">Any service</option>{stats.services.map(x => <option key={x}>{x}</option>)}
          </select>
        )}
        <label className="row small" style={{ gap: 4 }} title="Detection date in the telemetry (recordings are from 2023–2024)">From
          <input type="date" value={f.date_from ?? ''} onChange={e => set({ date_from: e.target.value || undefined })} /></label>
        <label className="row small" style={{ gap: 4 }}>to <input type="date" value={f.date_to ?? ''} onChange={e => set({ date_to: e.target.value || undefined })} /></label>
        <select value={`${f.sort}:${f.order}`} onChange={e => { const [sort, order] = e.target.value.split(':'); set({ sort, order: order as 'asc' | 'desc' }) }} aria-label="Sort incidents">
          <option value="detected:desc">Newest detection</option><option value="detected:asc">Oldest detection</option>
          <option value="updated:desc">Recently updated</option><option value="severity:desc">Most severe</option>
          <option value="status:asc">By status</option>
        </select>
        <label className="row small" style={{ gap: 4 }} title="Incidents made only of low-severity (info) anomalies are recorded but not investigated">
          <input type="checkbox" checked={!f.min_severity} onChange={e => set({ min_severity: e.target.checked ? undefined : 'warning' })} />
          include low-severity groups</label>
        {filtered && <button className="link-btn" onClick={() => { setPage(0); setF(x => ({ sort: 'detected', order: 'desc', min_severity: x.min_severity })) }}>Clear filters</button>}
      </div>

      {error ? <ErrorState message={error} onRetry={load} /> : items === null ? <Loading label="Loading incidents…" /> : items.length === 0 ? (
        <Empty title={filtered ? 'No incident matches these filters' : 'No incidents detected yet'}>
          {filtered ? null : emptyHint ?? 'Incidents appear when the anomaly detectors find something in this project’s telemetry.'}
        </Empty>
      ) : (
        <div className="card" style={{ padding: 0 }}>
          <div className="table-wrap">
            <table className="incident-table">
              <thead><tr>
                <th>Incident{global && ' · project'}</th><th>Severity</th><th>Status</th><th>Affected services</th>
                <th>Detected</th><th>Root cause</th><th>Updated</th><th className="actions-col"><span className="sr-only">Actions</span></th>
              </tr></thead>
              <tbody>{items.map(i => (
                <tr key={i.id}>
                  <td className="name-cell">
                    <Link to={link(i)} className="strong-link">{i.title}</Link>
                    <div className="small muted"><span className="mono">{i.id}</span>
                      {global && <> · {i.project_kind === 'original' ? <span className="badge neutral">{i.project_name}</span> : <span className="badge accent" title={i.project_name}>{i.dataset_variant}</span>}</>}</div>
                  </td>
                  <td><SeverityBadge s={i.severity} /></td>
                  <td><StatusBadge s={i.status} /></td>
                  <td className="small">{i.affected_services.slice(0, 3).join(', ')}{i.affected_services.length > 3 ? ` +${i.affected_services.length - 3}` : ''}</td>
                  <td className="small" title="Telemetry (recording) time">{fmtTime(i.start_time)}</td>
                  <td className="small"><StatusBadge s={i.root_cause_status} />
                    {i.top_candidate && i.root_cause_status === 'identified' && <div><b>{i.top_candidate.service}</b></div>}</td>
                  <td className="small">{fmtTime(i.updated_at)}</td>
                  <td className="actions-col"><Link className="btn" to={link(i)}>View details</Link></td>
                </tr>))}
              </tbody>
            </table>
          </div>
          <div className="row spread pager">
            <span className="small muted">{total} incident{total === 1 ? '' : 's'} · page {page + 1} of {pages}</span>
            <div className="row">
              <button onClick={() => setPage(p => p - 1)} disabled={page === 0}>Previous</button>
              <button onClick={() => setPage(p => p + 1)} disabled={page + 1 >= pages}>Next</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function Kpi({ v, l, cls = '', title }: { v: number; l: string; cls?: string; title?: string }) {
  return <div className="kpi" title={title}><div className={`v ${cls}`}>{v}</div><div className="l">{l}</div></div>
}
