import { useState } from 'react'
import { IncidentList } from '../components/IncidentList'
import { ReplayCase } from '../components/ReplayCase'
import { usePageTitle } from '../usePageTitle'

/** Global incidents: every project the user can see, each row labelled with its project and variant. */
export default function Incidents() {
  usePageTitle('Incidents')
  const [refresh, setRefresh] = useState(0)
  return (
    <div className="stack">
      <div>
        <h1>Incidents</h1>
        <p className="muted small" style={{ margin: '4px 0 0' }}>
          All projects you can see. Each incident shows the project and dataset variant it came from; open a project to see only its incidents.
        </p>
      </div>
      <IncidentList refreshKey={refresh} emptyHint="Replay a recorded case below, or analyse cases inside a dataset project." />
      <details className="card">
        <summary>Replay a case in the original AI Incident Response project</summary>
        <ReplayCase onDone={() => setRefresh(x => x + 1)} />
      </details>
    </div>
  )
}
