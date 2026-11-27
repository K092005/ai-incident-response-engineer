import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { errorMessage, projectsApi } from '../../api'
import { Icon } from '../../components/Icon'
import { ConfirmDialog, Modal } from '../../components/Modal'
import { Empty, ErrorState, Loading } from '../../components/States'
import { useToast } from '../../toastContext'
import type { Technology } from '../../types'
import type { TabProps } from './ProjectWorkspace'
import { useProjectOptions } from './useProjectOptions'

export function TechnologyTab({ project, canEdit, refresh }: TabProps) {
  const pid = project.id
  const toast = useToast()
  const [items, setItems] = useState<Technology[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [editing, setEditing] = useState<Partial<Technology> | null>(null)
  const [deleting, setDeleting] = useState<Technology | null>(null)
  const load = useCallback(() => {
    projectsApi.technologies(pid).then(t => { setItems(t); setError(null) }).catch(e => setError(errorMessage(e)))
  }, [pid])
  useEffect(() => { load() }, [load])
  const groups = useMemo(() => {
    const m = new Map<string, Technology[]>()
    for (const t of items ?? []) m.set(t.category, [...(m.get(t.category) ?? []), t])
    return [...m.entries()]
  }, [items])

  if (items === null) return error ? <ErrorState message={error} onRetry={load} /> : <Loading />
  return (
    <div className="stack">
      <div className="row spread">
        <p className="muted small" style={{ margin: 0 }}>Languages, frameworks, libraries, databases and tools used by this project, with versions and the reason each is used.</p>
        {canEdit && <button className="primary" onClick={() => setEditing({ category: 'Library' })}><Icon name="plus" /> Add technology</button>}
      </div>
      {items.length === 0 ? <Empty title="No technologies listed">{canEdit ? 'Add the first one with “Add technology”.' : ''}</Empty> : (
        <div className="grid grid-2">
          {groups.map(([cat, ts]) => (
            <div key={cat} className="card">
              <h2>{cat} <span className="muted small">({ts.length})</span></h2>
              <table><tbody>{ts.map(t => (
                <tr key={t.id}>
                  <td><b>{t.name}</b>{t.version && <span className="badge neutral" style={{ marginLeft: 6 }}>{t.version}</span>}
                    {t.purpose && <div className="small muted">{t.purpose}</div>}</td>
                  {canEdit && <td className="actions-col"><div className="row actions">
                    <button className="icon-btn" aria-label={`Edit ${t.name}`} onClick={() => setEditing(t)}><Icon name="edit" /></button>
                    <button className="icon-btn danger" aria-label={`Remove ${t.name}`} onClick={() => setDeleting(t)}><Icon name="trash" /></button>
                  </div></td>}
                </tr>))}</tbody></table>
            </div>
          ))}
        </div>
      )}
      <TechModal pid={pid} value={editing} onClose={() => setEditing(null)}
        onSaved={() => { setEditing(null); toast.ok('Saved.'); load(); refresh() }} />
      <ConfirmDialog open={!!deleting} title={`Remove ${deleting?.name}?`} confirmLabel="Remove" message="It is removed from this project's technology list."
        onClose={() => setDeleting(null)}
        onConfirm={async () => { await projectsApi.deleteTechnology(pid, deleting!.id); toast.ok('Removed.'); load(); refresh() }} />
    </div>
  )
}

function TechModal({ pid, value, onClose, onSaved }: { pid: string; value: Partial<Technology> | null; onClose: () => void; onSaved: () => void }) {
  const opts = useProjectOptions()
  const [v, setV] = useState<Partial<Technology>>({})
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { if (value) { setV(value); setErr(null) } }, [value])
  const save = async (e?: FormEvent) => {
    e?.preventDefault()
    if (busy) return
    if (!v.name?.trim()) { setErr('Enter the technology name.'); return }
    setBusy(true); setErr(null)
    const body = { name: v.name.trim(), category: v.category, version: v.version ?? '', purpose: v.purpose ?? '' }
    try { if (v.id) await projectsApi.updateTechnology(pid, v.id, body); else await projectsApi.addTechnology(pid, body); onSaved() }
    catch (e2) { setErr(errorMessage(e2)) } finally { setBusy(false) }
  }
  return (
    <Modal open={!!value} title={value?.id ? `Edit ${value.name}` : 'Add technology'} onClose={onClose} busy={busy}
      footer={<><button onClick={onClose} disabled={busy}>Cancel</button><button className="primary" onClick={() => save()} disabled={busy}>{busy ? 'Saving…' : 'Save'}</button></>}>
      <form onSubmit={save} className="form-grid" noValidate>
        {err && <div className="form-error span-2" role="alert">{err}</div>}
        <label className="field"><span>Name</span><input value={v.name ?? ''} maxLength={80} autoFocus onChange={e => setV({ ...v, name: e.target.value })} placeholder="FastAPI" /></label>
        <label className="field"><span>Category</span>
          <select value={v.category ?? 'Other'} onChange={e => setV({ ...v, category: e.target.value })}>{(opts?.tech_categories ?? ['Other']).map(c => <option key={c}>{c}</option>)}</select></label>
        <label className="field"><span>Version</span><input value={v.version ?? ''} maxLength={40} onChange={e => setV({ ...v, version: e.target.value })} placeholder="0.143" /></label>
        <span />
        <label className="field span-2"><span>Why it is used</span><textarea value={v.purpose ?? ''} maxLength={1000} rows={3} onChange={e => setV({ ...v, purpose: e.target.value })} /></label>
        <button type="submit" hidden />
      </form>
    </Modal>
  )
}
