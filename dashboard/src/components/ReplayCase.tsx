import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, errorMessage } from '../api'
import { useCanAct } from '../authContext'
import type { CaseMeta } from '../types'
import { Notice } from './States'

/** Replays a recorded case through the original project's pipeline (incidents get project_id NULL).
 *  `linkFor` decides where to open the resulting incident (global page or the project workspace). */
export function ReplayCase({ onDone, linkFor = id => `/incidents/${id}` }: { onDone?: () => void; linkFor?: (id: string) => string }) {
  const nav = useNavigate()
  const canAct = useCanAct()
  const [cases, setCases] = useState<CaseMeta[]>([])
  const [split, setSplit] = useState('test')
  const [source, setSource] = useState('')
  const [caseId, setCaseId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)

  useEffect(() => { api.cases(split).then(setCases).catch(e => setError(errorMessage(e))) }, [split])
  const sources = useMemo(() => [...new Set(cases.map(c => c.source_dataset))].sort(), [cases])
  const shown = useMemo(() => cases.filter(c => !source || c.source_dataset === source), [cases, source])
  useEffect(() => { if (shown.length && !shown.some(c => c.combined_case_id === caseId)) setCaseId(shown[0].combined_case_id) }, [shown, caseId])

  const replay = async () => {
    if (busy) return
    setBusy(true); setError(null); setDone(null)
    try {
      const r = await api.replay(caseId)
      onDone?.()
      if (r.incident_ids.length === 0) { setDone(`Replay finished: no anomalies in ${caseId} were strong enough to open an incident.`); return }
      const details = await Promise.all(r.incident_ids.map(id => api.incident(id)))
      const target = details.find(d => d.recommendations.length) ?? details[0]
      nav(linkFor(target.id))
    } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }

  return (
    <div>
      <p className="muted small" style={{ marginTop: 0 }}>
        Streams the case's metrics, logs and traces through detection, correlation, root cause analysis and the investigation agent.
        Incidents created here belong to the original project. Replaying the same case again does not create duplicates.
      </p>
      <div className="row">
        <select value={split} onChange={e => setSplit(e.target.value)} aria-label="split">
          <option value="test">test split</option><option value="val">validation split</option><option value="train">train split</option>
        </select>
        <select value={source} onChange={e => setSource(e.target.value)} aria-label="source">
          <option value="">all sources</option>{sources.map(s => <option key={s} value={s}>{s}</option>)}
        </select>
        <select value={caseId} onChange={e => setCaseId(e.target.value)} style={{ minWidth: 240, maxWidth: '100%' }} aria-label="case">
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
  )
}
