import { createContext, useContext } from 'react'
import type { User } from './types'

export interface AuthState {
  /** 'unavailable' = the session could not be checked (server unreachable); not the same as signed out. */
  status: 'loading' | 'signedOut' | 'signedIn' | 'unavailable'
  user: User | null
  /** Message for the sign-in page, e.g. "Your session has expired". */
  notice: string | null
  login: (email: string, password: string) => Promise<void>
  logout: () => Promise<void>
  /** Re-runs the session check (used by the "server unavailable" screen). */
  recheck: () => void
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}

/** True when the signed-in user may change state (replay, live sessions, approvals). */
export const useCanAct = () => useAuth().user?.role === 'engineer'
