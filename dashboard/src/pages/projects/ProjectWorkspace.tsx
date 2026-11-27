import { useCallback, useEffect, useState } from 'react'
import { Link, Navigate, NavLink, useNavigate, useParams } from 'react-router-dom'
import { errorMessage, isNotFound, projectsApi } from '../../api'
import { useAuth } from '../../authContext'
import { StatusBadge } from '../../components/Badges'
import { Icon, type IconName } from '../../components/Icon'
import { ConfirmDialog } from '../../components/Modal'
import { ErrorState, Loading, NotFound } from '../../components/States'
import { useToast } from '../../toastContext'
import type { Project } from '../../types'
import { usePageTitle } from '../../usePageTitle'
import { DataProcessingTab, GraphTab } from './AnalysisTab'
import { DocumentationTab } from './DocumentationTab'
import { FileManager } from './FileManager'
import { AiTab, AnomaliesTab, IncidentsTab, RcaTab, ReportsTab } from './IncidentSections'
import { Members, OverviewTab } from './OverviewTab'
import { ProgressTab } from './ProgressTab'
import { ProjectAvatar } from './ProjectAvatar'
import { ProjectForm } from './ProjectForm'
import { TechnologyTab } from './TechnologyTab'

/** Workspace sections, grouped. Analysis sections exist only for projects with an incident pipeline
 *  (the original project and dataset-variant projects); general projects have none. */
const TABS: { id: string; label: string; icon: IconName; group: 'Overview' | 'Project' | 'Data' | 'Analysis'; pipeline?: boolean }[] = [
  { id: 'overview', label: 'Overview', icon: 'info', group: 'Overview' },
  { id: 'datasets', label: 'Datasets', icon: 'table', group: 'Data' },
  { id: 'files', label: 'Files & resources', icon: 'folder', group: 'Data' },
  { id: 'processing', label: 'Data processing', icon: 'layers', group: 'Data', pipeline: true },
  { id: 'anomalies', label: 'Anomaly detection', icon: 'search', group: 'Analysis', pipeline: true },
  { id: 'incidents', label: 'Incidents', icon: 'list', group: 'Analysis', pipeline: true },
  { id: 'rca', label: 'Root cause analysis', icon: 'check', group: 'Analysis', pipeline: true },
  { id: 'graph', label: 'Dependency graph', icon: 'link', group: 'Analysis', pipeline: true },
  { id: 'ai', label: 'AI investigation', icon: 'book', group: 'Analysis', pipeline: true },
  { id: 'reports', label: 'Reports', icon: 'file', group: 'Project', pipeline: true },
  { id: 'technology', label: 'Technology', icon: 'code', group: 'Project' },
  { id: 'progress', label: 'Progress', icon: 'clock', group: 'Project' },
  { id: 'docs', label: 'Documentation', icon: 'book', group: 'Project' },
  { id: 'settings', label: 'Settings', icon: 'users', group: 'Project' },
]
const GROUPS = ['Overview', 'Data', 'Analysis', 'Project'] as const

export interface TabProps {
  project: Project
  canEdit: boolean
  isOwner: boolean
  /** Re-reads the project (counts, updated date) after a change. */
  refresh: () => void
}

export default function ProjectWorkspace() {
  const { id = '', tab = 'overview' } = useParams()
  const nav = useNavigate()
  const toast = useToast()
  const { user } = useAuth()
  const [project, setProject] = useState<Project | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  usePageTitle(project ? `${project.name} · ${TABS.find(t => t.id === tab)?.label ?? ''}` : 'Project')

  const refresh = useCallback(() => {
    projectsApi.get(id).then(p => { setProject(p); setError(null) }).catch(setError)
  }, [id])
  useEffect(() => { setProject(null); setError(null); refresh() }, [refresh])

  if (error && isNotFound(error)) return <NotFound what="project" back="/projects" backLabel="Back to projects" />
  if (error && !project) return <ErrorState message={errorMessage(error)} onRetry={refresh} title="Could not load this project" />
  if (!project) return <Loading label="Loading project…" />
  const tabs = TABS.filter(t => !t.pipeline || project.kind !== 'general')
  if (tab === 'analysis' && project.kind !== 'general') return <Navigate to={`/projects/${id}/processing`} replace />   // P14 link
  if (!tabs.some(t => t.id === tab)) return <Navigate to={`/projects/${id}`} replace />

  const canEdit = user?.role === 'engineer' && (project.my_role === 'owner' || project.my_role === 'editor')
  const isOwner = user?.role === 'engineer' && project.my_role === 'owner'
  const props: TabProps = { project, canEdit, isOwner, refresh }

  return (
    <div className="stack">
      <div>
        <Link to="/projects" className="small"><Icon name="arrowLeft" size={14} /> All projects</Link>
        <div className="row spread workspace-head">
          <div className="row" style={{ gap: 12, flexWrap: 'nowrap', minWidth: 0 }}>
            <ProjectAvatar project={project} size="lg" />
            <div style={{ minWidth: 0 }}>
              <h1 className="ellipsis">{project.name}</h1>
              <div className="row" style={{ gap: 6, marginTop: 4 }}>
                <StatusBadge s={project.status} />
                {project.kind === 'original' && <span className="badge accent">Original project</span>}
                {project.kind === 'dataset_variant' && <span className="badge accent">{project.dataset_family} · {project.dataset_variant}</span>}
                <span className="badge neutral">{project.category}</span>
                <span className="badge neutral" title="Your role in this project">{project.my_role}</span>
              </div>
            </div>
          </div>
          <div className="row">
            {canEdit && <button onClick={() => setEditing(true)}><Icon name="edit" /> Edit</button>}
          </div>
        </div>
      </div>

      <nav className="tabs grouped" aria-label="Project sections">
        {GROUPS.map(gname => {
          const items = tabs.filter(t => t.group === gname)
          return items.length === 0 ? null : (
            <div className="tab-group" key={gname} role="group" aria-label={gname}>
              {gname !== 'Overview' && <span className="tab-group-label">{gname}</span>}
              {items.map(t => (
                <NavLink key={t.id} to={t.id === 'overview' ? `/projects/${id}` : `/projects/${id}/${t.id}`} end
                  className={({ isActive }) => (isActive ? 'tab active' : 'tab')}>
                  <Icon name={t.icon} /> {t.label}
                  {t.id === 'datasets' && project.counts.datasets > 0 && <span className="count">{project.counts.datasets}</span>}
                </NavLink>
              ))}
            </div>
          )
        })}
      </nav>

      {tab === 'overview' && <OverviewTab {...props} />}
      {tab === 'processing' && <DataProcessingTab {...props} />}
      {tab === 'anomalies' && <AnomaliesTab {...props} />}
      {tab === 'incidents' && <IncidentsTab {...props} />}
      {tab === 'rca' && <RcaTab {...props} />}
      {tab === 'graph' && <GraphTab {...props} />}
      {tab === 'ai' && <AiTab {...props} />}
      {tab === 'reports' && <ReportsTab {...props} />}
      {tab === 'settings' && (
        <div className="stack">
          <div className="card">
            <h2>Project details</h2>
            <p className="muted small" style={{ marginTop: 0 }}>Name, description, objectives, scope, dates, status and category.</p>
            {canEdit ? <button onClick={() => setEditing(true)}><Icon name="edit" /> Edit project details</button>
              : <p className="muted small" style={{ margin: 0 }}>Only owners and editors (engineer accounts) can change the project.</p>}
          </div>
          <Members projectId={project.id} isOwner={isOwner} />
          {project.kind !== 'original' && (
            <div className="card danger-zone">
              <h2>Delete project</h2>
              <p className="muted small" style={{ marginTop: 0 }}>Moves the project to the trash; the owner can restore it or delete it permanently (that also deletes its incidents).</p>
              {isOwner ? <button className="reject" onClick={() => setDeleting(true)}><Icon name="trash" /> Move to trash</button>
                : <p className="muted small" style={{ margin: 0 }}>Only the project owner can delete it.</p>}
            </div>
          )}
        </div>
      )}
      {tab === 'datasets' && <FileManager kind="dataset" {...props} />}
      {tab === 'files' && <FileManager kind="resource" {...props} />}
      {tab === 'technology' && <TechnologyTab {...props} />}
      {tab === 'progress' && <ProgressTab {...props} />}
      {tab === 'docs' && <DocumentationTab {...props} />}

      <ProjectForm open={editing} project={project} categories={[project.category]} onClose={() => setEditing(false)}
        onSaved={(p, warning) => { setEditing(false); setProject(p); toast.ok('Project saved.'); if (warning) toast.error(warning) }} />
      <ConfirmDialog open={deleting} title="Move project to the trash?" confirmLabel="Move to trash"
        message={<><b>{project.name}</b> and everything in it will be hidden from all members. The owner can restore it from the
          trash on the Projects page, or delete it permanently there.</>}
        onClose={() => setDeleting(false)}
        onConfirm={async () => { await projectsApi.trash(project.id); toast.ok(`"${project.name}" moved to the trash.`); nav('/projects') }} />
    </div>
  )
}
