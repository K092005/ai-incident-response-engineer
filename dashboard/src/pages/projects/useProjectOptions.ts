import { useEffect, useState } from 'react'
import { projectsApi } from '../../api'
import type { ProjectOptions } from '../../types'

let cached: Promise<ProjectOptions> | null = null

/** Allowed values (statuses, roles, file types, limits) from the API, fetched once per page load. */
export function useProjectOptions(): ProjectOptions | null {
  const [opts, setOpts] = useState<ProjectOptions | null>(null)
  useEffect(() => {
    cached ??= projectsApi.options().catch(e => { cached = null; throw e })
    cached.then(setOpts).catch(() => setOpts(null))
  }, [])
  return opts
}

export const STATUS_LABEL: Record<string, string> = { planning: 'Planning', active: 'Active', on_hold: 'On hold', completed: 'Completed' }
export const RESOURCE_LABEL: Record<string, string> = {
  source_code: 'Source code', dataset: 'Dataset', documentation: 'Documentation', research_paper: 'Research paper',
  diagram: 'Architecture diagram', report: 'Report', presentation: 'Presentation', other: 'Other',
}
export const PROCESSING_LABEL: Record<string, string> = {
  not_prepared: 'Not prepared', prepared: 'Prepared', partially_analysed: 'Partially analysed', analysed: 'Analysed',
}
