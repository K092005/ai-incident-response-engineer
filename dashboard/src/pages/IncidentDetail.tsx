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

const SECTIONS = [['overview', 'Overview'], ['problem', 'Problem'], ['evidence', 'Anomaly evidence'], ['timeline', 'Timeline'],
  ['rca', 'Root cause'], ['graph', 'Dependencies'], ['ai', 'AI investigation'], ['resolution', 'Resolution'], ['activity', 'Activity']] as const

/** Incident details. Opened from a project (/projects/:pid/incidents/:id) the API also checks that the
 *  incident belongs to that project; opened from the global list (/incidents/:id) it shows its project. */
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
      const x = await api.incident(incidentId, pid)
      setD(x)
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
  const projectLink = d.project_kind === 'original' ? (d.project_id ? `/projects/${d.project_id}` : '/') : `/projects/${d.project_id}`
  const incidentsLink = d.project_kind === 'original' ? (d.project_id ? `/projects/${d.project_id}/incidents` : '/') : `/projects/${d.project_id}/incidents`

  return (
    <div className="stack">
      <nav className="breadcrumb small" aria-label="Breadcrumb">
        <Link to="/projects">Projects</Link> / <Link to={projectLink}>{d.project_name}</Link> / <Link to={incidentsLink}>Incidents</Link> / <span className="mono">{d.id}</span>
      </nav>
      <div className="row spread" style={{ alignItems: 'flex-start' }}>
        <div style={{ minWidth: 0 }}>
          <h1>{d.title}</h1>
          <div className="row" style={{ gap: 6, marginTop: 6 }}>
            <span className="mono small muted">{d.id}</span>
            <SeverityBadge s={d.severity} /><StatusBadge s={d.status} />
            <span className="badge accent">{d.project_kind === 'original' ? 'Original project' : `${d.dataset_family} · ${d.dataset_variant}`}</span>
          </div>
        </div>
      </div>
      <nav className="section-nav" aria-label="Incident sections">
        {SECTIONS.map(([k, l]) => <a key={k} href={`#${k}`} onClick={e => { e.preventDefault(); document.getElementById(k)?.scrollIntoView({ behavior: 'smooth' }) }}>{l}</a>)}
      </nav>

      <Section id="overview" title="Incident overview">
        <ProblemSummary d={d} />
        <div className="grid grid-2" style={{ marginTop: 12 }}>
          <dl className="facts">
            <dt>Project</dt><dd><Link to={projectLink}>{d.project_name}</Link>{d.dataset_variant && !d.project_name.includes(d.dataset_variant) && <> · {d.dataset_variant}</>}</dd>
            <dt>Application</dt><dd>{d.application}</dd>
            <dt>Case</dt><dd className="mono small">{d.case_id}</dd>
            <dt>Detected</dt><dd title="Telemetry (recording) time">{fmtTime(d.start_time)}</dd>
            <dt>Duration</dt><dd>{d.end_time > d.start_time ? `${Math.round((d.end_time - d.start_time) / 60)} min of anomalous telemetry` : 'unknown'}</dd>
            <dt>Affected services</dt><dd>{d.affected_services.join(', ') || '–'}</dd>
            <dt>Alerts</dt><dd>{d.n_raw_alerts} raw → {d.n_events} after de-duplication</dd>
            <dt>Owner</dt><dd>{d.owner ?? 'unassigned'}</dd>
            {d.resolution_note && <><dt>Resolution</dt><dd>{d.resolution_note}</dd></>}
          </dl>
          <StatusPanel d={d} canEdit={canEdit} onDone={load} />
        </div>
      </Section>

      <Section id="problem" title="Problem description">
        <div className="grid grid-2">
          <div><h3>Observed (from telemetry)</h3>
            <ul className="fact-list">{d.description.observed.map((f, i) => <li key={i}>{f.text}{f.evidence && f.evidence.length > 0 && f.evidence.length <= 3 && <span className="muted small"> [{f.evidence.join(', ')}]</span>}</li>)}</ul></div>
          <div><h3>Inferred (by the analysis)</h3>
            <ul className="fact-list">{d.description.inferred.map((f, i) => <li key={i}>{f.text} <span className="badge neutral">{f.source}</span></li>)}</ul></div>
        </div>
      </Section>

      <Section id="evidence" title={`Anomaly evidence (${d.events.length} contributing anomalies)`}>
        {tl ? <TimelineChart t={tl} /> : <p className="muted small">The telemetry chart is unavailable (case data could not be loaded).</p>}
        <div className="table-wrap" style={{ marginTop: 10 }}><table>
          <thead><tr><th>Time</th><th>Service</th><th>Modality</th><th>Detector</th><th>Signal</th><th className="num">Observed</th><th className="num">Baseline</th><th>Score</th></tr></thead>
          <tbody>{d.events.map(e => (
            <tr key={e.id}>
              <td className="small">{fmtClock(e.timestamp)}</td><td>{e.service}</td><td className="small">{e.signal_type}</td><td className="small">{e.detector}</td>
              <td className="small">{e.metric_name}{e.log_snippets.length > 0 && <div className="snippet">{e.log_snippets[0]}</div>}</td>
              <td className="num small">{num(e.observed_value)}</td><td className="num small">{num(e.baseline_value)}</td>
              <td><span className={`badge ${e.severity}`}>{e.score.toFixed(2)}</span></td>
            </tr>))}</tbody>
        </table></div>
        {det && (
          <details style={{ marginTop: 10 }}><summary className="small">Detection models and configuration</summary>
            <p className="small">Detectors allowed to open an incident: <b>{det.trigger_detectors?.join(', ') ?? '–'}</b>. Severity rules: {det.severity_rules}.</p>
            <pre className="small">{JSON.stringify(det.detectors, null, 2)}</pre>
          </details>
        )}
      </Section>

      <Section id="timeline" title="Incident timeline">
        {!life ? <Loading /> : (
          <div className="grid grid-2">
            <div><h3>In the telemetry (recording time)</h3>
              <ol className="timeline">{life.telemetry.map((t, i) => (
                <li key={i} className={`tl-${t.kind}`}><span className="small muted mono">{fmtTime(t.ts)}</span> {t.text}</li>))}</ol></div>
            <div><h3>In the response (processing time)</h3>
              <ol className="timeline">{life.processing.map((t, i) => (
                <li key={i} className={`tl-${t.kind}`}><span className="small muted mono">{fmtTime(t.ts)}</span> {activityText(t.kind, t.actor, t.detail ?? {})}</li>))}</ol>
              {!life.resolved && <p className="small muted">Not resolved yet: resolution must be confirmed by a person.</p>}</div>
          </div>
        )}
      </Section>

      <Section id="rca" title="Root cause analysis">
        <RcaSection d={d} v={rcav} />
      </Section>

      <Section id="graph" title="Service dependency graph">
        {g ? <ServiceGraph g={g} /> : <p className="muted small">The dependency graph is unavailable (case data could not be loaded).</p>}
      </Section>

      <Section id="ai" title="AI investigation">
        <AiSection d={d} hist={hist} canEdit={canEdit} onDone={load} />
      </Section>

      <Section id="resolution" title="Recommended resolution">
        <Resolution d={d} canEdit={canEdit} onDone={load} />
      </Section>

      <Section id="activity" title="Activity and history">
        <Activity d={d} canEdit={canEdit} onDone={load} />
        <GroundTruth caseId={d.case_id} predicted={d.rca?.candidates[0]?.service} />
      </Section>
    </div>
  )
}

const num = (v: number | null) => (v == null ? '–' : Math.abs(v) >= 1000 ? v.toExponential(2) : v.toPrecision(3))

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return <section id={id} className="card incident-section"><h2>{title}</h2>{children}</section>
}

/** Plain-language answer to "what went wrong?" (owner's design; scores worded as relative, not confidence). */
function ProblemSummary({ d }: { d: Detail }) {
  const rca = d.rca
  const top = rca?.candidates[0]
  const rec = d.recommendations[d.recommendations.length - 1]
  const weak = !!rca && rca.status !== 'completed'
  const closed = ['RESOLVED', 'CLOSED', 'FALSE_POSITIVE'].includes(d.status)
  return (
    <div className={`problem-card ${closed ? 'ok' : !rca ? 'info' : weak || d.severity !== 'critical' ? 'warn' : 'bad'}`}>
      <h3 style={{ margin: 0 }}>What went wrong</h3>
      <p className="problem-line">{rca && weak ? `Inconclusive: anomalies in ${d.affected_services.slice(0, 3).join(', ')}` : problemText({ affected_services: d.affected_services, top_candidate: top ?? null, predicted_fault_type: rca?.predicted_fault_type ?? null })}</p>
      <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
        <li>Detected {fmtTime(d.start_time)} in {d.affected_services.length ? d.affected_services.join(', ') : 'no named service'} ({d.n_raw_alerts} alerts grouped into this incident).</li>
        {rca && top && !weak && <li>Probable root cause <b>{top.service}</b> (relative score {pct(top.confidence)} among the candidates; not a calibrated probability).
          {rca.causal_path.length > 1 && <> Probable spread: {rca.causal_path.join(' → ')}.</>}</li>}
        {rca && weak && <li>The evidence is weak ({rca.status.replace(/_/g, ' ')}); treat the candidates as hypotheses.</li>}
        {rec && !closed && <li>Next step: <span className="mono">{rec.action_id}</span> on <b>{rec.target}</b> ({rec.status.replace(/_/g, ' ')}).</li>}
        <li>Status: <b>{d.status_label}</b>{closed ? '' : ' (not resolved)'}.</li>
      </ul>
    </div>
  )
}

function StatusPanel({ d, canEdit, onDone }: { d: Detail; canEdit: boolean; onDone: () => Promise<void> }) {
  const toast = useToast()
  const [to, setTo] = useState('')
  const [note, setNote] = useState('')
  const [owner, setOwner] = useState('')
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
  if (!canEdit) return <p className="muted small">Your account can view this incident but not change its status.</p>
  return (
    <div className="stack" style={{ gap: 10 }}>
      <form onSubmit={submit} className="stack" style={{ gap: 8 }}>
        <b className="small">Change status</b>
        {d.allowed_transitions.length === 0 ? <p className="muted small">No manual change is possible now (waiting for the approval workflow).</p> : (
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
      <form className="row" onSubmit={e => { e.preventDefault(); if (owner.trim()) assign(owner.trim()) }}>
        <input type="email" value={owner} onChange={e => setOwner(e.target.value)} placeholder="Assign owner (e-mail)" aria-label="Owner e-mail" style={{ flex: 1, minWidth: 160 }} />
        <button disabled={!owner.trim()}>Assign</button>
        {d.owner && <button type="button" className="link-btn" onClick={() => assign(null)}>Unassign</button>}
      </form>
    </div>
  )
}

function RcaSection({ d, v }: { d: Detail; v: RcaView | null }) {
  const rca = d.rca
  if (!v) return <Loading />
  if (!rca) return <Notice kind="info">{v.message} {v.missing_modalities.length > 0 && <>No {v.missing_modalities.join(' or ')} exist for this dataset.</>}</Notice>
  return (
    <div className="stack" style={{ gap: 12 }}>
      {v.conclusive
        ? <div className="notice ok">Probable root cause: <b>{v.probable_root_cause}</b>{v.fault_type_label && <> · fault type <b>{v.fault_type_label}</b> (relative score {pct(v.fault_type_score)})</>} · method {v.method}</div>
        : <div className="notice warn-notice" role="status"><b>RCA is inconclusive.</b> {v.message}</div>}
      <div className="grid grid-2">
        <div>
          <h3>Candidates (ranked)</h3>
          <table><tbody>{rca.candidates.map(c => (
            <tr key={c.service}>
              <td style={{ width: 28 }} className="muted">#{c.rank}</td>
              <td><b>{c.service}</b>
                <div className="bar" style={{ margin: '4px 0' }}><span style={{ width: pct(c.confidence, 1) }} className={c.rank === 1 ? 'top' : ''} /></div>
                <div className="row" style={{ gap: 4 }}>{c.reason_codes.map(r => <span key={r} className="badge neutral" style={{ fontSize: 11 }}>{r.replace(/_/g, ' ').toLowerCase()}</span>)}</div></td>
              <td style={{ width: 60, textAlign: 'right' }}>{pct(c.confidence)}</td>
            </tr>))}</tbody></table>
          <p className="muted small">{v.score_note}</p>
          {v.dependencies && v.top && (
            <p className="small">Dependencies of <b>{v.top.service}</b>: called by {v.dependencies.upstream.join(', ') || 'no service'}; calls {v.dependencies.downstream.join(', ') || 'no service'}.</p>
          )}
          {rca.causal_path.length > 1 && <div className="path">{rca.causal_path.map((s, i) => <span key={s}>{i > 0 && <span className="arrow">→ </span>}<span className={i === rca.causal_path.length - 1 ? 'badge critical' : 'badge neutral'}>{s}</span></span>)}</div>}
        </div>
        <div>
          <h3>Supporting evidence</h3>
          {Object.entries(v.evidence ?? {}).filter(([, xs]) => xs.length).map(([kind, xs]) => (
            <div key={kind} style={{ marginBottom: 8 }}><div className="small muted">{kind}</div>
              {xs.map(e => <div key={e.evidence_id} className="evidence-item"><span className="badge accent mono">{e.evidence_id}</span><span>{e.summary}</span></div>)}</div>
          ))}
          {(v.evidence_gaps ?? []).length > 0 && (<><h3>Evidence gaps and uncertainty</h3>
            <ul className="small">{v.evidence_gaps!.map(x => <li key={x}>{x.replace(/_/g, ' ')}</li>)}</ul></>)}
        </div>
      </div>
    </div>
  )
}

function AiSection({ d, hist, canEdit, onDone }: { d: Detail; hist: InvestigationHistory | null; canEdit: boolean; onDone: () => Promise<void> }) {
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
    <div className="stack" style={{ gap: 10 }}>
      <div className="row spread">
        <p className="muted small" style={{ margin: 0 }}>The agent receives this incident's anomalies and RCA, retrieves runbooks and past incidents
          {d.project_kind === 'dataset_variant' ? ` of ${d.dataset_variant} only` : ''}, writes an explanation that must cite the evidence (grounding check) and proposes one allowlisted action.</p>
        {canEdit && d.can_investigate && <button onClick={run} disabled={busy} aria-busy={busy}>{busy ? <><span className="spinner" aria-hidden="true" /> Investigating…</> : inv ? 'Re-run investigation' : 'Start investigation'}</button>}
      </div>
      {!inv ? <Notice kind="info">No investigation has been run for this incident yet.</Notice> : (
        <>
          <div className="row" style={{ gap: 6 }}>
            <span className={`badge ${inv.llm_used ? 'accent' : 'neutral'}`}>{inv.llm_used ? inv.llm_model : 'template explainer (no LLM)'}</span>
            <span className={`badge ${inv.grounding.grounded ? 'ok' : 'critical'}`}>{inv.grounding.grounded ? 'grounded in the evidence' : 'ungrounded claims'}</span>
          </div>
          <div className="explanation">{inv.explanation}</div>
          <h3>Retrieved knowledge</h3>
          {inv.retrieved.map(r => (
            <details key={r.doc_id}><summary>{r.kind.replace('_', ' ')}: {r.title} <span className="muted small">({r.doc_id}, similarity {r.score.toFixed(2)})</span></summary><pre>{r.text}</pre></details>
          ))}
          <details><summary className="small">Investigation steps</summary><ol className="small">{inv.steps_taken.map((s, i) => <li key={i}>{s}</li>)}</ol></details>
        </>
      )}
      {hist && hist.history.length > 0 && (
        <details><summary className="small">Investigation history ({hist.history.length} entries)</summary>
          <ul className="small">{hist.history.map((h, i) => <li key={i}>{fmtTime(h.ts)} · {activityText(h.action, h.actor, h.detail)}</li>)}</ul></details>
      )}
    </div>
  )
}

function Resolution({ d, canEdit, onDone }: { d: Detail; canEdit: boolean; onDone: () => Promise<void> }) {
  const rec = d.recommendations[d.recommendations.length - 1]
  const older = d.recommendations.slice(0, -1)
  return (
    <div className="stack" style={{ gap: 12 }}>
      {rec ? <ApprovalPanel rec={rec} canEdit={canEdit} closed={['RESOLVED', 'CLOSED', 'FALSE_POSITIVE'].includes(d.status)} onDone={onDone} /> : <Notice kind="info">No recommendation yet.</Notice>}
      {older.length > 0 && <details><summary className="small">Earlier recommendations ({older.length})</summary>
        <ul className="small">{older.map(r => <li key={r.id}><span className="mono">{r.action_id}</span> on {r.target}: {r.status.replace(/_/g, ' ')}</li>)}</ul></details>}
      {canEdit && !['RESOLVED', 'CLOSED', 'FALSE_POSITIVE'].includes(d.status) && <ProposeForm d={d} onDone={onDone} />}
    </div>
  )
}

function ApprovalPanel({ rec, canEdit, closed, onDone }: { rec: Detail['recommendations'][number]; canEdit: boolean; closed: boolean; onDone: () => Promise<void> }) {
  const { user } = useAuth()
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const open = rec.status === 'awaiting_approval' || rec.status === 'proposed'
  const pending = open && !closed
  const decide = async (decision: 'approve' | 'reject') => {
    if (busy) return
    setBusy(decision); setErr(null)
    try {
      await api.decide(rec.id, decision, comment)
      setDone(decision === 'approve' ? 'Approved. A dry run was recorded; nothing was executed. Verify the effect and resolve the incident yourself.' : 'Rejected and recorded.')
      await onDone()
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(null) }
  }
  return (
    <div>
      <div className="row" style={{ gap: 6 }}><b className="mono">{rec.action_id}</b> on <b>{rec.target}</b> <RiskBadge r={rec.risk_level} /> <StatusBadge s={rec.status} /></div>
      <dl className="facts" style={{ marginTop: 8 }}>
        <dt>Why</dt><dd>{rec.rationale || '–'}</dd>
        <dt>Expected impact</dt><dd>{rec.expected_impact ?? '–'}</dd>
        <dt>Approval</dt><dd>{rec.approval_required ? 'required before anything is done' : 'not required (read-only, low risk)'}</dd>
        <dt>Execution</dt><dd>{rec.execution}</dd>
        {rec.runbook_ref && <><dt>Runbook</dt><dd>{rec.runbook_ref}</dd></>}
      </dl>
      {rec.steps.length > 0 && <ol className="small">{rec.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>}
      {done && <Notice>{done}</Notice>}
      {pending && canEdit ? (
        <div className="stack" style={{ gap: 8 }}>
          <label htmlFor="decision-comment" className="small"><b>Comment</b> <span className="muted">(optional, recorded with your decision)</span></label>
          <textarea id="decision-comment" value={comment} maxLength={2000} onChange={e => setComment(e.target.value)} placeholder="Why are you approving or rejecting?" />
          <div className="row">
            <button className="approve" disabled={!!busy} onClick={() => decide('approve')}>{busy === 'approve' ? 'Approving…' : 'Approve'}</button>
            <button className="reject" disabled={!!busy} onClick={() => decide('reject')}>{busy === 'reject' ? 'Rejecting…' : 'Reject'}</button>
            <span className="muted small">Signing as <b>{user?.email}</b></span>
          </div>
          {err && <p className="error" role="alert">{err}</p>}
        </div>
      ) : pending ? <p className="muted small">Awaiting a decision by an engineer.</p>
        : open ? <p className="muted small">No decision is possible while the incident is closed; reopen it first.</p>
        : rec.approvals.map((a, i) => <div key={i} className="small"><StatusBadge s={a.decision === 'approve' ? 'APPROVED' : 'REJECTED'} /> by <b>{a.reviewer}</b> at {fmtTime(a.decided_at)}{a.comment && <> – “{a.comment}”</>}</div>)}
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
    <details><summary className="small">Propose a different action</summary>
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

function Activity({ d, canEdit, onDone }: { d: Detail; canEdit: boolean; onDone: () => Promise<void> }) {
  const toast = useToast()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const add = async (e: FormEvent) => {
    e.preventDefault()
    if (!text.trim() || busy) return
    setBusy(true)
    try { await incidentsApi.comment(d.id, text.trim()); setText(''); await onDone() } catch (x) { toast.error(errorMessage(x)) } finally { setBusy(false) }
  }
  return (
    <div className="stack" style={{ gap: 10 }}>
      {canEdit && <form onSubmit={add} className="row">
        <input value={text} onChange={e => setText(e.target.value)} maxLength={4000} placeholder="Add a comment" aria-label="Comment" style={{ flex: 1, minWidth: 200 }} />
        <button disabled={!text.trim() || busy}><Icon name="plus" /> Comment</button></form>}
      <div className="table-wrap"><table><tbody>{[...d.audit].reverse().map((a, i) => (
        <tr key={i}><td className="small muted" style={{ whiteSpace: 'nowrap' }}>{fmtTime(a.ts)}</td><td className="small"><b>{a.actor}</b></td>
          <td className="small">{activityText(a.action, a.actor, a.detail)}</td></tr>))}</tbody></table></div>
    </div>
  )
}

/** Human-readable activity line for an audit entry. */
function activityText(action: string, _actor: string | undefined, dt: Record<string, unknown>): string {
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
    case 'investigation_superseded': return 'Previous investigation replaced (kept here)'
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
    <div style={{ marginTop: 14 }}>
      <h3>Evaluation check</h3>
      <p className="muted small" style={{ marginTop: 0 }}>The injected fault is known for every recorded case. It is never shown to the pipeline; reveal it here to check the result.</p>
      {!show ? <button onClick={() => setShow(true)}>Reveal injected fault</button> : gt ? (
        <div>Injected root cause: <b>{gt.root_cause_service}</b> ({FAULT_LABEL[gt.fault_type] ?? gt.fault_type}) · {gt.split} split{' '}
          {predicted === gt.root_cause_service ? <span className="badge ok">top candidate is correct</span> : <span className="badge critical">top candidate differs</span>}</div>
      ) : <p className="muted">Loading…</p>}
    </div>
  )
}
