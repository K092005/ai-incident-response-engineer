import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { errorMessage } from '../api'
import { useAuth } from '../authContext'
import { ForgotPasswordDialog } from '../components/ChangePassword'
import { usePageTitle } from '../usePageTitle'

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/

type Errors = { email?: string; password?: string }

function validate(email: string, password: string): Errors {
  const e: Errors = {}
  if (!email.trim()) e.email = 'Enter your e-mail address.'
  else if (!EMAIL_RE.test(email.trim())) e.email = 'Enter an e-mail address like name@example.com.'
  if (!password) e.password = 'Enter your password.'
  return e
}

export default function Login() {
  usePageTitle('Sign in')
  const { status, login, notice } = useAuth()
  const nav = useNavigate()
  const from = (useLocation().state as { from?: string } | null)?.from
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
  const [errors, setErrors] = useState<Errors>({})
  const [submitted, setSubmitted] = useState(false)
  const [serverError, setServerError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [capsLock, setCapsLock] = useState(false)
  const [forgotOpen, setForgotOpen] = useState(false)
  const emailRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)

  if (status === 'signedIn') return <Navigate to={from && from !== '/login' ? from : '/'} replace />

  const submit = async (ev: FormEvent) => {
    ev.preventDefault()
    if (busy) return
    setSubmitted(true)
    const errs = validate(email, password)
    setErrors(errs)
    setServerError(null)
    if (errs.email) return emailRef.current?.focus()
    if (errs.password) return passwordRef.current?.focus()
    setBusy(true)
    try {
      await login(email.trim(), password)
      nav(from && from !== '/login' ? from : '/', { replace: true })
    } catch (e) {
      setServerError(errorMessage(e))
      setPassword('')
      passwordRef.current?.focus()
    } finally {
      setBusy(false)
    }
  }

  // re-validate as the user types, but only after the first submit attempt
  const revalidate = (nextEmail: string, nextPassword: string) => { if (submitted) setErrors(validate(nextEmail, nextPassword)) }
  const caps = (e: KeyboardEvent<HTMLInputElement>) => setCapsLock(e.getModifierState?.('CapsLock') ?? false)

  return (
    <div className="login-page">
      <main className="login-card" aria-labelledby="login-title">
        <div className="login-brand">
          <span className="logo-mark" aria-hidden="true">IR</span>
          <span>AI Incident Response<small>Agentic AIOps console</small></span>
        </div>
        <h1 id="login-title">Sign in</h1>
        <p className="muted login-intro">Welcome back. Sign in to monitor microservice incidents, review root-cause analyses and approve recommended actions.</p>

        {notice && !serverError && <div className="notice info" role="status">{notice}</div>}
        {serverError && <div className="form-error" role="alert">{serverError}</div>}

        <form onSubmit={submit} noValidate>
          <div className="field">
            <label htmlFor="email">E-mail address</label>
            <input id="email" ref={emailRef} type="email" inputMode="email" autoComplete="username" autoFocus
              value={email} maxLength={254} disabled={busy}
              aria-invalid={!!errors.email} aria-describedby={errors.email ? 'email-error' : undefined}
              onChange={e => { setEmail(e.target.value); revalidate(e.target.value, password) }} />
            {errors.email && <div id="email-error" className="field-error">{errors.email}</div>}
          </div>

          <div className="field">
            <div className="label-row">
              <label htmlFor="password">Password</label>
              <button type="button" className="link-btn small" onClick={() => setForgotOpen(true)}>Forgot password?</button>
            </div>
            <div className="password-wrap">
              <input id="password" ref={passwordRef} type={show ? 'text' : 'password'} autoComplete="current-password"
                value={password} maxLength={256} disabled={busy}
                aria-invalid={!!errors.password}
                aria-describedby={[errors.password && 'password-error', capsLock && 'caps-hint'].filter(Boolean).join(' ') || undefined}
                onKeyUp={caps} onKeyDown={caps}
                onChange={e => { setPassword(e.target.value); revalidate(email, e.target.value) }} />
              <button type="button" className="reveal" onClick={() => setShow(s => !s)}
                aria-pressed={show} aria-controls="password" aria-label={show ? 'Hide password' : 'Show password'}>
                {show ? 'Hide' : 'Show'}
              </button>
            </div>
            {errors.password && <div id="password-error" className="field-error">{errors.password}</div>}
            {capsLock && <div id="caps-hint" className="field-hint">Caps Lock is on.</div>}
          </div>

          <button type="submit" className="primary block" disabled={busy} aria-busy={busy}>
            {busy ? <><span className="spinner light" aria-hidden="true" /> Signing in…</> : 'Sign in'}
          </button>
        </form>

        <p className="muted small login-foot">
          Accounts are created by your administrator; there is no self-service sign-up.
          After signing in you can change your password under your name.
        </p>
        <ForgotPasswordDialog open={forgotOpen} email={email} onClose={() => setForgotOpen(false)} />
      </main>
    </div>
  )
}
