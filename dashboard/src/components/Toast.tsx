import { useCallback, useMemo, useRef, useState, type ReactNode } from 'react'
import { ToastContext, type ToastApi, type ToastKind } from '../toastContext'
import { Icon } from './Icon'

interface Item { id: number; message: string; kind: ToastKind }

/** Short-lived notifications (bottom right). Errors stay longer; all can be dismissed. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Item[]>([])
  const next = useRef(1)
  const dismiss = useCallback((id: number) => setItems(xs => xs.filter(x => x.id !== id)), [])
  const show = useCallback((message: string, kind: ToastKind = 'ok') => {
    const id = next.current++
    setItems(xs => [...xs.slice(-3), { id, message, kind }])
    setTimeout(() => dismiss(id), kind === 'error' ? 8000 : 4000)
  }, [dismiss])
  const api = useMemo<ToastApi>(() => ({
    show, ok: m => show(m, 'ok'), error: m => show(m, 'error'), info: m => show(m, 'info'),
  }), [show])
  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="toasts" aria-live="polite" aria-relevant="additions">
        {items.map(t => (
          <div key={t.id} className={`toast ${t.kind}`} role={t.kind === 'error' ? 'alert' : 'status'}>
            <Icon name={t.kind === 'error' ? 'x' : t.kind === 'info' ? 'info' : 'check'} />
            <span>{t.message}</span>
            <button className="icon-btn" onClick={() => dismiss(t.id)} aria-label="Dismiss notification"><Icon name="x" size={14} /></button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}
