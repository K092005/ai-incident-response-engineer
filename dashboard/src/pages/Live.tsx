import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { CartesianGrid, Legend, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, errorMessage, fmtClock, isNotFound, pct } from '../api'
import { useCanAct } from '../authContext'
import { SeverityBadge, StatusBadge } from '../components/Badges'
import { Empty, ErrorState, Loading, NotFound } from '../components/States'
import { usePageTitle } from '../usePageTitle'
import type { CaseMeta, LiveEvent, LiveIncident, LiveState, LiveTimeline, Severity } from '../types'

const SPEEDS = [1, 10, 30, 60]
const ACTIVE = ['created', 'warming_up', 'running']
const STREAM_TYPES = ['started', 'warming_up', 'tick', 'anomaly', 'incident_opened', 'incident_updated',
  'investigating', 'rca_ready', 'finished', 'stopped', 'failed', 'end']

/* ------------------------------------------------------------------ list + start form */
export function LiveHome() {
  usePageTitle('Live monitoring')
  const nav = useNavigate()
  const canAct = useCanAct()
  const [cases, setCases] = useState<CaseMeta[]>([])
  const [sessions, setSessions] = useState<LiveState[] | null>(null)
  const [listErr, setListErr] = useState<string | null>(null)
  const [caseId, setCaseId] = useState('')
  const [speed, setSpeed] = useState(10)
  const [delay, setDelay] = useState(60)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    api.cases('test').then(cs => { setCases(cs); if (cs.length) setCaseId(cs.find(c => c.source_dataset === 'RE2-OB')?.combined_case_id ?? cs[0].combined_case_id) })
      .catch(e => setErr(errorMessage(e)))
    const load = () => api.liveList().then(s => { setSessions(s); setListErr(null) }).catch(e => setListErr(errorMessage(e)))
    load()
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [])

  const start = async () => {
    if (busy) return
    setBusy(true); setErr(null)
    try { const s = await api.liveStart(caseId, speed, delay); nav(`/live/${s.session_id}`) }
    catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }

  return (
    <div className="stack">
      <h1>Live monitoring</h1>
      <div className="card">
        <h2>Start a live session</h2>
        <p className="muted small" style={{ marginTop: 0 }}>
          A recorded fault-injection case is streamed as if it were happening now. Every 20 simulated seconds the newly arrived
          telemetry is analysed; an incident appears the moment it is detected, and root cause analysis runs once enough
          evidence has arrived. The fault time is never revealed to the system.
        </p>
        <div className="row">
          <select value={caseId} onChange={e => setCaseId(e.target.value)} style={{ minWidth: 300, maxWidth: '100%' }} aria-label="case">
            {cases.map(c => <option key={c.combined_case_id} value={c.combined_case_id}>{c.combined_case_id}</option>)}
          </select>
          <select value={speed} onChange={e => setSpeed(Number(e.target.value))} aria-label="speed">
            {SPEEDS.map(s => <option key={s} value={s}>{s === 1 ? 'real time (1×)' : `${s}× faster`}</option>)}
          </select>
          <select value={delay} onChange={e => setDelay(Number(e.target.value))} aria-label="diagnosis delay">
            {[60, 120, 180, 300].map(d => <option key={d} value={d}>diagnose {d} s after detection</option>)}
          </select>
          <button className="primary" disabled={!caseId || busy || !canAct} onClick={start} aria-busy={busy}>
            {busy ? <><span className="spinner light" aria-hidden="true" /> Starting…</> : 'Start live session'}
          </button>
        </div>
        {!canAct && <p className="muted small">Your account has the viewer role: you can watch sessions but not start them.</p>}
        {err && <p className="error" role="alert">{err}</p>}
      </div>
      <div className="card">
        <h2>Sessions</h2>
        {listErr && <p className="error" role="alert">Could not refresh the session list: {listErr}</p>}
        {sessions === null ? (!listErr && <Loading label="Loading sessions…" />) : sessions.length === 0 ? (
          <Empty title="No live sessions yet">Sessions are kept in memory and disappear when the API restarts.</Empty>
        ) : (
          <div className="table-wrap"><table>
            <thead><tr><th>Session</th><th>Case</th><th>Speed</th><th>Status</th><th>Progress</th><th>Incidents</th></tr></thead>
            <tbody>{sessions.map(s => (
              <tr key={s.session_id} className="clickable" onClick={() => nav(`/live/${s.session_id}`)}>
                <td><Link className="mono" to={`/live/${s.session_id}`} onClick={e => e.stopPropagation()}>{s.session_id}</Link>{s.started_by && <div className="muted small">{s.started_by}</div>}</td>
                <td className="small">{s.feed.id}</td><td>{s.feed.speed}×</td>
                <td><StatusBadge s={s.status.toUpperCase()} /></td><td>{pct(s.progress)}</td>
                <td>{s.incidents.length ? s.incidents.map(i => i.top_candidate ?? 'diagnosing…').join(', ') : '–'}</td>
              </tr>))}
            </tbody>
          </table></div>
        )}
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ live session view */
export function LiveSessionView() {
  const { id = '' } = useParams()
  usePageTitle(`Live session ${id}`)
  const canAct = useCanAct()
  const [st, setSt] = useState<LiveState | null>(null)
  const [tl, setTl] = useState<LiveTimeline | null>(null)
  const [feed, setFeed] = useState<LiveEvent[]>([])
  const [err, setErr] = useState<unknown>(null)
  const [stopping, setStopping] = useState(false)
  const refreshing = useRef(false)

  const refresh = useCallback(async () => {
    if (refreshing.current) return
    refreshing.current = true
    try {
      const [s, t] = await Promise.all([api.liveState(id), api.liveTimeline(id)])
      setSt(s); setTl(t); setErr(null)
    } catch (e) { setErr(e) } finally { refreshing.current = false }
  }, [id])

  // Server-Sent Events: incremental event log; state + timeline are re-fetched as things happen
  useEffect(() => {
    setFeed([]); refresh()
    const es = new EventSource(api.liveStreamUrl(id))
    const onEvent = (msg: MessageEvent) => {
      const ev = JSON.parse(msg.data) as LiveEvent
      if (ev.type !== 'tick' && ev.type !== 'end' && ev.sim_time) setFeed(f => [ev, ...f].slice(0, 300))
      refresh()
    }
    STREAM_TYPES.forEach(t => es.addEventListener(t, onEvent as EventListener))
    es.addEventListener('end', () => { es.close(); refresh() })
    es.onerror = () => { if (es.readyState === EventSource.CLOSED) refresh() }
    return () => es.close()
  }, [id, refresh])

  // keep the clock moving between events
  useEffect(() => {
    if (!st || !ACTIVE.includes(st.status)) return
    const t = setInterval(refresh, 1500)
    return () => clearInterval(t)
  }, [st?.status, refresh]) // eslint-disable-line react-hooks/exhaustive-deps

  if (err && isNotFound(err)) return <NotFound what="live session" back="/live" backLabel="Back to live sessions" />
  if (err && !st) return <ErrorState message={errorMessage(err)} onRetry={refresh} title="Could not load this live session" />
  if (!st) return <Loading label="Connecting to the live session…" />
  const active = ACTIVE.includes(st.status)
  const stop = async () => {
    setStopping(true)
    try { await api.liveStop(id); await refresh() } catch (e) { setErr(e) } finally { setStopping(false) }
  }

  return (
    <div className="stack">
      <div>
        <Link to="/live" className="small">← live sessions</Link>
        <div className="row spread" style={{ marginTop: 6 }}>
          <div className="row">
            <h1 className="mono">{st.session_id}</h1>
            <StatusBadge s={st.status.toUpperCase()} />
            {active && st.status === 'running' && <span className="badge critical">● LIVE</span>}
          </div>
          <div className="row">
            <span className="muted small">{st.feed.application} · {st.feed.id} · {st.feed.speed}×{st.started_by && <> · started by {st.started_by}</>}</span>
            {active && canAct && <button className="reject" onClick={stop} disabled={stopping}>{stopping ? 'Stopping…' : 'Stop'}</button>}
          </div>
        </div>
      </div>

      {st.status === 'warming_up' && <div className="card"><p style={{ margin: 0 }}>Loading detection models and the knowledge index (first session after the API starts only)…</p></div>}
      {st.error && <p className="error" role="alert">{st.error}</p>}
      {!!err && <p className="error" role="alert">Connection problem: {errorMessage(err)} Retrying automatically.</p>}

      <div className="kpis">
        <div className="kpi"><div className="v mono">{fmtClock(st.now)}</div><div className="l">simulated clock</div></div>
        <div className="kpi"><div className="v">{pct(st.progress)}</div><div className="l">of the recording streamed</div></div>
        <div className="kpi"><div className="v">{st.n_anomalies}</div><div className="l">anomaly events so far</div></div>
        <div className="kpi"><div className="v">{st.incidents.length}</div><div className="l">incidents detected</div></div>
        <div className="kpi"><div className="v">{st.tick_latency_ms.last ?? '–'} ms</div><div className="l">processing per {st.tick_sec}s window (max {st.tick_latency_ms.max ?? '–'})</div></div>
      </div>

      <div className="bar" style={{ height: 10 }}><span style={{ width: pct(st.progress, 1), transition: 'width 1s linear' }} /></div>

      {st.incidents.map(i => <IncidentCard key={i.incident_id} i={i} now={st.now} />)}

      {tl && <div className="card"><h2>Live telemetry</h2><LiveChart tl={tl} /></div>}

      <div className="card">
        <h2>Event stream <span className="muted small" style={{ fontWeight: 400 }}>(newest first)</span></h2>
        {feed.length === 0 ? <p className="muted">Waiting for events… The first 4 minutes are the warm-up baseline, so no anomaly can be raised before then.</p> : (
          <div style={{ maxHeight: 420, overflowY: 'auto' }}>
            {feed.map(e => <FeedRow key={e.seq} e={e} />)}
          </div>
        )}
      </div>
    </div>
  )
}

function IncidentCard({ i, now }: { i: LiveIncident; now: number }) {
  const due = Math.max(0, Math.round(i.rca_due_at - now))
  return (
    <div className="card" style={{ borderLeft: `4px solid ${i.investigated ? 'var(--ok)' : 'var(--critical)'}` }}>
      <div className="row spread">
        <div className="row">
          <h2 style={{ margin: 0 }} className="mono">{i.incident_id}</h2>
          {i.severity && <SeverityBadge s={i.severity as Severity} />}
          {i.investigated ? <StatusBadge s="RCA_READY" /> : <span className="badge warning">diagnosing in {due}s (simulated)</span>}
        </div>
        {i.investigated && i.recommendation && <Link to={`/incidents/${i.incident_id}`}><button className="primary">Open investigation →</button></Link>}
      </div>
      <div className="small" style={{ marginTop: 8 }}>
        Detected at <b>{fmtClock(i.opened_at)}</b> · affected: {i.affected_services.join(', ') || '–'} · {i.n_raw_alerts} alerts
      </div>
      {i.investigated && (
        <div style={{ marginTop: 8 }}>
          Most likely root cause: <b>{i.top_candidate}</b> ({pct(i.confidence)}, {i.rca_status})
          {i.recommendation && <> · recommended <span className="mono">{i.recommendation.action_id}</span> on <b>{i.recommendation.target}</b> <StatusBadge s={i.recommendation.status} /></>}
        </div>
      )}
    </div>
  )
}

function FeedRow({ e }: { e: LiveEvent }) {
  const t = <span className="muted small mono" style={{ minWidth: 70, display: 'inline-block' }}>{fmtClock(e.sim_time)}</span>
  if (e.type === 'anomaly') {
    const a = e.event as { service: string; detector: string; metric_name: string | null; score: number; severity: Severity; trigger: boolean; snippet: string | null }
    return (
      <div className="evidence-item">{t}<span className={`badge ${a.severity}`}>{a.score.toFixed(2)}</span>
        <span><b>{a.service}</b> · {a.detector}{a.trigger ? ' (trigger)' : ''} · <span className="mono small">{a.metric_name}</span>
          {a.snippet && <div className="snippet">{a.snippet}</div>}</span></div>
    )
  }
  const label: Record<string, string> = {
    started: '▶ session started', warming_up: '… loading models', incident_opened: '🚨 incident opened', incident_updated: '↻ incident grew',
    investigating: '🔎 root cause analysis + agent running', rca_ready: '✅ diagnosis ready', finished: '■ recording finished',
    stopped: '■ stopped', failed: '✖ failed',
  }
  const inc = e.incident as LiveIncident | undefined
  return (
    <div className="evidence-item">{t}<b>{label[e.type] ?? e.type}</b>
      <span className="small">
        {inc && e.type !== 'rca_ready' && <> {inc.incident_id} · {inc.affected_services.join(', ')}</>}
        {inc && e.type === 'rca_ready' && <> {inc.incident_id}: <b>{inc.top_candidate}</b> ({pct(inc.confidence)}) · {String(e.latency_ms)} ms</>}
        {e.type === 'finished' && <> · {JSON.stringify(e.summary)}</>}
      </span>
    </div>
  )
}

const PALETTE = ['#d9534f', '#2f6fde', '#2f8a4e', '#c58a1a', '#8e5bd1']
const METRIC_LABEL: Record<string, string> = { cpu: 'CPU', mem: 'Memory', latency_p90: 'Latency p90', error: 'Error rate', throughput: 'Throughput' }

function LiveChart({ tl }: { tl: LiveTimeline }) {
  const metrics = useMemo(() => [...new Set(tl.series.map(s => s.metric))], [tl])
  const [metric, setMetric] = useState('latency_p90')
  const m = metrics.includes(metric) ? metric : metrics[0]
  const series = tl.series.filter(s => s.metric === m)
  const data = useMemo(() => {
    const rows = new Map<number, Record<string, number>>()
    for (const s of series) for (const [ts, v] of s.points) {
      const r = rows.get(ts) ?? { ts }
      r[s.service] = v
      rows.set(ts, r)
    }
    return [...rows.values()].sort((a, b) => a.ts - b.ts)
  }, [series])
  if (!metrics.length) return <p className="muted">No telemetry yet.</p>
  return (
    <div>
      <div className="row" style={{ marginBottom: 8 }}>
        {metrics.map(x => <button key={x} onClick={() => setMetric(x)} className={x === m ? 'primary' : ''} style={{ padding: '4px 10px' }}>{METRIC_LABEL[x] ?? x}</button>)}
      </div>
      <div style={{ width: '100%', height: 300 }}>
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
            <XAxis dataKey="ts" type="number" domain={[tl.start, tl.end ?? 'dataMax']} tickFormatter={fmtClock} stroke="var(--muted)" fontSize={11} />
            <YAxis stroke="var(--muted)" fontSize={11} width={60} tickFormatter={v => Number(v).toPrecision(3)} />
            <Tooltip labelFormatter={v => fmtClock(Number(v))} formatter={(v: number) => Number(v).toPrecision(4)}
              contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border)', fontSize: 12 }} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <ReferenceArea x1={tl.start} x2={tl.warmup_end} fill="var(--surface-2)" fillOpacity={0.8} label={{ value: 'warm-up', fontSize: 11, fill: 'var(--muted)', position: 'insideTopLeft' }} />
            {tl.end && <ReferenceArea x1={tl.now} x2={tl.end} fill="var(--surface-2)" fillOpacity={0.35} />}
            <ReferenceLine x={tl.now} stroke="var(--accent)" label={{ value: 'now', fontSize: 11, fill: 'var(--accent)', position: 'top' }} />
            {tl.incidents.map(i => <ReferenceLine key={i.incident_id} x={i.opened_at} stroke="#d9534f" strokeDasharray="4 3" label={{ value: 'detected', fontSize: 11, fill: '#d9534f', position: 'insideTopRight' }} />)}
            {tl.incidents.filter(i => i.investigated_at).map(i => <ReferenceLine key={`${i.incident_id}-rca`} x={i.investigated_at!} stroke="#2f8a4e" strokeDasharray="4 3" label={{ value: 'diagnosed', fontSize: 11, fill: '#2f8a4e', position: 'insideBottomRight' }} />)}
            {series.map((s, i) => <Line key={s.service} type="monotone" dataKey={s.service} stroke={PALETTE[i % PALETTE.length]} dot={false} strokeWidth={i === 0 ? 2.2 : 1.5} isAnimationActive={false} connectNulls />)}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p className="muted small">The x-axis spans the whole recording; data appears only up to “now”. Services shown: diagnosed candidates first, otherwise those deviating most from their warm-up baseline.</p>
    </div>
  )
}
