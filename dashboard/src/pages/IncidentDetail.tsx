import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { FAULT_LABEL, problemText } from '../faults'
import { api, errorMessage, fmtClock, fmtTime, incidentsApi, isNotFound, pct } from '../api'
import { useAuth } from '../authContext'
import { RiskBadge, SeverityBadge, StatusBadge } from '../components/Badges'
import { Icon } from '../components/Icon'
import ServiceGraph from '../components/ServiceGraph'
import { ErrorState, Loading, NotFound, Notice } from '../components/States'
import TimelineChart from '../components/TimelineChart'
import { useToast } from '../toastContext'
import { usePageTitle } from '../usePageTitle'
import type { DetectionConfig, GraphData, IncidentDetail as Detail, InvestigationHistory, Lifecycle, RcaView, Timeline } from '../types'

type Rec = Detail['recommendations'][number]
const CLOSED = ['RESOLVED', 'CLOSED', 'FALSE_POSITIVE']

/** Incident details: the card layout of the original page, with the Phase 15 extras
 *  (status management, observed vs inferred, lifecycle, gaps, history) in drop-down sections.
 *  Opened from a project (/projects/:pid/incidents/:iid) the API also checks the incident belongs to it. */
export default function IncidentDetail() {
  const { id = '', iid, pid } = useParams()
  const incidentId = iid ?? id
  const { user } = useAuth()
  const [d, setD] = useState<Detail | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [tl, setTl] = useState<Timeline | null>(null)
  const [g, setG] = useState<GraphData | null>(null)
  const [life, setLife] = useState<Lifecycle | null>(null)
  const [rcav, setRcav] = useState<RcaView | null>(null)
  const [det, setDet] = useState<DetectionConfig | null>(null)
  const [hist, setHist] = useState<InvestigationHistory | null>(null)
  usePageTitle(d ? d.title : `Incident ${incidentId}`)

  const load = useCallback(async () => {
    setError(null)
    try {
      setD(await api.incident(incidentId, pid))
      incidentsApi.lifecycle(incidentId).then(setLife).catch(() => setLife(null))
      incidentsApi.rca(incidentId).then(setRcav).catch(() => setRcav(null))
      incidentsApi.investigations(incidentId).then(setHist).catch(() => setHist(null))
    } catch (e) { setError(e) }
  }, [incidentId, pid])
  useEffect(() => {
    setD(null); setTl(null); setG(null); setLife(null); setRcav(null); setDet(null); setHist(null)
    load()
    api.timeline(incidentId).then(setTl).catch(() => setTl(null))
    api.graph(incidentId).then(setG).catch(() => setG(null))
    incidentsApi.anomalies(incidentId).then(a => setDet(a.detection)).catch(() => setDet(null))
  }, [incidentId, load])

  if (error && isNotFound(error)) return <NotFound what="incident" back={pid ? `/projects/${pid}/incidents` : '/'} backLabel={pid ? 'Back to the project incidents' : 'Go to incidents'} />
  if (error && !d) return <ErrorState message={errorMessage(error)} onRetry={load} title="Could not load this incident" />
  if (!d) return <Loading label="Loading incident…" />
  const canEdit = user?.role === 'engineer'
  const rca = d.rca, top = rca?.candidates[0], rec = d.recommendations[d.recommendations.length - 1]
  const projectLink = d.project_id ? `/projects/${d.project_id}` : '/'
  const incidentsLink = d.project_id ? `/projects/${d.project_id}/incidents` : '/'

  return (
    <div className="stack">
      <div>
        <nav className="breadcrumb small" aria-label="Breadcrumb">
          <Link to="/projects">Projects</Link> / <Link to={projectLink}>{d.project_name}</Link> / <Link to={incidentsLink}>Incidents</Link> / <span className="mono">{d.id}</span>
        </nav>
        <div className="row spread" style={{ marginTop: 6, alignItems: 'flex-start' }}>
          <div style={{ minWidth: 0 }}>
            <h1>{d.title}</h1>
            <div className="row" style={{ gap: 6, marginTop: 6 }}>
              <span className="mono small muted">{d.id}</span>
              <SeverityBadge s={d.severity} /><StatusBadge s={d.status} />
              <span className="badge accent">{d.project_kind === 'original' ? 'Original project' : d.dataset_variant}</span>
            </div>
          </div>
          <span className="muted small">{d.application} · {d.source_dataset} · case <span className="mono">{d.case_id}</span></span>
        </div>
      </div>

      <ProblemSummary d={d} />

      <div className="kpis">
        <div className="kpi"><div className="v">{fmtClock(d.start_time)}</div><div className="l">detected ({fmtTime(d.start_time).split(',')[0]}, recording time)</div></div>
        <div className="kpi"><div className="v">{d.affected_services.length}</div><div className="l">affected services</div></div>
        <div className="kpi"><div className="v">{d.n_raw_alerts} → 1</div><div className="l">raw alerts → incident ({d.n_events} after dedup)</div></div>
        <div className="kpi"><div className="v wrap">{top?.service ?? '–'}</div><div className="l">top candidate {top ? `(relative score ${pct(top.confidence)})` : ''}</div></div>
        <div className="kpi"><div className="v wrap">{rca?.predicted_fault_type ? FAULT_LABEL[rca.predicted_fault_type] ?? rca.predicted_fault_type : '–'}</div>
          <div className="l">predicted fault type {rca?.fault_type_confidence ? `(classifier score ${pct(rca.fault_type_confidence)})` : ''}</div></div>
      </div>

      <div className="folds">
        <Fold title="Manage incident" hint={`${d.status_label} · owner ${d.owner ?? 'unassigned'}${canEdit ? ' · change status, assign, comment' : ''}`}>
          <Manage d={d} canEdit={canEdit} onDone={load} />
        </Fold>
        <Fold title="Problem description" hint="what the telemetry shows vs what the analysis infers">
          <div className="grid grid-2">
            <div><h3>Observed (from telemetry)</h3>
              <ul className="fact-list">{d.description.observed.map((f, i) => <li key={i}>{f.text}{f.evidence && f.evidence.length > 0 && f.evidence.length <= 3 && <span className="muted small"> [{f.evidence.join(', ')}]</span>}</li>)}</ul></div>
            <div><h3>Inferred (by the analysis)</h3>
              <ul className="fact-list">{d.description.inferred.map((f, i) => <li key={i}>{f.text} <span className="badge neutral">{f.source}</span></li>)}</ul></div>
          </div>
        </Fold>
        <Fold title="Incident lifecycle" hint="recording time vs response time">
          {!life ? <Loading /> : (
            <div className="grid grid-2">
              <div><h3>In the telemetry (recording time)</h3>
                <ol className="timeline">{life.telemetry.map((t, i) => (
                  <li key={i} className={`tl-${t.kind}`}><span className="small muted mono">{fmtTime(t.ts)}</span> {t.text}</li>))}</ol></div>
              <div><h3>In the response (processing time)</h3>
                <ol className="timeline">{life.processing.map((t, i) => (
                  <li key={i} className={`tl-${t.kind}`}><span className="small muted mono">{fmtTime(t.ts)}</span> {activityText(t.kind, t.detail ?? {})}</li>))}</ol>
                {!life.resolved && <p className="small muted">Not resolved yet: resolution must be confirmed by a person.</p>}</div>
            </div>
          )}
        </Fold>
      </div>

      {!rca && <div className="card"><p className="muted" style={{ margin: 0 }}>
        {rcav?.message ?? 'No root cause analysis has been run for this incident.'} Incidents made only of low-severity (info) anomalies are recorded but not investigated.</p></div>}

      {tl && <div className="card"><h2>Telemetry timeline</h2><TimelineChart t={tl} /></div>}

      {rca && (
        <div className="grid grid-2">
          <RootCauseCard d={d} v={rcav} />
          <EvidenceCard d={d} det={det} />
        </div>
      )}

      {g && <div className="card"><h2>Service dependency graph</h2><ServiceGraph g={g} /></div>}

      <div className="grid grid-2">
        <AiCard d={d} hist={hist} canEdit={canEdit} onDone={load} />
        {rec ? <RecommendationCard d={d} rec={rec} canEdit={canEdit} onDone={load} />
          : <div className="card"><h2>Recommended action</h2><p className="muted small" style={{ margin: 0 }}>No recommendation yet.</p>
            {canEdit && !CLOSED.includes(d.status) && <ProposeForm d={d} onDone={load} />}</div>}
      </div>

      <div className="grid grid-2">
        <AuditCard d={d} />
        <GroundTruth caseId={d.case_id} predicted={top?.service} />
      </div>
    </div>
  )
}

const num = (v: number | null) => (v == null ? '–' : Math.abs(v) >= 1000 ? v.toExponential(2) : v.toPrecision(3))

/** Collapsible card used for the secondary sections. */
function Fold({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <details className="card fold">
      <summary><span className="fold-title">{title}</span>{hint && <span className="fold-hint">{hint}</span>}</summary>
      <div className="fold-body">{children}</div>
    </details>
  )
}

/** Plain-language answer to "what went wrong?" (scores worded as relative, not confidence). */
function ProblemSummary({ d }: { d: Detail }) {
  const rca = d.rca
  const top = rca?.candidates[0]
  const rec = d.recommendations[d.recommendations.length - 1]
  const weak = !!rca && rca.status !== 'completed'
  const closed = CLOSED.includes(d.status)
  return (
    <div className={`card problem-card ${closed ? 'ok' : !rca ? 'info' : weak || d.severity !== 'critical' ? 'warn' : 'bad'}`}>
      <h2 style={{ margin: 0 }}>What went wrong</h2>
      <p className="problem-line">{rca && weak ? `Inconclusive: anomalies in ${d.affected_services.slice(0, 3).join(', ')}` : problemText({ affected_services: d.affected_services, top_candidate: top ?? null, predicted_fault_type: rca?.predicted_fault_type ?? null })}</p>
      <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
        <li>Detected {fmtTime(d.start_time)} in {d.affected_services.length ? d.affected_services.join(', ') : 'no named service'} ({d.n_raw_alerts} alerts grouped into this incident).</li>
        {rca && top && !weak && <li>Probable root cause <b>{top.service}</b> (relative score {pct(top.confidence)} among the candidates; not a calibrated probability).
          {rca.causal_path.length > 1 && <> Probable spread: {rca.causal_path.join(' → ')}.</>}</li>}
        {rca && weak && <li>The evidence is weak ({rca.status.replace(/_/g, ' ')}); treat the candidates as hypotheses.</li>}
        {!rca && <li>Only low-severity anomalies, so no root cause analysis was run.</li>}
        {rec && !closed && <li>Next step: <span className="mono">{rec.action_id}</span> on <b>{rec.target}</b> ({rec.status.replace(/_/g, ' ')}).</li>}
        <li>Status: <b>{d.status_label}</b>{closed ? '' : ' (not resolved)'}{d.resolution_note && <> · resolution: “{d.resolution_note}”</>}.</li>
      </ul>
    </div>
  )
}

/** Status change, owner and comments (in the "Manage incident" drop-down). */
function Manage({ d, canEdit, onDone }: { d: Detail; canEdit: boolean; onDone: () => Promise<void> }) {
  const toast = useToast()
  const [to, setTo] = useState('')
  const [note, setNote] = useState('')
  const [owner, setOwner] = useState('')
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const sel = d.allowed_transitions.find(t => t.status === to)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!to || busy) return
    setBusy(true); setErr(null)
    try { await incidentsApi.setStatus(d.id, to, note); toast.ok(`Status changed to ${sel?.label ?? to}.`); setTo(''); setNote(''); await onDone() }
    catch (x) { setErr(errorMessage(x)) } finally { setBusy(false) }
  }
  const assign = async (email: string | null) => {
    try { await incidentsApi.setOwner(d.id, email); toast.ok(email ? `Assigned to ${email}.` : 'Unassigned.'); setOwner(''); await onDone() }
    catch (x) { toast.error(errorMessage(x)) }
  }
  const addComment = async (e: FormEvent) => {
    e.preventDefault()
    if (!comment.trim()) return
    try { await incidentsApi.comment(d.id, comment.trim()); setComment(''); toast.ok('Comment added.'); await onDone() } catch (x) { toast.error(errorMessage(x)) }
  }
  if (!canEdit) return <p className="muted small" style={{ margin: 0 }}>Your account can view this incident but not change it.</p>
  return (
    <div className="grid grid-2">
      <form onSubmit={submit} className="stack" style={{ gap: 8 }}>
        <b className="small">Change status</b>
        {d.allowed_transitions.length === 0 ? <p className="muted small" style={{ margin: 0 }}>No manual change is possible now (waiting for the approval workflow).</p> : (
          <>
            <select value={to} onChange={e => setTo(e.target.value)} aria-label="New status">
              <option value="">Choose the next status…</option>
              {d.allowed_transitions.map(t => <option key={t.status} value={t.status}>{t.label}</option>)}
            </select>
            {to && <textarea value={note} onChange={e => setNote(e.target.value)} maxLength={4000} rows={2} aria-label="Note"
              placeholder={sel?.note_required ? 'Required: what was done / why' : 'Optional note'} />}
            <div><button className="primary" disabled={!to || busy || (!!sel?.note_required && note.trim().length < 5)}>{busy ? 'Saving…' : 'Change status'}</button></div>
          </>
        )}
        {err && <p className="error" role="alert">{err}</p>}
        <p className="muted small" style={{ margin: 0 }}>Awaiting approval and Remediating are set by the approval workflow only. Resolving needs a note from a person.</p>
      </form>
      <div className="stack" style={{ gap: 8 }}>
        <b className="small">Owner</b>
        <form className="row" onSubmit={e => { e.preventDefault(); if (owner.trim()) assign(owner.trim()) }}>
          <input type="email" value={owner} onChange={e => setOwner(e.target.value)} placeholder={d.owner ?? 'Assign owner (e-mail)'} aria-label="Owner e-mail" style={{ flex: 1, minWidth: 160 }} />
          <button disabled={!owner.trim()}>Assign</button>
          {d.owner && <button type="button" className="link-btn" onClick={() => assign(null)}>Unassign</button>}
        </form>
        <b className="small">Comment</b>
        <form onSubmit={addComment} className="row">
          <input value={comment} onChange={e => setComment(e.target.value)} maxLength={4000} placeholder="Add a comment (shown in the audit trail)" aria-label="Comment" style={{ flex: 1, minWidth: 160 }} />
          <button disabled={!comment.trim()}><Icon name="plus" /> Add</button>
        </form>
      </div>
    </div>
  )
}

function RootCauseCard({ d, v }: { d: Detail; v: RcaView | null }) {
  const rca = d.rca!
  const gaps = v?.evidence_gaps ?? []
  return (
    <div className="card">
      <h2>Root cause ranking <StatusBadge s={rca.status} /></h2>
      {v && !v.conclusive && <div className="notice warn-notice" role="status"><b>RCA is inconclusive.</b> Treat the candidates below as hypotheses, not a finding.</div>}
      <table>
        <tbody>{rca.candidates.map(c => (
          <tr key={c.service}>
            <td style={{ width: 28 }} className="muted">#{c.rank}</td>
            <td>
              <b>{c.service}</b>
              <div className="bar" style={{ margin: '4px 0' }}><span style={{ width: pct(c.confidence, 1) }} className={c.rank === 1 ? 'top' : ''} /></div>
              <div className="row" style={{ gap: 4 }}>{c.reason_codes.map(r => <span key={r} className="badge neutral" style={{ fontSize: 11 }}>{r.replace(/_/g, ' ').toLowerCase()}</span>)}</div>
            </td>
            <td style={{ width: 60, textAlign: 'right' }}>{pct(c.confidence)}</td>
          </tr>))}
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
      <p className="muted small">Method: {rca.method}. Scores are relative (a softmax over the candidates), not calibrated probabilities.</p>
      {v && (v.dependencies || gaps.length > 0) && (
        <details className="sub-fold"><summary className="small">Dependencies and evidence gaps{gaps.length ? ` (${gaps.length})` : ''}</summary>
          {v.dependencies && v.top && <p className="small">Dependencies of <b>{v.top.service}</b>: called by {v.dependencies.upstream.join(', ') || 'no service'}; calls {v.dependencies.downstream.join(', ') || 'no service'}.</p>}
          {gaps.length > 0 && <ul className="small">{gaps.map(x => <li key={x}>{x.replace(/_/g, ' ')}</li>)}</ul>}
        </details>
      )}
    </div>
  )
}

function EvidenceCard({ d, det }: { d: Detail; det: DetectionConfig | null }) {
  const rca = d.rca!
  const SHOWN = 6
  const [all, setAll] = useState(false)
  return (
    <div className="card">
      <h2>Supporting evidence</h2>
      {rca.evidence.length === 0 && <p className="muted small">No evidence items were recorded.</p>}
      {(all ? rca.evidence : rca.evidence.slice(0, SHOWN)).map(e => (
        <div key={e.evidence_id} className="evidence-item">
          <span className="badge accent mono">{e.evidence_id}</span>
          <span className="badge neutral">{e.type}</span>
          <span>{e.summary}</span>
        </div>
      ))}
      {rca.evidence.length > SHOWN && <button className="link-btn small" onClick={() => setAll(x => !x)}>
        {all ? `Show the first ${SHOWN}` : `Show all ${rca.evidence.length} evidence items`}</button>}
      <details className="sub-fold">
        <summary className="small">All {d.events.length} anomaly events (after de-duplication)</summary>
        <div className="table-wrap"><table>
          <thead><tr><th>Time</th><th>Service</th><th>Signal</th><th>Detector</th><th>What</th><th className="num">Observed / baseline</th><th>Score</th><th>×</th></tr></thead>
          <tbody>{d.events.map(e => (
            <tr key={e.id}>
              <td className="small">{fmtClock(e.timestamp)}</td><td>{e.service}</td><td>{e.signal_type}</td><td className="small">{e.detector}</td>
              <td className="small">{e.metric_name}{e.log_snippets.length > 0 && <div className="snippet">{e.log_snippets[0]}</div>}</td>
              <td className="num small">{num(e.observed_value)} / {num(e.baseline_value)}</td>
              <td><span className={`badge ${e.severity}`}>{e.score.toFixed(2)}</span></td><td className="small">{e.count}</td>
            </tr>))}
          </tbody>
        </table></div>
      </details>
      {det && (
        <details className="sub-fold"><summary className="small">Detection models and configuration</summary>
          <p className="small">Detectors allowed to open an incident: <b>{det.trigger_detectors?.join(', ') ?? '–'}</b>. Severity rules: {det.severity_rules}.</p>
          <pre className="small">{JSON.stringify(det.detectors, null, 2)}</pre>
        </details>
      )}
    </div>
  )
}

function AiCard({ d, hist, canEdit, onDone }: { d: Detail; hist: InvestigationHistory | null; canEdit: boolean; onDone: () => Promise<void> }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const inv = d.investigation
  const run = async () => {
    if (busy) return
    setBusy(true)
    try { const r = await incidentsApi.investigate(d.id); toast.ok(`Investigation finished in ${r.seconds} s: ${r.top ?? 'no single cause'} (${r.rca_status.replace(/_/g, ' ')}).`); await onDone() }
    catch (e) { toast.error(errorMessage(e)) } finally { setBusy(false) }
  }
  return (
    <div className="card">
      <div className="row spread" style={{ alignItems: 'flex-start' }}>
        <h2 style={{ margin: 0 }}>AI investigation
          {inv && <span className={`badge ${inv.llm_used ? 'accent' : 'neutral'}`}>{inv.llm_used ? inv.llm_model : 'template explainer (no LLM)'}</span>}
          {inv && <span className={`badge ${inv.grounding.grounded ? 'ok' : 'critical'}`}>{inv.grounding.grounded ? 'grounded' : 'ungrounded claims'}</span>}
        </h2>
        {canEdit && d.can_investigate && <button className="small-btn" onClick={run} disabled={busy} aria-busy={busy}
          title={`Runs RCA and the agent again with ${d.project_kind === 'dataset_variant' ? `${d.dataset_variant} knowledge only` : 'the shared knowledge base'}; the previous result is kept in the history`}>
          {busy ? <><span className="spinner" aria-hidden="true" /> Investigating…</> : inv ? 'Re-run' : 'Start investigation'}</button>}
      </div>
      {!inv ? <p className="muted small">No investigation has been run for this incident yet.</p> : (
        <>
          <div className="explanation" style={{ marginTop: 12 }}>{inv.explanation}</div>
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
        </>
      )}
      {hist && hist.history.length > 0 && (
        <details style={{ marginTop: 10 }}><summary className="small">Investigation history ({hist.history.length} entries)</summary>
          <ul className="small">{hist.history.map((h, i) => <li key={i}>{fmtTime(h.ts)} · {activityText(h.action, h.detail)}</li>)}</ul></details>
      )}
    </div>
  )
}

function RecommendationCard({ d, rec, canEdit, onDone }: { d: Detail; rec: Rec; canEdit: boolean; onDone: () => Promise<void> }) {
  const { user } = useAuth()
  const closed = CLOSED.includes(d.status)
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const open = rec.status === 'awaiting_approval' || rec.status === 'proposed'
  const pending = open && !closed
  const older = d.recommendations.slice(0, -1)
  const decide = async (decision: 'approve' | 'reject') => {
    if (busy) return
    setBusy(decision); setErr(null)
    try {
      await api.decide(rec.id, decision, comment)
      setDone(decision === 'approve' ? 'Approved. A dry run was recorded in the audit trail; nothing was executed. Verify the effect and resolve the incident yourself.' : 'Rejected. The decision was recorded in the audit trail.')
      await onDone()
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(null) }
  }
  return (
    <div className="card">
      <h2>Recommended action <RiskBadge r={rec.risk_level} /> <StatusBadge s={rec.status} /></h2>
      <div style={{ fontSize: 16 }}><b className="mono">{rec.action_id}</b> on <b>{rec.target}</b></div>
      {rec.runbook_ref && <div className="muted small">from runbook {rec.runbook_ref}</div>}
      {rec.steps.length > 0 && <ol>{rec.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>}
      <p className="muted small">Actions are never executed automatically. Approval records a <b>dry run</b> in the audit log; no infrastructure is changed.
        {rec.approval_required ? ' This action needs approval.' : ' This read-only action needs no approval.'}</p>
      <details className="sub-fold"><summary className="small">Why, expected impact and execution</summary>
        <dl className="facts" style={{ marginTop: 8 }}>
          <dt>Why</dt><dd>{rec.rationale || '–'}</dd>
          <dt>Expected impact</dt><dd>{rec.expected_impact ?? '–'}</dd>
          <dt>Execution</dt><dd>{rec.execution}</dd>
        </dl>
      </details>
      {done && <Notice>{done}</Notice>}
      {pending && canEdit ? (
        <div className="stack" style={{ gap: 8, marginTop: 10 }}>
          <input value={user?.email ?? ''} readOnly aria-label="Signing as" title="The decision is recorded under your account" />
          <textarea value={comment} maxLength={2000} onChange={e => setComment(e.target.value)} placeholder="Comment (optional)" aria-label="Decision comment" />
          <div className="row">
            <button className="approve" disabled={!!busy} onClick={() => decide('approve')} aria-busy={busy === 'approve'}>{busy === 'approve' ? 'Approving…' : 'Approve'}</button>
            <button className="reject" disabled={!!busy} onClick={() => decide('reject')} aria-busy={busy === 'reject'}>{busy === 'reject' ? 'Rejecting…' : 'Reject'}</button>
          </div>
          {err && <p className="error" role="alert">{err}</p>}
        </div>
      ) : pending ? <p className="muted small">Awaiting a decision by an engineer. Your account has the viewer role.</p>
        : open ? <p className="muted small">No decision is possible while the incident is closed; reopen it first.</p>
        : rec.approvals.map((a, i) => <div key={i} className="small"><StatusBadge s={a.decision === 'approve' ? 'APPROVED' : 'REJECTED'} /> by <b>{a.reviewer}</b> at {fmtTime(a.decided_at)}{a.comment && <> – “{a.comment}”</>}</div>)}
      {older.length > 0 && <details className="sub-fold"><summary className="small">Earlier recommendations ({older.length})</summary>
        <ul className="small">{older.map(r => <li key={r.id}><span className="mono">{r.action_id}</span> on {r.target}: {r.status.replace(/_/g, ' ')}</li>)}</ul></details>}
      {canEdit && !closed && <ProposeForm d={d} onDone={onDone} />}
    </div>
  )
}

function ProposeForm({ d, onDone }: { d: Detail; onDone: () => Promise<void> }) {
  const toast = useToast()
  const [action, setAction] = useState('')
  const [target, setTarget] = useState(d.rca?.candidates[0]?.service ?? d.affected_services[0] ?? '')
  const [why, setWhy] = useState('')
  const [busy, setBusy] = useState(false)
  const a = d.available_actions.find(x => x.action_id === action)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!action || !target || busy) return
    setBusy(true)
    try { await incidentsApi.propose(d.id, action, target, why); toast.ok('Recommendation recorded.'); setAction(''); setWhy(''); await onDone() }
    catch (x) { toast.error(errorMessage(x)) } finally { setBusy(false) }
  }
  return (
    <details className="sub-fold"><summary className="small">Propose a different action</summary>
      <form onSubmit={submit} className="stack" style={{ gap: 8, marginTop: 8 }}>
        <div className="row">
          <select value={action} onChange={e => setAction(e.target.value)} aria-label="Action"><option value="">Allowlisted action…</option>
            {d.available_actions.map(x => <option key={x.action_id} value={x.action_id}>{x.action_id} ({x.risk} risk)</option>)}</select>
          <select value={target} onChange={e => setTarget(e.target.value)} aria-label="Target service">{d.services.map(s => <option key={s}>{s}</option>)}</select>
        </div>
        {a && <p className="small muted" style={{ margin: 0 }}>{a.description}. {a.read_only ? 'Read-only.' : 'Changes the system: needs approval.'}</p>}
        <textarea value={why} onChange={e => setWhy(e.target.value)} maxLength={2000} rows={2} placeholder="Reason" aria-label="Reason" />
        <div><button className="primary" disabled={!action || busy}>{busy ? 'Saving…' : 'Propose'}</button></div>
      </form>
    </details>
  )
}

function AuditCard({ d }: { d: Detail }) {
  const [all, setAll] = useState(false)
  const rows = all ? d.audit : d.audit.slice(-8)
  return (
    <div className="card">
      <h2>Audit trail</h2>
      <table><tbody>
        {rows.map((a, i) => (
          <tr key={i}>
            <td className="small muted" style={{ whiteSpace: 'nowrap' }} title={fmtTime(a.ts)}>{fmtClock(a.ts)}</td>
            <td className="small"><b>{a.actor}</b></td>
            <td className="small">{activityText(a.action, a.detail)}</td>
          </tr>
        ))}
      </tbody></table>
      {d.audit.length > 8 && <button className="link-btn small" onClick={() => setAll(x => !x)}>{all ? 'Show the latest 8' : `Show all ${d.audit.length} entries`}</button>}
    </div>
  )
}

/** Human-readable line for an audit entry. */
function activityText(action: string, dt: Record<string, unknown>): string {
  const s = (k: string) => (dt[k] == null ? '' : String(dt[k]))
  switch (action) {
    case 'incident_opened': return `Incident opened (${s('severity')}, ${s('raw_alerts')} raw alerts${dt.mode ? `, ${s('mode')} replay` : ''})`
    case 'status_changed': return `Status ${s('from').replace(/_/g, ' ').toLowerCase()} → ${s('to').replace(/_/g, ' ').toLowerCase()}${dt.note ? `: “${s('note')}”` : ''}`
    case 'rca_completed': return `Root cause analysis: ${s('status').replace(/_/g, ' ')}${dt.top ? `, top ${s('top')}` : ''}`
    case 'recommendation_proposed': return `Recommended ${s('action_id')} on ${s('target')} (${s('risk')} risk${dt.by === 'human' ? ', proposed by a person' : ''})`
    case 'recommendation_approved': return `Recommendation approved${dt.comment ? `: “${s('comment')}”` : ''}`
    case 'recommendation_rejected': return `Recommendation rejected${dt.comment ? `: “${s('comment')}”` : ''}`
    case 'dry_run_execution': return `Dry run recorded for ${s('action_id')} on ${s('target')} (nothing executed)`
    case 'comment': return `Comment: “${s('text')}”`
    case 'owner_changed': return `Owner ${s('from') || 'none'} → ${s('to') || 'none'}`
    case 'investigation_started': return 'Investigation started'
    case 'investigation_superseded': return 'Previous investigation replaced (kept in the history)'
    case 'investigation_failed': return `Investigation failed: ${s('error')}`
    case 'recommendation_withdrawn': return `Open recommendation withdrawn (${s('reason')})`
    case 'duplicate_suppressed': return 'Replay found this same incident again; no duplicate created'
    default: return action.replace(/_/g, ' ')
  }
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
