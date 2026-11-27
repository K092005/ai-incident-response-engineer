import { useEffect, useRef } from 'react'
import cytoscape from 'cytoscape'
import type { GraphData } from '../types'

function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#888'
}

/** layout 'tree': breadth-first from the user-facing entry point (readable for small applications such as Online Boutique).
 *  layout 'force': force-directed, for large graphs where one gateway calls dozens of services (Train Ticket).
 *  'auto' (default) picks tree for up to 20 shown services, force above that. */
export default function ServiceGraph({ g, layout = 'auto' }: { g: GraphData; layout?: 'auto' | 'tree' | 'force' }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!ref.current) return
    const text = cssVar('--text'), muted = cssVar('--muted'), border = cssVar('--border'), surface = cssVar('--surface')
    const relevant = new Set(g.nodes.filter(n => n.rank || n.affected || n.on_path).map(n => n.id))
    // Keep large graphs readable: show relevant services and their direct neighbours only.
    const keep = new Set(relevant)
    if (g.nodes.length > 25) {
      for (const e of g.edges) {
        if (relevant.has(e.source)) keep.add(e.target)
        if (relevant.has(e.target)) keep.add(e.source)
      }
    } else g.nodes.forEach(n => keep.add(n.id))
    const nodes = g.nodes.filter(n => keep.has(n.id))
    const roots = nodes.filter(n => n.user_facing).map(n => n.id)
    const cy = cytoscape({
      container: ref.current,
      elements: [
        ...nodes.map(n => ({ data: { id: n.id, label: n.rank ? `#${n.rank} ${n.id}` : n.id }, classes: [
          n.rank === 1 ? 'root' : n.rank && n.rank <= 3 ? 'cand' : '', n.affected ? 'affected' : '',
          n.on_path ? 'path' : '', n.datastore ? 'ds' : ''].join(' ') })),
        ...g.edges.filter(e => keep.has(e.source) && keep.has(e.target))
          .map(e => ({ data: { id: `${e.source}->${e.target}`, source: e.source, target: e.target },
            classes: [e.on_path ? 'path' : '', e.origin === 'configured' ? 'configured' : ''].join(' ') })),
      ],
      style: [
        { selector: 'node', style: { 'background-color': surface, 'border-width': 1.5, 'border-color': muted, label: 'data(label)',
          color: text, 'font-size': 10, 'text-valign': 'bottom', 'text-margin-y': 4, width: 22, height: 22,
          'text-wrap': 'wrap', 'text-max-width': '90px' } },
        { selector: 'node.ds', style: { shape: 'round-rectangle' } },
        { selector: 'node.affected', style: { 'background-color': '#f3d48a', 'border-color': '#c58a1a' } },
        { selector: 'node.cand', style: { 'background-color': '#f0a35e', 'border-color': '#c56a1a', width: 28, height: 28 } },
        { selector: 'node.root', style: { 'background-color': '#d9534f', 'border-color': '#9e2a26', width: 36, height: 36, 'font-weight': 700 } },
        { selector: 'edge', style: { width: 1.2, 'line-color': border, 'target-arrow-color': border, 'target-arrow-shape': 'triangle', 'curve-style': 'bezier', 'arrow-scale': 0.8 } },
        { selector: 'edge.configured', style: { 'line-style': 'dashed' } },
        { selector: 'edge.path', style: { width: 3, 'line-color': '#d9534f', 'target-arrow-color': '#d9534f' } },
      ],
      layout: layout === 'force' || (layout === 'auto' && nodes.length > 20)
        ? { name: 'cose', animate: false, padding: 24, nodeRepulsion: () => 9000, idealEdgeLength: () => 70, randomize: false }
        : { name: 'breadthfirst', directed: true, roots: roots.length ? roots : undefined, spacingFactor: 1.5, padding: 24 },
      wheelSensitivity: 0.2,
    })
    return () => cy.destroy()
  }, [g, layout])
  return (
    <div>
      <div ref={ref} className="graph-box" />
      <div className="legend">
        <span><i style={{ background: '#d9534f' }} />top root-cause candidate</span>
        <span><i style={{ background: '#f0a35e' }} />other candidates</span>
        <span><i style={{ background: '#f3d48a' }} />affected</span>
        <span>red edges = causal path · dashed = documented (not observed) call · arrows: caller → callee</span>
      </div>
    </div>
  )
}
