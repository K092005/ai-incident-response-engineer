import { Fragment, useMemo, type ReactNode } from 'react'
import { parseMarkdown, safeHref, slugify, type Block } from '../markdown'

const INLINE = /(`[^`]+`)|(\[([^\]]+)\]\(([^)\s]+)\))|(\*\*([^*]+)\*\*)|(__([^_]+)__)|(\*([^*\s][^*]*)\*)|(\b_([^_\s][^_]*)_\b)/

function inline(text: string, key = 'i'): ReactNode[] {
  const out: ReactNode[] = []
  let rest = text
  let n = 0
  while (rest) {
    const m = rest.match(INLINE)
    if (!m || m.index === undefined) { out.push(rest); break }
    if (m.index > 0) out.push(rest.slice(0, m.index))
    const k = `${key}-${n++}`
    if (m[1]) out.push(<code key={k}>{m[1].slice(1, -1)}</code>)
    else if (m[2]) {
      const href = safeHref(m[4])
      if (href?.startsWith('#')) {
        const id = slugify(href.slice(1))
        out.push(<a key={k} href={`#${id}`} onClick={e => { e.preventDefault(); document.getElementById(id)?.scrollIntoView({ behavior: 'smooth' }) }}>{inline(m[3], k)}</a>)
      } else if (href) out.push(<a key={k} href={href} target="_blank" rel="noopener noreferrer">{inline(m[3], k)}</a>)
      else out.push(<span key={k}>{inline(m[3], k)} <code>{m[4]}</code></span>)
    } else if (m[5] || m[7]) out.push(<strong key={k}>{inline(m[6] ?? m[8], k)}</strong>)
    else if (m[9] || m[11]) out.push(<em key={k}>{inline(m[10] ?? m[12], k)}</em>)
    rest = rest.slice(m.index + m[0].length)
  }
  return out
}

function render(blocks: Block[], key = 'b'): ReactNode[] {
  return blocks.map((b, i) => {
    const k = `${key}-${i}`
    switch (b.t) {
      case 'h': {
        const H = `h${Math.min(b.level + 1, 6)}` as 'h2'   // document h1 → page h2 (the page already has an h1)
        return <H key={k} id={b.id} className={`md-h md-h${b.level}`}>{inline(b.text, k)}</H>
      }
      case 'p': return <p key={k}>{inline(b.text, k)}</p>
      case 'code': return <pre key={k} className="md-code"><code>{b.text}</code></pre>
      case 'quote': return <blockquote key={k}>{render(b.blocks, k)}</blockquote>
      case 'hr': return <hr key={k} />
      case 'list': {
        const items = b.items.map((it, j) => <li key={j}>{it.map((x, n) => x.t === 'p' && n === 0 ? <Fragment key={n}>{inline(x.text, `${k}-${j}`)}</Fragment> : render([x], `${k}-${j}-${n}`))}</li>)
        return b.ordered ? <ol key={k} start={b.start}>{items}</ol> : <ul key={k}>{items}</ul>
      }
      case 'table': return (
        <div key={k} className="table-wrap"><table className="md-table">
          <thead><tr>{b.head.map((c, j) => <th key={j}>{inline(c, `${k}-h${j}`)}</th>)}</tr></thead>
          <tbody>{b.rows.map((r, j) => <tr key={j}>{b.head.map((_, c) => <td key={c}>{inline(r[c] ?? '', `${k}-${j}-${c}`)}</td>)}</tr>)}</tbody>
        </table></div>
      )
    }
  })
}

export function Markdown({ source }: { source: string }) {
  const blocks = useMemo(() => parseMarkdown(source), [source])
  return <div className="markdown">{blocks.length ? render(blocks) : <p className="muted">This document is empty.</p>}</div>
}
