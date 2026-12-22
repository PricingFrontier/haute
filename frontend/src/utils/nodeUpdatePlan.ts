import type { Edge, Node } from "@xyflow/react"

import type { SimpleEdge, SimpleNode } from "../panels/editors/_shared"
import { isSubmodelInstanceConfig } from "../types/node"
import {
  applyApiInputConfigChange,
  edgeInputName,
  incomingEdgeInputNames,
} from "./apiInputPorts"
import { attachEditorEdgeIdentities } from "./editorIdentities"
import { NODE_TYPES, isRequestInputType } from "./nodeTypes"
import {
  codeStepReadsInputMessage,
  freeCodeInputRead,
  renameStepInputs,
  steppedSurfaceAllowsInputReferences,
} from "./polarsStepInputs"
import { isPlainObject } from "../types/guards"
import { workbenchNodePorts, type WorkbenchTables } from "./workbenchTables"

type RenamePair = { from: string; to: string }

type RenameGraphScope = {
  nodes: Node[]
  edges: Edge[]
  submodels: Record<string, unknown>
}

type AffectedRenameTarget = {
  scope: RenameGraphScope
  target: Node
  incomingScope: RenameGraphScope
  incomingTargetId: string
  pairs: RenamePair[]
}

type AffectedTargets = Map<RenameGraphScope, Map<string, AffectedRenameTarget>>
type MappingChanges = Map<RenameGraphScope, Map<string, Record<string, unknown>>>

export type PreparedNodeUpdate = {
  ok: true
  nodeId: string
  data: Record<string, unknown>
  nodes: Node[]
  edges: Edge[]
  submodels: Record<string, unknown>
  removed: Array<{ edge: Edge; sourceHandle: string | null }>
}

export type NodeUpdatePlanFailure = { ok: false; error: string }
export type PrepareNodeUpdateResult = PreparedNodeUpdate | NodeUpdatePlanFailure

export type PrepareNodeUpdateInput = {
  nodeId: string
  data: Record<string, unknown>
  refreshSourceIdentity: boolean
  readOnly: boolean
  graph: { nodes: Node[]; edges: Edge[] }
  submodels: Record<string, unknown>
  reservedApiInputFrameLabels: ReadonlySet<string>
  /** The newest fetch of the workbench's tables, which a Workbench Input's ports are. */
  workbench: WorkbenchTables | null
}

type EdgeReconciliation = {
  ok: true
  edges: Edge[]
  rebound: Array<{ edge: Edge; from: string; to: string }>
  removed: Array<{ edge: Edge; sourceHandle: string | null }>
}

function remapRecordKeys(
  value: unknown,
  renames: readonly RenamePair[],
): { value: unknown; collision?: string } {
  if (!isPlainObject(value) || renames.length === 0) return { value }
  const renameByFrom = new Map(renames.map(({ from, to }) => [from, to]))
  const next: Record<string, unknown> = {}
  for (const [key, entry] of Object.entries(value)) {
    const nextKey = renameByFrom.get(key) ?? key
    if (Object.hasOwn(next, nextKey)) return { value, collision: nextKey }
    next[nextKey] = entry
  }
  return { value: next }
}

function remapRecordValues(value: unknown, renames: readonly RenamePair[]): unknown {
  if (!isPlainObject(value) || renames.length === 0) return value
  const renameByFrom = new Map(renames.map(({ from, to }) => [from, to]))
  let changed = false
  const next = Object.fromEntries(
    Object.entries(value).map(([key, entry]) => {
      if (typeof entry !== "string") return [key, entry]
      const replacement = renameByFrom.get(entry)
      if (replacement === undefined) return [key, entry]
      changed = true
      return [key, replacement]
    }),
  )
  return changed ? next : value
}

/** *edges* without those out of *nodeId* on a port it had *before* and has not *now*. */
function withoutLostPorts(
  nodeId: string,
  before: readonly string[],
  now: readonly string[],
  edges: Edge[],
): Pick<EdgeReconciliation, "edges" | "rebound" | "removed"> {
  const lost = new Set(before.filter((port) => !now.includes(port)))
  const goes = (edge: Edge): boolean => edge.source === nodeId && lost.has(edge.sourceHandle ?? "")
  const removed = edges.filter(goes).map((edge) => ({ edge, sourceHandle: edge.sourceHandle ?? null }))
  return { edges: removed.length === 0 ? edges : edges.filter((edge) => !goes(edge)), rebound: [], removed }
}

function reconcileSourceEdges({
  nodeId,
  data,
  previousNode,
  graph,
  submodels,
  refreshSourceIdentity,
  reservedApiInputFrameLabels,
  workbench,
}: Omit<PrepareNodeUpdateInput, "readOnly"> & { previousNode: Node }): EdgeReconciliation | NodeUpdatePlanFailure {
  if (isRequestInputType(data.nodeType)) {
    const config = (data.config ?? {}) as Record<string, unknown>
    const previousConfig = ((previousNode.data as Record<string, unknown>).config ?? {}) as Record<string, unknown>
    // A Workbench Input's ports are the tables the workbench store fetched, held as each
    // fetch lands (`useWorkbenchConnections`): an update of the node takes away only those
    // Previous version gave it (specs/workbench).
    const result = data.nodeType === NODE_TYPES.WORKBENCH_INPUT
      ? withoutLostPorts(nodeId, workbenchNodePorts(previousNode.data, workbench), workbenchNodePorts(data, workbench), graph.edges)
      : applyApiInputConfigChange({
        nodeId,
        prevConfig: previousConfig,
        nextConfig: config,
        edges: graph.edges,
        reservedLabels: reservedApiInputFrameLabels,
      })
    if (!refreshSourceIdentity) {
      return { ok: true, edges: result.edges, rebound: result.rebound, removed: result.removed }
    }
    const nextNode = { ...previousNode, data }
    const refreshedById = new Map(
      attachEditorEdgeIdentities(
        result.edges.filter((edge) => edge.source === nodeId),
        [nextNode],
      ).map((edge) => [edge.id, edge]),
    )
    return {
      ok: true,
      edges: result.edges.map((edge) => refreshedById.get(edge.id) ?? edge),
      rebound: result.rebound,
      removed: result.removed,
    }
  }

  if (previousNode.data.label === data.label) {
    return { ok: true, edges: graph.edges, rebound: [], removed: [] }
  }
  if (!refreshSourceIdentity) {
    return {
      ok: false,
      error: "Node labels must be resolved by the editor identity service before commit.",
    }
  }

  const outgoing = graph.edges.filter((edge) => edge.source === nodeId)
  const refreshed = attachEditorEdgeIdentities(outgoing, [{ ...previousNode, data }])
  const refreshedById = new Map(refreshed.map((edge) => [edge.id, edge]))
  const rebound = outgoing
    .map((edge, index) => {
      const nextInputName = refreshed[index]?.data?._inputName
      if (typeof nextInputName !== "string" || nextInputName.length === 0) {
        throw new Error(`Identity resolver omitted the input name for edge ${edge.id}`)
      }
      return {
        edge,
        from: edgeInputName(
          edge as unknown as SimpleEdge,
          previousNode as unknown as SimpleNode,
          submodels,
        ),
        to: nextInputName,
      }
    })
    .filter((change) => change.from !== change.to)
  return {
    ok: true,
    edges: graph.edges.map((edge) => refreshedById.get(edge.id) ?? edge),
    rebound,
    removed: [],
  }
}

function collectAffectedTargets(
  rootScope: RenameGraphScope,
  rebound: readonly { edge: Edge; from: string; to: string }[],
): AffectedTargets {
  const nodeById = new Map(rootScope.nodes.map((node) => [node.id, node]))
  const affectedByScope: AffectedTargets = new Map()
  for (const change of rebound) {
    const target = nodeById.get(change.edge.target)
    if (!target) throw new Error(`Cannot derive rename target ${change.edge.target}`)
    if (target.data.nodeType === NODE_TYPES.SUBMODEL) {
      if (!isSubmodelInstanceConfig(target.data.config)) {
        throw new Error(`Submodel instance ${target.id} has malformed identity config`)
      }
      // Public port ids are immutable definition-owned input names, so an
      // external frame rename changes only the parent edge binding.
      continue
    }
    const targets = affectedByScope.get(rootScope) ?? new Map<string, AffectedRenameTarget>()
    const affected = targets.get(target.id) ?? {
      scope: rootScope,
      target,
      incomingScope: rootScope,
      incomingTargetId: target.id,
      pairs: [],
    }
    if (!affected.pairs.some((pair) => pair.from === change.from && pair.to === change.to)) {
      affected.pairs.push({ from: change.from, to: change.to })
    }
    targets.set(target.id, affected)
    affectedByScope.set(rootScope, targets)
  }
  return affectedByScope
}

function applyConfigMapping(
  changes: MappingChanges,
  scope: RenameGraphScope,
  node: Node,
  field: "input_scenario_map" | "input_mapping" | "data_input" | "banding_source" | "analysis_input" | "ratebook_input",
  pairs: readonly RenamePair[],
  keys: boolean,
): NodeUpdatePlanFailure | null {
  const scopeChanges = changes.get(scope) ?? new Map<string, Record<string, unknown>>()
  const config = scopeChanges.get(node.id) ?? ((node.data.config ?? {}) as Record<string, unknown>)
  if (keys) {
    const mapped = remapRecordKeys(config[field], pairs)
    if (mapped.collision !== undefined) {
      return {
        ok: false,
        error: `Target "${String(node.data.label ?? node.id)}" already has an input named "${mapped.collision}".`,
      }
    }
    if (mapped.value === config[field]) return null
    scopeChanges.set(node.id, { ...config, [field]: mapped.value })
  } else if (field === "input_mapping") {
    const mappedValue = remapRecordValues(config[field], pairs)
    if (mappedValue === config[field]) return null
    scopeChanges.set(node.id, { ...config, [field]: mappedValue })
  } else {
    const current = config[field]
    if (typeof current !== "string") return null
    const replacement = new Map(pairs.map(({ from, to }) => [from, to])).get(current)
    if (replacement === undefined) return null
    scopeChanges.set(node.id, { ...config, [field]: replacement })
  }
  changes.set(scope, scopeChanges)
  return null
}

function targetInputCollision(affected: AffectedRenameTarget): string | null {
  const names = incomingEdgeInputNames({
    targetNodeId: affected.target.id,
    boundaryNodeId: affected.incomingTargetId,
    nodes: affected.incomingScope.nodes as unknown as SimpleNode[],
    edges: affected.incomingScope.edges as unknown as SimpleEdge[],
    submodels: affected.incomingScope.submodels,
  })
  if (affected.scope !== affected.incomingScope) {
    names.push(...incomingEdgeInputNames({
      targetNodeId: affected.target.id,
      nodes: affected.scope.nodes as unknown as SimpleNode[],
      edges: affected.scope.edges as unknown as SimpleEdge[],
      submodels: affected.scope.submodels,
    }))
  }
  const seen = new Set<string>()
  for (const name of names) {
    if (seen.has(name)) return name
    seen.add(name)
  }
  return null
}

/** *target*'s config as the plan has changed it so far. */
function plannedConfig(changes: MappingChanges, affected: AffectedRenameTarget): Record<string, unknown> {
  return changes.get(affected.scope)?.get(affected.target.id)
    ?? ((affected.target.data.config ?? {}) as Record<string, unknown>)
}

/** A stepped original on a surface whose steps may name its inputs (a Transform, an External File). */
function isSteppedOrdinaryTransform(node: Node, config: Record<string, unknown>): boolean {
  if (!steppedSurfaceAllowsInputReferences(String(node.data.nodeType))) return false
  return Array.isArray(config.steps)
}

/** A free-code original on a surface whose code names its inputs (a Transform, an External File). */
function isCodedOrdinaryTransform(node: Node, config: Record<string, unknown>): boolean {
  if (!steppedSurfaceAllowsInputReferences(String(node.data.nodeType))) return false
  // A stepped transform's `code` is the rendering of its steps; renames
  // rewrite the step references instead of recording an input_mapping.
  if (Array.isArray(config.steps)) return false
  return typeof config.code === "string" && config.code.trim().length > 0
}

/**
 * A stepped transform whose free-code step reads a renamed input by name would
 * keep reading the old name, which the rename cannot rewrite in its code; the
 * browser's copy of the code may not be the current steps' rendering, so the
 * node cannot safely become code either. The rename is refused, saying how to
 * read the input instead.
 */
function refuseCodeStepReadingRenamedInput(
  changes: MappingChanges,
  affected: AffectedRenameTarget,
): NodeUpdatePlanFailure | null {
  const { target, pairs } = affected
  const config = plannedConfig(changes, affected)
  if (!isSteppedOrdinaryTransform(target, config)) return null
  const renamed = pairs.filter(({ from, to }) => from !== to).map(({ from }) => from)
  const read = freeCodeInputRead(config.steps as unknown[], renamed)
  if (read === null) return null
  return { ok: false, error: codeStepReadsInputMessage(String(target.data.label ?? target.id), read) }
}

/**
 * A stepped ordinary transform addresses its inputs by their current edge
 * names inside `config.steps` (`source.input`, `join.input`, `concat.inputs`).
 * A rename rewrites those references so the re-rendered code follows the edge;
 * it never adds `input_mapping` to a stepped transform.
 */
function rewriteSteppedTransformInputs(
  changes: MappingChanges,
  affected: AffectedRenameTarget,
): NodeUpdatePlanFailure | null {
  const { scope, target, pairs } = affected
  const config = plannedConfig(changes, affected)
  if (!isSteppedOrdinaryTransform(target, config)) return null
  const label = String(target.data.label ?? target.id)
  const edgeCollision = targetInputCollision(affected)
  if (edgeCollision !== null) {
    return { ok: false, error: `Target "${label}" already has an input named "${edgeCollision}".` }
  }
  const scopeChanges = changes.get(scope) ?? new Map<string, Record<string, unknown>>()
  const renamed = renameStepInputs(config.steps as unknown[], new Map(pairs.map(({ from, to }) => [from, to])))
  if (!renamed.ok) return { ok: false, error: `Target "${label}" already has an input named "${renamed.duplicate}".` }
  if (!renamed.changed) return null
  scopeChanges.set(target.id, { ...config, steps: renamed.steps })
  changes.set(scope, scopeChanges)
  return null
}

/**
 * A coded ordinary transform references its inputs by name in `config.code`.
 * A rename never edits that code: it records the logical→edge binding on the
 * transform's `input_mapping` instead, so the generated parameter names and the
 * code stay exactly as authored while the edge carries the new name.
 */
function preserveCodedTransformBindings(
  changes: MappingChanges,
  affected: AffectedRenameTarget,
): NodeUpdatePlanFailure | null {
  const { scope, target, pairs } = affected
  const config = plannedConfig(changes, affected)
  if (!isCodedOrdinaryTransform(target, config)) return null
  const edgeCollision = targetInputCollision(affected)
  const label = String(target.data.label ?? target.id)
  if (edgeCollision !== null) {
    return { ok: false, error: `Target "${label}" already has an input named "${edgeCollision}".` }
  }
  const scopeChanges = changes.get(scope) ?? new Map<string, Record<string, unknown>>()
  const mapping: Record<string, string> = {}
  if (isPlainObject(config.input_mapping)) {
    for (const [logical, current] of Object.entries(config.input_mapping)) {
      if (typeof current === "string") mapping[logical] = current
    }
  }
  for (const { from, to } of pairs) {
    if (Object.values(mapping).includes(to)) continue // a logical name already follows this edge
    if (Object.hasOwn(mapping, from)) {
      return { ok: false, error: `Target "${label}" already has an input named "${from}".` }
    }
    if (Object.hasOwn(mapping, to)) {
      return { ok: false, error: `Target "${label}" already has an input named "${to}".` }
    }
    mapping[from] = to
  }
  for (const [logical, current] of Object.entries(mapping)) {
    if (logical === current) delete mapping[logical]
  }
  // The post-rename edge names resolve to logical names through the mapping;
  // two edges resolving to one logical name would be an unbound or ambiguous
  // input at run time, so refuse before anything mutates.
  const logicalByEdge = new Map(Object.entries(mapping).map(([logical, current]) => [current, logical]))
  const edgeNames = incomingEdgeInputNames({
    targetNodeId: target.id,
    boundaryNodeId: affected.incomingTargetId,
    nodes: affected.incomingScope.nodes as unknown as SimpleNode[],
    edges: affected.incomingScope.edges as unknown as SimpleEdge[],
    submodels: affected.incomingScope.submodels,
  })
  if (affected.scope !== affected.incomingScope) {
    edgeNames.push(...incomingEdgeInputNames({
      targetNodeId: target.id,
      nodes: affected.scope.nodes as unknown as SimpleNode[],
      edges: affected.scope.edges as unknown as SimpleEdge[],
      submodels: affected.scope.submodels,
    }))
  }
  const seen = new Set<string>()
  for (const edgeName of edgeNames) {
    const logical = logicalByEdge.get(edgeName) ?? edgeName
    if (seen.has(logical)) {
      return { ok: false, error: `Target "${label}" already has an input named "${logical}".` }
    }
    seen.add(logical)
  }
  const nextConfig: Record<string, unknown> = { ...config }
  if (Object.keys(mapping).length === 0) delete nextConfig.input_mapping
  else nextConfig.input_mapping = mapping
  const unchanged =
    JSON.stringify(nextConfig.input_mapping ?? null) === JSON.stringify(config.input_mapping ?? null)
  if (unchanged) return null
  scopeChanges.set(target.id, nextConfig)
  changes.set(scope, scopeChanges)
  return null
}

function collectMappingChanges(
  affectedByScope: AffectedTargets,
): MappingChanges | NodeUpdatePlanFailure {
  const changes: MappingChanges = new Map()
  for (const targets of affectedByScope.values()) {
    for (const affected of targets.values()) {
      if (affected.target.data.nodeType === NODE_TYPES.OUTPUT) {
        const scopeChanges = changes.get(affected.scope) ?? new Map<string, Record<string, unknown>>()
        const config = (affected.target.data.config ?? {}) as Record<string, unknown>
        if (config.output_mapping !== undefined) {
          if (!Array.isArray(config.output_mapping)) return { ok: false, error: "Quote Response output_mapping must be a list." }
          const renames = new Map(affected.pairs.map(({ from, to }) => [from, to]))
          const destinations = new Set<string>()
          const mapping = []
          for (const entry of config.output_mapping) {
            if (!isPlainObject(entry) || typeof entry.source_port !== "string" || !entry.source_port) {
              return { ok: false, error: "Quote Response output_mapping entry requires source_port." }
            }
            const source_port = renames.get(entry.source_port) ?? entry.source_port
            const destination = JSON.stringify([entry.output_path, source_port])
            if (entry.enabled !== false) {
              if (destinations.has(destination)) {
                return { ok: false, error: `Quote Response "${String(affected.target.data.label)}" output mapping collides on "${source_port}".` }
              }
              destinations.add(destination)
            }
            mapping.push({ ...entry, source_port })
          }
          scopeChanges.set(affected.target.id, { ...config, output_mapping: mapping })
          changes.set(affected.scope, scopeChanges)
        }
      }
      if (affected.target.data.nodeType === NODE_TYPES.LIVE_SWITCH) {
        const failure = applyConfigMapping(
          changes,
          affected.scope,
          affected.target,
          "input_scenario_map",
          affected.pairs,
          true,
        )
        if (failure) return failure
      }
      const failure = applyConfigMapping(
        changes,
        affected.scope,
        affected.target,
        "input_mapping",
        affected.pairs,
        false,
      )
      if (failure) return failure
      const codeStepFailure = refuseCodeStepReadingRenamedInput(changes, affected)
      if (codeStepFailure) return codeStepFailure
      const bindingFailure = preserveCodedTransformBindings(changes, affected)
      if (bindingFailure) return bindingFailure
      const stepFailure = rewriteSteppedTransformInputs(changes, affected)
      if (stepFailure) return stepFailure
      for (const field of ["data_input", "banding_source", "analysis_input", "ratebook_input"] as const) {
        const scalarFailure = applyConfigMapping(changes, affected.scope, affected.target, field, affected.pairs, false)
        if (scalarFailure) return scalarFailure
      }
    }
  }

  return changes
}

function applyMappingChanges(changes: MappingChanges): void {
  for (const [scope, scopeChanges] of changes) {
    const mappedNodes = scope.nodes.map((node) => {
      const config = scopeChanges.get(node.id)
      return config ? { ...node, data: { ...node.data, config } } : node
    })
    scope.nodes.splice(0, scope.nodes.length, ...mappedNodes)
  }
}

function findInputCollision(affectedByScope: AffectedTargets): NodeUpdatePlanFailure | null {
  for (const targets of affectedByScope.values()) {
    for (const affected of targets.values()) {
      const collision = targetInputCollision(affected)
      if (collision !== null) {
        return {
          ok: false,
          error: `Target "${String(affected.target.data.label ?? affected.target.id)}" already has an input named "${collision}".`,
        }
      }
    }
  }
  return null
}

/**
 * Preserve authored consumer bindings when an identity refresh renames edges: each edge of
 * *next* that *previous* holds under the same id and endpoints, read under another input
 * name, moves what its target names that input by (a code's `input_mapping`, step
 * references, input selectors), as a rename of the input does. Boundary edits and paste
 * (whose *previous* is the copied nodes under their new ids, FEG-06) go through it.
 */
export function reconcileGraphInputBindings(
  previous: RenameGraphScope,
  next: RenameGraphScope,
): ({ ok: true } & RenameGraphScope) | NodeUpdatePlanFailure {
  const previousEdges = new Map(previous.edges.map((edge) => [edge.id, edge]))
  const previousNodes = new Map(previous.nodes.map((node) => [node.id, node]))
  const nextNodes = new Map(next.nodes.map((node) => [node.id, node]))
  const rebound: Array<{ edge: Edge; from: string; to: string }> = []
  for (const edge of next.edges) {
    const before = previousEdges.get(edge.id)
    if (
      !before || before.source !== edge.source || before.target !== edge.target
      || (before.sourceHandle ?? null) !== (edge.sourceHandle ?? null)
      || (before.targetHandle ?? null) !== (edge.targetHandle ?? null)
    ) continue
    const from = edgeInputName(
      before as unknown as SimpleEdge,
      previousNodes.get(before.source) as unknown as SimpleNode,
      previous.submodels,
    )
    const to = edgeInputName(
      edge as unknown as SimpleEdge,
      nextNodes.get(edge.source) as unknown as SimpleNode,
      next.submodels,
    )
    if (from !== to) rebound.push({ edge, from, to })
  }
  const scope = { nodes: [...next.nodes], edges: next.edges, submodels: next.submodels }
  const failure = reconcileConsumerBindings(scope, rebound)
  return failure ?? { ok: true, ...scope }
}

/**
 * The one rename transaction of a consumer's inputs: each rebound edge's target now reads
 * the input `from` named under `to`, so what the target calls it moves (a Quote Response's
 * `output_mapping`, a Source Switch's scenario map, an `input_mapping`, a coded Transform's
 * logical binding, stepped references, the Optimiser's and Optimiser Apply's input
 * selectors), every target checked for a name two inputs would share. A rename, an identity
 * refresh, a paste and an Edge Join insertion all go through it. *scope*'s nodes are
 * replaced in place; a failure names the target and the colliding name.
 */
export function reconcileConsumerBindings(
  scope: RenameGraphScope,
  rebound: readonly { edge: Edge; from: string; to: string }[],
): NodeUpdatePlanFailure | null {
  const affected = collectAffectedTargets(scope, rebound)
  const changes = collectMappingChanges(affected)
  if ("ok" in changes) return changes
  applyMappingChanges(changes)
  return findInputCollision(affected)
}

/**
 * Computes a complete selected-node graph update without mutating the supplied
 * graph, registry, or store. The caller owns request identity and commit.
 */
export function prepareNodeUpdate(input: PrepareNodeUpdateInput): PrepareNodeUpdateResult {
  if (input.readOnly) return { ok: false, error: "This pipeline document is read-only." }
  const previousNode = input.graph.nodes.find((node) => node.id === input.nodeId)
  if (!previousNode) {
    return { ok: false, error: `Cannot update missing node "${input.nodeId}".` }
  }

  const edgeResult = reconcileSourceEdges({ ...input, previousNode })
  if (!edgeResult.ok) return edgeResult

  // The definitions are read, never written: the plan replaces the root nodes it changes,
  // and every definition it leaves keeps its identity, which its digests are kept for.
  const rootScope: RenameGraphScope = {
    nodes: input.graph.nodes.map((node) => (
      node.id === input.nodeId ? { ...node, data: input.data } : node
    )),
    edges: edgeResult.edges,
    submodels: input.submodels,
  }
  const failure = reconcileConsumerBindings(rootScope, edgeResult.rebound)
  if (failure) return failure

  return {
    ok: true,
    nodeId: input.nodeId,
    data: input.data,
    nodes: rootScope.nodes,
    edges: rootScope.edges,
    submodels: input.submodels,
    removed: edgeResult.removed,
  }
}
