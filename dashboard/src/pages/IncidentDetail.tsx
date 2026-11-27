import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { FAULT_LABEL, problemText } from '../faults'
import { api, errorMessage, fmtClock, fmtTime, isNotFound, pct } from '../api'
import { useAuth } from '../authContext'
import { RiskBadge, SeverityBadge, StatusBadge } from '../components/Badges'
import ServiceGraph from '../components/ServiceGraph'
import { ErrorState, Loading, NotFound, Notice } from '../components/States'
import { usePageTitle } from '../usePageTitle'
import TimelineChart from '../components/TimelineChart'
import type { GraphData, IncidentDetail as Detail, Timeline } from '../types'


export default function IncidentDetail() {
  const { id = '' } = useParams()
  const [d, setD] = useState<Detail | null>(null)
  const [tl, setTl] = useState<Timeline | null>(null)
  const [g, setG] = useState<GraphData | null>(null)
  const [error, setError] = useState<unknown>(null)
  usePageTitle(`Incident ${id}`)

  const load = useCallback(() => {
    setError(null)
    return api.incident(id).then(setD).catch(e => setError(e))
  }, [id])
  useEffect(() => {
    setD(null); setTl(null); setG(null)
    load()
    api.timeline(id).then(setTl).catch(() => setTl(null))
    api.graph(id).then(setG).catch(() => setG(null))
  }, [id, load])

  if (error && isNotFound(error)) return <NotFound what="incident" />
  if (error && !d) return <ErrorState message={errorMessage(error)} onRetry={load} title="Could not load this incident" />
  if (!d) return <Loading label="Loading incident…" />
  const rca = d.rca, inv = d.investigation, rec = d.recommendations[d.recommendations.length - 1]

  return (
    <div className="stack">
      <div>
        {d.project_id
          ? <Link to={`/projects/${d.project_id}/incidents`} className="small">← {d.source_dataset} project incidents</Link>
          : <Link to="/" className="small">← all incidents</Link>}
        <div className="row spread" style={{ marginTop: 6 }}>
          <div className="row">
            <h1 className="mono">{d.id}</h1>
            <SeverityBadge s={d.severity} />
            <StatusBadge s={d.status} />
          </div>
          <span className="muted small">{d.application} · {d.source_dataset} · case {d.case_id}</span>
        </div>
      </div>

      <ProblemSummary d={d} />

      <div className="kpis">
        <div className="kpi"><div className="v">{fmtClock(d.start_time)}</div><div className="l">detected ({fmtTime(d.start_time).split(',')[0]})</div></div>
        <div className="kpi"><div className="v">{d.affected_services.length}</div><div className="l">affected services</div></div>
        <div className="kpi"><div className="v">{d.n_raw_alerts} → 1</div><div className="l">raw alerts → incident ({d.n_events} after dedup)</div></div>
        <div className="kpi"><div className="v">{rca?.candidates[0]?.service ?? '–'}</div><div className="l">top root-cause candidate {rca ? pct(rca.confidence) : ''}</div></div>
        <div className="kpi"><div className="v">{rca?.predicted_fault_type ? FAULT_LABEL[rca.predicted_fault_type] ?? rca.predicted_fault_type : '–'}</div><div className="l">predicted fault type {rca?.fault_type_confidence ? pct(rca.fault_type_confidence) : ''}</div></div>
      </div>

      {!rca && <div className="card"><p className="muted" style={{ margin: 0 }}>This incident only contains low-severity (info) anomalies, so it was recorded but not investigated.</p></div>}

      {tl && <div className="card"><h2>Telemetry timeline</h2><TimelineChart t={tl} /></div>}

      <div className="grid grid-2">
        {rca && (
          <div className="card">
            <h2>Root cause ranking <StatusBadge s={rca.status} /></h2>
            <table>
              <tbody>
                {rca.candidates.map(c => (
                  <tr key={c.service}>
                    <td style={{ width: 28 }} className="muted">#{c.rank}</td>
                    <td>
                      <b>{c.service}</b>
                      <div className="bar" style={{ margin: '4px 0' }}><span style={{ width: pct(c.confidence, 1) }} className={c.rank === 1 ? 'top' : ''} /></div>
                      <div className="row" style={{ gap: 4 }}>{c.reason_codes.map(r => <span key={r} className="badge neutral" style={{ fontSize: 11 }}>{r.replace(/_/g, ' ').toLowerCase()}</span>)}</div>
                    </td>
                    <td style={{ width: 60, textAlign: 'right' }}>{pct(c.confidence)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rca.causal_path.length > 1 && (
              <>
                <h3 style={{ marginTop: 14 }}>Propagation path</h3>
                <div className="path" style={{ marginTop: 6 }}>
                  {rca.causal_path.map((s, i) => <span key={s}>{i > 0 && <span className="arrow">→ </span>}<span className={i === rca.causal_path.length - 1 ? 'badge critical' : 'badge neutral'}>{s}</span></span>)}
                </div>
              </>
            )}
            {rca.evidence_limitations.length > 0 && <p className="muted small">Evidence limitations: {rca.evidence_limitations.join(', ').replace(/_/g, ' ')}</p>}
            <p className="muted small">Method: {rca.method}. Confidence is a softmax over candidate scores, not a calibrated probability.</p>
          </div>
        )}
        {rca && (
        <div className="card">
          <h2>Supporting evidence</h2>
          {rca.evidence.map(e => (
            <div key={e.evidence_id} className="evidence-item">
              <span className="badge accent mono">{e.evidence_id}</span>
              <span className="badge neutral">{e.type}</span>
              <span>{e.summary}</span>
            </div>
          ))}
          <EventLog d={d} />
        </div>
        )}
      </div>

      {g && <div className="card"><h2>Service dependency graph</h2><ServiceGraph g={g} /></div>}

      {inv && (
        <div className="grid grid-2">
          <div className="card">
            <h2>AI investigation
              <span className={`badge ${inv.llm_used ? 'accent' : 'neutral'}`}>{inv.llm_used ? inv.llm_model : 'template explainer (no LLM)'}</span>
              <span className={`badge ${inv.grounding.grounded ? 'ok' : 'critical'}`}>{inv.grounding.grounded ? 'grounded' : 'ungrounded claims'}</span>
            </h2>
            <div className="explanation">{inv.explanation}</div>
            <h3 style={{ marginTop: 14 }}>Retrieved knowledge</h3>
            {inv.retrieved.map(r => (
              <details key={r.doc_id} style={{ marginTop: 8 }}>
                <summary>{r.kind === 'runbook' ? '📘' : r.kind === 'incident' ? '🗂' : '📄'} {r.title} <span className="muted small">({r.doc_id}, similarity {r.score.toFixed(2)})</span></summary>
                <pre>{r.text}</pre>
              </details>
            ))}
            <details style={{ marginTop: 10 }}>
              <summary className="small">Agent steps</summary>
              <ol className="small">{inv.steps_taken.map((s, i) => <li key={i}>{s}</li>)}</ol>
            </details>
          </div>
          {rec && <ApprovalPanel rec={rec} onDone={load} />}
        </div>
      )}

      <div className="grid grid-2">
        <div className="card">
          <h2>Audit trail</h2>
          <table><tbody>
            {d.audit.map((a, i) => (
              <tr key={i}><td className="small muted" style={{ whiteSpace: 'nowrap' }}>{fmtClock(a.ts)}</td><td className="small"><b>{a.actor}</b></td>
                <td className="small">{a.action.replace(/_/g, ' ')}<div className="muted mono" style={{ fontSize: 11, wordBreak: 'break-all' }}>{JSON.stringify(a.detail)}</div></td></tr>
            ))}
          </tbody></table>
        </div>
        <GroundTruth caseId={d.case_id} predicted={rca?.candidates[0]?.service} />
      </div>
    </div>
  )
}

function EventLog({ d }: { d: Detail }) {
  return (
    <details style={{ marginTop: 12 }}>
      <summary className="small">All {d.events.length} anomaly events (after de-duplication)</summary>
      <div className="table-wrap"><table>
        <thead><tr><th>Time</th><th>Service</th><th>Signal</th><th>Detector</th><th>What</th><th>Score</th><th>×</th></tr></thead>
        <tbody>{d.events.map(e => (
          <tr key={e.id}>
            <td className="small">{fmtClock(e.timestamp)}</td><td>{e.service}</td><td>{e.signal_type}</td><td className="small">{e.detector}</td>
            <td className="small">{e.metric_name}{e.log_snippets.length > 0 && <div className="snippet">{e.log_snippets[0]}</div>}</td>
            <td><span className={`badge ${e.severity}`}>{e.score.toFixed(2)}</span></td><td className="small">{e.count}</td>
          </tr>))}
        </tbody>
      </table></div>
    </details>
  )
}

function ApprovalPanel({ rec, onDone }: { rec: Detail['recommendations'][number]; onDone: () => Promise<void> }) {
  const { user } = useAuth()
  const canAct = user?.role === 'engineer'
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const pending = rec.status === 'awaiting_approval' || rec.status === 'proposed'
  const decide = async (decision: 'approve' | 'reject') => {
    if (busy) return
    setBusy(decision); setErr(null)
    try {
      await api.decide(rec.id, decision, comment)
      setDone(decision === 'approve' ? 'Approved. A dry run was recorded in the audit trail; nothing was executed.' : 'Rejected. The decision was recorded in the audit trail.')
      await onDone()
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(null) }
  }
  return (
    <div className="card">
      <h2>Recommended action <RiskBadge r={rec.risk_level} /> <StatusBadge s={rec.status} /></h2>
      <div style={{ fontSize: 16 }}><b className="mono">{rec.action_id}</b> on <b>{rec.target}</b></div>
      {rec.runbook_ref && <div className="muted small">from runbook {rec.runbook_ref}</div>}
      {rec.steps.length > 0 && <ol>{rec.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>}
      <p className="muted small">Actions are never executed automatically. Approval records a <b>dry run</b> in the audit log; no infrastructure is changed.</p>
      {done && <Notice>{done}</Notice>}
      {pending && canAct ? (
        <div className="stack" style={{ gap: 8 }}>
          <label htmlFor="decision-comment" className="small"><b>Comment</b> <span className="muted">(optional, recorded with your decision)</span></label>
          <textarea id="decision-comment" value={comment} maxLength={2000} onChange={e => setComment(e.target.value)} placeholder="Why are you approving or rejecting?" />
          <div className="row">
            <button className="approve" disabled={!!busy} onClick={() => decide('approve')} aria-busy={busy === 'approve'}>{busy === 'approve' ? 'Approving…' : 'Approve'}</button>
            <button className="reject" disabled={!!busy} onClick={() => decide('reject')} aria-busy={busy === 'reject'}>{busy === 'reject' ? 'Rejecting…' : 'Reject'}</button>
            <span className="muted small">Signing as <b>{user?.email}</b></span>
          </div>
          {err && <p className="error" role="alert">{err}</p>}
        </div>
      ) : pending ? (
        <p className="muted small">Awaiting approval by an engineer. Your account has the viewer role, so you cannot approve or reject.</p>
      ) : rec.approvals.map((a, i) => (
        <div key={i} className="small"><StatusBadge s={a.decision === 'approve' ? 'APPROVED' : 'REJECTED'} /> by <b>{a.reviewer}</b> at {fmtTime(a.decided_at)}{a.comment && <> – “{a.comment}”</>}</div>
      ))}
    </div>
  )
}

function GroundTruth({ caseId, predicted }: { caseId: string; predicted?: string }) {
  const [gt, setGt] = useState<{ root_cause_service: string; fault_type: string; split: string } | null>(null)
  const [show, setShow] = useState(false)
  useEffect(() => { if (show && !gt) api.groundTruth(caseId).then(setGt).catch(() => setGt(null)) }, [show, gt, caseId])
  return (
    <div className="card">
      <h2>Evaluation check</h2>
      <p className="muted small" style={{ marginTop: 0 }}>The injected fault is known for every replayed case. It is never shown to the pipeline; reveal it here to check the result.</p>
      {!show ? <button onClick={() => setShow(true)}>Reveal injected fault</button> : gt ? (
        <div>
          <div>Injected root cause: <b>{gt.root_cause_service}</b> ({FAULT_LABEL[gt.fault_type] ?? gt.fault_type}) · {gt.split} split</div>
          <div style={{ marginTop: 6 }}>
            {predicted === gt.root_cause_service ? <span className="badge ok">top candidate is correct</span> : <span className="badge critical">top candidate differs</span>}
          </div>
        </div>
      ) : <p className="muted">Loading…</p>}
    </div>
  )
}

/** Plain-language answer to "what went wrong?" at the top of the page. */
function ProblemSummary({ d }: { d: Detail }) {
  const rca = d.rca
  const top = rca?.candidates[0]
  const rec = d.recommendations[d.recommendations.length - 1]
  const weak = !!rca && (rca.status !== 'completed' || rca.confidence < 0.5)
  return (
    <div className={`card problem-card ${!rca ? 'info' : weak ? 'warn' : 'bad'}`}>
      <h2 style={{ margin: 0 }}>What went wrong</h2>
      <p className="problem-line">{problemText({ affected_services: d.affected_services, top_candidate: top ?? null, predicted_fault_type: rca?.predicted_fault_type ?? null })}</p>
      <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
        <li>Detected {fmtTime(d.start_time)} in {d.affected_services.length ? d.affected_services.join(', ') : 'no named service'} ({d.n_raw_alerts} alerts grouped into this incident).</li>
        {rca && top && <li>Most likely root cause <b>{top.service}</b> ({pct(rca.confidence)} confidence{rca.predicted_fault_type ? `; fault type ${pct(rca.fault_type_confidence)}` : ''}).
          {rca.causal_path.length > 1 && <> It spread along {rca.causal_path.join(' → ')}.</>}</li>}
        {rca && weak && <li>The evidence is weak ({rca.status.replace(/_/g, ' ')}); check the other candidates below before acting.</li>}
        {rec && <li>Recommended next step: <span className="mono">{rec.action_id}</span> on <b>{rec.target}</b> ({rec.status.replace(/_/g, ' ')}).</li>}
        {!rca && <li>Only low-severity anomalies, so no root cause analysis was run.</li>}
      </ul>
    </div>
  )
}
