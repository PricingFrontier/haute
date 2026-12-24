/**
 * A Workbench Input takes its tables, and the sample quote its previews run on, from the
 * project's workbench (specs/workbench), and a Workbench Output takes the response's
 * tables from it: each schema table's inputs are an input side, port `<table>_input`, and
 * its outputs an output side, port `<table>_output`. Neither node holds them: the editor
 * fetches them (`useWorkbenchStore`), and these rules say which of them are a node's ports
 * and which connections a fetch leaves without a table. A Workbench Output's panel also
 * judges, by the same rule as a run, how a frame fills its columns. The index of values'
 * allowed values that cannot key two rows (`keyCollisions`) are the server's rule
 * (`src/haute/_workbench_tables.py`).
 */
import type { Edge } from "@xyflow/react"
import type { SchemaTable, WorkbenchColumn, WorkbenchTable } from "../api/types"
import type { SubmodelBoundaryEdgeData } from "../types/node"
import { listed } from "./indexText"
import { NODE_TYPES } from "./nodeTypes"
import { castFamily } from "./polarsDtypes"
import { TRANSACTION_NAME, IDENTITY_LENGTH, QUOTE_DETAILS_NAME, tableIndex } from "./quoteIdentity"
import { readTypedNumber, readTypedWhole } from "./typedNumbers"

/** The workbench's tables and sample quote from one fetch, numbered so that only the newest counts. */
export interface WorkbenchTables {
  tables: readonly WorkbenchTable[]
  /** One quote as a request holds it: `{}` for none. */
  sample: Readonly<Record<string, unknown>>
  /** The tables a priced quote fills in, which a Workbench Output fills: `[]` for none. */
  responseTables: readonly WorkbenchTable[]
  fetch: number
}

/**
 * Whether a node has a port for `table`: it holds a column, and so a frame to read into or to
 * fill, and is not the inputs of Haute's `transaction_details`, which Haute reads and no
 * pipeline does (`WorkbenchTable.has_port`).
 */
const isPort = (table: WorkbenchTable): boolean => table.columns.length > 0 && !(table.name === TRANSACTION_NAME && table.side === "input")

/** Tables' ports (`isPort`), by `port`, in order, a port counting once. */
export function workbenchTablePorts(tables: readonly WorkbenchTable[]): string[] {
  const ports: string[] = []
  for (const table of tables) {
    if (isPort(table) && !ports.includes(table.port)) ports.push(table.port)
  }
  return ports
}

/**
 * The tables a node of *nodeType* takes from *workbench*, the newest fetch: a Workbench
 * Input's input tables and a Workbench Output's response tables; none before the first
 * fetch lands, and none for any other node.
 */
export function workbenchNodeTables(
  nodeType: unknown,
  workbench: WorkbenchTables | null,
): readonly WorkbenchTable[] {
  if (workbench === null) return []
  if (nodeType === NODE_TYPES.WORKBENCH_INPUT) return workbench.tables
  if (nodeType === NODE_TYPES.WORKBENCH_OUTPUT) return workbench.responseTables
  return []
}

/** A node's ports from *workbench*: those of the tables it takes from it (`workbenchNodeTables`). */
export function workbenchNodePorts(nodeType: unknown, workbench: WorkbenchTables | null): string[] {
  return workbenchTablePorts(workbenchNodeTables(nodeType, workbench))
}

/** A workbench node's connections to tables a fetch no longer has. */
export interface WorkbenchDisconnection<N> {
  node: N
  edges: Edge[]
}

/**
 * The connections in *graph* to a port *workbench* does not have, by the node that loses
 * them: each out of a Workbench Input whose `sourceHandle` is none of its ports, and each
 * into a Workbench Output whose `targetHandle` is none of its. A connection follows its
 * port's name however the tables were reordered or replaced. One through a submodel's
 * boundary is the definition's port, which only the boundary's own editing changes, so it
 * is left for the run to refuse, naming its port. Null when every connection has its table.
 */
export function workbenchDisconnections<N extends { id: string; data: Record<string, unknown> }>(
  graph: { nodes: readonly N[]; edges: readonly Edge[] },
  workbench: WorkbenchTables,
): { edges: Edge[]; removed: WorkbenchDisconnection<N>[] } | null {
  const inputPorts = new Set(workbenchTablePorts(workbench.tables))
  const outputPorts = new Set(workbenchTablePorts(workbench.responseTables))
  const typeOf = new Map(graph.nodes.map((node) => [node.id, node.data.nodeType]))
  const lost = new Map<string, Edge[]>()
  for (const edge of graph.edges) {
    if ((edge.data as SubmodelBoundaryEdgeData | undefined)?.submodelBoundary !== undefined) continue
    const owner =
      typeOf.get(edge.source) === NODE_TYPES.WORKBENCH_INPUT && !inputPorts.has(edge.sourceHandle ?? "")
        ? edge.source
        : typeOf.get(edge.target) === NODE_TYPES.WORKBENCH_OUTPUT && !outputPorts.has(edge.targetHandle ?? "")
          ? edge.target
          : null
    if (owner !== null) lost.set(owner, [...(lost.get(owner) ?? []), edge])
  }
  if (lost.size === 0) return null
  const gone = new Set([...lost.values()].flat())
  return {
    edges: graph.edges.filter((edge) => !gone.has(edge)),
    removed: graph.nodes.flatMap((node) => {
      const edges = lost.get(node.id)
      return edges === undefined ? [] : [{ node, edges }]
    }),
  }
}

/** An index of values' allowed value as the server types it for an Integer (`_typed`): a whole number exactly, else a number, else the text itself. */
const typedOption = (value: string): string => {
  const read = readTypedWhole(value) ?? readTypedNumber(value)
  return read === null ? `text:${value}` : `number:${String(read)}`
}

/**
 * A table's index of values' allowed values that read as one value in its Integer type, each
 * group said with what to correct (`key_collisions`): `1` and `01` cannot key two rows. A
 * Text index's values are distinct as the params reader gives them.
 */
export function keyCollisions(table: SchemaTable): string[] {
  const column = tableIndex(table)
  if (column === null || column.index !== "values" || column.type !== "int") return []
  const groups = new Map<string, string[]>()
  for (const value of column.options) {
    const at = typedOption(value)
    groups.set(at, [...(groups.get(at) ?? []), value])
  }
  return [...groups.values()]
    .filter((values) => values.length > 1)
    .map((values) => `${table.name}.${column.name}'s allowed values ${listed(values)} are one Integer, so they cannot key its rows: correct the params file`)
}

/**
 * Whether an answer's value is one the quote store keeps (`holds_output`): neither null nor
 * a number that is not finite, which a JSON answer holds as the sentinel the server's
 * `to_json_safe` writes for it (`{"__haute_type__": "non_finite_float", "value": "nan"}`).
 */
export function holdsOutput(value: unknown): boolean {
  if (value === null || value === undefined) return false
  if (typeof value === "number") return Number.isFinite(value)
  return !(typeof value === "object" && (value as Record<string, unknown>).__haute_type__ === "non_finite_float")
}

/**
 * Whether a frame's column of *dtype*, as `str(dtype)` renders it, fills a column declared
 * *declared*: the backend's `column_fits`. A column of nulls fills any.
 */
export function dtypeFits(declared: WorkbenchColumn["type"], dtype: string): boolean {
  const family = castFamily(dtype)
  if (family === "null") return true
  switch (declared) {
    case "int":
      return family === "integer"
    case "float":
      return family === "integer" || family === "float" || family === "decimal"
    case "str":
      return family === "text" || family === "category"
    case "bool":
      return family === "boolean"
    case "date":
      return family === "date"
  }
}

/**
 * How a Workbench Output's column is filled from the frame connected to its table, which a
 * run fills with nulls unless it is `filled`; `unknown` while the frame's columns are; and
 * `haute` for the quote's reference and option, which the response gives whatever the frame
 * holds, and for a numbered index of outputs alone, which the Workbench Output numbers.
 */
export type ColumnFill = { kind: "filled" | "missing" | "unknown" | "haute" } | { kind: "mistyped"; dtype: string }

/**
 * Whether a table leads with the quote's reference and option: every table but
 * quote_details that the form gives the identity (`carries_identity` in
 * `src/haute/_workbench_tables.py`). A node's table holds names and types alone, so a
 * labelled Text column of its own before a column of its own named `quote_option` would read
 * as the identity by place: the table says it outright (`reference`), and nothing reads it
 * by place.
 */
export const carriesIdentity = (table: WorkbenchTable): boolean => table.name !== QUOTE_DETAILS_NAME && table.reference !== null

/** A table's columns after the quote's identity it leads with (`carriesIdentity`): all of them for one that leads with none. */
export const ownColumns = (table: WorkbenchTable): WorkbenchColumn[] => table.columns.slice(carriesIdentity(table) ? IDENTITY_LENGTH : 0)

/**
 * How *table*'s column at *at* is filled: `haute` for the quote's identity and for a numbered
 * index of outputs alone (`index_kind`), which the Workbench Output numbers whatever the frame
 * holds under its name; a typed index or an index of values of outputs alone, and an input
 * table's index carried on its output side, are filled from the frame as any column is:
 * `missing` while nothing is connected to its table or the frame has no column of exactly
 * its name, `mistyped` when the frame's column is of a type that does not fit, else `filled`.
 * *frameColumns* are the connected frame's columns as its last preview recorded them,
 * undefined until it has one.
 */
export function columnFill(
  table: WorkbenchTable,
  at: number,
  connected: boolean,
  frameColumns: readonly { name: string; dtype: string }[] | undefined,
): ColumnFill {
  const column = table.columns[at]
  if (at < IDENTITY_LENGTH && carriesIdentity(table)) return { kind: "haute" }
  if (table.index_kind === "numbered" && column.name === table.key) return { kind: "haute" }
  if (!connected) return { kind: "missing" }
  if (frameColumns === undefined) return { kind: "unknown" }
  const held = frameColumns.find((each) => each.name === column.name)
  if (held === undefined) return { kind: "missing" }
  return dtypeFits(column.type, held.dtype) ? { kind: "filled" } : { kind: "mistyped", dtype: held.dtype }
}
