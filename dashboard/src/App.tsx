import { useEffect, useState } from 'react'
import { NavLink, Route, Routes } from 'react-router-dom'
import { api } from './api'
import { RequireAuth } from './auth'
import { useAuth } from './authContext'
import { ChangePasswordDialog } from './components/ChangePassword'
import { NotFound } from './components/States'
import type { Health } from './types'
import Incidents from './pages/Incidents'
import IncidentDetail from './pages/IncidentDetail'
import Evaluation from './pages/Evaluation'
import Login from './pages/Login'
import { LiveHome, LiveSessionView } from './pages/Live'
import ProjectsList from './pages/projects/ProjectsList'
import ProjectWorkspace from './pages/projects/ProjectWorkspace'

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="*" element={<RequireAuth><Shell /></RequireAuth>} />
    </Routes>
  )
}

function Shell() {
  const { user, logout } = useAuth()
  const [health, setHealth] = useState<Health | null>(null)
  const [healthErr, setHealthErr] = useState(false)
  const [signingOut, setSigningOut] = useState(false)
  const [pwOpen, setPwOpen] = useState(false)

  // poll: every 10 s while the models are loading ("warming" → "ready"), then every 30 s so an outage shows up
  useEffect(() => {
    let stop = false
    let t: ReturnType<typeof setTimeout>
    const load = () => api.health()
      .then(h => { if (stop) return; setHealth(h); setHealthErr(false); t = setTimeout(load, ['ready', 'failed'].includes(h.models?.status ?? '') ? 30000 : 10000) })
      .catch(() => { if (stop) return; setHealth(null); setHealthErr(true); t = setTimeout(load, 15000) })
    load()
    return () => { stop = true; clearTimeout(t) }
  }, [])

  const signOut = async () => { setSigningOut(true); await logout() }

  return (
    <div className="app">
      <a className="skip-link" href="#main">Skip to content</a>
      <nav className="nav" aria-label="Main">
        <div className="brand"><span className="logo-mark" aria-hidden="true">IR</span><span>AI Incident Response<small>Agentic AIOps console</small></span></div>
        <div className="nav-links">
          <NavLink to="/live">Live monitoring</NavLink>
          <NavLink to="/" end>Incidents</NavLink>
          <NavLink to="/evaluation">Evaluation</NavLink>
          <NavLink to="/projects">Projects</NavLink>
        </div>
        <div className="status" aria-label="System status">
          {health ? (
            <>
              <div>API <span className={`badge ${health.status === 'ok' ? 'ok' : 'warning'}`}>{health.status === 'ok' ? 'online' : 'degraded'}</span></div>
              <div>Database: {health.database}</div>
              <div>Explanations: {health.llm.enabled ? health.llm.model : 'template mode'}</div>
              <div>Models: {health.models?.status ?? '–'}</div>
              {health.analysis && !health.analysis.available && <div className="warn-text" title={health.analysis.error ?? ''}>Analysis libraries unavailable</div>}
              <div>{health.cases_in_store} replayable cases</div>
            </>
          ) : healthErr ? <div>API <span className="badge critical">offline</span></div> : <div className="muted">Checking status…</div>}
        </div>
        {user && (
          <div className="user-box">
            <div className="user-name" title={user.email}>{user.display_name}</div>
            <div className="small muted user-email">{user.email}</div>
            <div className="row" style={{ gap: 6, marginTop: 6 }}>
              <span className={`badge ${user.role === 'engineer' ? 'accent' : 'neutral'}`}>{user.role}</span>
              <button className="small-btn" onClick={signOut} disabled={signingOut}>{signingOut ? 'Signing out…' : 'Sign out'}</button>
            </div>
            <button className="link-btn small change-pw" onClick={() => setPwOpen(true)}>Change password</button>
            <ChangePasswordDialog open={pwOpen} email={user.email} onClose={() => setPwOpen(false)} />
          </div>
        )}
      </nav>
      <main className="main" id="main" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<Incidents />} />
          <Route path="/incidents/:id" element={<IncidentDetail />} />
          <Route path="/evaluation" element={<Evaluation />} />
          <Route path="/live" element={<LiveHome />} />
          <Route path="/live/:id" element={<LiveSessionView />} />
          <Route path="/projects" element={<ProjectsList />} />
          <Route path="/projects/:id" element={<ProjectWorkspace />} />
          <Route path="/projects/:id/:tab" element={<ProjectWorkspace />} />
          <Route path="/projects/:pid/incidents/:iid" element={<IncidentDetail />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </div>
  )
}
