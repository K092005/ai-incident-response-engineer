import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage, fmtTime, incidentsApi, pct } from '../../api'
import { RiskBadge, SeverityBadge, StatusBadge } from '../../components/Badges'
import { Icon } from '../../components/Icon'
import { IncidentList } from '../../components/IncidentList'
import { Markdown } from '../../components/Markdown'
import { Empty, ErrorState, Loading } from '../../components/States'
import type { ProjectAnomalies, ProjectInvestigation, ProjectRca } from '../../types'
import { KnowledgePanel } from './AnalysisTab'
import type { TabProps } from './ProjectWorkspace'

/** Every section here reads only this project's incidents: the API scopes the query by project
 *  (and answers 404 to non-members), the UI only passes the id. */

const noIncidents = (p: TabProps['project']) => (p.kind === 'dataset_variant'
  ? 'Analyse a case in Data processing to create them.' : 'Replay a case in Data processing to create them.')

function useLoad<T>(fn: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(() => { setError(null); fn().then(setData).catch(e => setError(errorMessage(e))) }, [fn])
  useEffect(() => { load() }, [load])
  return { data, error, load }
}

export function IncidentsTab({ project }: TabProps) {
  return <IncidentList projectId={project.id} emptyHint={`No incidents detected in this project yet. ${noIncidents(project)}`} />
}

function Counts({ title, m }: { title: string; m: Record<string, number> }) {
  const rows = Object.entries(m).sort((a, b) => b[1] - a[1])
  return (
    <div className="card"><h3 style={{ marginTop: 0 }}>{title}</h3>
      {rows.length === 0 ? <p className="muted small">–</p> : <table><tbody>{rows.map(([k, v]) => <tr key={k}><td className="small">{k.replace(/_/g, ' ')}</td><td className="num">{v}</td></tr>)}</tbody></table>}
    </div>
  )
}

export function AnomaliesTab({ project }: TabProps) {
  const pid = project.id
  const { data, error, load } = useLoad<ProjectAnomalies>(useCallback(() => incidentsApi.projectAnomalies(pid), [pid]))
  const [sev, setSev] = useState('')
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!data) return <Loading label="Loading anomalies…" />
  if (data.total === 0) return <Empty title="No anomalies recorded">{noIncidents(project)} Only anomalies grouped into an incident are stored.</Empty>
  const items = data.items.filter(e => !sev || e.severity === sev)
  return (
    <div className="stack">
      <div className="kpis">
        <div className="kpi"><div className="v">{data.total}</div><div className="l">anomaly events in this project's incidents</div></div>
        {['critical', 'warning', 'info'].map(s => <div className="kpi" key={s}><div className="v">{data.by_severity[s] ?? 0}</div><div className="l">{s}</div></div>)}
      </div>
      <div className="grid grid-2"><Counts title="By detector" m={data.by_detector} /><Counts title="By modality" m={data.by_modality} /></div>
      <div className="card" style={{ padding: 0 }}>
        <div className="row spread" style={{ padding: '12px 16px' }}>
          <h2 style={{ margin: 0 }}>Strongest anomalies</h2>
          <select value={sev} onChange={e => setSev(e.target.value)} aria-label="Filter by severity">
            <option value="">Any severity</option><option value="critical">Critical</option><option value="warning">Warning</option><option value="info">Info</option></select>
        </div>
        <div className="table-wrap" style={{ maxHeight: 520, overflowY: 'auto' }}><table>
          <thead><tr><th>Time</th><th>Service</th><th>Modality</th><th>Detector</th><th>Signal</th><th>Score</th><th>Incident</th></tr></thead>
          <tbody>{items.slice(0, 200).map(e => (
            <tr key={e.id}><td className="small">{fmtTime(e.timestamp)}</td><td>{e.service}</td><td className="small">{e.signal_type}</td>
              <td className="small">{e.detector}</td><td className="small">{e.metric_name ?? '–'}</td>
              <td><span className={`badge ${e.severity}`}>{e.score.toFixed(2)}</span></td>
              <td><Link className="mono small" to={`/projects/${pid}/incidents/${e.incident_id}`}>{e.incident_id}</Link></td></tr>))}</tbody>
        </table></div>
        <p className="small muted" style={{ padding: '0 16px 12px' }}>Showing {Math.min(items.length, 200)} of {items.length}, strongest first. Detection runs when a case is analysed; isolated anomalies that never formed an incident are not stored.</p>
      </div>
    </div>
  )
}

export function RcaTab({ project }: TabProps) {
  const pid = project.id
  const { data, error, load } = useLoad<ProjectRca>(useCallback(() => incidentsApi.projectRca(pid), [pid]))
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!data) return <Loading label="Loading root cause analyses…" />
  if (data.total === 0) return <Empty title="No root cause analysis yet">{noIncidents(project)}</Empty>
  const conclusive = data.items.filter(i => i.conclusive).length
  return (
    <div className="stack">
      <div className="kpis">
        <div className="kpi"><div className="v">{data.total}</div><div className="l">incidents analysed</div></div>
        <div className="kpi"><div className="v">{conclusive}</div><div className="l">root cause identified</div></div>
        <div className="kpi"><div className="v">{data.total - conclusive}</div><div className="l">inconclusive / ambiguous</div></div>
      </div>
      <p className="small muted" style={{ margin: 0 }}>Scores are softmax-normalised relative scores among the candidates of one incident, not calibrated probabilities.</p>
      <div className="grid grid-2">
        <Counts title="Probable root-cause services" m={data.root_cause_services} />
        <Counts title="RCA outcome" m={data.by_status} />
      </div>
      <div className="card" style={{ padding: 0 }}><div className="table-wrap"><table>
        <thead><tr><th>Incident</th><th>Outcome</th><th>Top candidate</th><th>Fault type</th><th>Evidence gaps</th></tr></thead>
        <tbody>{data.items.map(i => (
          <tr key={i.incident.id}>
            <td><Link className="strong-link" to={`/projects/${pid}/incidents/${i.incident.id}`}>{i.incident.title}</Link><div className="mono small muted">{i.incident.id}</div></td>
            <td><StatusBadge s={i.conclusive ? 'identified' : i.status === 'completed' ? 'ambiguous' : 'inconclusive'} /></td>
            <td className="small">{i.top ? <><b>{i.top.service}</b> ({pct(i.top.score)})</> : '–'}</td>
            <td className="small">{i.fault_type_label ?? '–'}</td>
            <td className="small">{i.evidence_gaps.length ? i.evidence_gaps.slice(0, 2).join('; ').replace(/_/g, ' ') : '–'}</td>
          </tr>))}</tbody>
      </table></div></div>
    </div>
  )
}

export function AiTab({ project }: TabProps) {
  const pid = project.id
  const { data, error, load } = useLoad<ProjectInvestigation[]>(useCallback(() => incidentsApi.projectInvestigations(pid), [pid]))
  return (
    <div className="stack">
      {error ? <ErrorState message={error} onRetry={load} /> : !data ? <Loading label="Loading investigations…" /> : data.length === 0
        ? <Empty title="No AI investigations yet">{noIncidents(project)}</Empty> : (
          <div className="card" style={{ padding: 0 }}><div className="table-wrap"><table>
            <thead><tr><th>Incident</th><th>Explanation</th><th>Grounding</th><th>Recommendation</th></tr></thead>
            <tbody>{data.map(x => (
              <tr key={x.incident.id}>
                <td><Link className="strong-link" to={`/projects/${pid}/incidents/${x.incident.id}#ai`}>{x.incident.title}</Link>
                  <div className="small muted">{fmtTime(x.created_at)} · {x.llm_used ? x.llm_model : 'template explainer'}</div></td>
                <td className="small" style={{ maxWidth: 420 }}>{x.explanation}{x.explanation.length >= 400 ? '…' : ''}
                  <div className="muted">{x.retrieved.length} retrieved document{x.retrieved.length === 1 ? '' : 's'}</div></td>
                <td><span className={`badge ${x.grounded ? 'ok' : 'critical'}`}>{x.grounded ? 'grounded' : 'ungrounded'}</span></td>
                <td className="small">{x.recommendation ? <><span className="mono">{x.recommendation.action_id}</span> on {x.recommendation.target}
                  <div className="row" style={{ gap: 4, marginTop: 4 }}><RiskBadge r={x.recommendation.risk_level} /><StatusBadge s={x.recommendation.status} /></div></> : '–'}</td>
              </tr>))}</tbody>
          </table></div></div>
        )}
      <KnowledgePanel pid={pid} variant={project.kind === 'dataset_variant' ? project.dataset_variant : null} />
    </div>
  )
}

export function ReportsTab({ project }: TabProps) {
  const pid = project.id
  const { data, error, load } = useLoad<string>(useCallback(() => incidentsApi.reportText(pid), [pid]))
  return (
    <div className="stack">
      <div className="row">
        <a className="btn" href={incidentsApi.reportUrl(pid, 'md')} download><Icon name="download" /> Incident report (Markdown)</a>
        <a className="btn" href={incidentsApi.reportUrl(pid, 'csv')} download><Icon name="download" /> Incident export (CSV)</a>
      </div>
      <div className="card">
        {error ? <ErrorState message={error} onRetry={load} /> : data === null ? <Loading label="Building the report…" /> : <div className="markdown"><Markdown source={data} /></div>}
      </div>
      <p className="small muted">Generated on request from this project's stored incidents, RCA results, investigations and approvals; nothing is estimated or added.</p>
    </div>
  )
}

/** Severity/status mix for the project overview (dataset-variant and original projects). */
export function IncidentOverview({ project }: { project: TabProps['project'] }) {
  const pid = project.id
  const { data, error } = useLoad(useCallback(() => incidentsApi.stats({ project_id: pid, min_severity: 'warning' }), [pid]))
  if (error) return null
  return (
    <div className="card">
      <h2>Incidents</h2>
      {!data ? <Loading /> : data.total === 0 ? <p className="muted" style={{ margin: 0 }}>No incidents detected yet.</p> : (
        <dl className="facts">
          <dt title="Warning or critical; low-severity groups are listed on the Incidents tab on request">Total</dt><dd><Link to={`/projects/${pid}/incidents`}>{data.total}</Link></dd>
          <dt>Open</dt><dd>{data.open}</dd>
          <dt>Critical</dt><dd>{data.critical ? <SeverityBadge s="critical" /> : null} {data.critical}</dd>
          <dt>Awaiting approval</dt><dd>{data.awaiting_approval}</dd>
          <dt>Resolved or closed</dt><dd>{data.resolved}</dd>
        </dl>
      )}
    </div>
  )
}
