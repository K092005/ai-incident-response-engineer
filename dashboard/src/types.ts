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
  predicted_fault_type: string | null
  fault_type_confidence: number | null
  recommendation: { id: string; action_id: string; status: string } | null
  project_id?: string | null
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
  analysis?: { available: boolean; error: string | null }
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

// ------------------------------------------------------------------ projects workspace
export type ProjectStatus = 'planning' | 'active' | 'on_hold' | 'completed'
export type ProjectRole = 'owner' | 'editor' | 'viewer'

export interface ProjectCounts { datasets: number; files: number; links: number; tasks: number; tasks_done: number; docs: number }

export interface Project {
  id: string
  name: string
  description: string
  category: string
  status: ProjectStatus
  start_date: string
  end_date: string | null
  has_image: boolean
  created_by: string
  created_at: number
  updated_at: number
  deleted_at: number | null
  my_role: ProjectRole
  technologies: string[]
  counts: ProjectCounts
  progress: number | null
  objective?: string
  scope?: string
  notes?: string
  kind: 'general' | 'original' | 'dataset_variant'
  dataset_family: string | null
  dataset_variant: string | null
  application: string | null
  modalities: string[]
  processing_status: 'not_prepared' | 'prepared' | 'partially_analysed' | 'analysed' | null
  dataset_stats: DatasetStats
}

export interface DatasetStats {
  cases?: { total?: number; train?: number; val?: number; test?: number }
  records?: Record<string, number>
  source_files?: number
  archives?: string[]
  integrity?: string[]
  missing_modalities?: string[]
}

export interface ProjectCase { case_id: string; split: string | null; has_logs: boolean; has_traces: boolean; incidents: number; running: boolean }
export interface ProjectAnalysis {
  variant: string
  cases: ProjectCase[]
  summary: { cases: number; analysed_cases: number; incidents: number; running: number }
}
export interface ProjectTopology extends GraphData { variant: string; application: string; observed_edges: number; has_traces: boolean }
export interface KnowledgeHit { doc_id: string; kind: string; title: string; score: number; text: string; source_case: string | null }
export interface HistoryEntry { ts: number; actor: string; action: string; detail: Record<string, unknown> }

export interface ProjectInput {
  name?: string
  description?: string
  objective?: string
  scope?: string
  notes?: string
  category?: string
  status?: ProjectStatus
  start_date?: string
  end_date?: string | null
  technologies?: string[]
}

export interface ProjectOptions {
  statuses: ProjectStatus[]
  project_roles: ProjectRole[]
  task_statuses: TaskStatus[]
  priorities: Priority[]
  task_kinds: ('task' | 'milestone')[]
  resource_types: string[]
  tech_categories: string[]
  dataset_extensions: string[]
  resource_extensions: string[]
  upload_max_bytes: number
  image_max_bytes: number
}

export interface Member { user_id: number; email: string; display_name: string; role: ProjectRole; account_role: Role; added_at: number }

export interface DatasetCategory { id: string; name: string; description: string; file_count: number }

export interface ColumnInfo { name: string; type: string; nulls_in_sample: number; storage_type?: string }

export interface FileProfile {
  type?: 'table' | 'archive' | 'json' | 'text' | 'image' | 'document' | 'notebook'
  columns?: ColumnInfo[]
  column_count?: number
  row_count?: number | null
  row_count_exact?: boolean
  sample_size?: number
  inconsistent_rows?: number
  encoding?: string
  sheets?: { name: string; rows: number; columns: number }[]
  entries?: number
  uncompressed_bytes?: number
  lines?: number
  width?: number
  height?: number
  note?: string
  [k: string]: unknown
}

export interface ProjectFile {
  id: string
  kind: 'dataset' | 'resource' | 'link'
  name: string
  ext: string
  format: string
  size_bytes: number
  category_id: string | null
  category: string | null
  resource_type: string | null
  url: string | null
  description: string
  labels: string[]
  profile: FileProfile
  version: number
  uploaded_by: string
  uploaded_at: number
  updated_at: number
  deleted_at: number | null
  previewable: boolean
  inline_image: boolean
}

export type FilePreview =
  | { type: 'table'; columns: string[]; rows: (string | null)[][]; column_info: ColumnInfo[]; row_count: number | null; row_count_exact: boolean; sheet?: string; sheets?: string[] }
  | { type: 'text'; text: string; truncated: boolean }
  | { type: 'archive'; entries: number; uncompressed_bytes: number; listing: { name: string; size: number }[] }
  | { type: 'image'; mime: string }
  | { type: 'none'; message: string }

export interface Technology { id: string; name: string; category: string; version: string; purpose: string }

export type TaskStatus = 'pending' | 'in_progress' | 'completed'
export type Priority = 'low' | 'medium' | 'high' | 'critical'

export interface Task {
  id: string
  title: string
  description: string
  kind: 'task' | 'milestone'
  priority: Priority
  status: TaskStatus
  due_date: string | null
  completed_at: number | null
  created_by: string
  created_at: number
  updated_at: number
}

export interface TaskSummary {
  total: number
  pending: number
  in_progress: number
  completed: number
  percent: number
  overdue: string[]
  upcoming: string[]
  milestones: number
  milestones_done: number
  today: string
}

export interface ProjectDoc {
  id: string
  title: string
  version: number
  created_by: string
  created_at: number
  updated_by: string
  updated_at: number
  deleted_at: number | null
  size: number
  content?: string
}

export interface DocRevision { id: string; version: number; title: string; saved_by: string; saved_at: number; size: number }
