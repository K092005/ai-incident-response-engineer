import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, errorMessage, fmtTime, pct, projectsApi } from '../../api'
import { SeverityBadge, StatusBadge } from '../../components/Badges'
import { Icon } from '../../components/Icon'
import ServiceGraph from '../../components/ServiceGraph'
import { Empty, ErrorState, Loading } from '../../components/States'
import { useToast } from '../../toastContext'
import type { HistoryEntry, IncidentSummary, KnowledgeHit, ProjectAnalysis, ProjectTopology } from '../../types'
import type { TabProps } from './ProjectWorkspace'
import { PROCESSING_LABEL } from './useProjectOptions'

export function AnalysisTab(props: TabProps) {
  return props.project.kind === 'dataset_variant' ? <VariantAnalysis {...props} /> : <OriginalAnalysis {...props} />
}

/** The original project keeps its analysis on the existing pages; nothing is moved here. */
function OriginalAnalysis({ project }: TabProps) {
  const [incidents, setIncidents] = useState<IncidentSummary[] | null>(null)
  useEffect(() => { api.incidents().then(setIncidents).catch(() => setIncidents([])) }, [])
  if (project.kind !== 'original') {
    return <Empty title="No analysis for this project">Analysis is available for the original project and for dataset-variant projects.</Empty>
  }
  return (
    <div className="stack">
      <div className="card">
        <h2>Original AI Incident Response analysis</h2>
        <p className="muted" style={{ marginTop: 0 }}>
          This project is the complete system over all nine dataset variants. Its incidents, live sessions and evaluation results stay
          on their own pages and are not changed by the dataset-variant projects.
        </p>
        <div className="kpis">
          <div className="kpi"><div className="v">{incidents ? incidents.length : '…'}</div><div className="l">incidents of the original project</div></div>
          <div className="kpi"><div className="v">736</div><div className="l">cases, all variants</div></div>
        </div>
        <div className="row" style={{ marginTop: 12 }}>
          <Link className="btn" to="/">Incidents</Link>
          <Link className="btn" to="/live">Live monitoring</Link>
          <Link className="btn" to="/evaluation">Evaluation</Link>
        </div>
      </div>
    </div>
  )
}

function VariantAnalysis({ project, canEdit, refresh }: TabProps) {
  const pid = project.id
  const toast = useToast()
  const [data, setData] = useState<ProjectAnalysis | null>(null)
  const [incidents, setIncidents] = useState<IncidentSummary[]>([])
  const [error, setError] = useState<string | null>(null)
  const [split, setSplit] = useState('test')
  const [q, setQ] = useState('')
  const [running, setRunning] = useState<Set<string>>(new Set())

  const load = useCallback(async () => {
    try {
      const [a, inc] = await Promise.all([projectsApi.analysis(pid), api.incidents(pid)])
      setData(a); setIncidents(inc); setError(null)
    } catch (e) { setError(errorMessage(e)) }
  }, [pid])
  useEffect(() => { load() }, [load])

  const replay = async (caseId: string) => {
    if (running.has(caseId)) return
    setRunning(r => new Set(r).add(caseId))
    try {
      const r = await projectsApi.replayCase(pid, caseId)
      toast.ok(`${caseId}: ${r.incident_ids.length} incident(s) in ${r.seconds} s.`)
      await load(); refresh()
    } catch (e) { toast.error(errorMessage(e)) } finally {
      setRunning(r => { const n = new Set(r); n.delete(caseId); return n })
    }
  }

  const cases = useMemo(() => (data?.cases ?? []).filter(c => (!split || c.split === split) && (!q || c.case_id.toLowerCase().includes(q.toLowerCase()))), [data, split, q])
  if (!data) return error ? <ErrorState message={error} onRetry={load} /> : <Loading label="Loading analysis…" />
  const st = project.dataset_stats
  const missing = st.missing_modalities ?? ['metrics', 'logs', 'traces'].filter(m => !project.modalities.includes(m))

  return (
    <div className="stack">
      <div className="kpis">
        <div className="kpi"><div className="v">{data.summary.cases}</div><div className="l">{data.variant} cases</div></div>
        <div className="kpi"><div className="v">{data.summary.analysed_cases}</div><div className="l">cases analysed in this project</div></div>
        <div className="kpi"><div className="v">{data.summary.incidents}</div><div className="l">incidents (this project only)</div></div>
        <div className="kpi"><div className="v">{PROCESSING_LABEL[project.processing_status ?? ''] ?? '–'}</div><div className="l">processing status</div></div>
      </div>
      <div className="notice info">
        Only {data.variant} data is used here: its own cases, files, incidents and past-incident retrieval.
        {missing.length > 0 && <> Not available for this variant (absent in the source): <b>{missing.join(', ')}</b>.</>}
        {' '}The trained detection and RCA models are shared by all projects (trained once on the train split).
      </div>

      <div className="grid grid-2 progress-layout">
        <div className="card">
          <h2>Cases</h2>
          <div className="toolbar" style={{ marginBottom: 8 }}>
            <label className="search"><Icon name="search" /><input value={q} onChange={e => setQ(e.target.value)} placeholder="Search case" aria-label="Search cases" /></label>
            <select value={split} onChange={e => setSplit(e.target.value)} aria-label="Filter by split">
              <option value="test">Test split</option><option value="val">Validation split</option><option value="train">Train split</option><option value="">All splits</option>
            </select>
          </div>
          {cases.length === 0 ? <Empty title="No case matches" /> : (
            <div className="table-wrap" style={{ maxHeight: 420, overflowY: 'auto' }}><table>
              <thead><tr><th>Case</th><th title="Telemetry in this case: M = metrics, L = logs, T = traces">Data</th><th className="num">Incidents</th>{canEdit && <th className="actions-col"><span className="sr-only">Actions</span></th>}</tr></thead>
              <tbody>{cases.map(c => (
                <tr key={c.case_id}>
                  <td className="mono small" style={{ wordBreak: 'break-all' }}>{c.case_id.replace(`${data.variant}__`, '')}
                    {!split && <div className="muted">{c.split ?? '–'}</div>}</td>
                  <td className="small mono" title={['metrics', c.has_logs && 'logs', c.has_traces && 'traces'].filter(Boolean).join(', ')}>
                    M{c.has_logs ? ' L' : ''}{c.has_traces ? ' T' : ''}</td>
                  <td className="num">{c.incidents || '–'}</td>
                  {canEdit && <td className="actions-col">
                    <button onClick={() => replay(c.case_id)} disabled={running.has(c.case_id) || c.running} aria-busy={running.has(c.case_id)}
                      title={c.incidents ? 'Runs the case again and adds a new set of incidents; earlier ones are kept' : 'Run the analysis pipeline on this case'}>
                      {running.has(c.case_id) || c.running ? <><span className="spinner" aria-hidden="true" /> Running…</> : c.incidents ? 'Re-run' : 'Analyse'}
                    </button>
                  </td>}
                </tr>))}</tbody>
            </table></div>
          )}
          <p className="small muted" style={{ marginBottom: 0 }}>Analyse runs detection → correlation → root cause analysis → investigation agent on that case. Test-split cases were never used for training.</p>
        </div>
        <div className="card">
          <h2>Incidents in this project</h2>
          {incidents.length === 0 ? <Empty title="No incidents yet">{canEdit ? 'Analyse a case to create them.' : 'An editor has not analysed a case yet.'}</Empty> : (
            <ul className="deadline-list">{incidents.map(i => (
              <li key={i.id}>
                <SeverityBadge s={i.severity} />
                <Link className="mono small" to={`/incidents/${i.id}`}>{i.id}</Link>
                <span className="small muted">{i.case_id.replace(`${data.variant}__`, '')}</span>
                {i.top_candidate && <span className="small">→ <b>{i.top_candidate.service}</b> {pct(i.top_candidate.confidence)}</span>}
                <StatusBadge s={i.status} />
              </li>))}</ul>
          )}
        </div>
      </div>

      <Topology pid={pid} />
      <Knowledge pid={pid} variant={data.variant} />
      <History pid={pid} />
    </div>
  )
}

function Topology({ pid }: { pid: string }) {
  const [g, setG] = useState<ProjectTopology | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback(() => { projectsApi.topology(pid).then(setG).catch(e => setErr(errorMessage(e))) }, [pid])
  useEffect(() => { load() }, [load])
  return (
    <div className="card">
      <h2>Service dependency graph</h2>
      {err ? <ErrorState message={err} onRetry={load} /> : !g ? <Loading /> : (
        <>
          <p className="small muted" style={{ marginTop: 0 }}>
            {g.application}: documented calls (dashed) plus {g.observed_edges} call{g.observed_edges === 1 ? '' : 's'} observed in {g.variant} traces (solid).
            {!g.has_traces && ' This variant has no traces, so only the documented topology is shown.'}
          </p>
          <ServiceGraph g={g} />
        </>
      )}
    </div>
  )
}

function Knowledge({ pid, variant }: { pid: string; variant: string }) {
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<KnowledgeHit[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const search = async (e: FormEvent) => {
    e.preventDefault()
    if (q.trim().length < 2 || busy) return
    setBusy(true); setErr(null)
    try { setHits(await projectsApi.knowledge(pid, q.trim())) } catch (x) { setErr(errorMessage(x)) } finally { setBusy(false) }
  }
  return (
    <div className="card">
      <h2>Knowledge retrieval (RAG)</h2>
      <p className="small muted" style={{ marginTop: 0 }}>Past incidents come from {variant} train-split cases only; runbooks and application notes are general knowledge shared by all projects.</p>
      <form className="row" onSubmit={search}>
        <input value={q} onChange={e => setQ(e.target.value)} placeholder="e.g. memory leak in cartservice" aria-label="Knowledge search" style={{ flex: 1, minWidth: 200 }} maxLength={300} />
        <button className="primary" disabled={busy || q.trim().length < 2}>{busy ? 'Searching…' : 'Search'}</button>
      </form>
      {err && <p className="error" role="alert">{err}</p>}
      {hits && (hits.length === 0 ? <p className="muted">No results.</p> : (
        <ul className="deadline-list" style={{ marginTop: 10 }}>{hits.map(h => (
          <li key={h.doc_id}><span className="badge neutral">{h.kind.replace('_', ' ')}</span><b>{h.title}</b>
            <span className="small muted">score {h.score.toFixed(2)}{h.source_case ? ` · ${h.source_case}` : ''}</span></li>))}</ul>
      ))}
    </div>
  )
}

function History({ pid }: { pid: string }) {
  const [rows, setRows] = useState<HistoryEntry[] | null>(null)
  useEffect(() => { projectsApi.history(pid).then(setRows).catch(() => setRows([])) }, [pid])
  return (
    <details className="card">
      <summary>Processing history{rows ? ` (${rows.length})` : ''}</summary>
      {!rows ? <Loading /> : rows.length === 0 ? <p className="muted">Nothing recorded yet.</p> : (
        <div className="table-wrap" style={{ marginTop: 8 }}><table><tbody>{rows.map((r, i) => (
          <tr key={i}><td className="small muted" style={{ whiteSpace: 'nowrap' }}>{fmtTime(r.ts)}</td><td className="small">{r.actor}</td>
            <td className="small">{r.action.replace(/^project_/, '').replace(/_/g, ' ')}{typeof r.detail.case_id === 'string' && <span className="mono"> {r.detail.case_id}</span>}</td></tr>))}
        </tbody></table></div>
      )}
    </details>
  )
}
