import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage, fmtDate, projectsApi } from '../../api'
import { useAuth } from '../../authContext'
import { Icon } from '../../components/Icon'
import { ConfirmDialog } from '../../components/Modal'
import { ErrorState, Loading } from '../../components/States'
import { useToast } from '../../toastContext'
import type { Member, ProjectRole } from '../../types'
import type { TabProps } from './ProjectWorkspace'
import { IncidentOverview } from './IncidentSections'
import { STATUS_LABEL } from './useProjectOptions'

function TextCard({ title, text, empty }: { title: string; text?: string; empty: string }) {
  return (
    <div className="card">
      <h2>{title}</h2>
      {text?.trim() ? <p className="prewrap" style={{ margin: 0 }}>{text}</p> : <p className="muted" style={{ margin: 0 }}>{empty}</p>}
    </div>
  )
}

export function OverviewTab({ project, canEdit }: TabProps) {
  const p = project
  const c = p.counts
  return (
    <div className="grid grid-2 overview">
      <div className="stack">
        <TextCard title="Description" text={p.description} empty="No description." />
        <TextCard title="Objectives" text={p.objective} empty={canEdit ? 'No objectives yet. Use Edit to add them.' : 'No objectives recorded.'} />
        <TextCard title="Scope" text={p.scope} empty={canEdit ? 'No scope yet. Use Edit to add it.' : 'No scope recorded.'} />
        <TextCard title="Notes" text={p.notes} empty="No notes." />
      </div>
      <div className="stack">
        <div className="card">
          <h2>Project facts</h2>
          <dl className="facts">
            <dt>Status</dt><dd>{STATUS_LABEL[p.status] ?? p.status}</dd>
            <dt>Category</dt><dd>{p.category}</dd>
            <dt>Start date</dt><dd>{p.start_date}</dd>
            <dt>End date</dt><dd>{p.end_date ?? 'not set'}</dd>
            <dt>Created</dt><dd>{fmtDate(p.created_at)} by {p.created_by}</dd>
            <dt>Last updated</dt><dd>{fmtDate(p.updated_at)}</dd>
            <dt>Datasets</dt><dd><Link to={`/projects/${p.id}/datasets`}>{c.datasets}</Link></dd>
            <dt>Files and links</dt><dd><Link to={`/projects/${p.id}/files`}>{c.files + c.links}</Link></dd>
            <dt>Tasks</dt><dd><Link to={`/projects/${p.id}/progress`}>{c.tasks_done} of {c.tasks} completed</Link></dd>
            <dt>Documents</dt><dd><Link to={`/projects/${p.id}/docs`}>{c.docs}</Link></dd>
          </dl>
        </div>
        <div className="card">
          <h2>Technology stack</h2>
          {p.technologies.length ? <div className="chips">{p.technologies.map(t => <span key={t} className="chip">{t}</span>)}</div>
            : <p className="muted" style={{ margin: 0 }}>None listed.</p>}
          <p className="small" style={{ marginBottom: 0 }}><Link to={`/projects/${p.id}/technology`}>Details and versions →</Link></p>
        </div>
        {p.kind !== 'general' && <IncidentOverview project={p} />}
        <p className="small muted" style={{ margin: 0 }}>Members and access: <Link to={`/projects/${p.id}/settings`}>Settings</Link>.</p>
      </div>
    </div>
  )
}

export function Members({ projectId, isOwner }: { projectId: string; isOwner: boolean }) {
  const toast = useToast()
  const { user } = useAuth()
  const [members, setMembers] = useState<Member[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<ProjectRole>('viewer')
  const [busy, setBusy] = useState(false)
  const [removing, setRemoving] = useState<Member | null>(null)

  const load = useCallback(() => {
    projectsApi.members(projectId).then(m => { setMembers(m); setError(null) }).catch(e => setError(errorMessage(e)))
  }, [projectId])
  useEffect(() => { load() }, [load])

  const add = async (e: FormEvent) => {
    e.preventDefault()
    if (busy || !email.trim()) return
    setBusy(true)
    try { setMembers(await projectsApi.addMember(projectId, email.trim(), role)); setEmail(''); toast.ok('Member added.') }
    catch (err) { toast.error(errorMessage(err)) } finally { setBusy(false) }
  }
  const change = async (m: Member, r: string) => {
    try { setMembers(await projectsApi.changeMember(projectId, m.user_id, r)); toast.ok(`${m.email} is now ${r}.`) }
    catch (err) { toast.error(errorMessage(err)); load() }
  }

  return (
    <div className="card">
      <h2><Icon name="users" /> People and access</h2>
      {error ? <ErrorState message={error} onRetry={load} /> : members === null ? <Loading /> : (
        <table>
          <tbody>{members.map(m => (
            <tr key={m.user_id}>
              <td><b>{m.display_name}</b>{m.email === user?.email && <span className="muted small"> (you)</span>}<div className="small muted">{m.email}</div></td>
              <td style={{ width: 130 }}>
                {isOwner ? (
                  <select value={m.role} aria-label={`Role of ${m.email}`} onChange={e => change(m, e.target.value)}>
                    <option value="owner" disabled={m.account_role !== 'engineer'}>owner</option>
                    <option value="editor" disabled={m.account_role !== 'engineer'}>editor</option>
                    <option value="viewer">viewer</option>
                  </select>
                ) : <span className="badge neutral">{m.role}</span>}
              </td>
              {isOwner && <td style={{ width: 40 }}><button className="icon-btn" aria-label={`Remove ${m.email}`} onClick={() => setRemoving(m)}><Icon name="x" /></button></td>}
            </tr>))}
          </tbody>
        </table>
      )}
      {isOwner && (
        <form className="row" style={{ marginTop: 12 }} onSubmit={add}>
          <input type="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="colleague@example.com" aria-label="E-mail of the person to add" style={{ flex: 1, minWidth: 160 }} />
          <select value={role} onChange={e => setRole(e.target.value as ProjectRole)} aria-label="Role">
            <option value="viewer">viewer</option><option value="editor">editor</option><option value="owner">owner</option>
          </select>
          <button type="submit" disabled={busy || !email.trim()}>{busy ? 'Adding…' : 'Add'}</button>
        </form>
      )}
      <p className="small muted" style={{ marginBottom: 0 }}>Owners manage people and can delete the project; editors change content; viewers read. Only people with an account can be added.</p>
      <ConfirmDialog open={!!removing} title="Remove member?" confirmLabel="Remove"
        message={<><b>{removing?.email}</b> will no longer see this project.</>} onClose={() => setRemoving(null)}
        onConfirm={async () => { await projectsApi.removeMember(projectId, removing!.user_id); toast.ok('Member removed.'); load() }} />
    </div>
  )
}
