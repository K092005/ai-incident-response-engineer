import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, errorMessage } from '../api'
import { useToast } from '../toastContext'
import { Modal } from './Modal'

const MIN_PASSWORD_LENGTH = 10   // same rule as PASSWORD_MIN_LENGTH in aiops/config.py

type Errors = { current?: string; next?: string; confirm?: string }

function validate(current: string, next: string, confirm: string, email: string): Errors {
  const e: Errors = {}
  if (!current) e.current = 'Enter your current password.'
  if (!next) e.next = 'Enter a new password.'
  else if (next.length < MIN_PASSWORD_LENGTH) e.next = `Use at least ${MIN_PASSWORD_LENGTH} characters.`
  else if (!next.trim()) e.next = 'The password must not be only spaces.'
  else if (next === current) e.next = 'Choose a password different from the current one.'
  else if (next.trim().toLowerCase() === email.trim().toLowerCase()) e.next = 'Do not use your e-mail address as the password.'
  if (next && confirm !== next) e.confirm = 'The two new passwords do not match.'
  return e
}

/** Dialog for a signed-in user to change their own password (any role). */
export function ChangePasswordDialog({ open, email, onClose }: { open: boolean; email: string; onClose: () => void }) {
  const toast = useToast()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [show, setShow] = useState(false)
  const [errors, setErrors] = useState<Errors>({})
  const [submitted, setSubmitted] = useState(false)
  const [serverError, setServerError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const currentRef = useRef<HTMLInputElement>(null)
  const nextRef = useRef<HTMLInputElement>(null)
  const confirmRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (open) { setCurrent(''); setNext(''); setConfirm(''); setShow(false); setErrors({}); setSubmitted(false); setServerError(null) }
  }, [open])

  const revalidate = (c: string, n: string, k: string) => { if (submitted) setErrors(validate(c, n, k, email)) }

  const submit = async (ev?: FormEvent) => {
    ev?.preventDefault()
    if (busy) return
    setSubmitted(true)
    const errs = validate(current, next, confirm, email)
    setErrors(errs)
    setServerError(null)
    if (errs.current) return currentRef.current?.focus()
    if (errs.next) return nextRef.current?.focus()
    if (errs.confirm) return confirmRef.current?.focus()
    setBusy(true)
    try {
      await api.changePassword(current, next)
      toast.ok('Password changed. You stay signed in here; other devices were signed out.')
      onClose()
    } catch (e) {
      setServerError(errorMessage(e))
      setCurrent('')
      currentRef.current?.focus()
    } finally {
      setBusy(false)
    }
  }

  const type = show ? 'text' : 'password'
  return (
    <Modal open={open} title="Change password" onClose={onClose} busy={busy}
      footer={<>
        <button type="button" onClick={onClose} disabled={busy}>Cancel</button>
        <button type="submit" form="change-password-form" className="primary" disabled={busy} aria-busy={busy}>
          {busy ? <><span className="spinner light" aria-hidden="true" /> Saving…</> : 'Change password'}
        </button>
      </>}>
      <form id="change-password-form" onSubmit={submit} noValidate className="stack" style={{ gap: 12 }}>
        <p className="muted small" style={{ margin: 0 }}>
          Signed in as <b>{email}</b>. After the change you stay signed in here, and every other device is signed out.
        </p>
        {serverError && <div className="form-error" role="alert">{serverError}</div>}
        {/* hidden username field so password managers save the new password for the right account */}
        <input type="email" autoComplete="username" value={email} readOnly hidden />
        <div className="field">
          <label htmlFor="cp-current">Current password</label>
          <input id="cp-current" ref={currentRef} type={type} autoComplete="current-password" autoFocus maxLength={256}
            value={current} disabled={busy} aria-invalid={!!errors.current} aria-describedby={errors.current ? 'cp-current-err' : undefined}
            onChange={e => { setCurrent(e.target.value); revalidate(e.target.value, next, confirm) }} />
          {errors.current && <div id="cp-current-err" className="field-error">{errors.current}</div>}
        </div>
        <div className="field">
          <label htmlFor="cp-new">New password</label>
          <input id="cp-new" ref={nextRef} type={type} autoComplete="new-password" maxLength={256}
            value={next} disabled={busy} aria-invalid={!!errors.next} aria-describedby={errors.next ? 'cp-new-err' : 'cp-new-hint'}
            onChange={e => { setNext(e.target.value); revalidate(current, e.target.value, confirm) }} />
          {errors.next
            ? <div id="cp-new-err" className="field-error">{errors.next}</div>
            : <div id="cp-new-hint" className="muted small">At least {MIN_PASSWORD_LENGTH} characters, not your e-mail address.</div>}
        </div>
        <div className="field">
          <label htmlFor="cp-confirm">Repeat the new password</label>
          <input id="cp-confirm" ref={confirmRef} type={type} autoComplete="new-password" maxLength={256}
            value={confirm} disabled={busy} aria-invalid={!!errors.confirm} aria-describedby={errors.confirm ? 'cp-confirm-err' : undefined}
            onChange={e => { setConfirm(e.target.value); revalidate(current, next, e.target.value) }} />
          {errors.confirm && <div id="cp-confirm-err" className="field-error">{errors.confirm}</div>}
        </div>
        <label className="row small" style={{ gap: 6, cursor: 'pointer' }}>
          <input type="checkbox" checked={show} onChange={e => setShow(e.target.checked)} disabled={busy} /> Show passwords
        </label>
      </form>
    </Modal>
  )
}

/** Explains how a forgotten password is reset. There is no e-mail reset on purpose:
 *  without an e-mail server, a self-service reset would let anyone take over any account. */
export function ForgotPasswordDialog({ open, email, onClose }: { open: boolean; email: string; onClose: () => void }) {
  const shownEmail = /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim()) ? email.trim().toLowerCase() : 'your.name@example.com'
  return (
    <Modal open={open} title="Forgot your password?" onClose={onClose}
      footer={<button className="primary" onClick={onClose}>Back to sign in</button>}>
      <div className="stack" style={{ gap: 12 }}>
        <p style={{ margin: 0 }}>
          This system does not send reset e-mails. Ask your <b>administrator</b> to set a new password for you.
          Once you are signed in again, you can change it yourself with <b>Change password</b> under your name.
        </p>
        <div>
          <div className="small muted" style={{ marginBottom: 4 }}>For the administrator, on the server:</div>
          <pre className="cmd-block">python -m aiops.auth set-password --email {shownEmail}</pre>
          <div className="small muted">It asks for the new password twice and signs the account out on every device.</div>
        </div>
      </div>
    </Modal>
  )
}
