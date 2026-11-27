/**
 * Minimal Markdown parser for project documentation (headings, paragraphs, lists,
 * fenced code, tables, block quotes, rules, inline code/bold/italic/links).
 * It produces a block tree that components/Markdown.tsx renders as React
 * elements, so raw HTML in a document is shown as text and never executed.
 */
export type Block =
  | { t: 'h'; level: number; text: string; id: string }
  | { t: 'p'; text: string }
  | { t: 'code'; lang: string; text: string }
  | { t: 'quote'; blocks: Block[] }
  | { t: 'hr' }
  | { t: 'list'; ordered: boolean; start: number; items: Block[][] }
  | { t: 'table'; head: string[]; rows: string[][] }

export const slugify = (s: string) =>
  s.toLowerCase().replace(/[`*_[\]()]/g, '').replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-+|-+$/g, '') || 'section'

const LIST = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/
const isTableSep = (l: string) => /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(l)
const cells = (l: string) => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim())

export function parseMarkdown(src: string): Block[] {
  const lines = src.replace(/\r\n?/g, '\n').split('\n')
  const used = new Map<string, number>()
  const uniqueId = (text: string) => {
    const base = slugify(text)
    const n = used.get(base) ?? 0
    used.set(base, n + 1)
    return n ? `${base}-${n}` : base
  }
  return parseLines(lines, uniqueId)
}

function parseLines(lines: string[], uniqueId: (t: string) => string): Block[] {
  const out: Block[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) { i++; continue }
    const fence = line.match(/^\s*(```|~~~)\s*([\w+-]*)/)
    if (fence) {
      const body: string[] = []
      i++
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++])
      i++
      out.push({ t: 'code', lang: fence[2], text: body.join('\n') })
      continue
    }
    const h = line.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/)
    if (h) { out.push({ t: 'h', level: h[1].length, text: h[2], id: uniqueId(h[2]) }); i++; continue }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { out.push({ t: 'hr' }); i++; continue }
    if (/^\s*>/.test(line)) {
      const body: string[] = []
      while (i < lines.length && /^\s*>/.test(lines[i])) body.push(lines[i++].replace(/^\s*>\s?/, ''))
      out.push({ t: 'quote', blocks: parseLines(body, uniqueId) })
      continue
    }
    if (line.includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const head = cells(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(cells(lines[i++]))
      out.push({ t: 'table', head, rows })
      continue
    }
    if (LIST.test(line)) {
      const [block, next] = parseList(lines, i, uniqueId)
      out.push(block)
      i = next
      continue
    }
    const para: string[] = []
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|\s*```|\s*~~~|\s*>)/.test(lines[i]) && !LIST.test(lines[i]) &&
      !(lines[i].includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1]))) para.push(lines[i++].trim())
    out.push({ t: 'p', text: para.join(' ') })
  }
  return out
}

function parseList(lines: string[], start: number, uniqueId: (t: string) => string): [Block, number] {
  const first = lines[start].match(LIST)!
  const indent = first[1].length
  const ordered = /\d/.test(first[2])
  const items: Block[][] = []
  let i = start
  while (i < lines.length) {
    const m = lines[i].match(LIST)
    if (!m || m[1].length < indent) {
      if (!lines[i].trim() && i + 1 < lines.length && (lines[i + 1].match(LIST)?.[1].length ?? -1) >= indent) { i++; continue }
      if (lines[i].trim() && /^\s+/.test(lines[i]) && items.length && !m) {   // continuation line
        const last = items[items.length - 1][0]
        if (last && last.t === 'p') last.text += ' ' + lines[i].trim()
        i++
        continue
      }
      break
    }
    if (m[1].length > indent) {                       // nested list belongs to the previous item
      const [sub, next] = parseList(lines, i, uniqueId)
      items[items.length - 1]?.push(sub)
      i = next
      continue
    }
    items.push([{ t: 'p', text: m[3] }])
    i++
  }
  return [{ t: 'list', ordered, start: ordered ? parseInt(first[2], 10) || 1 : 1, items }, i]
}

export function extractHeadings(src: string, maxLevel = 3): { level: number; text: string; id: string }[] {
  return parseMarkdown(src).flatMap(b => (b.t === 'h' && b.level <= maxLevel ? [{ level: b.level, text: b.text, id: b.id }] : []))
}

/** Only web, mail and in-page links are clickable; anything else (javascript:, data:, …) is shown as text. */
export const safeHref = (url: string) => (/^(https?:\/\/|mailto:|#)/i.test(url) ? url : null)
