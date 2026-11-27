import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { usePageTitle } from '../usePageTitle'

/** Shared loading / error / empty / not-found states, so every page behaves the same. */

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="state" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" /> <span className="muted">{label}</span>
    </div>
  )
}

export function ErrorState({ message, onRetry, title = 'Something went wrong' }: { message: string; onRetry?: () => void; title?: string }) {
  return (
    <div className="state-card error-card" role="alert">
      <b>{title}</b>
      <p>{message}</p>
      {onRetry && <button onClick={onRetry}>Try again</button>}
    </div>
  )
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state-card empty-card">
      <b>{title}</b>
      {children && <div className="muted">{children}</div>}
    </div>
  )
}

export function NotFound({ what = 'page', back = '/', backLabel = 'Go to incidents' }: { what?: string; back?: string; backLabel?: string }) {
  usePageTitle('Not found')
  return (
    <div className="state-card empty-card">
      <b>This {what} does not exist</b>
      <p className="muted">It may have been removed, or the link is wrong.</p>
      <Link to={back}>{backLabel}</Link>
    </div>
  )
}

/** Inline notice for a completed action (announced to screen readers). */
export function Notice({ kind = 'ok', children }: { kind?: 'ok' | 'info'; children: ReactNode }) {
  return <div className={`notice ${kind}`} role="status">{children}</div>
}

