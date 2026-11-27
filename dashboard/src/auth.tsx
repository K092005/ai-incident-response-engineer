import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { ApiError, api, errorMessage, setCsrfToken, setUnauthorizedHandler } from './api'
import { AuthContext, useAuth, type AuthState } from './authContext'
import { ErrorState, Loading } from './components/States'
import type { User } from './types'

type Core = Pick<AuthState, 'status' | 'user' | 'notice'>

export function AuthProvider({ children }: { children: ReactNode }) {
  const [core, setCore] = useState<Core>({ status: 'loading', user: null, notice: null })

  const recheck = useCallback(() => {
    setCore(c => ({ ...c, status: 'loading' }))
    api.me()
      .then(s => { setCsrfToken(s.csrf_token); setCore({ status: 'signedIn', user: s.user, notice: null }) })
      .catch(e => setCore(e instanceof ApiError && e.status === 401
        ? { status: 'signedOut', user: null, notice: null }
        // server down or broken: keep the user where they are and offer a retry instead of a misleading sign-in page
        : { status: 'unavailable', user: null, notice: errorMessage(e) }))
  }, [])

  useEffect(() => {
    // any 401 from the API (expired or revoked session) sends the user back to sign-in
    setUnauthorizedHandler(message => {
      setCsrfToken(null)
      setCore(c => (c.status === 'signedIn' ? { status: 'signedOut', user: null, notice: message } : c))
    })
    recheck()
    return () => setUnauthorizedHandler(null)
  }, [recheck])

  const login = useCallback(async (email: string, password: string) => {
    const s = await api.login(email, password)
    setCsrfToken(s.csrf_token)
    setCore({ status: 'signedIn', user: s.user as User, notice: null })
  }, [])

  const logout = useCallback(async () => {
    try { await api.logout() } catch { /* the cookie is cleared server-side or already invalid */ }
    setCsrfToken(null)
    setCore({ status: 'signedOut', user: null, notice: 'You have been signed out.' })
  }, [])

  const value = useMemo(() => ({ ...core, login, logout, recheck }), [core, login, logout, recheck])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

/** Renders children only for a signed-in user; otherwise goes to /login and remembers where to return. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { status, notice, recheck } = useAuth()
  const loc = useLocation()
  if (status === 'loading') return <div className="center-page"><Loading label="Checking your session…" /></div>
  if (status === 'unavailable') {
    return (
      <div className="center-page"><div style={{ maxWidth: 440, padding: 16 }}>
        <ErrorState title="Cannot reach the server" message={`${notice ?? ''} Your sign-in was not checked, so nothing has been lost.`} onRetry={recheck} />
      </div></div>
    )
  }
  if (status === 'signedOut') return <Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />
  return <>{children}</>
}
