import { describe, expect, it } from "vitest"
import type { Edge } from "@xyflow/react"
import {
  isPipelineConnectionValid,
  validatePipelineConnection,
} from "../connectionValidation"
import type { SimpleNode } from "../../panels/editors/_shared"
import { NODE_TYPES, type NodeTypeValue } from "../nodeTypes"
import { SUBMODEL_INPUT_HANDLE } from "../flowHandles"

const node = (
  id: string,
  label: string,
  nodeType: NodeTypeValue = NODE_TYPES.POLARS,
): SimpleNode => ({
  id,
  type: nodeType,
  data: {
    label,
    description: "",
    nodeType,
    config: {},
    _defaultInputName: id,
    _sourceHandleInputNames: {},
  },
})

const apiInput = (id: string, frame = "quotes"): SimpleNode => ({
  ...node(id, id, NODE_TYPES.API_INPUT),
  data: {
    label: id,
    description: "",
    nodeType: NODE_TYPES.API_INPUT,
    config: {
      tables: [{
        path: `$[:].${frame}`,
        label: frame,
        emit: true,
        columns: [{ name: "id", selected: true }],
      }],
    },
    _defaultInputName: null,
    _sourceHandleInputNames: { [frame]: frame },
  },
})

const definition = (child: SimpleNode) => ({
  definitionId: "definition_pricing",
  file: "modules/pricing.py",
  graph: { nodes: [child], edges: [] },
  inputPorts: [{
    name: "policy",
    targets: [{ nodeId: child.id, handleId: null }],
  }],
  outputPorts: [],
})

const occurrence = (copy = false) => {
  const alias = copy ? "pricing_copy" : "pricing"
  return {
    ...node(alias, alias, NODE_TYPES.SUBMODEL),
    data: {
      label: alias,
      description: "",
      nodeType: NODE_TYPES.SUBMODEL,
      config: {
        definition_id: "definition_pricing",
        alias,
        ...(copy ? { instance_of: "pricing" } : {}),
      },
    },
  }
}

describe("connection validation", () => {
  it("offers only unbound inputs for a differently named frame and accepts the picked unrouted port", () => {
    const source = apiInput("api", "quotes")
    const copy = occurrence(true)
    const submodels = { definition_pricing: { ...definition(node("prepare", "Prepare")), inputPorts: [
      { name: "policy", targets: [] }, { name: "rates", targets: [] }, { name: "claims", targets: [] },
    ] } }
    const edges = [{ id: "filled", source: "upstream", target: copy.id, targetHandle: "in__rates" }]
    const connection = { source: source.id, sourceHandle: "quotes", target: copy.id, targetHandle: SUBMODEL_INPUT_HANDLE }
    expect(validatePipelineConnection(connection, [source, copy], edges, submodels)).toEqual({ ok: true, inputChoices: ["policy", "claims"] })
    expect(validatePipelineConnection({ ...connection, targetHandle: "in__claims" }, [source, copy], edges, submodels)).toEqual({ ok: true })
    expect(validatePipelineConnection(connection, [source, copy], ["policy", "rates", "claims"].map((name) => ({ id: name, source: "upstream", target: copy.id, targetHandle: `in__${name}` })), submodels)).toMatchObject({ ok: false, reason: { message: "Every input of pricing_copy is connected" } })
  })
  it("rejects self loops", () => {
    const item = node("one", "One")
    expect(isPipelineConnectionValid({
      source: item.id,
      target: item.id,
      sourceHandle: null,
      targetHandle: null,
    }, [item], [])).toBe(false)
  })

  it.each([
    ["two", ["loop_a", "loop_b"]],
    ["three", ["loop_a", "loop_b", "loop_c"]],
  ])("refuses an edge that closes a loop of %s", (_size, chain) => {
    const nodes = ["enriched", ...chain].map((id) => node(id, id))
    const edges = nodes.slice(1).map((item, index) => ({ id: `e${index}`, source: nodes[index].id, target: item.id }))
    const last = chain[chain.length - 1]
    const closing = { source: last, target: "loop_a", sourceHandle: null, targetHandle: null }
    expect(validatePipelineConnection(closing, nodes, edges)).toEqual(
      { ok: false, reason: { kind: "invalid-connection", message: "that connection would create a cycle" } },
    )
    // An edge between the same nodes that runs with the chain makes no loop.
    expect(validatePipelineConnection({ ...closing, source: "enriched", target: last }, nodes, edges).ok).toBe(true)
  })

  it("allows a canonical public input", () => {
    const api = apiInput("api")
    const submodel = occurrence()
    const child = node("prepare", "Prepare")
    expect(validatePipelineConnection({
      source: api.id,
      target: submodel.id,
      sourceHandle: "quotes",
      targetHandle: "in__policy",
    }, [api, submodel], [], { definition_pricing: definition(child) }))
      .toEqual({ ok: true })
  })

  it("maps a matching frame through the one generic socket on owners and copies", () => {
    const api = apiInput("api", "policy")
    const owner = occurrence()
    const copy = occurrence(true)
    const child = node("prepare", "Prepare")
    const submodels = { definition_pricing: definition(child) }
    const connection = {
      source: api.id,
      sourceHandle: "policy",
      targetHandle: SUBMODEL_INPUT_HANDLE,
    }

    expect(validatePipelineConnection({
      ...connection,
      target: owner.id,
    }, [api, owner], [], submodels)).toEqual({ ok: true })
    expect(validatePipelineConnection({
      ...connection,
      target: copy.id,
    }, [api, copy], [], submodels)).toEqual({ ok: true })
  })

  it("mints an owner input and binds a differently named frame to an existing copy input", () => {
    const api = apiInput("api", "quotes")
    const owner = occurrence()
    const copy = occurrence(true)
    const child = node("prepare", "Prepare")
    const submodels = { definition_pricing: definition(child) }
    const connection = {
      source: api.id,
      sourceHandle: "quotes",
      targetHandle: SUBMODEL_INPUT_HANDLE,
    }

    expect(validatePipelineConnection({
      ...connection,
      target: owner.id,
    }, [api, owner], [], submodels)).toEqual({ ok: true })
    expect(validatePipelineConnection({
      ...connection,
      target: copy.id,
    }, [api, copy], [], submodels)).toEqual({ ok: true })
  })

  it("rejects a second generic binding to the same declared frame", () => {
    const api = apiInput("api", "policy")
    const upstream = node("upstream", "Upstream")
    const submodel = occurrence()
    const child = node("prepare", "Prepare")
    const edges: Edge[] = [{
      id: "existing",
      source: upstream.id,
      target: submodel.id,
      sourceHandle: null,
      targetHandle: "in__policy",
    }]
    expect(validatePipelineConnection({
      source: api.id,
      target: submodel.id,
      sourceHandle: "policy",
      targetHandle: SUBMODEL_INPUT_HANDLE,
    }, [api, upstream, submodel], edges, {
      definition_pricing: definition(child),
    })).toEqual({
      ok: false,
      reason: { kind: "duplicate-input-name", inputName: "policy" },
    })
  })

  it("rejects invalid submodel definitions with duplicate port names", () => {
    const api = apiInput("api", "policy")
    const submodel = occurrence()
    const child = node("prepare", "Prepare")
    const base = definition(child)
    const duplicate = {
      ...base,
      inputPorts: [
        ...base.inputPorts,
        {
          name: "policy",
          targets: [{ nodeId: child.id, handleId: "copy" }],
        },
      ],
    }
    expect(validatePipelineConnection({
      source: api.id,
      target: submodel.id,
      sourceHandle: "policy",
      targetHandle: SUBMODEL_INPUT_HANDLE,
    }, [api, submodel], [], { definition_pricing: duplicate })).toEqual({
      ok: false,
      reason: {
        kind: "invalid-connection",
        message: "Canonical submodel definition is unavailable",
      },
    })
  })

  it("rejects a second binding to the same canonical public input", () => {
    const api = apiInput("api")
    const upstream = node("upstream", "Upstream")
    const submodel = occurrence()
    const child = node("prepare", "Prepare")
    const edges: Edge[] = [{
      id: "existing",
      source: upstream.id,
      target: submodel.id,
      sourceHandle: null,
      targetHandle: "in__policy",
    }]
    expect(validatePipelineConnection({
      source: api.id,
      target: submodel.id,
      sourceHandle: "quotes",
      targetHandle: "in__policy",
    }, [api, upstream, submodel], edges, {
      definition_pricing: definition(child),
    })).toEqual({
      ok: false,
      reason: { kind: "duplicate-input-name", inputName: "policy" },
    })
  })

  it("rejects an undeclared canonical public handle", () => {
    const api = apiInput("api")
    const submodel = occurrence()
    const child = node("prepare", "Prepare")
    expect(validatePipelineConnection({
      source: api.id,
      target: submodel.id,
      sourceHandle: "quotes",
      targetHandle: "in__unknown",
    }, [api, submodel], [], { definition_pricing: definition(child) }))
      .toMatchObject({ ok: false })
  })
})

describe("a Workbench Output's tables", () => {
  const workbenchOutput = node("response", "response", NODE_TYPES.WORKBENCH_OUTPUT)
  // The newest fetch of the workbench's tables, whose response tables are its ports.
  const workbench = {
    tables: [],
    sample: {},
    previousTables: [], responseTables: [
      { name: "pricing", side: "output" as const, port: "pricing_output", rows: "one" as const, columns: [{ name: "premium", type: "float" as const, decimal_places: null }], key: null, null_key: null, index_kind: null, previous: false, index_values: [], reference: null },
      { name: "layers", side: "output" as const, port: "layers_output", rows: "many" as const, columns: [{ name: "layer", type: "int" as const, decimal_places: null }], key: null, null_key: null, index_kind: null, previous: false, index_values: [], reference: null },
    ],
    fetch: 1,
  }
  const priced = node("priced", "priced")
  const layered = node("layered", "layered")
  const nodes = [workbenchOutput, priced, layered]
  const filled: Edge[] = [{
    id: "filled",
    source: priced.id,
    target: workbenchOutput.id,
    sourceHandle: null,
    targetHandle: "pricing_output",
  }]
  const connect = (source: string, targetHandle: string | null, edges: Edge[] = [], fetched: typeof workbench | null = workbench) =>
    validatePipelineConnection(
      { source, target: workbenchOutput.id, sourceHandle: null, targetHandle },
      nodes,
      edges,
      undefined,
      fetched,
    )
  const refused = (message: string) => ({ ok: false, reason: { kind: "invalid-connection", message } })

  it("takes a connection on a table's port", () => {
    expect(connect(priced.id, "pricing_output")).toEqual({ ok: true })
    expect(connect(layered.id, "layers_output", filled)).toEqual({ ok: true })
    // A port is the table's side, never its bare name.
    expect(connect(layered.id, "layers", filled)).toEqual(refused("Connect to one of response's tables"))
  })

  it("refuses a connection on no table, on a filled table, or from a node that fills another", () => {
    expect(connect(priced.id, null)).toEqual(refused("Connect to one of response's tables"))
    expect(connect(priced.id, "renamed")).toEqual(refused("Connect to one of response's tables"))
    // Before the first fetch lands it has no port.
    expect(connect(priced.id, "pricing_output", [], null)).toEqual(refused("Connect to one of response's tables"))
    expect(connect(layered.id, "pricing_output", filled)).toEqual(
      refused("pricing_output is already filled by priced"),
    )
    expect(connect(priced.id, "layers_output", filled)).toEqual(
      refused("priced already fills pricing_output; a node fills one table"),
    )
  })
})
