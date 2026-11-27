export type Severity = 'info' | 'warning' | 'critical'

export interface CaseMeta {
  combined_case_id: string
  source_dataset: string
  application: string
  has_logs: boolean
  has_traces: boolean
  split: 'train' | 'val' | 'test' | null
}

export interface IncidentSummary {
  id: string
  case_id: string
  application: string
  source_dataset: string
  start_time: number
  estimated_onset: number
  severity: Severity
  status: string
  affected_services: string[]
  n_raw_alerts: number
  n_events: number
  created_at: number
  top_candidate: { service: string; confidence: number } | null
  rca_status: string | null
  recommendation: { id: string; action_id: string; status: string } | null
}

export interface AnomalyEvent {
  id: string
  timestamp: number
  service: string
  signal_type: 'metric' | 'log' | 'trace'
  detector: string
  metric_name: string | null
  observed_value: number | null
  baseline_value: number | null
  deviation: number | null
  score: number
  severity: Severity
  count: number
  log_snippets: string[]
}

export interface Candidate {
  rank: number
  service: string
  score: number
  confidence: number
  reason_codes: string[]
  features: Record<string, number>
}

export interface Evidence {
  evidence_id: string
  type: 'metric' | 'log' | 'trace' | 'topology'
  service: string
  summary: string
  timestamp: number | null
}

export interface RetrievedDoc {
  doc_id: string
  kind: 'runbook' | 'app_note' | 'incident'
  title: string
  score: number
  text: string
  metadata: Record<string, unknown>
}

export interface Recommendation {
  id: string
  action_id: string
  target: string
  risk_level: 'low' | 'medium' | 'high' | 'critical'
  approval_required: boolean
  steps: string[]
  runbook_ref: string | null
  status: string
  approvals: { decision: string; reviewer: string; comment: string; decided_at: number }[]
}

export interface IncidentDetail extends IncidentSummary {
  events: AnomalyEvent[]
  rca?: {
    method: string
    status: string
    anomaly_time: number
    confidence: number
    causal_path: string[]
    affected_services: string[]
    evidence_limitations: string[]
    predicted_fault_type: string | null
    fault_type_confidence: number | null
    candidates: Candidate[]
    evidence: Evidence[]
  }
  investigation?: {
    explanation: string
    llm_used: boolean
    llm_model: string | null
    grounding: { grounded: boolean; [k: string]: unknown }
    retrieved: RetrievedDoc[]
    steps_taken: string[]
  }
  recommendations: Recommendation[]
  audit: { ts: number; actor: string; action: string; detail: Record<string, unknown> }[]
}

export interface Timeline {
  services: string[]
  series: { service: string; metric: string; points: [number, number][] }[]
  events: { timestamp: number; service: string; detector: string; metric_name: string | null; severity: Severity }[]
  incident_start: number
  estimated_onset: number
  case_start: number
  warmup_end: number
}

export interface GraphData {
  nodes: { id: string; rank: number | null; confidence: number | null; affected: boolean; on_path: boolean; datastore?: boolean; user_facing?: boolean }[]
  edges: { source: string; target: string; origin: string; on_path: boolean }[]
}

export interface Health {
  status: string
  database: string
  llm: { enabled: boolean; model: string }
  models?: { status: string; seconds: number | null; error: string | null }
  cases_in_store: number
}

// ------------------------------------------------------------------ live mode
export interface LiveIncident {
  incident_id: string
  opened_at: number
  start_time: number | null
  severity: Severity | null
  affected_services: string[]
  n_raw_alerts: number
  investigated: boolean
  investigated_at: number | null
  rca_due_at: number
  top_candidate: string | null
  confidence: number | null
  rca_status: string | null
  recommendation: { id: string; action_id: string; target: string; risk_level: string; status: string } | null
}

export interface LiveState {
  session_id: string
  status: 'created' | 'warming_up' | 'running' | 'finished' | 'stopped' | 'failed'
  error: string | null
  started_by: string | null
  feed: { id: string; application: string; source: string; start: number; end: number | null; speed: number | null }
  now: number
  progress: number | null
  warmup_end: number
  tick_sec: number
  rca_delay_sec: number
  n_anomalies: number
  incidents: LiveIncident[]
  tick_latency_ms: { last: number | null; max: number | null }
  last_seq: number
}

export interface LiveEvent {
  seq: number
  type: string
  sim_time: number
  wall_time: number
  [k: string]: unknown
}

export interface LiveTimeline {
  now: number
  start: number
  end: number | null
  warmup_end: number
  services: string[]
  series: { service: string; metric: string; points: [number, number][] }[]
  incidents: { incident_id: string; opened_at: number; investigated_at: number | null }[]
}

// ------------------------------------------------------------------ authentication
export type Role = 'viewer' | 'engineer'

export interface User {
  email: string
  display_name: string
  role: Role
}

export interface SessionInfo {
  user: User
  csrf_token: string
}
