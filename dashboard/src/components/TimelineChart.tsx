import { useMemo, useState } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { fmtClock } from '../api'
import type { Timeline } from '../types'

const PALETTE = ['#d9534f', '#2f6fde', '#2f8a4e', '#c58a1a', '#8e5bd1', '#1aa3a3']
const METRIC_LABEL: Record<string, string> = {
  cpu: 'CPU', mem: 'Memory', latency_p90: 'Latency p90', error: 'Error rate', throughput: 'Throughput',
}

export default function TimelineChart({ t }: { t: Timeline }) {
  const metrics = useMemo(() => [...new Set(t.series.map(s => s.metric))], [t])
  const [metric, setMetric] = useState(metrics.includes('latency_p90') ? 'latency_p90' : metrics[0])
  const series = t.series.filter(s => s.metric === metric)

  const data = useMemo(() => {
    const rows = new Map<number, Record<string, number>>()
    for (const s of series) for (const [ts, v] of s.points) {
      const r = rows.get(ts) ?? { ts }
      r[s.service] = v
      rows.set(ts, r)
    }
    return [...rows.values()].sort((a, b) => a.ts - b.ts)
  }, [series])

  if (!metrics.length) return <p className="muted">No metric series for this incident.</p>
  const xmin = data.length ? data[0].ts : t.case_start
  return (
    <div>
      <div className="row" style={{ marginBottom: 8 }}>
        {metrics.map(m => (
          <button key={m} onClick={() => setMetric(m)} className={m === metric ? 'primary' : ''} style={{ padding: '4px 10px' }}>
            {METRIC_LABEL[m] ?? m}
          </button>
        ))}
      </div>
      <div style={{ width: '100%', height: 300 }}>
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
            <XAxis dataKey="ts" type="number" domain={['dataMin', 'dataMax']} tickFormatter={fmtClock} stroke="var(--muted)" fontSize={11} />
            <YAxis stroke="var(--muted)" fontSize={11} width={60} tickFormatter={v => Number(v).toPrecision(3)} />
            <Tooltip labelFormatter={v => fmtClock(Number(v))} formatter={(v: number) => Number(v).toPrecision(4)}
              contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border)', fontSize: 12 }} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <ReferenceArea x1={xmin} x2={t.warmup_end} fill="var(--surface-2)" fillOpacity={0.8} label={{ value: 'warm-up (baseline)', fontSize: 11, fill: 'var(--muted)', position: 'insideTopLeft' }} />
            <ReferenceLine x={t.estimated_onset} stroke="#c58a1a" strokeDasharray="4 3" label={{ value: 'estimated onset', fontSize: 11, fill: '#c58a1a', position: 'top' }} />
            <ReferenceLine x={t.incident_start} stroke="#d9534f" label={{ value: 'detected', fontSize: 11, fill: '#d9534f', position: 'insideTopRight' }} />
            {series.map((s, i) => (
              <Line key={s.service} type="monotone" dataKey={s.service} stroke={PALETTE[i % PALETTE.length]} dot={false} strokeWidth={i === 0 ? 2.4 : 1.5} isAnimationActive={false} connectNulls />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p className="muted small">First line = top root-cause candidate. Shaded area = warm-up window used as each service's normal baseline.</p>
    </div>
  )
}
