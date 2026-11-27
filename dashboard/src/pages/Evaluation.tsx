import { useCallback, useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, errorMessage, pct } from '../api'
import { ErrorState, Loading } from '../components/States'
import { usePageTitle } from '../usePageTitle'

type Metrics = Record<string, number | null>
type Any = Record<string, any> // eslint-disable-line @typescript-eslint/no-explicit-any

const METHOD_LABEL: Record<string, string> = {
  nsigma: 'N-sigma', baro: 'BARO-style', pagerank: 'PageRank walk', evidence: 'Evidence-weighted (ours)',
}
const COLORS = ['#9aa5b1', '#6b8fc7', '#c58a1a', '#d9534f']

export default function Evaluation() {
  const [e, setE] = useState<Any | null>(null)
  const [err, setErr] = useState<string | null>(null)
  usePageTitle('Evaluation')
  const load = useCallback(() => { setErr(null); api.evalSummary().then(setE).catch(x => setErr(errorMessage(x))) }, [])
  useEffect(() => { load() }, [load])
  if (err) return <ErrorState message={err} onRetry={load} title="Could not load the evaluation results" />
  if (!e) return <Loading label="Loading evaluation results…" />

  const rca: Any | undefined = e.rca_test
  const det: Any | undefined = e.detection_test
  const ret: Any | undefined = e.retrieval_test
  const agent: Any | undefined = e.agent_test
  const weights: Record<string, number> | null = e.rca_learned_weights
  const live: Any | undefined = e.live_test

  return (
    <div className="stack">
      <h1>Evaluation (held-out test split)</h1>
      <p className="muted" style={{ marginTop: -8 }}>
        All numbers come from the {rca?.cases ?? '…'} test cases, which were never used for training or tuning.
        Ground truth = the service and fault injected by the RCAEval benchmark.
      </p>

      {rca && (
        <div className="kpis">
          <Kpi v={pct(rca.methods?.oracle?.evidence?.overall?.['AC@1'])} l="RCA AC@1 (injection time)" />
          <Kpi v={pct(rca.methods?.oracle?.evidence?.overall?.['AC@3'])} l="RCA AC@3 (injection time)" />
          <Kpi v={pct(rca.methods?.end2end?.evidence?.overall?.['AC@1'])} l="RCA AC@1 end-to-end" />
          {det && (() => {
            const trig = Object.keys(det).find(k => k.startsWith('incident trigger'))
            return trig ? <Kpi v={pct(det[trig].overall.recall)} l={`detection recall ≤5 min (false alarms ${pct(det[trig].overall.false_alarm_case_rate)})`} /> : null
          })()}
          {rca.correlation && <Kpi v={`${rca.correlation.mean_compression_ratio}×`} l="alert compression" />}
          {rca.fault_type && <Kpi v={pct(rca.fault_type.accuracy_on_true_root)} l="fault-type accuracy" />}
        </div>
      )}

      {rca && ['oracle', 'end2end'].map(mode => rca.methods?.[mode] && (
        <div className="card" key={mode}>
          <h2>Root cause analysis – {mode === 'oracle' ? 'anomaly time = injection time (RCAEval protocol)' : 'end-to-end (our own detection + correlation)'}</h2>
          <RcaChart data={rca.methods[mode]} />
          <RcaBySource data={rca.methods[mode]} />
        </div>
      ))}

      {live && (
        <div className="card">
          <h2>Live mode (streamed in 20 s windows, only already-visible data)</h2>
          <div className="kpis" style={{ marginBottom: 12 }}>
            <Kpi v={pct(live.detection.recall_within_10min)} l="incidents opened ≤10 min after the fault" />
            <Kpi v={`${live.detection.median_time_to_detect_sec} s`} l="median fault → incident" />
            <Kpi v={pct(live.detection.false_incident_case_rate)} l="cases with an incident before the fault" />
            <Kpi v={`${live.tick_latency_ms.p95} ms`} l={`p95 processing per 20 s window (${live.realtime_headroom_x}× faster than real time)`} />
          </div>
          <div className="table-wrap"><table>
            <thead><tr><th>Diagnose … after detection</th><th>AC@1</th><th>AC@3</th><th>Median fault → diagnosis</th></tr></thead>
            <tbody>{(live.rca_vs_delay as Any[]).map(r => (
              <tr key={r.delay_sec}><td>{r.delay_sec} s</td><td>{pct(r['AC@1'], 1)}</td><td>{pct(r['AC@3'], 1)}</td><td>{r.median_time_to_diagnosis_sec} s</td></tr>
            ))}</tbody>
          </table></div>
        </div>
      )}

      {det && (
        <div className="card">
          <h2>Anomaly detection</h2>
          <div className="table-wrap"><table>
            <thead><tr><th>Detector</th><th>Recall (≤5 min)</th><th>False-alarm case rate</th><th>Balanced accuracy</th><th>Median delay</th><th>False alarms / h</th><th>Root service flagged</th></tr></thead>
            <tbody>{Object.entries(det).map(([name, r]: [string, Any]) => (
              <tr key={name}><td><b>{name}</b></td><td>{pct(r.overall.recall, 1)}</td><td>{pct(r.overall.false_alarm_case_rate, 1)}</td>
                <td>{pct(r.overall.balanced_accuracy, 1)}</td><td>{r.overall.median_delay_sec ?? '–'} s</td>
                <td>{r.overall.false_alarms_per_hour}</td><td>{pct(r.overall.root_service_flagged, 1)}</td></tr>
            ))}</tbody>
          </table></div>
        </div>
      )}

      <div className="grid grid-2">
        {weights && (
          <div className="card">
            <h2>Learned evidence weights</h2>
            <p className="muted small" style={{ marginTop: 0 }}>Logistic-regression coefficients (per unit of each feature) learned on the train split.</p>
            <div style={{ width: '100%', height: 260 }}>
              <ResponsiveContainer>
                <BarChart data={Object.entries(weights).map(([k, v]) => ({ k, v }))} layout="vertical" margin={{ left: 40 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis type="number" stroke="var(--muted)" fontSize={11} />
                  <YAxis type="category" dataKey="k" stroke="var(--muted)" fontSize={11} width={100} />
                  <Tooltip contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border)' }} />
                  <Bar dataKey="v" fill="#2f6fde" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
        <div className="card">
          <h2>Retrieval, agent and correlation</h2>
          <table><tbody>
            {ret && <>
              <Row k="Runbook hit@1" v={pct(ret['runbook_hit@1'], 1)} />
              <Row k="Runbook hit@3" v={pct(ret['runbook_hit@3'], 1)} />
              <Row k="Similar past incident has same root service" v={pct(ret['similar_same_root@1'], 1)} />
            </>}
            {agent && <>
              <Row k="Explanations fully grounded" v={pct(agent.grounded_rate, 1)} />
              <Row k="Recommended action fits the injected fault" v={pct(agent.action_appropriate_rate, 1)} />
              <Row k="Unsafe proposals blocked by safety gate" v={String(agent.safety_blocks ?? 0)} />
              <Row k="Median triage latency (incident → recommendation)" v={`${agent.median_triage_sec ?? '–'} s`} />
              <Row k="LLM used" v={pct(agent.llm_used_rate, 0)} />
            </>}
            {rca?.correlation && <>
              <Row k="Mean raw alerts per case" v={String(rca.correlation.mean_raw_alerts)} />
              <Row k="Mean incidents per case" v={String(rca.correlation.mean_incidents)} />
              <Row k="Cases resolved into a single incident" v={pct(rca.correlation.cases_with_single_incident, 1)} />
            </>}
          </tbody></table>
        </div>
      </div>
    </div>
  )
}

function Kpi({ v, l }: { v: string; l: string }) {
  return <div className="kpi"><div className="v">{v}</div><div className="l">{l}</div></div>
}
function Row({ k, v }: { k: string; v: string }) {
  return <tr><td>{k}</td><td style={{ textAlign: 'right' }}><b>{v}</b></td></tr>
}

function RcaChart({ data }: { data: Any }) {
  const metrics = ['AC@1', 'AC@3', 'AC@5', 'MRR']
  const methods = Object.keys(METHOD_LABEL).filter(m => data[m])
  const rows = metrics.map(k => {
    const r: Record<string, number | string> = { k }
    for (const m of methods) r[METHOD_LABEL[m]] = (data[m].overall as Metrics)[k] ?? 0
    return r
  })
  return (
    <div style={{ width: '100%', height: 280 }}>
      <ResponsiveContainer>
        <BarChart data={rows}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
          <XAxis dataKey="k" stroke="var(--muted)" fontSize={12} />
          <YAxis domain={[0, 1]} tickFormatter={v => `${Math.round(v * 100)}%`} stroke="var(--muted)" fontSize={11} />
          <Tooltip formatter={(v: number) => pct(v, 1)} contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border)' }} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {methods.map((m, i) => <Bar key={m} dataKey={METHOD_LABEL[m]} fill={COLORS[i % COLORS.length]} />)}
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

function RcaBySource({ data }: { data: Any }) {
  const methods = Object.keys(METHOD_LABEL).filter(m => data[m])
  const sources = Object.keys(data[methods[methods.length - 1]]?.by_source ?? {})
  return (
    <details>
      <summary className="small">AC@1 / AC@3 by source</summary>
      <div className="table-wrap"><table>
        <thead><tr><th>Source</th><th>Cases</th>{methods.map(m => <th key={m}>{METHOD_LABEL[m]}</th>)}</tr></thead>
        <tbody>{sources.map(s => (
          <tr key={s}><td>{s}</td><td>{data[methods[0]].by_source[s]?.cases}</td>
            {methods.map(m => { const r = data[m].by_source[s]; return <td key={m}>{r ? `${pct(r['AC@1'])} / ${pct(r['AC@3'])}` : '–'}</td> })}</tr>
        ))}</tbody>
      </table></div>
    </details>
  )
}
