import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Icon } from './Icon'

/** Accessible dialog on the native <dialog> element (focus trap, Esc to close, backdrop). */
export function Modal({ open, title, onClose, children, footer, wide = false, busy = false }: {
  open: boolean; title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean; busy?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  return (
    <dialog ref={ref} className={`modal${wide ? ' wide' : ''}`} aria-labelledby={titleId}
      onCancel={e => { e.preventDefault(); if (!busy) onClose() }}
      onClick={e => { if (e.target === ref.current && !busy) onClose() }}>
      {open && (
        <div className="modal-inner">
          <div className="modal-head">
            <h2 id={titleId}>{title}</h2>
            <button className="icon-btn" onClick={onClose} disabled={busy} aria-label="Close"><Icon name="x" /></button>
          </div>
          <div className="modal-body">{children}</div>
          {footer && <div className="modal-foot">{footer}</div>}
        </div>
      )}
    </dialog>
  )
}

/** Confirmation for destructive actions. With `typeToConfirm`, the user must type that text first. */
export function ConfirmDialog({ open, title, message, confirmLabel = 'Delete', danger = true, typeToConfirm, onConfirm, onClose }: {
  open: boolean; title: string; message: ReactNode; confirmLabel?: string; danger?: boolean; typeToConfirm?: string
  onConfirm: () => Promise<void> | void; onClose: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [typed, setTyped] = useState('')
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { if (open) { setTyped(''); setErr(null) } }, [open])
  const ok = !typeToConfirm || typed.trim().toLowerCase() === typeToConfirm.trim().toLowerCase()
  const run = async () => {
    if (busy || !ok) return
    setBusy(true); setErr(null)
    try { await onConfirm(); onClose() } catch (e) { setErr(e instanceof Error ? e.message : String(e)) } finally { setBusy(false) }
  }
  return (
    <Modal open={open} title={title} onClose={onClose} busy={busy}
      footer={<>
        <button onClick={onClose} disabled={busy}>Cancel</button>
        <button className={danger ? 'danger' : 'primary'} onClick={run} disabled={busy || !ok} aria-busy={busy}>
          {busy ? <><span className="spinner light" aria-hidden="true" /> Working…</> : confirmLabel}
        </button>
      </>}>
      <div className="stack" style={{ gap: 10 }}>
        <div>{message}</div>
        {typeToConfirm && (
          <label className="field">
            <span>Type <b>{typeToConfirm}</b> to confirm</span>
            <input value={typed} onChange={e => setTyped(e.target.value)} autoFocus onKeyDown={e => { if (e.key === 'Enter') run() }} />
          </label>
        )}
        {err && <p className="error" role="alert">{err}</p>}
      </div>
    </Modal>
  )
}
