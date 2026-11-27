import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, errorMessage, fmtTime, pct } from '../api'
import { useCanAct } from '../authContext'
import { SeverityBadge, StatusBadge } from '../components/Badges'
import { Empty, ErrorState, Loading, Notice } from '../components/States'
import { usePageTitle } from '../usePageTitle'
import type { CaseMeta, IncidentSummary } from '../types'

export default function Incidents() {
  usePageTitle('Incidents')
  const nav = useNavigate()
  const canAct = useCanAct()
  const [incidents, setIncidents] = useState<IncidentSummary[] | null>(null)
  const [listError, setListError] = useState<string | null>(null)
  const [cases, setCases] = useState<CaseMeta[]>([])
  const [split, setSplit] = useState('test')
  const [source, setSource] = useState('')
  const [caseId, setCaseId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const [showInfo, setShowInfo] = useState(false)

  const load = useCallback(() => {
    setListError(null)
    return api.incidents().then(setIncidents).catch(e => setListError(errorMessage(e)))
  }, [])
  useEffect(() => { load() }, [load])
  useEffect(() => { api.cases(split).then(setCases).catch(e => setError(errorMessage(e))) }, [split])

  const sources = useMemo(() => [...new Set(cases.map(c => c.source_dataset))].sort(), [cases])
  const shown = cases.filter(c => !source || c.source_dataset === source)
  useEffect(() => { if (shown.length && !shown.some(c => c.combined_case_id === caseId)) setCaseId(shown[0].combined_case_id) }, [shown, caseId])

  const replay = async () => {
    if (busy) return
    setBusy(true); setError(null); setDone(null)
    try {
      const r = await api.replay(caseId)
      const list = await api.incidents()
      setIncidents(list)
      const target = list.find(i => r.incident_ids.includes(i.id) && i.recommendation) ?? list.find(i => r.incident_ids.includes(i.id))
      if (target) nav(`/incidents/${target.id}`)
      else setDone(`Replay finished: no anomalies in ${caseId} were strong enough to open an incident.`)
    } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }

  const SEV: Record<string, number> = { critical: 2, warning: 1, info: 0 }
  if (incidents === null) {
    return <div className="stack"><h1>Incidents</h1>{listError ? <ErrorState message={listError} onRetry={load} /> : <Loading label="Loading incidents…" />}</div>
  }
  const visible = incidents
    .filter(i => showInfo || i.severity !== 'info')
    .sort((a, b) => (SEV[b.severity] - SEV[a.severity]) || (b.created_at - a.created_at))
  const hidden = incidents.length - incidents.filter(i => i.severity !== 'info').length
  const awaiting = incidents.filter(i => i.status === 'AWAITING_APPROVAL').length
  const critical = incidents.filter(i => i.severity === 'critical').length

  return (
    <div className="stack">
      <div className="row spread">
        <h1>Incidents</h1>
      </div>

      <div className="kpis">
        <div className="kpi"><div className="v">{incidents.length - hidden}</div><div className="l">actionable incidents</div></div>
        <div className="kpi"><div className="v">{critical}</div><div className="l">critical</div></div>
        <div className="kpi"><div className="v">{awaiting}</div><div className="l">awaiting approval</div></div>
        <div className="kpi"><div className="v">{incidents.reduce((a, i) => a + i.n_raw_alerts, 0)}</div><div className="l">raw alerts correlated</div></div>
      </div>

      <div className="card">
        <h2>Replay a recorded fault-injection case</h2>
        <p className="muted small" style={{ marginTop: 0 }}>
          Streams the case's metrics, logs and traces through detection, correlation, root cause analysis and the investigation agent,
          exactly as if it were live. Test-split cases were never used for training or tuning.
        </p>
        <div className="row">
          <select value={split} onChange={e => setSplit(e.target.value)} aria-label="split">
            <option value="test">test split</option><option value="val">validation split</option><option value="train">train split</option>
          </select>
          <select value={source} onChange={e => setSource(e.target.value)} aria-label="source">
            <option value="">all sources</option>
            {sources.map(s => <option key={s} value={s}>{s}</option>)}
          </select>
          <select value={caseId} onChange={e => setCaseId(e.target.value)} style={{ minWidth: 280, maxWidth: '100%' }} aria-label="case">
            {shown.map(c => <option key={c.combined_case_id} value={c.combined_case_id}>{c.combined_case_id}</option>)}
          </select>
          <button className="primary" disabled={!caseId || busy || !canAct} onClick={replay} aria-busy={busy}>
            {busy ? <><span className="spinner light" aria-hidden="true" /> Investigating…</> : 'Replay & investigate'}
          </button>
        </div>
        {!canAct && <p className="muted small">Your account has the viewer role: you can open incidents but not start replays.</p>}
        {busy && <p className="muted small" role="status">Running detection, root cause analysis and the agent. This usually takes 5–30 seconds.</p>}
        {done && <Notice kind="info">{done}</Notice>}
        {error && <p className="error" role="alert">{error}</p>}
      </div>

      <div className="card">
        <h2>Incidents
          <label className="small muted" style={{ marginLeft: 'auto', fontWeight: 400 }}>
            <input type="checkbox" checked={showInfo} onChange={e => setShowInfo(e.target.checked)} style={{ marginRight: 6 }} />
            show {hidden} low-severity group{hidden === 1 ? '' : 's'} (recorded, not investigated)
          </label>
        </h2>
        {listError && <ErrorState message={listError} onRetry={load} title="Could not refresh the list" />}
        {visible.length === 0 ? (
          <Empty title={incidents.length ? 'No actionable incidents' : 'No incidents yet'}>
            {incidents.length ? 'Only low-severity groups were recorded; tick the box above to show them.' : canAct ? 'Replay a recorded case above to see the full investigation.' : 'An engineer has not replayed any case yet.'}
          </Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead><tr>
                <th>Severity</th><th>Incident</th><th>Application</th><th>Started</th><th>Affected</th>
                <th>Top root-cause candidate</th><th>Status</th><th>Recommendation</th>
              </tr></thead>
              <tbody>
                {visible.map(i => (
                  <tr key={i.id} className="clickable" onClick={() => nav(`/incidents/${i.id}`)}>
                    <td><SeverityBadge s={i.severity} /></td>
                    <td><Link className="mono" to={`/incidents/${i.id}`} onClick={e => e.stopPropagation()}>{i.id}</Link><div className="muted small">{i.case_id}</div></td>
                    <td>{i.application}<div className="muted small">{i.source_dataset}</div></td>
                    <td className="small">{fmtTime(i.start_time)}</td>
                    <td className="small">{i.affected_services.slice(0, 3).join(', ')}{i.affected_services.length > 3 ? ` +${i.affected_services.length - 3}` : ''}</td>
                    <td>{i.top_candidate ? <><b>{i.top_candidate.service}</b> <span className="muted small">{pct(i.top_candidate.confidence)}</span></> : <span className="muted small">not investigated (low severity)</span>}</td>
                    <td><StatusBadge s={i.status} /></td>
                    <td className="small">{i.recommendation ? <>{i.recommendation.action_id}<br /><StatusBadge s={i.recommendation.status} /></> : '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
