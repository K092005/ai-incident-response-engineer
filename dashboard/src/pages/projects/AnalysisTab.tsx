import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { errorMessage, fmtTime, projectsApi } from '../../api'
import { Icon } from '../../components/Icon'
import { ReplayCase } from '../../components/ReplayCase'
import ServiceGraph from '../../components/ServiceGraph'
import { Empty, ErrorState, Loading } from '../../components/States'
import { useToast } from '../../toastContext'
import type { HistoryEntry, KnowledgeHit, ProjectAnalysis, ProjectTopology } from '../../types'
import type { TabProps } from './ProjectWorkspace'
import { PROCESSING_LABEL } from './useProjectOptions'

/** Data processing: which recorded cases the pipeline has run on, and running it on more. */
export function DataProcessingTab(props: TabProps) {
  return props.project.kind === 'dataset_variant' ? <VariantProcessing {...props} /> : <OriginalProcessing {...props} />
}

function OriginalProcessing({ project, refresh }: TabProps) {
  return (
    <div className="stack">
      <div className="card">
        <h2>Processing pipeline (all nine dataset variants)</h2>
        <p className="muted" style={{ marginTop: 0 }}>
          The offline build (<span className="mono">python -m aiops.build_all</span>) turns the 736 RCAEval recordings into the case store,
          trains the detectors and the RCA ranker on the train split, builds the knowledge base and writes the evaluation. Each replay below then
          runs one recorded case through detection → correlation → root cause analysis → investigation agent.
        </p>
        <div className="row">
          <Link className="btn" to="/live">Live monitoring (stream a case)</Link>
          <Link className="btn" to="/evaluation">Evaluation results</Link>
        </div>
      </div>
      <div className="card">
        <h2>Replay a recorded case</h2>
        <ReplayCase onDone={refresh} linkFor={id => `/projects/${project.id}/incidents/${id}`} />
      </div>
    </div>
  )
}

function VariantProcessing({ project, canEdit, refresh }: TabProps) {
  const pid = project.id
  const toast = useToast()
  const nav = useNavigate()
  const [data, setData] = useState<ProjectAnalysis | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [split, setSplit] = useState('test')
  const [q, setQ] = useState('')
  const [running, setRunning] = useState<Set<string>>(new Set())
  const [histKey, setHistKey] = useState(0)

  const load = useCallback(async () => {
    try { setData(await projectsApi.analysis(pid)); setError(null) } catch (e) { setError(errorMessage(e)) }
  }, [pid])
  useEffect(() => { load() }, [load])

  const replay = async (caseId: string) => {
    if (running.has(caseId)) return
    setRunning(r => new Set(r).add(caseId))
    try {
      const r = await projectsApi.replayCase(pid, caseId)
      const n = r.incident_ids.length
      toast.ok(n ? `${caseId}: ${n} incident(s) in ${r.seconds} s.` : `${caseId}: no new incident (nothing found, or already recorded).`)
      await load(); refresh(); setHistKey(k => k + 1)
      if (n === 1) nav(`/projects/${pid}/incidents/${r.incident_ids[0]}`)
    } catch (e) { toast.error(errorMessage(e)) } finally {
      setRunning(r => { const x = new Set(r); x.delete(caseId); return x })
    }
  }

  const cases = useMemo(() => (data?.cases ?? []).filter(c => (!split || c.split === split) && (!q || c.case_id.toLowerCase().includes(q.toLowerCase()))), [data, split, q])
  if (!data) return error ? <ErrorState message={error} onRetry={load} /> : <Loading label="Loading cases…" />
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
      <div className="card">
        <h2>Cases</h2>
        <div className="toolbar" style={{ marginBottom: 8 }}>
          <label className="search"><Icon name="search" /><input value={q} onChange={e => setQ(e.target.value)} placeholder="Search case" aria-label="Search cases" /></label>
          <select value={split} onChange={e => setSplit(e.target.value)} aria-label="Filter by split">
            <option value="test">Test split</option><option value="val">Validation split</option><option value="train">Train split</option><option value="">All splits</option>
          </select>
        </div>
        {cases.length === 0 ? <Empty title="No case matches" /> : (
          <div className="table-wrap" style={{ maxHeight: 460, overflowY: 'auto' }}><table>
            <thead><tr><th>Case</th><th title="Telemetry in this case: M = metrics, L = logs, T = traces">Data</th><th className="num">Incidents</th>{canEdit && <th className="actions-col"><span className="sr-only">Actions</span></th>}</tr></thead>
            <tbody>{cases.map(c => (
              <tr key={c.case_id}>
                <td className="mono small" style={{ wordBreak: 'break-all' }}>{c.case_id.replace(`${data.variant}__`, '')}
                  {!split && <div className="muted">{c.split ?? '–'}</div>}</td>
                <td className="small mono" title={['metrics', c.has_logs && 'logs', c.has_traces && 'traces'].filter(Boolean).join(', ')}>
                  M{c.has_logs ? ' L' : ''}{c.has_traces ? ' T' : ''}</td>
                <td className="num">{c.incidents ? <Link to={`/projects/${pid}/incidents`}>{c.incidents}</Link> : '–'}</td>
                {canEdit && <td className="actions-col">
                  <button onClick={() => replay(c.case_id)} disabled={running.has(c.case_id) || c.running} aria-busy={running.has(c.case_id)}
                    title={c.incidents ? 'Runs the case again; anomalies already recorded as an incident are not duplicated' : 'Run the analysis pipeline on this case'}>
                    {running.has(c.case_id) || c.running ? <><span className="spinner" aria-hidden="true" /> Running…</> : c.incidents ? 'Re-run' : 'Analyse'}
                  </button>
                </td>}
              </tr>))}</tbody>
          </table></div>
        )}
        <p className="small muted" style={{ marginBottom: 0 }}>Analyse runs detection → correlation → root cause analysis → investigation agent on that case. Test-split cases were never used for training.</p>
      </div>
      <History pid={pid} key={histKey} />
    </div>
  )
}

/** Dependency graph with this project's incident overlay (how often each service was the root cause / affected). */
export function GraphTab({ project }: TabProps) {
  const pid = project.id
  const [app, setApp] = useState<string | undefined>(undefined)
  const [g, setG] = useState<ProjectTopology | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback(() => { setErr(null); projectsApi.topology(pid, app).then(setG).catch(e => setErr(errorMessage(e))) }, [pid, app])
  useEffect(() => { load() }, [load])
  const hot = (g?.nodes ?? []).filter(n => (n.root_cause_count ?? 0) + (n.affected_count ?? 0) > 0)
    .sort((a, b) => (b.root_cause_count ?? 0) - (a.root_cause_count ?? 0) || (b.affected_count ?? 0) - (a.affected_count ?? 0))
  return (
    <div className="card">
      <div className="row spread"><h2 style={{ margin: 0 }}>Service dependency graph</h2>
        {g?.applications && <select value={g.application} onChange={e => setApp(e.target.value)} aria-label="Application">
          {g.applications.map(a => <option key={a}>{a}</option>)}</select>}
      </div>
      {err ? <ErrorState message={err} onRetry={load} /> : !g ? <Loading /> : (
        <>
          <p className="small muted">
            {g.application}: documented calls (dashed) plus {g.observed_edges} call{g.observed_edges === 1 ? '' : 's'} observed in {g.variant ?? 'the recorded'} traces (solid).
            {!g.has_traces && ' No trace-observed calls are recorded for this application, so only the documented topology is shown.'}
            {' '}Highlighted: services affected by this project's {g.incidents ?? 0} incident{g.incidents === 1 ? '' : 's'} on this application; the most frequent probable root cause is ranked first.
          </p>
          <ServiceGraph g={g} layout="force" />
          {hot.length > 0 ? (
            <div className="table-wrap" style={{ marginTop: 10 }}><table>
              <thead><tr><th>Service</th><th className="num">Probable root cause in</th><th className="num">Affected in</th></tr></thead>
              <tbody>{hot.map(n => <tr key={n.id}><td>{n.id}</td><td className="num">{n.root_cause_count || '–'}</td><td className="num">{n.affected_count || '–'}</td></tr>)}</tbody>
            </table></div>
          ) : <p className="small muted">No incident of this project involves {g.application} yet.</p>}
        </>
      )}
    </div>
  )
}

export function KnowledgePanel({ pid, variant }: { pid: string; variant: string | null }) {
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
      <p className="small muted" style={{ marginTop: 0 }}>{variant
        ? `Past incidents come from ${variant} train-split cases only; runbooks and application notes are general knowledge shared by all projects.`
        : 'Past incidents come from the train split of all variants, plus the runbooks and application notes.'}</p>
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
