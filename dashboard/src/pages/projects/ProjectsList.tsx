import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { errorMessage, fmtDate, projectsApi } from '../../api'
import { useCanAct } from '../../authContext'
import { StatusBadge } from '../../components/Badges'
import { Icon } from '../../components/Icon'
import { ConfirmDialog } from '../../components/Modal'
import { Empty, ErrorState, Loading } from '../../components/States'
import { useToast } from '../../toastContext'
import type { Project } from '../../types'
import { usePageTitle } from '../../usePageTitle'
import { ProjectAvatar } from './ProjectAvatar'
import { ProjectForm } from './ProjectForm'
import { PROCESSING_LABEL, STATUS_LABEL } from './useProjectOptions'

type Sort = 'updated' | 'name' | 'created' | 'variant'

export default function ProjectsList() {
  usePageTitle('Projects')
  const nav = useNavigate()
  const toast = useToast()
  const canAct = useCanAct()
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [trash, setTrash] = useState<Project[]>([])
  const [error, setError] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('')
  const [category, setCategory] = useState('')
  const [kind, setKind] = useState('')
  const [family, setFamily] = useState('')
  const [processing, setProcessing] = useState('')
  const [sort, setSort] = useState<Sort>('updated')
  const [showTrash, setShowTrash] = useState(false)
  const [formOpen, setFormOpen] = useState(false)
  const [purging, setPurging] = useState<Project | null>(null)
  const [restoring, setRestoring] = useState<string | null>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const [list, tr] = await Promise.all([projectsApi.list(), projectsApi.list(true)])
      setProjects(list); setTrash(tr)
      if (!tr.length) setShowTrash(false)
    } catch (e) { setError(errorMessage(e)) }
  }, [])
  useEffect(() => { load() }, [load])

  const categories = useMemo(() => [...new Set((projects ?? []).map(p => p.category))].sort(), [projects])
  const families = useMemo(() => [...new Set((projects ?? []).map(p => p.dataset_family).filter(Boolean) as string[])].sort(), [projects])
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const rank = (p: Project) => (p.kind === 'original' ? 0 : 1)        // the original project always comes first
    return (projects ?? [])
      .filter(p => !status || p.status === status)
      .filter(p => !category || p.category === category)
      .filter(p => !kind || p.kind === kind)
      .filter(p => !family || p.dataset_family === family)
      .filter(p => !processing || p.processing_status === processing)
      .filter(p => !needle || [p.name, p.description, p.category, p.dataset_variant ?? '', p.application ?? '', ...p.technologies, ...p.modalities]
        .some(x => x.toLowerCase().includes(needle)))
      .sort((a, b) => rank(a) - rank(b) || (sort === 'name' ? a.name.localeCompare(b.name)
        : sort === 'variant' ? (a.dataset_variant ?? '~').localeCompare(b.dataset_variant ?? '~')
        : sort === 'created' ? b.created_at - a.created_at : b.updated_at - a.updated_at))
  }, [projects, q, status, category, kind, family, processing, sort])

  const restore = async (p: Project) => {
    setRestoring(p.id)
    try { await projectsApi.restore(p.id); toast.ok(`"${p.name}" was restored.`); await load() }
    catch (e) { toast.error(errorMessage(e)) } finally { setRestoring(null) }
  }

  if (projects === null) {
    return <div className="stack"><h1>Projects</h1>{error ? <ErrorState message={error} onRetry={load} /> : <Loading label="Loading projects…" />}</div>
  }
  const filtered = q || status || category

  return (
    <div className="stack">
      <div className="row spread">
        <div>
          <h1>Projects</h1>
          <p className="muted small" style={{ margin: '4px 0 0' }}>Workspaces for datasets, files, progress and documentation. You see the projects you are a member of.</p>
        </div>
        {canAct && <button className="primary" onClick={() => setFormOpen(true)}><Icon name="plus" /> New project</button>}
      </div>
      {error && <ErrorState message={error} onRetry={load} title="Could not refresh the projects" />}

      {projects.length > 0 && (
        <div className="toolbar" role="search">
          <label className="search">
            <Icon name="search" />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search name, description, technology…" aria-label="Search projects" />
          </label>
          <select value={status} onChange={e => setStatus(e.target.value)} aria-label="Filter by status">
            <option value="">All statuses</option>
            {Object.entries(STATUS_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
          <select value={category} onChange={e => setCategory(e.target.value)} aria-label="Filter by category">
            <option value="">All categories</option>
            {categories.map(c => <option key={c} value={c}>{c}</option>)}
          </select>
          <select value={kind} onChange={e => setKind(e.target.value)} aria-label="Filter by project type">
            <option value="">All project types</option>
            <option value="original">Original project</option>
            <option value="dataset_variant">Dataset variants</option>
            <option value="general">Other projects</option>
          </select>
          {families.length > 0 && (
            <select value={family} onChange={e => setFamily(e.target.value)} aria-label="Filter by dataset family">
              <option value="">All dataset families</option>
              {families.map(f => <option key={f} value={f}>{f}</option>)}
            </select>
          )}
          {families.length > 0 && (
            <select value={processing} onChange={e => setProcessing(e.target.value)} aria-label="Filter by processing status">
              <option value="">Any processing status</option>
              {Object.entries(PROCESSING_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          )}
          <select value={sort} onChange={e => setSort(e.target.value as Sort)} aria-label="Sort projects">
            <option value="updated">Recently updated</option>
            <option value="name">Name (A–Z)</option>
            <option value="created">Recently created</option>
            <option value="variant">Dataset variant</option>
          </select>
        </div>
      )}

      {projects.length === 0 ? (
        <Empty title="No projects yet">
          {canAct ? <>Create a project to collect its datasets, files, tasks and documentation in one place.
            <div style={{ marginTop: 10 }}><button className="primary" onClick={() => setFormOpen(true)}><Icon name="plus" /> New project</button></div></>
            : 'An engineer can create a project and add you as a member.'}
        </Empty>
      ) : shown.length === 0 ? (
        <Empty title="No project matches these filters">
          <button onClick={() => { setQ(''); setStatus(''); setCategory('') }}>Clear filters</button>
        </Empty>
      ) : (
        <div className="project-grid">
          {shown.map(p => (
            <article key={p.id} className="project-card">
              <div className="row" style={{ gap: 12, alignItems: 'flex-start', flexWrap: 'nowrap' }}>
                <ProjectAvatar project={p} />
                <div style={{ minWidth: 0, flex: 1 }}>
                  <h2 className="card-title"><Link to={`/projects/${p.id}`}>{p.name}</Link></h2>
                  <div className="row" style={{ gap: 6, marginTop: 4 }}>
                    {p.kind === 'original' && <span className="badge accent">Original project</span>}
                    {p.kind === 'dataset_variant' && <span className="badge accent">{p.dataset_family} · {p.dataset_variant}</span>}
                    {p.kind === 'dataset_variant' && p.processing_status
                      ? <span className={`badge ${PROCESSING_CLASS[p.processing_status] ?? 'neutral'}`}>{PROCESSING_LABEL[p.processing_status] ?? p.processing_status}</span>
                      : <StatusBadge s={p.status} />}
                    {p.kind === 'general' && <span className="badge neutral">{p.category}</span>}
                  </div>
                </div>
              </div>
              <p className="clamp-3">{p.description}</p>
              {p.kind === 'dataset_variant' && <VariantFacts p={p} />}
              {p.kind !== 'dataset_variant' && p.technologies.length > 0 && (
                <div className="chips">{p.technologies.slice(0, 4).map(t => <span key={t} className="chip">{t}</span>)}
                  {p.technologies.length > 4 && <span className="chip muted">+{p.technologies.length - 4}</span>}</div>
              )}
              <div className="card-stats small muted">
                <span title="Datasets"><Icon name="table" /> {p.counts.datasets} dataset{p.counts.datasets === 1 ? '' : 's'}</span>
                <span title="Files and links"><Icon name="file" /> {p.counts.files + p.counts.links} file{p.counts.files + p.counts.links === 1 ? '' : 's'}</span>
                <span title="Documents"><Icon name="book" /> {p.counts.docs}</span>
              </div>
              {p.progress !== null && (
                <div className="progress-line" title={`${p.counts.tasks_done} of ${p.counts.tasks} tasks completed`}>
                  <div className="bar"><span style={{ width: `${p.progress}%` }} /></div>
                  <span className="small muted">{p.progress}%</span>
                </div>
              )}
              <div className="row spread card-foot">
                <span className="small muted">Updated {fmtDate(p.updated_at)}</span>
                <button onClick={() => nav(`/projects/${p.id}`)} aria-label={`Open ${p.name}`}>Open <span aria-hidden="true">→</span></button>
              </div>
            </article>
          ))}
        </div>
      )}
      {filtered && shown.length > 0 && <p className="small muted">{shown.length} of {projects.length} projects shown.</p>}

      {trash.length > 0 && (
        <div className="card">
          <button className="link-btn" onClick={() => setShowTrash(s => !s)} aria-expanded={showTrash}>
            <Icon name="trash" /> Trash ({trash.length}) {showTrash ? '▾' : '▸'}
          </button>
          {showTrash && (
            <div className="table-wrap" style={{ marginTop: 10 }}>
              <table>
                <thead><tr><th>Project</th><th>Deleted</th><th>Contents</th><th /></tr></thead>
                <tbody>{trash.map(p => (
                  <tr key={p.id}>
                    <td><b>{p.name}</b><div className="small muted">{p.category}</div></td>
                    <td className="small">{p.deleted_at ? fmtDate(p.deleted_at) : '–'}</td>
                    <td className="small">{p.counts.datasets} datasets, {p.counts.files + p.counts.links} files, {p.counts.docs} documents</td>
                    <td className="row" style={{ justifyContent: 'flex-end' }}>
                      <button onClick={() => restore(p)} disabled={restoring === p.id}><Icon name="restore" /> {restoring === p.id ? 'Restoring…' : 'Restore'}</button>
                      <button className="reject" onClick={() => setPurging(p)}>Delete permanently</button>
                    </td>
                  </tr>))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <ProjectForm open={formOpen} categories={categories} onClose={() => setFormOpen(false)}
        onSaved={(p, warning) => { setFormOpen(false); toast.ok(`Project "${p.name}" created.`); if (warning) toast.error(warning); nav(`/projects/${p.id}`) }} />
      <ConfirmDialog open={!!purging} title="Delete project permanently?" confirmLabel="Delete permanently" typeToConfirm={purging?.name}
        message={<>All datasets, files, tasks and documents of <b>{purging?.name}</b> are deleted from the server. <b>This cannot be undone.</b></>}
        onClose={() => setPurging(null)}
        onConfirm={async () => {
          const r = await projectsApi.purge(purging!.id, purging!.name)
          toast.ok(`"${purging!.name}" was deleted permanently.`)
          r.warnings.forEach(w => toast.error(w))
          await load()
        }} />
    </div>
  )
}

const PROCESSING_CLASS: Record<string, string> = { not_prepared: 'neutral', prepared: 'info', partially_analysed: 'warning', analysed: 'ok' }
const MODALITY_FILE: Record<string, string> = { metrics: 'combined_metrics.csv', logs: 'combined_logs.csv', traces: 'combined_traces.csv' }

/** Telemetry modalities, cases, source files and record counts of a dataset-variant project. */
function VariantFacts({ p }: { p: Project }) {
  const st = p.dataset_stats
  const records = Object.entries(MODALITY_FILE).reduce((n, [, f]) => n + (st.records?.[f] ?? 0), 0)
  return (
    <div className="stack" style={{ gap: 6 }}>
      <div className="chips" aria-label="Telemetry modalities">
        {(['metrics', 'logs', 'traces'] as const).map(m => p.modalities.includes(m)
          ? <span key={m} className="chip">{m}</span>
          : <span key={m} className="chip muted" title="Not present in the source dataset"><s>{m}</s></span>)}
      </div>
      <div className="card-stats small muted">
        <span title="Cases (fault-injection trials)">{st.cases?.total ?? 0} cases</span>
        <span title="Original source archives">{st.source_files ?? 0} source archive{st.source_files === 1 ? '' : 's'}</span>
        <span title="Metric, log and trace rows in this project's files">{records ? `${records.toLocaleString()} records` : 'records: not prepared'}</span>
      </div>
    </div>
  )
}
