import { projectsApi } from '../../api'
import type { Project } from '../../types'

const HUES = [212, 152, 28, 280, 340, 190, 100]

/** Project cover image, or coloured initials when there is none. */
export function ProjectAvatar({ project, size = 'md' }: {
  project: Pick<Project, 'id' | 'name' | 'has_image' | 'updated_at'> & Partial<Pick<Project, 'dataset_variant'>>; size?: 'md' | 'lg'
}) {
  if (project.has_image) return <img className={`avatar ${size}`} alt="" src={projectsApi.imageUrl(project.id, project.updated_at)} />
  const words = project.name.split(/\s+/).filter(w => /[\p{L}\p{N}]/u.test(w))
  // dataset variants: "RE3-TT" -> "3TT"; other projects: first letters of the first two words
  const initials = project.dataset_variant ? project.dataset_variant.replace(/^RE/, '').replace('-', '')
    : words.slice(0, 2).map(w => w[0]!.toUpperCase()).join('') || '?'
  const hue = HUES[[...project.id].reduce((a, c) => a + c.charCodeAt(0), 0) % HUES.length]
  return <span className={`avatar ${size}`} aria-hidden="true" style={{ background: `hsl(${hue} 55% 45%)` }}>{initials}</span>
}
