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
 * The current version: the highest numbered label by number, the first of equal ones (2.0
 * and v2.0), or null when no label is numbered. Labels of any other shape are not counted.
 */
export function currentVersion<T extends { label: string }>(labels: readonly T[]): T | null {
  let current: { entry: T; parts: number[] } | null = null
  for (const entry of labels) {
    const candidate = numbered(entry.label)
    if (candidate && (!current || above(candidate.parts, current.parts))) {
      current = { entry, parts: candidate.parts }
    }
  }
  return current?.entry ?? null
}

/**
 * The label each size of bump gives: one past the current version, keeping its `v` and its
 * number of parts where the size allows (from 2.0: 3.0, 2.1, 2.0.1); from 0.0 when there is
 * none. The current version is the highest label taken, so no bump names a label that exists.
 */
export function nextVersionLabels(current: string | null): Record<BumpSize, string> {
  const base = (current !== null && numbered(current)) || { prefix: "", parts: [0, 0] }
  const [major, minor, patch] = padded(base.parts)
  const count = base.parts.length
  const name = (parts: number[]) => base.prefix + parts.join(".")
  return {
    major: name([major + 1, ...Array<number>(Math.max(count, 1) - 1).fill(0)]),
    minor: name([major, minor + 1, ...Array<number>(Math.max(count, 2) - 2).fill(0)]),
    patch: name([major, minor, patch + 1]),
  }
}
