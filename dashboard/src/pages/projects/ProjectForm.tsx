import { useEffect, useId, useState, type FormEvent, type KeyboardEvent } from 'react'
import { errorMessage, projectsApi } from '../../api'
import { Modal } from '../../components/Modal'
import type { Project, ProjectInput, ProjectStatus } from '../../types'
import { STATUS_LABEL, useProjectOptions } from './useProjectOptions'

type Errors = Partial<Record<'name' | 'description' | 'category' | 'start_date' | 'end_date' | 'image', string>>
const today = () => new Date().toISOString().slice(0, 10)
const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp']

function validate(v: ProjectInput, image: File | null, imageMax: number): Errors {
  const e: Errors = {}
  if (!v.name?.trim()) e.name = 'Enter a project name.'
  else if (v.name.trim().length > 120) e.name = 'At most 120 characters.'
  if (!v.description?.trim()) e.description = 'Describe the project in a sentence or two.'
  else if (v.description.length > 2000) e.description = 'At most 2000 characters.'
  if (!v.category?.trim()) e.category = 'Choose or type a category.'
  else if (v.category.trim().length > 60) e.category = 'At most 60 characters.'
  if (!v.start_date) e.start_date = 'Choose the start date.'
  if (v.end_date && v.start_date && v.end_date < v.start_date) e.end_date = 'The end date is before the start date.'
  if (image && !IMAGE_TYPES.includes(image.type)) e.image = 'Use a PNG, JPEG, GIF or WebP image.'
  else if (image && image.size > imageMax) e.image = `The image is larger than ${Math.round(imageMax / 1048576)} MB.`
  return e
}

/** Create or edit a project. On create the technologies are entered as tags; afterwards they are managed in the Technology tab. */
export function ProjectForm({ open, project, categories, onClose, onSaved }: {
  open: boolean; project?: Project | null; categories: string[]; onClose: () => void; onSaved: (p: Project, warning?: string) => void
}) {
  const opts = useProjectOptions()
  const editing = !!project
  const [v, setV] = useState<ProjectInput>({})
  const [techs, setTechs] = useState<string[]>([])
  const [techText, setTechText] = useState('')
  const [image, setImage] = useState<File | null>(null)
  const [removeImage, setRemoveImage] = useState(false)
  const [preview, setPreview] = useState<string | null>(null)
  const [errors, setErrors] = useState<Errors>({})
  const [submitted, setSubmitted] = useState(false)
  const [busy, setBusy] = useState(false)
  const [serverError, setServerError] = useState<string | null>(null)
  const listId = useId()
  const imageMax = opts?.image_max_bytes ?? 2 * 1048576

  useEffect(() => {
    if (!open) return
    setV(project ? {
      name: project.name, description: project.description, objective: project.objective ?? '', scope: project.scope ?? '',
      notes: project.notes ?? '', category: project.category, status: project.status, start_date: project.start_date,
      end_date: project.end_date ?? '',
    } : { status: 'planning', start_date: today(), end_date: '' })
    setTechs([]); setTechText(''); setImage(null); setRemoveImage(false); setErrors({}); setSubmitted(false); setServerError(null)
  }, [open, project])

  useEffect(() => {
    if (!image) { setPreview(null); return }
    const url = URL.createObjectURL(image)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [image])

  const set = (k: keyof ProjectInput, value: string) => {
    const next = { ...v, [k]: value }
    setV(next)
    if (submitted) setErrors(validate(next, image, imageMax))
  }
  const addTech = () => {
    const parts = techText.split(',').map(t => t.trim()).filter(Boolean)
    if (parts.length) setTechs(ts => [...ts, ...parts.filter(p => !ts.some(t => t.toLowerCase() === p.toLowerCase()))].slice(0, 50))
    setTechText('')
  }
  const techKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); addTech() }
    if (e.key === 'Backspace' && !techText && techs.length) setTechs(ts => ts.slice(0, -1))
  }

  const submit = async (ev?: FormEvent) => {
    ev?.preventDefault()
    if (busy) return
    setSubmitted(true)
    const errs = validate(v, image, imageMax)
    setErrors(errs)
    if (Object.keys(errs).length) {
      document.getElementById(`pf-${Object.keys(errs)[0]}`)?.focus()
      return
    }
    setBusy(true); setServerError(null)
    const body: ProjectInput = { ...v, name: v.name?.trim(), category: v.category?.trim(), end_date: v.end_date || null }
    try {
      let saved = editing ? await projectsApi.update(project!.id, body) : await projectsApi.create({ ...body, technologies: [...techs, ...techText.split(',').map(t => t.trim()).filter(Boolean)] })
      let warning: string | undefined
      try {                                   // the project exists now; an image problem must not lose it
        if (image) { await projectsApi.putImage(saved.id, image); saved = { ...saved, has_image: true, updated_at: Date.now() / 1000 } }
        else if (removeImage && saved.has_image) { await projectsApi.deleteImage(saved.id); saved = { ...saved, has_image: false } }
      } catch (e) { warning = `The project was saved, but the image was not: ${errorMessage(e)}` }
      onSaved(saved, warning)
    } catch (e) {
      setServerError(errorMessage(e))
    } finally { setBusy(false) }
  }

  const field = (k: keyof Errors) => ({ id: `pf-${k}`, 'aria-invalid': !!errors[k], 'aria-describedby': errors[k] ? `pf-${k}-err` : undefined })
  const err = (k: keyof Errors) => errors[k] && <div id={`pf-${k}-err`} className="field-error">{errors[k]}</div>

  return (
    <Modal open={open} title={editing ? `Edit ${project?.name}` : 'New project'} onClose={onClose} busy={busy} wide
      footer={<>
        <button onClick={onClose} disabled={busy}>Cancel</button>
        <button className="primary" onClick={() => submit()} disabled={busy} aria-busy={busy}>
          {busy ? <><span className="spinner light" aria-hidden="true" /> Saving…</> : editing ? 'Save changes' : 'Create project'}
        </button>
      </>}>
      <form onSubmit={submit} noValidate className="form-grid">
        {serverError && <div className="form-error span-2" role="alert">{serverError}</div>}
        <div className="field span-2">
          <label htmlFor="pf-name">Project name <span className="req">*</span></label>
          <input {...field('name')} value={v.name ?? ''} maxLength={120} autoFocus onChange={e => set('name', e.target.value)} />
          {err('name')}
        </div>
        <div className="field span-2">
          <label htmlFor="pf-description">Short description <span className="req">*</span></label>
          <textarea {...field('description')} value={v.description ?? ''} maxLength={2000} rows={2} onChange={e => set('description', e.target.value)} />
          {err('description')}
        </div>
        <div className="field">
          <label htmlFor="pf-category">Category <span className="req">*</span></label>
          <input {...field('category')} list={listId} value={v.category ?? ''} maxLength={60} placeholder="e.g. AIOps / Machine learning"
            onChange={e => set('category', e.target.value)} />
          <datalist id={listId}>{categories.map(c => <option key={c} value={c} />)}</datalist>
          {err('category')}
        </div>
        <div className="field">
          <label htmlFor="pf-status">Status</label>
          <select id="pf-status" value={v.status ?? 'planning'} onChange={e => set('status', e.target.value as ProjectStatus)}>
            {(opts?.statuses ?? ['planning', 'active', 'on_hold', 'completed']).map(s => <option key={s} value={s}>{STATUS_LABEL[s] ?? s}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="pf-start_date">Start date <span className="req">*</span></label>
          <input type="date" {...field('start_date')} value={v.start_date ?? ''} onChange={e => set('start_date', e.target.value)} />
          {err('start_date')}
        </div>
        <div className="field">
          <label htmlFor="pf-end_date">End date <span className="muted">(optional)</span></label>
          <input type="date" {...field('end_date')} value={v.end_date ?? ''} min={v.start_date} onChange={e => set('end_date', e.target.value)} />
          {err('end_date')}
        </div>
        <div className="field span-2">
          <label htmlFor="pf-objective">Objective</label>
          <textarea id="pf-objective" value={v.objective ?? ''} maxLength={5000} rows={2} onChange={e => set('objective', e.target.value)}
            placeholder="What should the project achieve?" />
        </div>
        <div className="field span-2">
          <label htmlFor="pf-scope">Scope</label>
          <textarea id="pf-scope" value={v.scope ?? ''} maxLength={5000} rows={2} onChange={e => set('scope', e.target.value)}
            placeholder="What is in and out of scope?" />
        </div>
        {!editing && (
          <div className="field span-2">
            <label htmlFor="pf-tech">Technologies and tools</label>
            <div className="tag-input">
              {techs.map(t => <span key={t} className="chip">{t}<button type="button" className="chip-x" aria-label={`Remove ${t}`} onClick={() => setTechs(ts => ts.filter(x => x !== t))}>×</button></span>)}
              <input id="pf-tech" value={techText} onChange={e => setTechText(e.target.value)} onKeyDown={techKey} onBlur={addTech}
                placeholder={techs.length ? '' : 'Type and press Enter, e.g. Python, FastAPI'} />
            </div>
            <div className="hint">You can add versions and details later in the Technology section.</div>
          </div>
        )}
        <div className="field span-2">
          <label htmlFor="pf-image">Project image <span className="muted">(optional; PNG, JPEG, GIF or WebP, up to {Math.round(imageMax / 1048576)} MB)</span></label>
          <div className="row">
            {(preview || (editing && project?.has_image && !removeImage)) && (
              <img className="avatar lg" alt="" src={preview ?? projectsApi.imageUrl(project!.id, project!.updated_at)} />
            )}
            <input {...field('image')} type="file" accept={IMAGE_TYPES.join(',')} onChange={e => { setImage(e.target.files?.[0] ?? null); setRemoveImage(false) }} />
            {editing && project?.has_image && !image && !removeImage && <button type="button" onClick={() => setRemoveImage(true)}>Remove image</button>}
          </div>
          {err('image')}
        </div>
        <div className="field span-2">
          <label htmlFor="pf-notes">Additional notes</label>
          <textarea id="pf-notes" value={v.notes ?? ''} maxLength={5000} rows={3} onChange={e => set('notes', e.target.value)} />
        </div>
        <button type="submit" hidden />
      </form>
    </Modal>
  )
}
