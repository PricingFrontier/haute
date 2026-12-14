import { isObjectLiteral } from "../../../utils/objectLiteral"
import { castFamily } from "../../../utils/polarsDtypes"
import { readTypedNumber, trimTyped } from "../../../utils/typedNumbers"
import { rowsSharingName, sharedNameMessage, sharedNameRefusal } from "../shared/sharedNames"

// ─── Rating Table Types & Pure Utilities ──────────────────────────

type PrimitiveRatingFactorKind =
  | "Int8" | "Int16" | "Int32" | "Int64" | "Int128"
  | "UInt8" | "UInt16" | "UInt32" | "UInt64"
  | "Float32" | "Float64" | "Boolean" | "String" | "Categorical"
  | "Date" | "Time" | "Null"

export type RatingFactorDtype =
  | { kind: PrimitiveRatingFactorKind }
  | { kind: "Datetime"; time_unit: "ms" | "us" | "ns"; time_zone: string | null }
  | { kind: "Duration"; time_unit: "ms" | "us" | "ns" }
  | { kind: "Decimal"; precision: number | null; scale: number }
  | { kind: "Enum"; categories: string[] }

export type RatingTable = {
  factors: string[]
  factor_dtypes?: Record<string, RatingFactorDtype>
  output_column: string
  /** Fills every miss (On miss: Use default); absent or null leaves a miss empty. */
  default_value?: number | null
  entries: Record<string, string | number>[]
}

export type RatingFactorColumn = {
  name: string
  dtype: string
}

export type RatingTableStatus = {
  state: "healthy" | "problem"
  issues: string[]
}

/** A new table has no default, so a level it does not list leaves its rate empty. */
export function newRatingTable(): RatingTable {
  return { factors: [], output_column: "", entries: [] }
}

/**
 * Whether a table's misses take its default (On miss: Use default) rather than
 * staying empty: the engine's rule, a `default_value` that is not blank. A
 * normalised table holds its default as a number, as the settings file does.
 */
export function tableUsesDefault(table: RatingTable): boolean {
  return typeof table.default_value === "number"
}

function isEntry(value: unknown): value is Record<string, string | number> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value)
}

const primitiveRatingKinds = new Set<PrimitiveRatingFactorKind>([
  "Int8", "Int16", "Int32", "Int64", "Int128",
  "UInt8", "UInt16", "UInt32", "UInt64",
  "Float32", "Float64", "Boolean", "String", "Categorical",
  "Date", "Time", "Null",
])

function hasExactKeys(value: Record<string, unknown>, keys: string[]): boolean {
  const actual = Object.keys(value)
  return actual.length === keys.length && keys.every(key => Object.hasOwn(value, key))
}

function isRatingTimeUnit(value: unknown): value is "ms" | "us" | "ns" {
  return value === "ms" || value === "us" || value === "ns"
}

function normaliseRatingFactorDtype(value: unknown): RatingFactorDtype | undefined {
  if (!isObjectLiteral(value) || typeof value.kind !== "string") return undefined

  const kind = value.kind
  if (primitiveRatingKinds.has(kind as PrimitiveRatingFactorKind)) {
    return hasExactKeys(value, ["kind"])
      ? { kind: kind as PrimitiveRatingFactorKind }
      : undefined
  }
  if (kind === "Datetime") {
    if (
      !hasExactKeys(value, ["kind", "time_unit", "time_zone"])
      || !isRatingTimeUnit(value.time_unit)
      || (value.time_zone !== null && typeof value.time_zone !== "string")
    ) return undefined
    return { kind, time_unit: value.time_unit, time_zone: value.time_zone }
  }
  if (kind === "Duration") {
    if (!hasExactKeys(value, ["kind", "time_unit"]) || !isRatingTimeUnit(value.time_unit)) return undefined
    return { kind, time_unit: value.time_unit }
  }
  if (kind === "Decimal") {
    if (
      !hasExactKeys(value, ["kind", "precision", "scale"])
      || (value.precision !== null
        && (typeof value.precision !== "number" || !Number.isInteger(value.precision)))
      || typeof value.scale !== "number"
      || !Number.isInteger(value.scale)
    ) return undefined
    return { kind, precision: value.precision, scale: value.scale }
  }
  if (kind === "Enum") {
    if (
      !hasExactKeys(value, ["kind", "categories"])
      || !Array.isArray(value.categories)
      || !value.categories.every(category => typeof category === "string")
      || new Set(value.categories).size !== value.categories.length
    ) return undefined
    return { kind, categories: [...value.categories] }
  }
  return undefined
}

function normaliseFactorDtypes(raw: unknown, factors: string[]): Record<string, RatingFactorDtype> | undefined {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return undefined

  const selectedFactors = new Set(factors)
  const factorDtypes: Record<string, RatingFactorDtype> = {}
  for (const [factor, descriptor] of Object.entries(raw)) {
    if (!selectedFactors.has(factor)) continue
    const normalised = normaliseRatingFactorDtype(descriptor)
    if (!normalised) continue
    factorDtypes[factor] = normalised
  }
  return Object.keys(factorDtypes).length > 0 ? factorDtypes : undefined
}

/**
 * A table's Default as the editor holds it: a number, as the field writes it; text a settings
 * file holds read by the one grammar for a typed number, a blank leaving misses empty.
 */
function normaliseDefaultValue(raw: unknown): { default_value?: number | null } {
  if (raw === null) return { default_value: null }
  const value = storedNumber(raw)
  return value === null ? {} : { default_value: value }
}

function normaliseRatingTable(raw: unknown): RatingTable {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return newRatingTable()

  const table = raw as Record<string, unknown>
  const outputColumn = typeof table.output_column === "string" ? table.output_column : ""
  const factors = Array.isArray(table.factors)
    ? table.factors.filter((factor): factor is string => typeof factor === "string")
    : []
  const factorDtypes = normaliseFactorDtypes(table.factor_dtypes, factors)
  return {
    factors,
    ...(factorDtypes ? { factor_dtypes: factorDtypes } : {}),
    output_column: outputColumn,
    ...normaliseDefaultValue(table.default_value),
    entries: Array.isArray(table.entries) ? table.entries.filter(isEntry) : [],
  }
}

export function normaliseRatingTables(config: Record<string, unknown>): RatingTable[] {
  const raw = config.tables
  if (Array.isArray(raw) && raw.length > 0) return raw.map(normaliseRatingTable)
  return [newRatingTable()]
}

/** A row of a Rating Step that writes a column: a table or a combined output. */
type RatingWriter = { output_column: string }

/**
 * The columns a Rating Step's rows write, its tables' then its combined outputs', as
 * execution reads them (trimmed), with each row's label in a message: "Table 2",
 * "Combined output 1". Execution refuses two rows writing one column.
 */
function ratingOutputWriters(
  tables: readonly RatingWriter[],
  combinedOutputs: readonly RatingWriter[],
): { columns: string[]; labelOf: (row: number) => string } {
  return {
    columns: [...tables, ...combinedOutputs].map((row) => row.output_column.trim()),
    labelOf: (row) =>
      row < tables.length ? `Table ${row + 1}` : `Combined output ${row - tables.length + 1}`,
  }
}

/**
 * What is wrong with the column the row at `writer` writes (a table's index, or the tables'
 * count plus a combined output's): the other rows writing it, or null.
 */
export function ratingOutputClash(
  tables: readonly RatingWriter[],
  combinedOutputs: readonly RatingWriter[],
  writer: number,
): string | null {
  const { columns, labelOf } = ratingOutputWriters(tables, combinedOutputs)
  const others = rowsSharingName(columns).get(writer)
  return others ? sharedNameMessage(labelOf, others, columns[writer]) : null
}

/** Why the row at `writer` cannot write `candidate`: the rows that write it already, or null. */
export function ratingOutputRefusal(
  tables: readonly RatingWriter[],
  combinedOutputs: readonly RatingWriter[],
  writer: number,
  candidate: string,
): string | null {
  const { columns, labelOf } = ratingOutputWriters(tables, combinedOutputs)
  return sharedNameRefusal(columns, labelOf, writer, candidate.trim())
}

export function ratingTableStatus(
  table: RatingTable,
  idx: number,
  tables: RatingTable[],
  combinedOutputs: readonly RatingWriter[],
): RatingTableStatus {
  const issues: string[] = []
  // A clash marks each row that writes the column, the combined outputs' among them, as the
  // rename refuses them: the table shows in the list's Problems too.
  const clash = ratingOutputClash(tables, combinedOutputs, idx)

  if (!table.output_column.trim()) {
    issues.push("Output column is required")
  } else if (clash !== null) {
    issues.push(clash)
  }

  if (table.factors.length === 0) issues.push("Add at least one factor")
  // A table with a default prices every row with it until it has entries.
  if ((table.entries || []).length === 0 && !tableUsesDefault(table)) issues.push("Add at least one rating entry")

  return {
    state: issues.length > 0 ? "problem" : "healthy",
    issues,
  }
}

/** Heatmap color for actuarial relativity values. */
export function relativityColor(value: number): string {
  if (isNaN(value)) return 'transparent'
  const dev = value - 1.0
  const t = Math.min(Math.abs(dev) / 0.5, 1)
  if (dev > 0.005) return `rgba(var(--danger-rgb), ${(t * 0.22).toFixed(3)})`
  if (dev < -0.005) return `rgba(var(--chart-below-rgb), ${(t * 0.22).toFixed(3)})`
  return 'transparent'
}

export function relativityTextColor(value: number): string {
  if (isNaN(value)) return 'var(--text-secondary)'
  const dev = value - 1.0
  if (dev > 0.005) return 'var(--danger-solid)'
  if (dev < -0.005) return 'var(--chart-below)'
  return 'var(--success)'
}

export function tableStats(entries: Record<string, string | number>[]): { min: number; max: number; avg: number; count: number } | null {
  const vals = entries.map(e => storedNumber(e.value)).filter((v): v is number => v !== null)
  if (vals.length === 0) return null
  const min = vals.reduce((a, b) => Math.min(a, b), Infinity)
  const max = vals.reduce((a, b) => Math.max(a, b), -Infinity)
  const avg = vals.reduce((s, v) => s + v, 0) / vals.length
  return { min, max, avg, count: vals.length }
}

/**
 * The key every rating row keeps its rate under, beside its factors' levels, so no
 * factor may share it: the server's config codec refuses such a factor too.
 */
const RATING_RATE_KEY = "value"

/** Why *column* cannot be a rating factor, or null when it can. */
export function ratingFactorProblem(column: string): string | null {
  if (column !== RATING_RATE_KEY) return null
  return (
    `A column named ${RATING_RATE_KEY} cannot be a factor: every rating row keeps its rate ` +
    `under ${RATING_RATE_KEY}. Rename the column upstream, in a Transform node for example.`
  )
}

export function buildCartesianEntries(
  factors: string[],
  bandingLevels: Record<string, string[]>,
  existing: Record<string, string | number>[],
  defaultValue: number | null | undefined,
): Record<string, string | number>[] {
  if (factors.length === 0) return []
  const levelArrays = factors.map(f => bandingLevels[f] || [])
  if (levelArrays.some(a => a.length === 0)) return existing

  const existingLookup = new Map<string, number>()
  for (const e of existing) {
    const key = factors.map(f => String(e[f] ?? "")).join("\x1F")
    const v = e.value
    const parsed = storedNumber(v)
    if (parsed !== null) existingLookup.set(key, parsed)
  }

  const defVal = resolveDefault(defaultValue)
  const entries: Record<string, string | number>[] = []

  function recurse(depth: number, current: Record<string, string>) {
    if (depth === factors.length) {
      const key = factors.map(f => current[f]).join("\x1F")
      entries.push({ ...current, value: existingLookup.get(key) ?? defVal })
      return
    }
    for (const level of levelArrays[depth]) {
      recurse(depth + 1, { ...current, [factors[depth]]: level })
    }
  }
  recurse(0, {})
  return entries
}

// ─── Shared helpers for rating editors ────────────────────────────

/**
 * True when a column can provide finite categorical rating levels from preview rows:
 * text or a category as Polars names it, or a Quote Input column declared `str`
 * (a request input's frame columns carry its declared types, not Polars dtypes).
 */
function isStringLikeDtype(dtype: string): boolean {
  const family = castFamily(dtype)
  return family === "text" || family === "category" || dtype === "str"
}

function previewCandidateColumns(
  previewRows: Record<string, unknown>[],
  upstreamColumns?: RatingFactorColumn[],
): string[] {
  if (upstreamColumns && upstreamColumns.length > 0) {
    return upstreamColumns
      .filter(col => isStringLikeDtype(col.dtype))
      .map(col => col.name)
  }

  const seen = new Set<string>()
  const names: string[] = []
  for (const row of previewRows) {
    for (const name of Object.keys(row)) {
      if (seen.has(name)) continue
      seen.add(name)
      names.push(name)
    }
  }
  return names
}

export function extractPreviewCategoricalLevels(
  previewRows: Record<string, unknown>[] | undefined,
  upstreamColumns?: RatingFactorColumn[],
): Record<string, string[]> {
  if (!previewRows?.length) return {}

  const names = previewCandidateColumns(previewRows, upstreamColumns)
  const levelSets = new Map<string, Set<string>>(names.map(name => [name, new Set<string>()]))
  const invalidColumns = new Set<string>()

  for (const row of previewRows) {
    for (const name of names) {
      const value = row[name]
      if (value === null || value === undefined) continue
      if (typeof value !== "string") {
        invalidColumns.add(name)
        continue
      }
      if (value.trim() === "") continue
      levelSets.get(name)?.add(value)
    }
  }

  const levels: Record<string, string[]> = {}
  for (const name of names) {
    const values = levelSets.get(name)
    if (!values || values.size === 0 || invalidColumns.has(name)) continue
    levels[name] = [...values]
  }
  return levels
}

export function mergeFactorLevels(
  baseLevels: Record<string, string[]>,
  extraLevels: Record<string, string[]>,
): Record<string, string[]> {
  const merged: Record<string, string[]> = {}

  for (const [name, levels] of Object.entries(baseLevels)) {
    merged[name] = [...levels]
  }

  for (const [name, levels] of Object.entries(extraLevels)) {
    if (!merged[name]) {
      merged[name] = [...levels]
      continue
    }
    const existing = new Set(merged[name])
    for (const level of levels) {
      if (existing.has(level)) continue
      merged[name].push(level)
      existing.add(level)
    }
  }

  return merged
}

export function extractTableEntryFactorLevels(
  tables: RatingTable[],
): Record<string, string[]> {
  const levelSets: Record<string, Set<string>> = {}

  for (const table of tables) {
    for (const factor of table.factors) {
      if (!levelSets[factor]) levelSets[factor] = new Set()
    }
    for (const entry of table.entries || []) {
      for (const factor of table.factors) {
        const value = entry[factor]
        if (value === null || value === undefined) continue
        const level = String(value)
        if (!level) continue
        levelSets[factor].add(level)
      }
    }
  }

  const levels: Record<string, string[]> = {}
  for (const [factor, values] of Object.entries(levelSets)) {
    if (values.size > 0) levels[factor] = [...values]
  }
  return levels
}

/**
 * A relativity as typed or pasted: a number by the one grammar for a typed number
 * (`1.25`, `-0.5`, `1e-3`, `1,000`), blank, or anything else, which is refused rather
 * than replaced (`1,5` could be one and a half or fifteen).
 */
export type TypedRelativity = { kind: "value"; value: number } | { kind: "blank" } | { kind: "invalid" }

export function parseRelativity(text: string): TypedRelativity {
  if (trimTyped(text) === "") return { kind: "blank" }
  const parsed = readTypedNumber(text)
  return parsed !== null ? { kind: "value", value: parsed } : { kind: "invalid" }
}

/**
 * A stored relativity or default as a number: a JSON number as it is, text by the one grammar
 * for a typed number; null for anything else, a blank among it.
 */
export function storedNumber(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null
  return typeof value === "string" ? readTypedNumber(value) : null
}

/** Resolve the table's defaultValue to a safe numeric fallback. */
export function resolveDefault(defaultValue: unknown): number {
  return storedNumber(defaultValue) ?? 1
}
