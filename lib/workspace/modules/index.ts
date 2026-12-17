import manifests from './builtin.json'
import type { BoardObject } from '../boardApi'

const installed = new Map(manifests.map(m => [m.id, m]))
const defaults = new Map<string, typeof manifests[number]>()
for (const m of manifests) {
  for (const kind of m.kinds) if (!defaults.has(kind)) defaults.set(kind, m)
}

/** A removed or incompatible viewer leaves the generic card and its data intact. */
export function viewerFor(o: BoardObject) {
  const m = o.module ? installed.get(o.module) : defaults.get(o.kind)
  return m?.kinds.includes(o.kind) ? m.viewer : undefined
}
