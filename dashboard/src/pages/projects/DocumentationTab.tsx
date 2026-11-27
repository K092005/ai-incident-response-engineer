import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiError, errorMessage, fmtDate, fmtTime, projectsApi } from '../../api'
import { Icon } from '../../components/Icon'
import { Markdown } from '../../components/Markdown'
import { ConfirmDialog, Modal } from '../../components/Modal'
import { Empty, ErrorState, Loading } from '../../components/States'
import { extractHeadings } from '../../markdown'
import { useToast } from '../../toastContext'
import type { DocRevision, ProjectDoc } from '../../types'
import type { TabProps } from './ProjectWorkspace'

export function DocumentationTab({ project, canEdit, refresh }: TabProps) {
  const pid = project.id
  const toast = useToast()
  const [docs, setDocs] = useState<ProjectDoc[] | null>(null)
  const [trash, setTrash] = useState<ProjectDoc[]>([])
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [doc, setDoc] = useState<ProjectDoc | null>(null)
  const [docError, setDocError] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState({ title: '', content: '' })
  const [tab, setTab] = useState<'write' | 'preview'>('write')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [newTitle, setNewTitle] = useState('')
  const [deleting, setDeleting] = useState(false)
  const [discard, setDiscard] = useState<null | (() => void)>(null)
  const [history, setHistory] = useState<DocRevision[] | null>(null)

  const load = useCallback(async () => {
    try {
      const [d, t] = await Promise.all([projectsApi.docs(pid), projectsApi.docs(pid, true)])
      setDocs(d); setTrash(t); setError(null)
      setSelected(s => (s && d.some(x => x.id === s) ? s : d[0]?.id ?? null))
    } catch (e) { setError(errorMessage(e)) }
  }, [pid])
  useEffect(() => { load() }, [load])

  const loadDoc = useCallback(() => {
    if (!selected) { setDoc(null); return }
    setDoc(null); setDocError(null)
    projectsApi.doc(pid, selected).then(setDoc).catch(e => setDocError(errorMessage(e)))
  }, [pid, selected])
  useEffect(() => { loadDoc() }, [loadDoc])

  const dirty = editing && !!doc && (draft.title !== doc.title || draft.content !== (doc.content ?? ''))
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const guard = (action: () => void) => (dirty ? setDiscard(() => action) : action())
  const startEdit = () => { if (doc) { setDraft({ title: doc.title, content: doc.content ?? '' }); setTab('write'); setSaveError(null); setEditing(true) } }
  const save = async () => {
    if (!doc || saving) return
    if (!draft.title.trim()) { setSaveError('The title is empty.'); return }
    setSaving(true); setSaveError(null)
    try {
      const d = await projectsApi.saveDoc(pid, doc.id, { title: draft.title.trim(), content: draft.content, base_version: doc.version })
      setDoc(d); setEditing(false); toast.ok(`Saved (version ${d.version}).`); load(); refresh()
    } catch (e) {
      setSaveError(e instanceof ApiError && e.status === 409 ? `${e.message} Your text is still in the editor.` : errorMessage(e))
    } finally { setSaving(false) }
  }
  const create = async () => {
    if (!newTitle.trim()) return
    try {
      const d = await projectsApi.addDoc(pid, newTitle.trim(), `# ${newTitle.trim()}\n\n`)
      setCreating(false); setNewTitle(''); await load(); setSelected(d.id); setDoc(d)
      setDraft({ title: d.title, content: d.content ?? '' }); setEditing(true); setTab('write'); refresh()
    } catch (e) { toast.error(errorMessage(e)) }
  }
  const openHistory = async () => {
    if (!doc) return
    try { setHistory(await projectsApi.revisions(pid, doc.id)) } catch (e) { toast.error(errorMessage(e)) }
  }
  const headings = useMemo(() => (doc?.content ? extractHeadings(doc.content, 2) : []), [doc])

  if (docs === null) return error ? <ErrorState message={error} onRetry={load} /> : <Loading />
  return (
    <div className="docs-layout">
      <aside className="card docs-list">
        <div className="row spread"><h2 style={{ margin: 0 }}>Documents</h2>
          {canEdit && <button className="icon-btn" aria-label="New document" title="New document" onClick={() => guard(() => setCreating(true))}><Icon name="plus" /></button>}</div>
        {docs.length === 0 ? <p className="muted small">No documents yet.</p> : (
          <ul>{docs.map(d => (
            <li key={d.id}><button className={`doc-link${d.id === selected ? ' on' : ''}`} onClick={() => guard(() => { setEditing(false); setSelected(d.id) })}>
              <Icon name="book" size={14} /> <span className="ellipsis">{d.title}</span></button></li>))}</ul>
        )}
        {headings.length > 2 && !editing && (
          <nav className="toc" aria-label="On this page"><div className="small muted">On this page</div>
            {headings.map(h => <button key={h.id} className={`link-btn toc-${h.level}`} onClick={() => document.getElementById(h.id)?.scrollIntoView({ behavior: 'smooth' })}>{h.text}</button>)}
          </nav>
        )}
        {trash.length > 0 && canEdit && (
          <details className="small" style={{ marginTop: 12 }}><summary>Recently deleted ({trash.length})</summary>
            {trash.map(d => <div key={d.id} className="row spread" style={{ marginTop: 6 }}><span className="ellipsis">{d.title}</span>
              <button className="link-btn" onClick={async () => { await projectsApi.restoreDoc(pid, d.id); toast.ok('Document restored.'); load(); refresh() }}>Restore</button></div>)}
          </details>
        )}
      </aside>

      <section className="card docs-main">
        {docs.length === 0 ? (
          <Empty title="No documentation yet">{canEdit ? <>Write Markdown documents: architecture, setup, decisions…
            <div style={{ marginTop: 10 }}><button className="primary" onClick={() => setCreating(true)}><Icon name="plus" /> New document</button></div></> : 'Nothing has been written yet.'}</Empty>
        ) : docError ? <ErrorState message={docError} onRetry={loadDoc} /> : !doc ? <Loading /> : editing ? (
          <div className="stack" style={{ gap: 10 }}>
            <input className="doc-title-input" value={draft.title} maxLength={200} aria-label="Document title" onChange={e => setDraft({ ...draft, title: e.target.value })} />
            <div className="row spread">
              <div className="seg" role="tablist">
                <button role="tab" aria-selected={tab === 'write'} className={tab === 'write' ? 'on' : ''} onClick={() => setTab('write')}>Write</button>
                <button role="tab" aria-selected={tab === 'preview'} className={tab === 'preview' ? 'on' : ''} onClick={() => setTab('preview')}>Preview</button>
              </div>
              <span className="small muted">Markdown · {draft.content.length.toLocaleString()} characters{dirty ? ' · unsaved changes' : ''}</span>
            </div>
            {tab === 'write'
              ? <textarea className="doc-editor" value={draft.content} aria-label="Document text (Markdown)" onChange={e => setDraft({ ...draft, content: e.target.value })}
                  onKeyDown={e => { if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); save() } }} />
              : <div className="doc-preview"><Markdown source={draft.content} /></div>}
            {saveError && <p className="error" role="alert">{saveError}</p>}
            <div className="row">
              <button className="primary" onClick={save} disabled={saving || !dirty}>{saving ? 'Saving…' : 'Save'}</button>
              <button onClick={() => guard(() => setEditing(false))} disabled={saving}>Cancel</button>
              <span className="small muted">Ctrl+S saves. Earlier versions are kept in the history.</span>
            </div>
          </div>
        ) : (
          <div className="stack" style={{ gap: 12 }}>
            <div className="row spread">
              <div><h2 style={{ margin: 0 }}>{doc.title}</h2>
                <div className="small muted">Version {doc.version} · updated {fmtDate(doc.updated_at)} by {doc.updated_by}</div></div>
              <div className="row">
                {canEdit && <button onClick={startEdit}><Icon name="edit" /> Edit</button>}
                <a className="btn" href={projectsApi.docDownloadUrl(pid, doc.id)} download><Icon name="download" /> Markdown</a>
                <button onClick={openHistory}><Icon name="clock" /> History</button>
                {canEdit && <button className="icon-btn danger" aria-label="Delete document" title="Delete document" onClick={() => setDeleting(true)}><Icon name="trash" /></button>}
              </div>
            </div>
            <Markdown source={doc.content ?? ''} />
          </div>
        )}
      </section>

      <Modal open={creating} title="New document" onClose={() => setCreating(false)}
        footer={<><button onClick={() => setCreating(false)}>Cancel</button><button className="primary" onClick={create} disabled={!newTitle.trim()}>Create</button></>}>
        <label className="field"><span>Title</span><input value={newTitle} maxLength={200} autoFocus onChange={e => setNewTitle(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') create() }} placeholder="e.g. System architecture" /></label>
      </Modal>
      <Modal open={!!history} title="Version history" onClose={() => setHistory(null)}>
        {history?.length === 0 ? <p className="muted">No earlier versions yet. Every save keeps the previous version (the last 20).</p> : (
          <table><tbody>{history?.map(r => (
            <tr key={r.id}><td><b>Version {r.version}</b> <span className="muted small">{r.title}</span><div className="small muted">{fmtTime(r.saved_at)} by {r.saved_by} · {r.size.toLocaleString()} characters</div></td>
              <td>{canEdit && <button onClick={async () => {
                try { const d = await projectsApi.restoreRevision(pid, doc!.id, r.id); setDoc(d); setHistory(null); toast.ok(`Version ${r.version} restored as version ${d.version}.`) }
                catch (e) { toast.error(errorMessage(e)) }
              }}><Icon name="restore" /> Restore</button>}</td></tr>))}</tbody></table>
        )}
      </Modal>
      <ConfirmDialog open={deleting} title={`Delete "${doc?.title}"?`} confirmLabel="Delete" message="It moves to “Recently deleted” in the document list, where it can be restored."
        onClose={() => setDeleting(false)}
        onConfirm={async () => { await projectsApi.trashDoc(pid, doc!.id); toast.ok('Document deleted.'); setSelected(null); await load(); refresh() }} />
      <ConfirmDialog open={!!discard} title="Discard unsaved changes?" confirmLabel="Discard" message="Your edits to this document have not been saved."
        onClose={() => setDiscard(null)} onConfirm={() => { setEditing(false); discard?.() }} />
    </div>
  )
}
