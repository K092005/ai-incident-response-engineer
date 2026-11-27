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
import { AnalysisTab } from './AnalysisTab'
import { DocumentationTab } from './DocumentationTab'
import { FileManager } from './FileManager'
import { OverviewTab } from './OverviewTab'
import { ProgressTab } from './ProgressTab'
import { ProjectAvatar } from './ProjectAvatar'
import { ProjectForm } from './ProjectForm'
import { TechnologyTab } from './TechnologyTab'

const TABS: { id: string; label: string; icon: IconName }[] = [
  { id: 'overview', label: 'Overview', icon: 'info' },
  { id: 'analysis', label: 'Analysis', icon: 'search' },
  { id: 'datasets', label: 'Datasets', icon: 'table' },
  { id: 'files', label: 'Files & resources', icon: 'folder' },
  { id: 'technology', label: 'Technology', icon: 'layers' },
  { id: 'progress', label: 'Progress', icon: 'list' },
  { id: 'docs', label: 'Documentation', icon: 'book' },
]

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
  const tabs = TABS.filter(t => t.id !== 'analysis' || project.kind !== 'general')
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
            {isOwner && <button className="reject" onClick={() => setDeleting(true)}><Icon name="trash" /> Delete</button>}
          </div>
        </div>
      </div>

      <nav className="tabs" aria-label="Project sections">
        {tabs.map(t => (
          <NavLink key={t.id} to={t.id === 'overview' ? `/projects/${id}` : `/projects/${id}/${t.id}`} end
            className={({ isActive }) => (isActive ? 'tab active' : 'tab')}>
            <Icon name={t.icon} /> {t.label}
            {t.id === 'datasets' && project.counts.datasets > 0 && <span className="count">{project.counts.datasets}</span>}
          </NavLink>
        ))}
      </nav>

      {tab === 'overview' && <OverviewTab {...props} />}
      {tab === 'analysis' && <AnalysisTab {...props} />}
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
