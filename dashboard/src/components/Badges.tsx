import type { Severity } from '../types'

export function SeverityBadge({ s }: { s: Severity }) {
  return <span className={`badge ${s}`}>{s}</span>
}

const STATUS_CLASS: Record<string, string> = {
  OPEN: 'info', INVESTIGATING: 'accent', RCA_READY: 'accent', AWAITING_APPROVAL: 'warning',
  APPROVED: 'ok', REJECTED: 'critical', RESOLVED: 'ok', FAILED: 'critical',
  awaiting_approval: 'warning', proposed: 'accent', dry_run_executed: 'ok', rejected: 'critical', blocked: 'critical',
  completed: 'ok', ambiguous: 'warning', insufficient_evidence: 'critical',
}

export function StatusBadge({ s }: { s: string }) {
  return <span className={`badge ${STATUS_CLASS[s] ?? 'neutral'}`}>{s.replace(/_/g, ' ').toLowerCase()}</span>
}

const RISK_CLASS: Record<string, string> = { low: 'ok', medium: 'warning', high: 'critical', critical: 'critical' }
export function RiskBadge({ r }: { r: string }) {
  return <span className={`badge ${RISK_CLASS[r] ?? 'neutral'}`}>{r} risk</span>
}
