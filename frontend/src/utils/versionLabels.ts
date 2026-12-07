export type BumpSize = "major" | "minor" | "patch"

export const BUMP_SIZES: readonly BumpSize[] = ["major", "minor", "patch"]

/** A numbered label: an optional `v`, then one to three dot-separated numbers. */
const NUMBERED = /^([vV]?)(\d+)(?:\.(\d+))?(?:\.(\d+))?$/

interface Numbered {
  prefix: string
  parts: number[]
}

function numbered(label: string): Numbered | null {
  const match = NUMBERED.exec(label)
  if (!match) return null
  const [, prefix, ...rest] = match
  return { prefix, parts: rest.filter((part) => part !== undefined).map(Number) }
}

function padded(parts: readonly number[]): [number, number, number] {
  return [parts[0] ?? 0, parts[1] ?? 0, parts[2] ?? 0]
}

function above(a: readonly number[], b: readonly number[]): boolean {
  const [x, y] = [padded(a), padded(b)]
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] > y[i]
  return false
}

/**
 * The label each size of bump gives: one past the highest numbered label, keeping its `v`
 * and its number of parts where the size allows (from 2.0: 3.0, 2.1, 2.0.1). Labels of any
 * other shape are not counted; with no numbered label the start is 0.0. One past the highest
 * is above every label taken, so no bump names a label that exists.
 */
export function nextVersionLabels(labels: readonly string[]): Record<BumpSize, string> {
  let highest: Numbered = { prefix: "", parts: [0, 0] }
  for (const label of labels) {
    const candidate = numbered(label)
    if (candidate && above(candidate.parts, highest.parts)) highest = candidate
  }
  const [major, minor, patch] = padded(highest.parts)
  const count = highest.parts.length
  const name = (parts: number[]) => highest.prefix + parts.join(".")
  return {
    major: name([major + 1, ...Array<number>(Math.max(count, 1) - 1).fill(0)]),
    minor: name([major, minor + 1, ...Array<number>(Math.max(count, 2) - 2).fill(0)]),
    patch: name([major, minor, patch + 1]),
  }
}
