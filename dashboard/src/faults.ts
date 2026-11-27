import type { IncidentSummary } from './types'

export const FAULT_LABEL: Record<string, string> = {
  CPU_SATURATION: 'CPU saturation', MEMORY_LEAK: 'Memory leak', DISK_IO_STRESS: 'Disk I/O stress',
  NETWORK_DELAY: 'Network delay', PACKET_LOSS: 'Packet loss', SOCKET_EXHAUSTION: 'Socket exhaustion',
}

export const faultLabel = (f: string | null | undefined) => (f ? FAULT_LABEL[f] ?? f.replace(/_/g, ' ').toLowerCase() : null)

/** One-line description of what went wrong, e.g. "CPU saturation in checkoutservice". */
export function problemText(i: Pick<IncidentSummary, 'top_candidate' | 'predicted_fault_type' | 'affected_services'>): string {
  const fault = faultLabel(i.predicted_fault_type)
  if (i.top_candidate) return fault ? `${fault} in ${i.top_candidate.service}` : `Fault in ${i.top_candidate.service} (type unknown)`
  const where = i.affected_services.slice(0, 2).join(', ')
  return `Low-severity anomalies${where ? ` in ${where}` : ''} (not investigated)`
}
