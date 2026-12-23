import type { Edge, Node } from "@xyflow/react"
import { describe, expect, it } from "vitest"

import { NODE_TYPES } from "../nodeTypes"
import {
  prepareNodeUpdate,
  reconcileGraphInputBindings,
  type NodeUpdatePlanFailure,
  type PreparedNodeUpdate,
} from "../nodeUpdatePlan"
import useGraphStore from "../../stores/useGraphStore"
import type { WorkbenchTable } from "../../api/types"

const RESERVED = new Set(["class", "for"])

describe("occurrence output identities", () => {
  it.each([0, 1])("renames response mappings with a disabled duplicate in position %s", (disabledIndex) => {
    const source = makeNode("source", "old", NODE_TYPES.POLARS)
    const outputMapping = [
      { source_port: "old", source_column: "x", output_path: "$.x", enabled: disabledIndex !== 0 },
      { source_port: "new", source_column: "y", output_path: "$.x", enabled: disabledIndex !== 1 },
    ]
    const response = makeNode("response", "response", NODE_TYPES.OUTPUT, { output_mapping: outputMapping })
    const input = {
      nodeId: source.id, data: renamedData(source, "new"), refreshSourceIdentity: true, readOnly: false,
      graph: { nodes: [source, response], edges: [makeEdge("e", source.id, response.id, null, "old")] },
      submodels: {}, workbench: null, reservedApiInputFrameLabels: RESERVED,
    }
    const before = structuredClone(input)
    const result = prepareNodeUpdate(input)
    expect(result.ok).toBe(true)
    if (!result.ok) throw new Error(result.error)
    expect(result.nodes[1].data.config).toEqual({
      output_mapping: outputMapping.map((entry) => ({ ...entry, source_port: "new" })),
    })
    expect(input).toEqual(before)
  })

  it.each(["rename", "add output", "remove output"])("reconciles %s and all consumers in one undoable edit", (edit) => {
    const from = edit === "remove output" ? "copy_premium" : "copy"
    const to = edit === "rename" ? "renamed" : edit === "add output" ? "copy_premium" : "copy"
    const source = makeNode("copy", "copy", NODE_TYPES.SUBMODEL, { definition_id: "pricing", alias: "copy", instance_of: "owner" })
    source.data._sourceHandleInputNames = { out__premium: from }
    const response = makeNode("response", "response", NODE_TYPES.OUTPUT, {
      output_mapping: [{ source_port: from, source_column: "premium", output_path: "$.premium" }],
    })
    const coded = makeNode("coded", "coded", NODE_TYPES.POLARS, { code: `df = ${from}` })
    const stepped = makeNode("stepped", "stepped", NODE_TYPES.POLARS, { steps: [{ kind: "source", input: from }] })
    const previous = { nodes: [source, response, coded, stepped], edges: [response, coded, stepped].map((n) => makeEdge(n.id, "copy", n.id, "out__premium", from)), submodels: {} }
    const data = { ...source.data, label: edit === "rename" ? "renamed" : "copy", _sourceHandleInputNames: { out__premium: to } }
    const next: typeof previous = { ...previous, nodes: previous.nodes.map((n) => n.id === "copy" ? { ...n, data } : n), edges: previous.edges.map((e) => ({ ...e, data: { _inputName: to } })) }
    const result = edit === "rename" ? prepareNodeUpdate({
      nodeId: "copy", data, refreshSourceIdentity: true, readOnly: false,
      graph: previous, submodels: {}, workbench: null, reservedApiInputFrameLabels: RESERVED,
    }) : reconcileGraphInputBindings(previous, next)
    expect(result.ok).toBe(true)
    if (!result.ok) throw new Error(result.error)
    expect(result.nodes.find((n) => n.id === "response")?.data.config).toEqual({
      output_mapping: [{ source_port: to, source_column: "premium", output_path: "$.premium" }],
    })
    expect(result.nodes.find((n) => n.id === "coded")?.data.config).toMatchObject({ input_mapping: { [from]: to } })
    expect(result.nodes.find((n) => n.id === "stepped")?.data.config).toEqual({ steps: [{ kind: "source", input: to }] })
    useGraphStore.setState({ ...previous, undoStack: [], redoStack: [] })
    useGraphStore.getState().setNodesAndEdgesAndSubmodels(result.nodes, result.edges, result.submodels)
    expect(useGraphStore.getState().undoStack).toHaveLength(1)
    useGraphStore.getState().undo()
    expect(useGraphStore.getState().nodes).toEqual(previous.nodes)
    expect(useGraphStore.getState().edges).toEqual(previous.edges)
    useGraphStore.getState().redo()
    expect(useGraphStore.getState().nodes).toEqual(result.nodes)
    expect(useGraphStore.getState().edges).toEqual(result.edges)

    const collision = structuredClone(next)
    collision.nodes.find((node) => node.id === "response")!.data.config = {
      output_mapping: [
        { source_port: from, source_column: "premium", output_path: "$.premium" },
        { source_port: to, source_column: "other", output_path: "$.premium" },
      ],
    }
    const beforeCollision = structuredClone(collision)
    expect(reconcileGraphInputBindings(previous, collision)).toMatchObject({ ok: false, error: expect.stringMatching(/mapping.*collid/i) })
    expect(collision).toEqual(beforeCollision)

    const competing = makeNode("competing", to, NODE_TYPES.POLARS)
    const duplicateInput = { ...next, nodes: [...next.nodes, competing], edges: [...next.edges, makeEdge("compete", competing.id, "coded", null, to)] }
    expect(reconcileGraphInputBindings(previous, duplicateInput)).toMatchObject({ ok: false, error: expect.stringContaining(to) })
  })

  it.each([NODE_TYPES.POLARS, NODE_TYPES.API_INPUT])("reconciles a %s rename in response mappings and refuses a collision", (type) => {
    const source = makeNode("source", "old", type, type === NODE_TYPES.API_INPUT ? { tables: [table("old", true)] } : {})
    source.data._sourceHandleInputNames = { old: "old" }
    const response = makeNode("response", "response", NODE_TYPES.OUTPUT, {
      output_mapping: [{ source_port: "old", source_column: "x", output_path: "$.x" }],
    })
    const nextData = type === NODE_TYPES.API_INPUT
      ? { ...source.data, config: { tables: [{ ...table("new", true), path: "$[:].old" }] }, _sourceHandleInputNames: { new: "new" } }
      : renamedData(source, "new")
    const input = { nodeId: source.id, data: nextData, refreshSourceIdentity: true, readOnly: false,
      graph: { nodes: [source, response], edges: [makeEdge("e", source.id, response.id, type === NODE_TYPES.API_INPUT ? "old" : null, "old")] },
      submodels: {}, workbench: null, reservedApiInputFrameLabels: RESERVED }
    const result = prepareNodeUpdate(input)
    expect(result.ok).toBe(true)
    if (!result.ok) throw new Error(result.error)
    expect(result.nodes[1].data.config).toEqual({ output_mapping: [{ source_port: "new", source_column: "x", output_path: "$.x" }] })
    response.data.config = { output_mapping: [
      { source_port: "old", source_column: "x", output_path: "$.x" },
      { source_port: "new", source_column: "y", output_path: "$.x" },
    ] }
    const before = structuredClone(input)
    expect(prepareNodeUpdate(input)).toMatchObject({ ok: false, error: expect.stringMatching(/mapping.*collid/i) })
    expect(input).toEqual(before)
  })
})

function sanitizeIdentifier(label: string): string {
  return label.trim().replace(/[\s-]+/g, "_")
}

function renamedData(node: Node, newLabel: string): Record<string, unknown> {
  const sanitized = sanitizeIdentifier(newLabel)
  return {
    ...node.data,
    label: newLabel,
    _functionName: sanitized,
    _defaultInputName: sanitized,
    _sourceHandleInputNames: {},
  }
}

function makeNode(
  id: string,
  label: string,
  nodeType: string,
  config: Record<string, unknown> = {},
): Node {
  const sanitized = sanitizeIdentifier(label)
  return {
    id,
    type: nodeType,
    position: { x: 0, y: 0 },
    data: {
      label,
      nodeType,
      config,
      _functionName: sanitized,
      _defaultInputName: sanitized,
      _sourceHandleInputNames: {},
    },
  }
}

function makeEdge(
  id: string,
  source: string,
  target: string,
  sourceHandle: string | null = null,
  inputName?: string,
): Edge {
  return {
    id,
    source,
    target,
    sourceHandle,
    targetHandle: null,
    ...(inputName ? { data: { _inputName: inputName } } : {}),
  }
}

const table = (
  label: string,
  emit: boolean,
  columns: Array<Record<string, unknown>> = [{ name: "c", selected: true }],
) => ({
  path: `$[:].${label}`,
  label,
  emit,
  columns,
})

describe("prepareNodeUpdate rename stable bindings", () => {
  it("1. coded consumer gains the binding on rename", () => {
    const src = makeNode("src", "src", NODE_TYPES.POLARS)
    const consumer = makeNode("consumer", "Consumer", NODE_TYPES.POLARS, {
      code: 'df = src.select("v")',
    })
    const edge = makeEdge("e1", "src", "consumer", null, "src")

    const result = prepareNodeUpdate({
      nodeId: "src",
      data: renamedData(src, "Renamed Src"),
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes: [src, consumer], edges: [edge] },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(true)
    const prepared = result as PreparedNodeUpdate
    const targetNode = prepared.nodes.find((n) => n.id === "consumer")
    expect(targetNode?.data.config).toEqual({
      code: 'df = src.select("v")',
      input_mapping: { src: "Renamed_Src" },
    })
    const updatedEdge = prepared.edges.find((e) => e.id === "e1")
    expect(updatedEdge?.data?._inputName).toBe("Renamed_Src")
  })

  it("2. uncoded consumer does not gain a mapping when code is empty or absent", () => {
    const src = makeNode("src", "src", NODE_TYPES.POLARS)
    const uncodedEmpty = makeNode("consumer_empty", "Consumer Empty", NODE_TYPES.POLARS, {
      code: "",
    })
    const uncodedAbsent = makeNode("consumer_absent", "Consumer Absent", NODE_TYPES.POLARS, {})
    const edge1 = makeEdge("e1", "src", "consumer_empty", null, "src")
    const edge2 = makeEdge("e2", "src", "consumer_absent", null, "src")

    const result = prepareNodeUpdate({
      nodeId: "src",
      data: renamedData(src, "Renamed Src"),
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes: [src, uncodedEmpty, uncodedAbsent], edges: [edge1, edge2] },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(true)
    const prepared = result as PreparedNodeUpdate
    const targetEmpty = prepared.nodes.find((n) => n.id === "consumer_empty")
    expect((targetEmpty?.data.config as Record<string, unknown>).input_mapping).toBeUndefined()
    const targetAbsent = prepared.nodes.find((n) => n.id === "consumer_absent")
    expect((targetAbsent?.data.config as Record<string, unknown>).input_mapping).toBeUndefined()
  })

  it("3. existing mapping value rewritten, logical kept", () => {
    const src = makeNode("src", "src", NODE_TYPES.POLARS)
    const consumer = makeNode("consumer", "Consumer", NODE_TYPES.POLARS, {
      code: 'df = raw.select("v")',
      input_mapping: { raw: "src" },
    })
    const edge = makeEdge("e1", "src", "consumer", null, "src")

    const result = prepareNodeUpdate({
      nodeId: "src",
      data: renamedData(src, "Renamed Src"),
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes: [src, consumer], edges: [edge] },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(true)
    const prepared = result as PreparedNodeUpdate
    const targetNode = prepared.nodes.find((n) => n.id === "consumer")
    expect(targetNode?.data.config).toEqual({
      code: 'df = raw.select("v")',
      input_mapping: { raw: "Renamed_Src" },
    })
  })

  it("4. renaming back removes the identity entry", () => {
    const src = makeNode("src", "Renamed Src", NODE_TYPES.POLARS)
    const consumer = makeNode("consumer", "Consumer", NODE_TYPES.POLARS, {
      code: 'df = src.select("v")',
      input_mapping: { src: "Renamed_Src" },
    })
    const edge = makeEdge("e1", "src", "consumer", null, "Renamed_Src")

    const result = prepareNodeUpdate({
      nodeId: "src",
      data: renamedData(src, "src"),
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes: [src, consumer], edges: [edge] },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(true)
    const prepared = result as PreparedNodeUpdate
    const targetNode = prepared.nodes.find((n) => n.id === "consumer")
    expect((targetNode?.data.config as Record<string, unknown>).input_mapping).toBeUndefined()
    expect(targetNode?.data.config).toEqual({
      code: 'df = src.select("v")',
    })
  })

  it("5. two coded consumers both gain binding while uncoded does not", () => {
    const src = makeNode("src", "src", NODE_TYPES.POLARS)
    const consumer1 = makeNode("c1", "Consumer 1", NODE_TYPES.POLARS, {
      code: 'df = src.select("v1")',
    })
    const consumer2 = makeNode("c2", "Consumer 2", NODE_TYPES.POLARS, {
      code: 'df = src.select("v2")',
    })
    const consumer3 = makeNode("c3", "Consumer 3", NODE_TYPES.POLARS, {})
    const edge1 = makeEdge("e1", "src", "c1", null, "src")
    const edge2 = makeEdge("e2", "src", "c2", null, "src")
    const edge3 = makeEdge("e3", "src", "c3", null, "src")

    const result = prepareNodeUpdate({
      nodeId: "src",
      data: renamedData(src, "Renamed Src"),
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes: [src, consumer1, consumer2, consumer3], edges: [edge1, edge2, edge3] },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(true)
    const prepared = result as PreparedNodeUpdate
    expect((prepared.nodes.find((n) => n.id === "c1")?.data.config as Record<string, unknown>).input_mapping)
      .toEqual({ src: "Renamed_Src" })
    expect((prepared.nodes.find((n) => n.id === "c2")?.data.config as Record<string, unknown>).input_mapping)
      .toEqual({ src: "Renamed_Src" })
    expect((prepared.nodes.find((n) => n.id === "c3")?.data.config as Record<string, unknown>).input_mapping)
      .toBeUndefined()
  })

  it("6. collision rejected when rename collides with another input without mutating graph", () => {
    const src = makeNode("src", "src", NODE_TYPES.POLARS)
    const other = makeNode("other", "other", NODE_TYPES.POLARS)
    const consumer = makeNode("consumer", "Consumer", NODE_TYPES.POLARS, {
      code: 'df = src.join(other, on="id")',
    })
    const edgeSrc = makeEdge("e_src", "src", "consumer", null, "src")
    const edgeOther = makeEdge("e_other", "other", "consumer", null, "other")
    const nodes = [src, other, consumer]
    const edges = [edgeSrc, edgeOther]
    const nodesBefore = JSON.stringify(nodes)
    const edgesBefore = JSON.stringify(edges)

    const result = prepareNodeUpdate({
      nodeId: "src",
      data: renamedData(src, "other"),
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes, edges },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(false)
    const failure = result as NodeUpdatePlanFailure
    expect(failure.error).toContain("Consumer")
    expect(failure.error).toContain("other")
    expect(JSON.stringify(nodes)).toBe(nodesBefore)
    expect(JSON.stringify(edges)).toBe(edgesBefore)
  })

  it("7. logical collision rejected when logical name is already bound", () => {
    const third = makeNode("third", "third", NODE_TYPES.POLARS)
    const src = makeNode("src", "src", NODE_TYPES.POLARS)
    const consumer = makeNode("consumer", "Consumer", NODE_TYPES.POLARS, {
      code: 'df = other.join(src, on="id")',
      input_mapping: { other: "third" },
    })
    const edgeThird = makeEdge("e_third", "third", "consumer", null, "third")
    const edgeSrc = makeEdge("e_src", "src", "consumer", null, "src")

    const result = prepareNodeUpdate({
      nodeId: "src",
      data: renamedData(src, "other"),
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes: [third, src, consumer], edges: [edgeThird, edgeSrc] },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(false)
    const failure = result as NodeUpdatePlanFailure
    expect(failure.error).toContain("Consumer")
    expect(failure.error).toContain("other")
  })

  it("8. API-frame rename reaches the rule and binds logical name", () => {
    const api = makeNode("api_0", "Quotes", NODE_TYPES.API_INPUT, {
      tables: [table("policies", true)],
    })
    api.data._sourceHandleInputNames = { policies: "policies" }
    const consumer = makeNode("consumer", "Consumer", NODE_TYPES.POLARS, {
      code: 'df = policies.select("c")',
    })
    const edge = makeEdge("e1", "api_0", "consumer", "policies", "policies")

    const updatedApiData: Record<string, unknown> = {
      ...api.data,
      config: {
        tables: [{ ...table("policies", true), label: "quotes" }],
      },
      _sourceHandleInputNames: { quotes: "quotes" },
    }

    const result = prepareNodeUpdate({
      nodeId: "api_0",
      data: updatedApiData,
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes: [api, consumer], edges: [edge] },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(true)
    const prepared = result as PreparedNodeUpdate
    const targetNode = prepared.nodes.find((n) => n.id === "consumer")
    expect(targetNode?.data.config).toEqual({
      code: 'df = policies.select("c")',
      input_mapping: { policies: "quotes" },
    })
  })

  it("10. sanitised label uses identity identifier in binding", () => {
    const src = makeNode("src", "src", NODE_TYPES.POLARS)
    const consumer = makeNode("consumer", "Consumer", NODE_TYPES.POLARS, {
      code: 'df = src.select("v")',
    })
    const edge = makeEdge("e1", "src", "consumer", null, "src")

    const result = prepareNodeUpdate({
      nodeId: "src",
      data: renamedData(src, "My Source 2"),
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes: [src, consumer], edges: [edge] },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(true)
    const prepared = result as PreparedNodeUpdate
    const targetNode = prepared.nodes.find((n) => n.id === "consumer")
    expect(targetNode?.data.config).toEqual({
      code: 'df = src.select("v")',
      input_mapping: { src: "My_Source_2" },
    })
  })

  // A Load File's free code names its inputs as a Transform's does.
  it("11. coded Load File consumer gains the binding on rename", () => {
    const src = makeNode("src", "src", NODE_TYPES.POLARS)
    const consumer = makeNode("consumer", "Loader", NODE_TYPES.EXTERNAL_FILE, {
      code: "df = df.join(src, on='k')",
    })
    const edge = makeEdge("e1", "src", "consumer", null, "src")

    const result = prepareNodeUpdate({
      nodeId: "src",
      data: renamedData(src, "Renamed Src"),
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes: [src, consumer], edges: [edge] },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(true)
    const prepared = result as PreparedNodeUpdate
    expect(prepared.nodes.find((n) => n.id === "consumer")?.data.config).toEqual({
      code: "df = df.join(src, on='k')",
      input_mapping: { src: "Renamed_Src" },
    })
  })
})

describe("prepareNodeUpdate on a workbench node", () => {
  // Its ports are the tables the workbench store fetched, of which an update of the node
  // changes only the previous version's (specs/workbench): useWorkbenchConnections holds its
  // connections to the rest.
  const port = (name: string, previous: boolean): WorkbenchTable => ({
    name, side: "input", port: `${previous ? "previous_" : ""}${name}_input`, rows: "one", columns: [{ name: "state", type: "str", decimal_places: null }],
    key: null, null_key: null, index_kind: null, index_values: [], reference: null, previous,
  })

  it("drops the connections to the previous version's ports with Previous version, and leaves the rest, a gone table's included", () => {
    const input = makeNode("workbench", "workbench", NODE_TYPES.WORKBENCH_INPUT, { previous_version: true })
    const priced = makeNode("priced", "priced", NODE_TYPES.POLARS)
    const kept = makeEdge("e_now", "workbench", "priced", "policy_input", "policy_input")
    const gone = makeEdge("e_gone", "workbench", "priced", "claims_input", "claims_input")
    const before = makeEdge("e_before", "workbench", "priced", "previous_policy_input", "previous_policy_input")
    const update = (previousVersion: boolean) => prepareNodeUpdate({
      nodeId: "workbench",
      data: { ...input.data, config: { previous_version: previousVersion } },
      refreshSourceIdentity: false,
      readOnly: false,
      graph: { nodes: [input, priced], edges: [kept, before, gone] },
      submodels: {},
      reservedApiInputFrameLabels: RESERVED,
      workbench: { tables: [port("policy", false)], previousTables: [port("policy", true)], sample: {}, responseTables: [], fetch: 1 },
    }) as PreparedNodeUpdate

    expect(update(false).edges.map((edge) => edge.id)).toEqual(["e_now", "e_gone"])
    expect(update(false).removed).toEqual([{ edge: before, sourceHandle: "previous_policy_input" }])
    expect(update(true).removed).toEqual([])
  })

  it.each([
    [NODE_TYPES.WORKBENCH_INPUT, { id: "e_out", source: "workbench", target: "priced", sourceHandle: "policy", targetHandle: null }],
    [NODE_TYPES.WORKBENCH_OUTPUT, { id: "e_in", source: "priced", target: "workbench", sourceHandle: null, targetHandle: "pricing_output" }],
  ])("removes none of a %s's connections", (nodeType, connection) => {
    const workbench = makeNode("workbench", "workbench", nodeType)
    const priced = makeNode("priced", "priced", NODE_TYPES.POLARS)

    const result = prepareNodeUpdate({
      nodeId: "workbench",
      data: { ...workbench.data, description: "Quotes from the sheets" },
      refreshSourceIdentity: true,
      readOnly: false,
      graph: { nodes: [workbench, priced], edges: [connection] },
      submodels: {},
      workbench: null, reservedApiInputFrameLabels: RESERVED,
    })

    expect(result.ok).toBe(true)
    const prepared = result as PreparedNodeUpdate
    expect(prepared.edges.map((edge) => edge.id)).toEqual([connection.id])
    expect(prepared.removed).toEqual([])
  })
})
