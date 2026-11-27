import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { errorMessage, projectsApi } from '../../api'
import { PriorityBadge } from '../../components/Badges'
import { Icon } from '../../components/Icon'
import { ConfirmDialog, Modal } from '../../components/Modal'
import { Empty, ErrorState, Loading } from '../../components/States'
import { useToast } from '../../toastContext'
import type { Priority, Task, TaskStatus, TaskSummary } from '../../types'
import type { TabProps } from './ProjectWorkspace'

const STATUS_TEXT: Record<TaskStatus, string> = { pending: 'Pending', in_progress: 'In progress', completed: 'Completed' }
const PRIORITY_ORDER: Record<Priority, number> = { critical: 0, high: 1, medium: 2, low: 3 }

function daysFrom(today: string, due: string) {
  return Math.round((Date.parse(due) - Date.parse(today)) / 86400000)
}

export function ProgressTab({ project, canEdit, refresh }: TabProps) {
  const pid = project.id
  const toast = useToast()
  const [tasks, setTasks] = useState<Task[] | null>(null)
  const [summary, setSummary] = useState<TaskSummary | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [statusF, setStatusF] = useState('')
  const [kindF, setKindF] = useState('')
  const [sort, setSort] = useState<'due' | 'priority' | 'created'>('due')
  const [editing, setEditing] = useState<Partial<Task> | null>(null)
  const [deleting, setDeleting] = useState<Task | null>(null)
  const [saving, setSaving] = useState<string | null>(null)

  const load = useCallback(() => {
    projectsApi.tasks(pid).then(r => { setTasks(r.tasks); setSummary(r.summary); setError(null) }).catch(e => setError(errorMessage(e)))
  }, [pid])
  useEffect(() => { load() }, [load])

  const shown = useMemo(() => (tasks ?? [])
    .filter(t => (!statusF || t.status === statusF) && (!kindF || t.kind === kindF))
    .sort((a, b) => sort === 'priority' ? PRIORITY_ORDER[a.priority] - PRIORITY_ORDER[b.priority]
      : sort === 'created' ? b.created_at - a.created_at
      : (a.due_date ?? '9999').localeCompare(b.due_date ?? '9999')), [tasks, statusF, kindF, sort])

  const setStatus = async (t: Task, status: TaskStatus) => {
    setSaving(t.id)
    try { await projectsApi.updateTask(pid, t.id, { status }); load(); refresh() }
    catch (e) { toast.error(errorMessage(e)) } finally { setSaving(null) }
  }

  if (!tasks || !summary) return error ? <ErrorState message={error} onRetry={load} /> : <Loading />
  const byId = new Map(tasks.map(t => [t.id, t]))
  const deadlines = [...summary.overdue, ...summary.upcoming].map(id => byId.get(id)!).filter(Boolean)

  return (
    <div className="stack">
      <div className="kpis">
        <div className="kpi"><div className="v">{summary.percent}%</div><div className="l">complete ({summary.completed} of {summary.total} tasks)</div>
          <div className="bar" style={{ marginTop: 8 }}><span style={{ width: `${summary.percent}%` }} /></div></div>
        <div className="kpi"><div className="v">{summary.in_progress}</div><div className="l">in progress</div></div>
        <div className="kpi"><div className="v">{summary.pending}</div><div className="l">pending</div></div>
        <div className="kpi"><div className={`v${summary.overdue.length ? ' error-text' : ''}`}>{summary.overdue.length}</div><div className="l">overdue</div></div>
        <div className="kpi"><div className="v">{summary.milestones_done}/{summary.milestones}</div><div className="l">milestones reached</div></div>
      </div>

      <div className="grid grid-2 progress-layout">
        <div className="card">
          <div className="row spread" style={{ marginBottom: 10 }}>
            <h2 style={{ margin: 0 }}>Tasks and milestones</h2>
            {canEdit && <button className="primary" onClick={() => setEditing({ kind: 'task', priority: 'medium', status: 'pending' })}><Icon name="plus" /> Add task</button>}
          </div>
          {tasks.length > 0 && (
            <div className="toolbar" style={{ marginBottom: 8 }}>
              <select value={statusF} onChange={e => setStatusF(e.target.value)} aria-label="Filter by status"><option value="">All statuses</option>
                {Object.entries(STATUS_TEXT).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
              <select value={kindF} onChange={e => setKindF(e.target.value)} aria-label="Filter by type"><option value="">Tasks and milestones</option>
                <option value="task">Tasks</option><option value="milestone">Milestones</option></select>
              <select value={sort} onChange={e => setSort(e.target.value as typeof sort)} aria-label="Sort tasks">
                <option value="due">By deadline</option><option value="priority">By priority</option><option value="created">Newest first</option></select>
            </div>
          )}
          {tasks.length === 0 ? <Empty title="No tasks yet">{canEdit ? 'Add tasks and milestones to track progress.' : ''}</Empty>
            : shown.length === 0 ? <Empty title="No task matches the filters" /> : (
            <div className="table-wrap"><table>
              <thead><tr><th>Status</th><th>Task</th><th>Priority</th><th>Due</th>{canEdit && <th className="actions-col"><span className="sr-only">Actions</span></th>}</tr></thead>
              <tbody>{shown.map(t => {
                const overdue = summary.overdue.includes(t.id)
                return (
                  <tr key={t.id} className={t.status === 'completed' ? 'done-row' : ''}>
                    <td style={{ width: 140 }}>
                      {canEdit ? (
                        <select value={t.status} disabled={saving === t.id} aria-label={`Status of ${t.title}`} onChange={e => setStatus(t, e.target.value as TaskStatus)}>
                          {Object.entries(STATUS_TEXT).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                        </select>
                      ) : <span className="badge neutral">{STATUS_TEXT[t.status]}</span>}
                    </td>
                    <td><b className="task-title">{t.title}</b>{t.kind === 'milestone' && <span className="badge accent" style={{ marginLeft: 6 }}>milestone</span>}
                      {t.description && <div className="small muted clamp-2">{t.description}</div>}</td>
                    <td><PriorityBadge p={t.priority} /></td>
                    <td className={`small ${overdue ? 'error-text' : ''}`}>{t.due_date ?? <span className="muted">–</span>}{overdue && <div>overdue</div>}</td>
                    {canEdit && <td className="actions-col"><div className="row actions">
                      <button className="icon-btn" aria-label={`Edit ${t.title}`} onClick={() => setEditing(t)}><Icon name="edit" /></button>
                      <button className="icon-btn danger" aria-label={`Delete ${t.title}`} onClick={() => setDeleting(t)}><Icon name="trash" /></button>
                    </div></td>}
                  </tr>)
              })}</tbody>
            </table></div>
          )}
        </div>
        <div className="card">
          <h2><Icon name="clock" /> Deadlines (next 14 days)</h2>
          {deadlines.length === 0 ? <p className="muted" style={{ margin: 0 }}>Nothing overdue or due in the next two weeks.</p> : (
            <ul className="deadline-list">{deadlines.map(t => {
              const d = daysFrom(summary.today, t.due_date!)
              return <li key={t.id}><span className={d < 0 ? 'error-text' : ''}>{d < 0 ? `${-d} day${d === -1 ? '' : 's'} overdue` : d === 0 ? 'today' : `in ${d} day${d === 1 ? '' : 's'}`}</span>
                <b>{t.title}</b> <PriorityBadge p={t.priority} /></li>
            })}</ul>
          )}
        </div>
      </div>

      <TaskModal pid={pid} value={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); toast.ok('Task saved.'); load(); refresh() }} />
      <ConfirmDialog open={!!deleting} title="Delete task?" confirmLabel="Delete" message={<><b>{deleting?.title}</b> is deleted.</>}
        onClose={() => setDeleting(null)}
        onConfirm={async () => { await projectsApi.deleteTask(pid, deleting!.id); toast.ok('Task deleted.'); load(); refresh() }} />
    </div>
  )
}

function TaskModal({ pid, value, onClose, onSaved }: { pid: string; value: Partial<Task> | null; onClose: () => void; onSaved: () => void }) {
  const [v, setV] = useState<Partial<Task>>({})
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { if (value) { setV(value); setErr(null) } }, [value])
  const save = async (e?: FormEvent) => {
    e?.preventDefault()
    if (busy) return
    if (!v.title?.trim()) { setErr('Enter a title.'); return }
    setBusy(true); setErr(null)
    const body = { title: v.title.trim(), description: v.description ?? '', kind: v.kind, priority: v.priority, status: v.status, due_date: v.due_date || null }
    try { if (v.id) await projectsApi.updateTask(pid, v.id, body); else await projectsApi.addTask(pid, body); onSaved() }
    catch (e2) { setErr(errorMessage(e2)) } finally { setBusy(false) }
  }
  return (
    <Modal open={!!value} title={value?.id ? 'Edit task' : 'Add task'} onClose={onClose} busy={busy}
      footer={<><button onClick={onClose} disabled={busy}>Cancel</button><button className="primary" onClick={() => save()} disabled={busy}>{busy ? 'Saving…' : 'Save'}</button></>}>
      <form onSubmit={save} className="form-grid" noValidate>
        {err && <div className="form-error span-2" role="alert">{err}</div>}
        <label className="field span-2"><span>Title</span><input value={v.title ?? ''} maxLength={200} autoFocus onChange={e => setV({ ...v, title: e.target.value })} /></label>
        <label className="field"><span>Type</span><select value={v.kind ?? 'task'} onChange={e => setV({ ...v, kind: e.target.value as Task['kind'] })}><option value="task">Task</option><option value="milestone">Milestone</option></select></label>
        <label className="field"><span>Priority</span><select value={v.priority ?? 'medium'} onChange={e => setV({ ...v, priority: e.target.value as Priority })}>
          {(['low', 'medium', 'high', 'critical'] as Priority[]).map(p => <option key={p} value={p}>{p}</option>)}</select></label>
        <label className="field"><span>Status</span><select value={v.status ?? 'pending'} onChange={e => setV({ ...v, status: e.target.value as TaskStatus })}>
          {Object.entries(STATUS_TEXT).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        <label className="field"><span>Deadline</span><input type="date" value={v.due_date ?? ''} onChange={e => setV({ ...v, due_date: e.target.value })} /></label>
        <label className="field span-2"><span>Description</span><textarea value={v.description ?? ''} maxLength={4000} rows={3} onChange={e => setV({ ...v, description: e.target.value })} /></label>
        <button type="submit" hidden />
      </form>
    </Modal>
  )
}
