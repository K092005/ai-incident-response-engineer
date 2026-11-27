import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent } from 'react'
import { ApiError, errorMessage, fmtBytes, fmtDate, projectsApi } from '../../api'
import { Icon } from '../../components/Icon'
import { ConfirmDialog, Modal } from '../../components/Modal'
import { Empty, ErrorState, Loading } from '../../components/States'
import { useToast } from '../../toastContext'
import type { DatasetCategory, FilePreview, ProjectFile } from '../../types'
import type { TabProps } from './ProjectWorkspace'
import { RESOURCE_LABEL, useProjectOptions } from './useProjectOptions'

type Kind = 'dataset' | 'resource'
interface QueueItem {
  key: number
  file: File
  status: 'queued' | 'uploading' | 'done' | 'error' | 'duplicate' | 'cancelled'
  progress: number
  message?: string
  allowDuplicate?: boolean
  final?: boolean          // rejected for a reason a retry cannot fix
  abort?: AbortController
}

const extOf = (n: string) => (n.includes('.') ? n.split('.').pop()!.toLowerCase() : '')

export function FileManager({ kind, project, canEdit, refresh }: TabProps & { kind: Kind }) {
  const pid = project.id
  const toast = useToast()
  const opts = useProjectOptions()
  const [files, setFiles] = useState<ProjectFile[] | null>(null)
  const [trash, setTrash] = useState<ProjectFile[]>([])
  const [cats, setCats] = useState<DatasetCategory[]>([])
  const [error, setError] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const [catFilter, setCatFilter] = useState('')
  const [fmtFilter, setFmtFilter] = useState('')
  const [showTrash, setShowTrash] = useState(false)
  const [target, setTarget] = useState('')            // category id (datasets) or resource type (resources)
  const [queue, setQueue] = useState<QueueItem[]>([])
  const [dragging, setDragging] = useState(false)
  const [previewing, setPreviewing] = useState<ProjectFile | null>(null)
  const [editingFile, setEditingFile] = useState<ProjectFile | null>(null)
  const [deleting, setDeleting] = useState<ProjectFile | null>(null)
  const [purging, setPurging] = useState<ProjectFile | null>(null)
  const [replacing, setReplacing] = useState<{ file: ProjectFile; with: File } | null>(null)
  const [linkOpen, setLinkOpen] = useState(false)
  const [catsOpen, setCatsOpen] = useState(false)
  const pickRef = useRef<HTMLInputElement>(null)
  const replaceRef = useRef<HTMLInputElement>(null)
  const replaceFor = useRef<ProjectFile | null>(null)
  const nextKey = useRef(1)
  const running = useRef(false)
  const label = kind === 'dataset' ? 'dataset' : 'file'

  const load = useCallback(async () => {
    try {
      const [f, t, c] = await Promise.all([projectsApi.files(pid, kind), projectsApi.files(pid, kind, true),
        kind === 'dataset' ? projectsApi.categories(pid) : Promise.resolve([] as DatasetCategory[])])
      setFiles(f); setTrash(t); setCats(c); setError(null)
    } catch (e) { setError(errorMessage(e)) }
  }, [pid, kind])
  useEffect(() => { setFiles(null); load() }, [load])

  // ---------------------------------------------------------------- uploads (one at a time, in order)
  const uploading = queue.some(i => i.status === 'uploading' || i.status === 'queued')
  useEffect(() => {
    if (!uploading) return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault() }   // leaving would cancel the upload
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [uploading])

  const patch = (key: number, p: Partial<QueueItem>) => setQueue(qs => qs.map(i => (i.key === key ? { ...i, ...p } : i)))

  const runQueue = useCallback(async (items: QueueItem[]) => {
    if (running.current) return
    running.current = true
    let changed = false
    for (const item of items) {
      if (item.status !== 'queued') continue
      const abort = new AbortController()
      patch(item.key, { status: 'uploading', progress: 0, abort })
      try {
        const r = await projectsApi.upload(pid, item.file, {
          kind, allow_duplicate: item.allowDuplicate,
          ...(kind === 'dataset' ? { category_id: target || undefined } : { resource_type: target || undefined }),
        }, { onProgress: f => patch(item.key, { progress: f }), signal: abort.signal })
        patch(item.key, { status: 'done', progress: 1, message: r.warnings.join(' ') || undefined })
        changed = true
      } catch (e) {
        const status = e instanceof ApiError ? e.status : 0
        // 4xx answers about the content (type, size, damage) cannot be fixed by retrying; network/server errors can
        const final = [413, 415, 422].includes(status)
        patch(item.key, { status: status === 409 ? 'duplicate' : status === -1 ? 'cancelled' : 'error', final, message: errorMessage(e) })
      }
    }
    running.current = false
    if (changed) { await load(); refresh() }
  }, [pid, kind, target, load, refresh])

  const addFiles = (list: FileList | File[]) => {
    const allowed = kind === 'dataset' ? opts?.dataset_extensions : opts?.resource_extensions
    const max = opts?.upload_max_bytes ?? Infinity
    const items: QueueItem[] = [...list].map(f => {
      const base: QueueItem = { key: nextKey.current++, file: f, status: 'queued', progress: 0 }
      // checked here for quick feedback (the server checks again); retrying cannot fix these, so no Retry link
      if (f.size === 0) return { ...base, status: 'error', final: true, message: 'The file is empty (0 bytes).' }
      if (f.size > max) return { ...base, status: 'error', final: true, message: `Larger than the ${fmtBytes(max)} limit.` }
      if (allowed && !allowed.includes(extOf(f.name))) return { ...base, status: 'error', final: true, message: `.${extOf(f.name) || '?'} files are not accepted here.` }
      return base
    })
    setQueue(qs => [...qs.filter(i => i.status !== 'done' && i.status !== 'cancelled'), ...items])
    runQueue(items)
  }
  const retry = (item: QueueItem, allowDuplicate = false) => {
    const again: QueueItem = { ...item, status: 'queued', progress: 0, message: undefined, allowDuplicate }
    setQueue(qs => qs.map(i => (i.key === item.key ? again : i)))
    runQueue([again])
  }
  const onDrop = (e: DragEvent) => {
    e.preventDefault(); setDragging(false)
    if (canEdit && e.dataTransfer.files.length) addFiles(e.dataTransfer.files)
  }

  // ---------------------------------------------------------------- filtering
  const formats = useMemo(() => [...new Set((files ?? []).map(f => f.format))].sort(), [files])
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return (files ?? []).filter(f =>
      (!catFilter || (kind === 'dataset' ? (catFilter === '_none' ? !f.category_id : f.category_id === catFilter) : f.resource_type === catFilter)) &&
      (!fmtFilter || f.format === fmtFilter) &&
      (!needle || [f.name, f.description, f.category ?? '', f.url ?? '', ...f.labels].some(x => x.toLowerCase().includes(needle))))
  }, [files, q, catFilter, fmtFilter, kind])

  if (files === null) return error ? <ErrorState message={error} onRetry={load} /> : <Loading label={`Loading ${label}s…`} />
  const accept = (kind === 'dataset' ? opts?.dataset_extensions : opts?.resource_extensions)?.map(e => `.${e}`).join(',')

  return (
    <div className="stack">
      {error && <ErrorState message={error} onRetry={load} title="Could not refresh" />}

      {kind === 'dataset' && (
        <div className="chips" aria-label="Dataset categories">
          <button className={`chip-btn${catFilter === '' ? ' on' : ''}`} onClick={() => setCatFilter('')}>All <span className="count">{files.length}</span></button>
          {cats.map(c => <button key={c.id} className={`chip-btn${catFilter === c.id ? ' on' : ''}`} title={c.description} onClick={() => setCatFilter(c.id)}>{c.name} <span className="count">{c.file_count}</span></button>)}
          {files.some(f => !f.category_id) && <button className={`chip-btn${catFilter === '_none' ? ' on' : ''}`} onClick={() => setCatFilter('_none')}>Uncategorised</button>}
          {canEdit && <button className="link-btn" onClick={() => setCatsOpen(true)}><Icon name="edit" size={14} /> Manage categories</button>}
        </div>
      )}

      {canEdit && (
        <div className={`dropzone${dragging ? ' over' : ''}`} onDragOver={e => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)} onDrop={onDrop}>
          <Icon name="upload" size={22} />
          <div>
            <b>Drop {label}s here</b> or{' '}
            <button className="link-btn" onClick={() => pickRef.current?.click()}>choose files</button>
            <div className="small muted">
              {kind === 'dataset' ? 'CSV, TSV, JSON, JSON Lines, Excel (.xlsx), Parquet, ZIP, TXT/LOG' : 'Documents, papers, diagrams, reports, code and data files'}
              {opts && <> · up to {fmtBytes(opts.upload_max_bytes)} each · several at once</>}
            </div>
          </div>
          <label className="row small" style={{ gap: 6 }}>
            {kind === 'dataset' ? 'Category' : 'Type'}
            <select value={target} onChange={e => setTarget(e.target.value)}>
              {kind === 'dataset' ? <><option value="">Uncategorised</option>{cats.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</>
                : <><option value="">Other</option>{(opts?.resource_types ?? []).filter(t => t !== 'other').map(t => <option key={t} value={t}>{RESOURCE_LABEL[t] ?? t}</option>)}</>}
            </select>
          </label>
          {kind === 'resource' && <button onClick={() => setLinkOpen(true)}><Icon name="link" /> Add link or code reference</button>}
          <input ref={pickRef} type="file" multiple hidden accept={accept} onChange={e => { if (e.target.files?.length) addFiles(e.target.files); e.target.value = '' }} />
        </div>
      )}

      {queue.length > 0 && (
        <div className="card upload-queue" aria-live="polite">
          <div className="row spread"><h2 style={{ margin: 0 }}>Uploads</h2>
            {!uploading && <button className="link-btn" onClick={() => setQueue([])}>Clear</button>}</div>
          {queue.map(i => (
            <div key={i.key} className={`upload-item ${i.status}`}>
              <div className="row spread" style={{ flexWrap: 'nowrap' }}>
                <span className="ellipsis"><b>{i.file.name}</b> <span className="muted small">{fmtBytes(i.file.size)}</span></span>
                <span className="small upload-status">
                  {i.status === 'queued' && 'waiting…'}
                  {i.status === 'uploading' && <>{i.progress < 1 ? `${Math.round(i.progress * 100)}%` : 'checking content…'} <button className="link-btn" onClick={() => i.abort?.abort()}>Cancel</button></>}
                  {i.status === 'done' && <><Icon name="check" /> uploaded</>}
                  {i.status === 'cancelled' && 'cancelled'}
                  {(i.status === 'error' || i.status === 'cancelled') && !i.final && <button className="link-btn" onClick={() => retry(i)}>Retry</button>}
                  {i.status === 'error' && i.final && 'not uploaded'}
                  {i.status === 'duplicate' && <><button className="link-btn" onClick={() => retry(i, true)}>Upload anyway</button> · <button className="link-btn" onClick={() => patch(i.key, { status: 'cancelled', message: 'Skipped (duplicate).' })}>Skip</button></>}
                </span>
              </div>
              {i.status === 'uploading' && <div className="bar"><span style={{ width: `${Math.round(i.progress * 100)}%` }} /></div>}
              {i.message && <div className={`small ${i.status === 'done' ? 'muted' : i.status === 'duplicate' ? 'warn-text' : 'error-text'}`}>{i.message}</div>}
            </div>
          ))}
        </div>
      )}

      <div className="toolbar" role="search">
        <label className="search"><Icon name="search" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder={`Search ${label}s, labels, descriptions…`} aria-label={`Search ${label}s`} /></label>
        {kind === 'resource' && (
          <select value={catFilter} onChange={e => setCatFilter(e.target.value)} aria-label="Filter by type">
            <option value="">All types</option>
            {(opts?.resource_types ?? []).map(t => <option key={t} value={t}>{RESOURCE_LABEL[t] ?? t}</option>)}
          </select>
        )}
        <select value={fmtFilter} onChange={e => setFmtFilter(e.target.value)} aria-label="Filter by format">
          <option value="">All formats</option>{formats.map(f => <option key={f} value={f}>{f}</option>)}
        </select>
      </div>

      {files.length === 0 ? (
        <Empty title={kind === 'dataset' ? 'No datasets yet' : 'No files or links yet'}>
          {canEdit ? (kind === 'dataset' ? 'Upload CSV, JSON, Excel, Parquet or ZIP files above. Each dataset belongs to this project only.'
            : 'Upload documentation, papers, diagrams and reports, or add links to source code.') : 'Nothing has been added yet.'}
        </Empty>
      ) : shown.length === 0 ? (
        <Empty title="Nothing matches"><button onClick={() => { setQ(''); setCatFilter(''); setFmtFilter('') }}>Clear filters</button></Empty>
      ) : (
        <div className="card" style={{ padding: 0 }}>
          <div className="table-wrap">
            <table className="file-table">
              <thead><tr>
                <th>Name</th><th>{kind === 'dataset' ? 'Category' : 'Type'}</th><th>Format</th><th className="num">Size</th>
                {kind === 'dataset' && <th className="num">Rows × columns</th>}<th>Uploaded</th><th className="actions-col"><span className="sr-only">Actions</span></th>
              </tr></thead>
              <tbody>{shown.map(f => (
                <tr key={f.id}>
                  <td className="name-cell">
                    <div className="row" style={{ gap: 6, flexWrap: 'nowrap' }}>
                      <Icon name={f.kind === 'link' ? (f.resource_type === 'source_code' ? 'code' : 'link') : f.profile.type === 'table' ? 'table' : 'file'} />
                      {f.kind === 'link' ? (/^https?:\/\//i.test(f.url ?? '') ? <a href={f.url!} target="_blank" rel="noopener noreferrer"><b>{f.name}</b></a> : <b>{f.name}</b>)
                        : <button className="link-btn strong ellipsis" onClick={() => setPreviewing(f)} disabled={!f.previewable} title={f.previewable ? 'Preview' : undefined}>{f.name}</button>}
                      {f.version > 1 && <span className="badge neutral" title="Replaced versions">v{f.version}</span>}
                    </div>
                    {f.kind === 'link' && !/^https?:\/\//i.test(f.url ?? '') && <code className="small">{f.url}</code>}
                    {f.description && <div className="small muted clamp-2">{f.description}</div>}
                    {f.labels.length > 0 && <div className="chips" style={{ marginTop: 4 }}>{f.labels.map(l => <span key={l} className="chip small">{l}</span>)}</div>}
                  </td>
                  <td className="small">{kind === 'dataset' ? (f.category ?? <span className="muted">–</span>) : RESOURCE_LABEL[f.resource_type ?? 'other']}</td>
                  <td className="small">{f.format}</td>
                  <td className="small num">{f.kind === 'link' ? '–' : fmtBytes(f.size_bytes)}</td>
                  {kind === 'dataset' && <td className="small num">{f.profile.type === 'table'
                    ? <>{f.profile.row_count == null ? '?' : `${f.profile.row_count_exact ? '' : '≈'}${f.profile.row_count.toLocaleString()}`} × {f.profile.column_count ?? '?'}</>
                    : f.profile.type === 'archive' ? `${f.profile.entries} files` : '–'}</td>}
                  <td className="small">{fmtDate(f.uploaded_at)}<div className="muted">{f.uploaded_by}</div></td>
                  <td className="actions-col">
                    <div className="row actions">
                      {f.previewable && <button className="icon-btn" title="Preview" aria-label={`Preview ${f.name}`} onClick={() => setPreviewing(f)}><Icon name="eye" /></button>}
                      {f.kind !== 'link' && <a className="icon-btn" title="Download" aria-label={`Download ${f.name}`} href={projectsApi.downloadUrl(pid, f.id)} download><Icon name="download" /></a>}
                      {canEdit && <button className="icon-btn" title="Edit details" aria-label={`Edit ${f.name}`} onClick={() => setEditingFile(f)}><Icon name="edit" /></button>}
                      {canEdit && f.kind !== 'link' && <button className="icon-btn" title="Replace with a new version" aria-label={`Replace ${f.name}`}
                        onClick={() => { replaceFor.current = f; replaceRef.current?.click() }}><Icon name="replace" /></button>}
                      {canEdit && <button className="icon-btn danger" title="Move to trash" aria-label={`Delete ${f.name}`} onClick={() => setDeleting(f)}><Icon name="trash" /></button>}
                    </div>
                  </td>
                </tr>))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <input ref={replaceRef} type="file" hidden onChange={e => {
        const nf = e.target.files?.[0]; e.target.value = ''
        if (nf && replaceFor.current) setReplacing({ file: replaceFor.current, with: nf })
      }} />

      {trash.length > 0 && (
        <div className="card">
          <button className="link-btn" onClick={() => setShowTrash(s => !s)} aria-expanded={showTrash}><Icon name="trash" /> Trash ({trash.length}) {showTrash ? '▾' : '▸'}</button>
          {showTrash && (
            <div className="table-wrap" style={{ marginTop: 8 }}><table><tbody>{trash.map(f => (
              <tr key={f.id}>
                <td><b>{f.name}</b><div className="small muted">{f.format} · {f.kind === 'link' ? 'link' : fmtBytes(f.size_bytes)} · deleted {f.deleted_at ? fmtDate(f.deleted_at) : ''}</div></td>
                <td className="row" style={{ justifyContent: 'flex-end' }}>
                  {f.kind !== 'link' && <a className="icon-btn" title="Download" aria-label={`Download ${f.name}`} href={projectsApi.downloadUrl(pid, f.id)} download><Icon name="download" /></a>}
                  {canEdit && <button onClick={async () => {
                    try { const r = await projectsApi.restoreFile(pid, f.id); toast.ok(`Restored "${r.file.name}".`); r.warnings.forEach(w => toast.info(w)); await load(); refresh() }
                    catch (e) { toast.error(errorMessage(e)) }
                  }}><Icon name="restore" /> Restore</button>}
                  {canEdit && <button className="reject" onClick={() => setPurging(f)}>Delete permanently</button>}
                </td>
              </tr>))}</tbody></table></div>
          )}
        </div>
      )}

      <PreviewModal pid={pid} file={previewing} onClose={() => setPreviewing(null)} />
      <EditFileModal pid={pid} file={editingFile} categories={cats} kind={kind} onClose={() => setEditingFile(null)}
        onSaved={async w => { setEditingFile(null); toast.ok('Saved.'); w.forEach(x => toast.info(x)); await load() }} />
      {kind === 'resource' && <LinkModal pid={pid} open={linkOpen} onClose={() => setLinkOpen(false)}
        onSaved={async () => { setLinkOpen(false); toast.ok('Link added.'); await load(); refresh() }} />}
      {kind === 'dataset' && <CategoryManager pid={pid} open={catsOpen} categories={cats} onClose={() => setCatsOpen(false)} onChanged={load} />}
      <ConfirmDialog open={!!deleting} title={`Move "${deleting?.name}" to the trash?`} confirmLabel="Move to trash"
        message="You can restore it from the trash below the table, or delete it permanently there."
        onClose={() => setDeleting(null)}
        onConfirm={async () => { await projectsApi.trashFile(pid, deleting!.id); toast.ok(`"${deleting!.name}" moved to the trash.`); await load(); refresh() }} />
      <ConfirmDialog open={!!purging} title="Delete permanently?" confirmLabel="Delete permanently"
        message={<><b>{purging?.name}</b> is removed from the server. This cannot be undone.</>} onClose={() => setPurging(null)}
        onConfirm={async () => { await projectsApi.purgeFile(pid, purging!.id); toast.ok('Deleted permanently.'); await load() }} />
      <ConfirmDialog open={!!replacing} danger={false} title={`Replace "${replacing?.file.name}"?`} confirmLabel="Replace"
        message={<>The content is replaced by <b>{replacing?.with.name}</b> ({replacing ? fmtBytes(replacing.with.size) : ''}). The current version is kept in the trash, so you can get it back.</>}
        onClose={() => setReplacing(null)}
        onConfirm={async () => {
          const r = await projectsApi.replace(pid, replacing!.file.id, replacing!.with)
          toast.ok(`Replaced; now version ${r.file.version}.`); await load(); refresh()
        }} />
    </div>
  )
}

// ------------------------------------------------------------------ preview
function PreviewModal({ pid, file, onClose }: { pid: string; file: ProjectFile | null; onClose: () => void }) {
  const [data, setData] = useState<FilePreview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sheet, setSheet] = useState<string | undefined>()
  const load = useCallback(() => {
    if (!file || file.inline_image) return
    setData(null); setError(null)
    projectsApi.preview(pid, file.id, 100, sheet).then(setData).catch(e => setError(errorMessage(e)))
  }, [pid, file, sheet])
  useEffect(() => { load() }, [load])
  useEffect(() => { setSheet(undefined) }, [file])
  const prof = file?.profile
  return (
    <Modal open={!!file} title={file?.name ?? ''} onClose={onClose} wide
      footer={file && <a className="btn" href={projectsApi.downloadUrl(pid, file.id)} download><Icon name="download" /> Download</a>}>
      {file && (
        <div className="stack" style={{ gap: 12 }}>
          <div className="small muted">
            {file.format} · {fmtBytes(file.size_bytes)} · uploaded {fmtDate(file.uploaded_at)} by {file.uploaded_by}
            {prof?.encoding && prof.encoding !== 'utf-8' && <> · encoding {prof.encoding}</>}
            {typeof prof?.inconsistent_rows === 'number' && prof.inconsistent_rows > 0 && <> · <span className="warn-text">{prof.inconsistent_rows} rows with a different number of fields</span></>}
          </div>
          {file.inline_image ? <img src={projectsApi.rawUrl(pid, file.id)} alt={file.name} className="preview-img" />
            : error ? <ErrorState message={error} onRetry={load} title="Preview failed" />
            : !data ? <Loading label="Loading preview…" />
            : data.type === 'table' ? (
              <>
                {data.sheets && data.sheets.length > 1 && (
                  <label className="row small">Sheet <select value={data.sheet} onChange={e => setSheet(e.target.value)}>{data.sheets.map(s => <option key={s}>{s}</option>)}</select></label>
                )}
                <div className="small"><b>{data.row_count == null ? 'Unknown number of' : `${data.row_count_exact ? '' : 'about '}${data.row_count.toLocaleString()}`}</b> rows · <b>{data.columns.length}</b> columns · showing the first {data.rows.length}</div>
                {data.column_info.length > 0 && (
                  <div className="chips">{data.column_info.map(c => (
                    <span key={c.name} className="chip col-chip" title={`${c.nulls_in_sample} empty values in the first ${prof?.sample_size ?? ''} rows${c.storage_type ? ` · stored as ${c.storage_type}` : ''}`}>
                      <b>{c.name || '(no name)'}</b> <span className="muted">{c.type}</span>{c.nulls_in_sample > 0 && <span className="warn-text"> · {c.nulls_in_sample} empty</span>}
                    </span>))}</div>
                )}
                {data.rows.length === 0 ? <Empty title="No data rows" /> : (
                  <div className="table-wrap preview-table"><table>
                    <thead><tr><th className="num">#</th>{data.columns.map((c, i) => <th key={i}>{c}</th>)}</tr></thead>
                    <tbody>{data.rows.map((r, i) => <tr key={i}><td className="num muted">{i + 1}</td>{r.map((v, j) => <td key={j} className={v === null ? 'null' : ''}>{v ?? 'null'}</td>)}</tr>)}</tbody>
                  </table></div>
                )}
              </>
            ) : data.type === 'text' ? (
              <><pre className="preview-text">{data.text}</pre>{data.truncated && <p className="small muted">Only the beginning is shown. Download the file for the rest.</p>}</>
            ) : data.type === 'archive' ? (
              <>
                <div className="small"><b>{data.entries}</b> files, {fmtBytes(data.uncompressed_bytes ?? 0)} uncompressed. The archive is never extracted on the server.</div>
                <div className="table-wrap preview-table"><table><thead><tr><th>Path</th><th className="num">Size</th></tr></thead>
                  <tbody>{data.listing.map(e => <tr key={e.name}><td className="mono small">{e.name}</td><td className="num small">{fmtBytes(e.size)}</td></tr>)}</tbody></table></div>
                {data.entries > data.listing.length && <p className="small muted">First {data.listing.length} entries shown.</p>}
              </>
            ) : data.type === 'none' ? <Empty title="No preview">{data.message}</Empty> : null}
        </div>
      )}
    </Modal>
  )
}

// ------------------------------------------------------------------ edit details
function EditFileModal({ pid, file, kind, categories, onClose, onSaved }: {
  pid: string; file: ProjectFile | null; kind: Kind; categories: DatasetCategory[]; onClose: () => void; onSaved: (warnings: string[]) => void
}) {
  const opts = useProjectOptions()
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  const [labels, setLabels] = useState('')
  const [cat, setCat] = useState('')
  const [rtype, setRtype] = useState('other')
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    if (!file) return
    setName(file.name); setDesc(file.description); setLabels(file.labels.join(', ')); setCat(file.category_id ?? '')
    setRtype(file.resource_type ?? 'other'); setUrl(file.url ?? ''); setErr(null)
  }, [file])
  const save = async (e?: FormEvent) => {
    e?.preventDefault()
    if (!file || busy) return
    if (!name.trim()) { setErr('Enter a name.'); return }
    setBusy(true); setErr(null)
    try {
      const body: Parameters<typeof projectsApi.updateFile>[2] = {
        name: name.trim(), description: desc, labels: labels.split(',').map(x => x.trim()).filter(Boolean),
        ...(kind === 'dataset' ? { category_id: cat || null } : { resource_type: rtype }),
        ...(file.kind === 'link' ? { url: url.trim() } : {}),
      }
      const r = await projectsApi.updateFile(pid, file.id, body)
      onSaved(r.warnings)
    } catch (e2) { setErr(errorMessage(e2)) } finally { setBusy(false) }
  }
  return (
    <Modal open={!!file} title="Edit details" onClose={onClose} busy={busy}
      footer={<><button onClick={onClose} disabled={busy}>Cancel</button><button className="primary" onClick={() => save()} disabled={busy}>{busy ? 'Saving…' : 'Save'}</button></>}>
      <form onSubmit={save} className="stack" style={{ gap: 12 }} noValidate>
        {err && <div className="form-error" role="alert">{err}</div>}
        <label className="field"><span>Name</span><input value={name} maxLength={160} onChange={e => setName(e.target.value)} autoFocus /></label>
        {file?.kind === 'link' && <label className="field"><span>Link or repository path</span><input value={url} maxLength={500} onChange={e => setUrl(e.target.value)} /></label>}
        {kind === 'dataset' ? (
          <label className="field"><span>Category</span>
            <select value={cat} onChange={e => setCat(e.target.value)}><option value="">Uncategorised</option>{categories.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        ) : (
          <label className="field"><span>Type</span>
            <select value={rtype} onChange={e => setRtype(e.target.value)}>{(opts?.resource_types ?? []).map(t => <option key={t} value={t}>{RESOURCE_LABEL[t] ?? t}</option>)}</select></label>
        )}
        <label className="field"><span>Description</span><textarea value={desc} maxLength={2000} rows={3} onChange={e => setDesc(e.target.value)} /></label>
        <label className="field"><span>Labels <span className="muted">(comma-separated)</span></span><input value={labels} onChange={e => setLabels(e.target.value)} placeholder="raw, v1, cleaned" /></label>
        <button type="submit" hidden />
      </form>
    </Modal>
  )
}

// ------------------------------------------------------------------ links / code references
function LinkModal({ pid, open, onClose, onSaved }: { pid: string; open: boolean; onClose: () => void; onSaved: () => void }) {
  const opts = useProjectOptions()
  const [title, setTitle] = useState('')
  const [url, setUrl] = useState('')
  const [rtype, setRtype] = useState('source_code')
  const [desc, setDesc] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { if (open) { setTitle(''); setUrl(''); setRtype('source_code'); setDesc(''); setErr(null) } }, [open])
  const save = async (e?: FormEvent) => {
    e?.preventDefault()
    if (busy) return
    if (!title.trim() || !url.trim()) { setErr('Enter a title and a link or path.'); return }
    setBusy(true); setErr(null)
    try { await projectsApi.addLink(pid, { title: title.trim(), url: url.trim(), resource_type: rtype, description: desc }); onSaved() }
    catch (e2) { setErr(errorMessage(e2)) } finally { setBusy(false) }
  }
  return (
    <Modal open={open} title="Add link or code reference" onClose={onClose} busy={busy}
      footer={<><button onClick={onClose} disabled={busy}>Cancel</button><button className="primary" onClick={() => save()} disabled={busy}>{busy ? 'Adding…' : 'Add'}</button></>}>
      <form onSubmit={save} className="stack" style={{ gap: 12 }} noValidate>
        {err && <div className="form-error" role="alert">{err}</div>}
        <label className="field"><span>Title</span><input value={title} maxLength={160} onChange={e => setTitle(e.target.value)} autoFocus placeholder="Detection module" /></label>
        <label className="field"><span>Link or repository path</span><input value={url} maxLength={500} onChange={e => setUrl(e.target.value)} placeholder="https://… or aiops/detection/zscore.py" />
          <span className="hint">Web links open in a new tab. Repository paths are shown as references; the server never fetches either.</span></label>
        <label className="field"><span>Type</span><select value={rtype} onChange={e => setRtype(e.target.value)}>{(opts?.resource_types ?? ['source_code']).map(t => <option key={t} value={t}>{RESOURCE_LABEL[t] ?? t}</option>)}</select></label>
        <label className="field"><span>Description</span><textarea value={desc} maxLength={2000} rows={2} onChange={e => setDesc(e.target.value)} /></label>
        <button type="submit" hidden />
      </form>
    </Modal>
  )
}

// ------------------------------------------------------------------ dataset categories
function CategoryManager({ pid, open, categories, onClose, onChanged }: {
  pid: string; open: boolean; categories: DatasetCategory[]; onClose: () => void; onChanged: () => Promise<void>
}) {
  const toast = useToast()
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState<{ id: string; name: string } | null>(null)
  const [deleting, setDeleting] = useState<DatasetCategory | null>(null)
  const add = async (e: FormEvent) => {
    e.preventDefault()
    if (busy || !name.trim()) return
    setBusy(true)
    try { await projectsApi.addCategory(pid, name.trim(), desc.trim()); setName(''); setDesc(''); toast.ok('Category added.'); await onChanged() }
    catch (e2) { toast.error(errorMessage(e2)) } finally { setBusy(false) }
  }
  const rename = async () => {
    if (!editing?.name.trim()) return
    try { await projectsApi.updateCategory(pid, editing.id, { name: editing.name.trim() }); setEditing(null); await onChanged() }
    catch (e) { toast.error(errorMessage(e)) }
  }
  return (
    <Modal open={open} title="Dataset categories" onClose={onClose}>
      <div className="stack" style={{ gap: 12 }}>
        <p className="small muted" style={{ margin: 0 }}>Categories are specific to this project. Deleting one keeps its datasets (they become uncategorised).</p>
        {categories.length === 0 ? <p className="muted">No categories yet.</p> : (
          <table><tbody>{categories.map(c => (
            <tr key={c.id}>
              <td>{editing?.id === c.id
                ? <input value={editing.name} autoFocus maxLength={80} aria-label="Category name" onChange={e => setEditing({ id: c.id, name: e.target.value })} onKeyDown={e => { if (e.key === 'Enter') rename(); if (e.key === 'Escape') setEditing(null) }} />
                : <><b>{c.name}</b>{c.description && <div className="small muted">{c.description}</div>}</>}</td>
              <td className="small num">{c.file_count} file{c.file_count === 1 ? '' : 's'}</td>
              <td className="row" style={{ justifyContent: 'flex-end' }}>
                {editing?.id === c.id ? <><button onClick={rename}>Save</button><button onClick={() => setEditing(null)}>Cancel</button></>
                  : <><button className="icon-btn" aria-label={`Rename ${c.name}`} onClick={() => setEditing({ id: c.id, name: c.name })}><Icon name="edit" /></button>
                    <button className="icon-btn danger" aria-label={`Delete ${c.name}`} onClick={() => setDeleting(c)}><Icon name="trash" /></button></>}
              </td>
            </tr>))}</tbody></table>
        )}
        <form onSubmit={add} className="stack" style={{ gap: 8 }}>
          <b className="small">Add a category</b>
          <input value={name} onChange={e => setName(e.target.value)} maxLength={80} placeholder="e.g. Combined metrics" aria-label="New category name" />
          <input value={desc} onChange={e => setDesc(e.target.value)} maxLength={1000} placeholder="Description (optional)" aria-label="New category description" />
          <div><button type="submit" className="primary" disabled={busy || !name.trim()}><Icon name="plus" /> Add category</button></div>
        </form>
      </div>
      <ConfirmDialog open={!!deleting} title={`Delete category "${deleting?.name}"?`} confirmLabel="Delete category"
        message={`Its ${deleting?.file_count ?? 0} dataset(s) are kept and become uncategorised.`} onClose={() => setDeleting(null)}
        onConfirm={async () => { await projectsApi.deleteCategory(pid, deleting!.id); toast.ok('Category deleted.'); await onChanged() }} />
    </Modal>
  )
}
