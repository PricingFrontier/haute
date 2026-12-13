import { describe, expect, it } from "vitest"
import { makeExecutionMetricsFixture } from "../../testSupport/executionMetricsFixture"
import {
  buildExecutionDiagnostic,
  buildExecutionFailureMessage,
  buildMemoryPressureDiagnostic,
  executionErrorDetailMessage,
  executionJobStatusFromReason,
  executionStrategyLocation,
  executionWarnings,
  executionTerminalReasonFromError,
  metricsNodeName,
  shouldShowMemoryPressureDiagnostic,
} from "../executionDiagnostics"
import { runtimeKey } from "../../test-utils/factories"

/** A submodel child under a key that is neither its id nor its label. */
const CHILD_KEY = "submodel_runtime/pricing/aggregate"
const CHILD = { occurrence: "pricing", node_id: "aggregate", label: "Claims by region" }

function warnedMetrics(overrides: Parameters<typeof makeExecutionMetricsFixture>[0]) {
  return makeExecutionMetricsFixture({
    execution_strategy: {
      schema_version: 1,
      status: "warned",
      strategy: "full-width-conservative",
      profile: "preview_eager",
      boundedness: "unbounded",
      reason_code: "materialisation_estimate_unavailable_conservative",
      detail_state: "available",
      boundaries: { state: "available", total_count: 0, items: [] },
      reasons: { state: "available", total_count: 0, items: [] },
      provenance: { state: "available", total_count: 0, items: [] },
      blocking_node_id: "aggregate",
      blocking_operator: "group_by",
      headroom_bytes: 2048,
      remediation: "Give this aggregation a bounded key set.",
    },
    ...overrides,
  })
}

describe("executionDiagnostics", () => {
  it("explains an adaptive Explore memory notice using clear units and labels", () => {
    const metrics = makeExecutionMetricsFixture({ profile: "explore_analysis" })
    Object.assign(metrics.memory_pressure_events[0], {
      threshold_percent: 50,
      rss_bytes: 11131 * 1024 ** 2,
      rss_limit_bytes: 22125.6 * 1024 ** 2,
      headroom_bytes: 10994.6 * 1024 ** 2,
      headroom_used_bytes: 11041.1 * 1024 ** 2,
      stage: "lazy_dataframe_cache_materialize",
      config_key: "adaptive:explore_analysis",
    })

    const diagnostic = buildMemoryPressureDiagnostic(metrics)

    expect(diagnostic?.message).toBe("Explore analysis reached 50% of its memory allowance.")
    expect(diagnostic?.details).toEqual([
      "Memory used: 10.9 GB; limit: 21.6 GB",
      "Memory remaining: 10.7 GB",
      "During: Caching the dataframe",
      "Limit source: set automatically from available RAM",
    ])
  })

  it("labels exceeded memory separately and retains an explicit limit setting", () => {
    const metrics = makeExecutionMetricsFixture()
    metrics.memory_pressure_events[0].headroom_bytes = -1024

    const diagnostic = buildMemoryPressureDiagnostic(metrics)

    expect(diagnostic?.details).toContain("Memory over limit: 1.0 KB")
    expect(diagnostic?.details).toContain("Limit source: HAUTE_PREVIEW_MEMORY_LIMIT_MB")
  })

  it("builds a concise memory-pressure summary with technical details", () => {
    const diagnostic = buildExecutionDiagnostic(makeExecutionMetricsFixture())

    expect(diagnostic?.message).toBe("Preview reached 75% of its memory allowance.")
    expect(diagnostic?.details).toContain("Memory used: 1.7 KB; limit: 2.9 KB")
    expect(diagnostic?.details).toContain("Memory remaining: 2.0 KB")
    expect(diagnostic?.details).toContain("During: Collecting results")
  })

  it("builds a warned strategy diagnostic naming the blocking node and reserved envelope", () => {
    const diagnostic = buildExecutionDiagnostic(warnedMetrics({ memory_pressure_events: [] }))

    expect(diagnostic?.kind).toBe("strategy")
    expect(diagnostic?.message).toBe("Execution ran without a memory estimate at 'aggregate' (group_by)")
    expect(diagnostic?.details).toContain("Reserved envelope 2.0 KB")
    expect(diagnostic?.details).toContain("Reason materialisation_estimate_unavailable_conservative")
    expect(diagnostic?.details).toContain("Remediation Give this aggregation a bounded key set.")
  })

  it.each([
    ["projected", "projected"],
    ["boundary", "materialisation-boundary"],
    ["boundary", "unprojected-streaming-boundary"],
    ["admitted_eager", "full-width-admitted-eager"],
    ["not_planned", "not-planned"],
  ] as const)("gives no diagnostic for a %s (%s) strategy without memory pressure", (status, strategy) => {
    const metrics = warnedMetrics({ memory_pressure_events: [] })
    if (!metrics.execution_strategy) throw new Error("the warned fixture has a strategy")
    Object.assign(metrics.execution_strategy, { status, strategy })

    expect(buildExecutionDiagnostic(metrics)).toBeNull()
  })

  it("names the blocking node by its label, and a submodel child with its occurrence", () => {
    const relabelled = warnedMetrics({
      memory_pressure_events: [],
      node_addresses: { aggregate: { occurrence: null, node_id: "aggregate", label: "Claims totals" } },
    })
    const relabelledDiagnostic = buildExecutionDiagnostic(relabelled)
    expect(relabelledDiagnostic?.message).toBe("Execution ran without a memory estimate at 'Claims totals' (group_by)")
    expect(relabelledDiagnostic?.details).toContain("Blocking node Claims totals")

    const child = warnedMetrics({ memory_pressure_events: [], node_addresses: { [CHILD_KEY]: CHILD } })
    if (!child.execution_strategy) throw new Error("the warned fixture has a strategy")
    child.execution_strategy.blocking_node_id = runtimeKey(CHILD_KEY)
    const childDiagnostic = buildExecutionDiagnostic(child)
    expect(childDiagnostic?.message).toBe("Execution ran without a memory estimate at 'Claims by region in pricing' (group_by)")
    expect(childDiagnostic?.details).toContain("Blocking node Claims by region in pricing")
    expect([childDiagnostic?.message, ...(childDiagnostic?.details ?? [])].join(" ")).not.toContain(CHILD_KEY)
  })

  it("names a node by its address in the metrics, never by its key", () => {
    const metrics = makeExecutionMetricsFixture({
      node_addresses: {
        join: { occurrence: null, node_id: "join", label: "Join claims" },
        [CHILD_KEY]: CHILD,
      },
    })

    expect(metricsNodeName(metrics, runtimeKey("join"))).toBe("Join claims")
    expect(metricsNodeName(metrics, runtimeKey(CHILD_KEY))).toBe("Claims by region in pricing")
    expect(metricsNodeName(metrics, runtimeKey("unaddressed"))).toBe("a node")
  })

  it("names a child with its occurrence's label from the occurrence's own address", () => {
    const key = "submodel_runtime/instance-17/aggregate"
    const metrics = makeExecutionMetricsFixture({
      node_addresses: {
        [key]: { occurrence: "instance-17", node_id: "aggregate", label: "Claims totals" },
        "instance-17": { occurrence: null, node_id: "instance-17", label: "Renewal pricing" },
      },
    })

    expect(metricsNodeName(metrics, runtimeKey(key))).toBe("Claims totals in Renewal pricing")
  })

  it("places a strategy's location at the blocking node's name, leaving out what it omits", () => {
    const metrics = warnedMetrics({ node_addresses: { [CHILD_KEY]: CHILD } })
    const strategy = metrics.execution_strategy
    if (!strategy) throw new Error("the warned fixture has a strategy")

    expect(executionStrategyLocation(strategy, metrics)).toBe(" at 'aggregate' (group_by)")
    expect(executionStrategyLocation({ ...strategy, blocking_node_id: runtimeKey(CHILD_KEY), blocking_operator: null }, metrics))
      .toBe(" at 'Claims by region in pricing'")
    expect(executionStrategyLocation({ ...strategy, blocking_node_id: null }, metrics)).toBe("")
  })

  it("lets memory pressure and terminal memory limits outrank a warned strategy", () => {
    const withoutPressure = warnedMetrics({ memory_pressure_events: [] })
    const withPressure = warnedMetrics({})

    expect(buildExecutionDiagnostic(withoutPressure)?.kind).toBe("strategy")
    expect(buildExecutionDiagnostic(withoutPressure)?.message).toBe(
      "Execution ran without a memory estimate at 'aggregate' (group_by)",
    )

    const pressureDiagnostic = buildExecutionDiagnostic(withPressure)
    expect(pressureDiagnostic?.kind).toBe("pressure")
    expect(pressureDiagnostic?.message).toBe("Preview reached 75% of its memory allowance.")

    expect(buildMemoryPressureDiagnostic(withoutPressure)).toBeNull()
    expect(buildMemoryPressureDiagnostic(withPressure)?.kind).toBe("pressure")

    expect(
      buildExecutionFailureMessage(
        "Stopped",
        warnedMetrics({ status: "memory_limited", terminal_reason: "memory_limited" }),
        { prefix: "Preview failed" },
      ),
    ).toBe("Preview failed: preview reached 75% of its memory allowance. Memory used: 1.7 KB; limit: 2.9 KB.")
  })

  it("marks the requested and blocking nodes as warned for a warned strategy", () => {
    expect(
      executionWarnings(warnedMetrics({ memory_pressure_events: [] })),
    ).toEqual({ requested: true, keys: ["aggregate"] })
  })

  it("marks the requested node and the pressured nodes as warned for memory pressure", () => {
    expect(executionWarnings(makeExecutionMetricsFixture())).toEqual({ requested: true, keys: ["score"] })
  })

  it("marks nothing as warned when no diagnostic implicates a node", () => {
    expect(executionWarnings(makeExecutionMetricsFixture({ memory_pressure_events: [] })))
      .toEqual({ requested: false, keys: [] })
    expect(executionWarnings(null)).toEqual({ requested: false, keys: [] })
  })

  it("implicates a relabelled submodel child by its key, not its label", () => {
    const metrics = warnedMetrics({ memory_pressure_events: [], node_addresses: { [CHILD_KEY]: CHILD } })
    if (!metrics.execution_strategy) throw new Error("the warned fixture has a strategy")
    metrics.execution_strategy.blocking_node_id = runtimeKey(CHILD_KEY)

    expect(executionWarnings(metrics)).toEqual({ requested: true, keys: [CHILD_KEY] })
  })

  it("marks the node that kept part of the pipeline full-width with the boundaries", () => {
    const metrics = makeExecutionMetricsFixture({
      memory_pressure_events: [],
      execution_strategy: {
        schema_version: 1,
        status: "boundary",
        strategy: "unprojected-streaming-boundary",
        profile: "preview_eager",
        boundedness: "bounded",
        reason_code: "unprojected_streaming_boundary",
        detail_state: "available",
        boundaries: {
          state: "available",
          total_count: 1,
          items: [{
            topological_rank: 0,
            node_id: "SaleJoin",
            operator: "edgeJoin",
            boundary_kind: "unprojected-streaming-boundary",
          }],
        },
        reasons: { state: "available", total_count: 0, items: [] },
        provenance: { state: "available", total_count: 0, items: [] },
        blocking_node_id: "SaleJoin",
        blocking_operator: "edgeJoin",
        projection_cause: {
          node_id: "fill_na",
          operator: "polars",
          kind: "input",
          reason_code: "polars_lineage_unsupported",
          message: "Polars code is outside the closed column-lineage model",
          total_count: 1,
          parent_node_id: "SaleJoin",
          operation: "with_columns",
        },
      },
    })

    expect(executionWarnings(metrics)).toEqual({ requested: true, keys: ["SaleJoin", "fill_na"] })
    // The preview's indicator shows a limited projection; the diagnostic banner does not.
    expect(buildExecutionDiagnostic(metrics)).toBeNull()
    expect(buildExecutionDiagnostic({
      ...metrics,
      memory_pressure_events: makeExecutionMetricsFixture().memory_pressure_events,
    })?.kind).toBe("pressure")

    const relabelled = makeExecutionMetricsFixture({
      ...metrics,
      node_addresses: {
        SaleJoin: { occurrence: null, node_id: "SaleJoin", label: "Sale join" },
        fill_na: { occurrence: "pricing", node_id: "fill_na", label: "Fill gaps" },
      },
    })
    expect(executionWarnings(relabelled)).toEqual({ requested: true, keys: ["SaleJoin", "fill_na"] })
  })

  it("lists a warned strategy's projection cause by the nodes' labels", () => {
    const projectionCause = {
      node_id: "fill_na",
      operator: "polars",
      kind: "input",
      reason_code: "polars_lineage_unsupported",
      message: "Polars code is outside the closed column-lineage model",
      total_count: 1,
      parent_node_id: "SaleJoin",
      operation: "with_columns",
    } as const
    const metrics = warnedMetrics({ memory_pressure_events: [] })
    if (!metrics.execution_strategy) throw new Error("the warned fixture has a strategy")
    const strategy = { ...metrics.execution_strategy, projection_cause: projectionCause }

    expect(buildExecutionDiagnostic(makeExecutionMetricsFixture({ ...metrics, execution_strategy: strategy }))?.details)
      .toContain("Projection cause fill_na (polars) from SaleJoin: polars_lineage_unsupported in with_columns; 1 total")
    expect(buildExecutionDiagnostic(makeExecutionMetricsFixture({
      ...metrics,
      execution_strategy: strategy,
      node_addresses: {
        SaleJoin: { occurrence: null, node_id: "SaleJoin", label: "Sale join" },
        fill_na: { occurrence: "pricing", node_id: "fill_na", label: "Fill gaps" },
      },
    }))?.details).toContain(
      "Projection cause Fill gaps in pricing (polars) from Sale join: polars_lineage_unsupported in with_columns; 1 total",
    )
  })

  it.each(["contract_error", "timed_out", "cancelled", "superseded"] as const)(
    "does not build a terminal memory-pressure banner for %s failures",
    (terminalReason) => {
      const diagnostic = buildExecutionDiagnostic(makeExecutionMetricsFixture({
        status: terminalReason,
        terminal_reason: terminalReason,
      }))

      expect(diagnostic).toBeNull()
    },
  )

  it.each(["contract_error", "timed_out", "cancelled", "superseded", "error"] as const)(
    "suppresses diagnostics for explicit %s terminal UI context",
    (status) => {
      const metrics = makeExecutionMetricsFixture({ status: "running", terminal_reason: null })

      expect(buildExecutionDiagnostic(metrics, { status })).toBeNull()
      expect(shouldShowMemoryPressureDiagnostic(metrics, { status })).toBe(false)
    },
  )

  it("preserves terminal memory-limited diagnostics", () => {
    const diagnostic = buildExecutionDiagnostic(makeExecutionMetricsFixture({
      status: "memory_limited",
      terminal_reason: "memory_limited",
    }))

    expect(diagnostic?.message).toBe("Preview reached 75% of its memory allowance.")
  })

  it("derives a useful memory-limited failure message from execution metrics", () => {
    const message = buildExecutionFailureMessage(
      "Stopped",
      makeExecutionMetricsFixture({ profile: "optimiser_solve", terminal_reason: "memory_limited" }),
      { prefix: "Auto range failed" },
    )

    expect(message).toBe(
      "Auto range failed: optimiser reached 75% of its memory allowance. Memory used: 1.7 KB; limit: 2.9 KB.",
    )
  })

  it("returns the base message when no memory-pressure diagnostic exists", () => {
    const message = buildExecutionFailureMessage(
      "Projection contract failed",
      makeExecutionMetricsFixture({
        memory_pressure_event_count: 0,
        retained_memory_pressure_event_count: 0,
        memory_pressure_events: [],
      }),
      { prefix: "Auto range failed", status: "memory_limited" },
    )

    expect(message).toBe("Projection contract failed")
  })

  it("keeps non-memory terminal failures even when retained memory pressure events exist", () => {
    const message = buildExecutionFailureMessage(
      "Fan-in projection contract does not cover columns required by the node.",
      makeExecutionMetricsFixture({ terminal_reason: "contract_error" }),
      { prefix: "Auto range failed", status: "contract_error", terminalReason: "contract_error" },
    )

    expect(message).toBe("Fan-in projection contract does not cover columns required by the node.")
  })

  it("does not infer memory-limited failure text from pressure events without a memory terminal signal", () => {
    const message = buildExecutionFailureMessage(
      "Projection contract failed",
      makeExecutionMetricsFixture({ terminal_reason: null }),
      { prefix: "Optimisation failed", status: "contract_error" },
    )

    expect(message).toBe("Projection contract failed")
  })

  it.each(["timed_out", "cancelled", "superseded"] as const)(
    "keeps %s terminal messages even when memory pressure was observed",
    (status) => {
      const message = buildExecutionFailureMessage(
        "Stopped for the original terminal reason",
        makeExecutionMetricsFixture({ terminal_reason: null }),
        { prefix: "Optimisation failed", status },
      )

      expect(message).toBe("Stopped for the original terminal reason")
    },
  )

  it("can derive memory-limited text from the explicit terminal status when metrics omit terminal_reason", () => {
    const message = buildExecutionFailureMessage(
      "Stopped",
      makeExecutionMetricsFixture({ profile: "optimiser_setup", terminal_reason: null }),
      { prefix: "Optimisation failed", status: "memory_limited" },
    )

    expect(message).toBe(
      "Optimisation failed: optimiser reached 75% of its memory allowance. Memory used: 1.7 KB; limit: 2.9 KB.",
    )
  })

  it("labels the solver session's profile as the optimiser", () => {
    const message = buildExecutionFailureMessage(
      "Stopped",
      makeExecutionMetricsFixture({ profile: "optimiser_solve", terminal_reason: null }),
      { prefix: "Optimisation failed", status: "memory_limited" },
    )

    expect(message).toContain("Optimisation failed: optimiser reached")
  })

  it("normalises admission memory_limit details to memory_limited terminal state", () => {
    const error = {
      rawDetail: {
        error_code: "memory_limit",
        reason: "rss_exceeds_memory_limit",
        execution_metrics: makeExecutionMetricsFixture({
          terminal_reason: null,
        }),
      },
    }

    expect(executionTerminalReasonFromError(error)).toBe("memory_limited")
    expect(executionJobStatusFromReason("memory_limit")).toBe("memory_limited")
  })

  describe("memory-limit error details", () => {
    const GB = 1024 ** 3
    const reduce = "To reduce the memory it needs, filter rows or drop columns earlier in the pipeline."

    it.each([
      [
        "a worker crash that looks memory-limited",
        { reason: "worker_may_have_exceeded_memory_limit" },
        `The process running this stopped abruptly, most likely because it ran out of memory. ${reduce}`,
      ],
      [
        "an exhausted worker",
        { reason: "worker_memory_exhausted" },
        `This ran out of memory before it finished. ${reduce}`,
      ],
      [
        "an unknown reason",
        { reason: "something_new" },
        `This ran out of memory before it finished. ${reduce}`,
      ],
      [
        "a worker over its RSS limit",
        { reason: "worker_rss_limit_exceeded", rss_bytes: 4.5 * GB, rss_limit_bytes: 4 * GB },
        `This used 4.5 GB of memory, over its 4.0 GB limit. ${reduce}`,
      ],
      [
        "a run over its growth allowance",
        { reason: "rss_exceeds_memory_limit", memory_limit_bytes: 4 * GB, rss_bytes: 9 * GB },
        `This needed more than its 4.0 GB memory allowance. ${reduce}`,
      ],
      [
        "a run over its growth allowance without byte values",
        { reason: "rss_exceeds_memory_limit" },
        `This needed more than its memory allowance. ${reduce}`,
      ],
      [
        "a run that reached the process limit",
        {
          reason: "process_rss_limit_exceeded",
          memory_limit_bytes: 16 * GB,
          rss_bytes: 12.5 * GB,
          baseline_rss_bytes: GB,
          rss_limit_bytes: 12 * GB,
        },
        `Haute reached its 12.0 GB process memory limit while running this. ${reduce}`,
      ],
      [
        "an admission refused at the process limit",
        {
          reason: "process_rss_limit_exceeded",
          rss_at_admission_bytes: 11 * GB,
          process_rss_limit_bytes: 12 * GB,
        },
        "There isn't enough free memory to start this: Haute is already using 11.0 GB of its 12.0 GB process memory limit.",
      ],
      [
        "an admission refused by in-flight work",
        { reason: "in_flight_memory_budget_exceeded", rss_at_admission_bytes: GB },
        "Another job is running. Try again when it finishes.",
      ],
      [
        "an admission refused by a running auto range",
        {
          reason: "in_flight_memory_budget_exceeded",
          in_flight_operations: ["optimiser_solve:frontier_auto_range"],
        },
        "Another job is running (Auto range). Try again when it finishes.",
      ],
      [
        "an admission refused by several jobs, one of them unnamed",
        {
          reason: "in_flight_memory_budget_exceeded",
          in_flight_operations: [
            "optimiser_solve:optimiser_solve",
            "training_prep:training_job",
            "lazy_sink:some_internal_step",
            "optimiser_solve:optimiser_solve_worker",
          ],
        },
        "Another job is running (Optimisation, Model training). Try again when it finishes.",
      ],
      [
        "an unenforceable native cap",
        { reason: "native_memory_cap_unavailable" },
        "This can't run because Haute can't enforce its memory limit on this machine.",
      ],
      [
        "an unavailable memory sampler",
        { reason: "memory_sampler_unavailable" },
        "Haute stopped this because it couldn't measure its memory use.",
      ],
    ])("renders %s in plain language", (_label, fields, expected) => {
      const error = { rawDetail: { error_code: "memory_limit", operation: "pipeline_preview", ...fields } }

      expect(executionErrorDetailMessage(error)).toBe(expected)
    })

    it("keeps an authored message on a memory-limit detail", () => {
      const error = {
        rawDetail: {
          error_code: "memory_limit",
          reason: "rss_exceeds_memory_limit",
          message: "Auto-range exceeded its memory budget.",
        },
      }

      expect(executionErrorDetailMessage(error)).toBe("Auto-range exceeded its memory budget.")
    })

    it("names the node whose cached data is unreadable, and both remedies", () => {
      // A corrupt generation used to reach the user as the store's own text,
      // which named no node, so they could not tell whose cache to press.
      const error = {
        rawDetail: {
          error_code: "snapshot_corrupt",
          node_id: "B",
          node_label: "Banding",
          message:
            "The cached data for 'Banding' is unreadable. Refresh that node to rebuild it, "
            + "or clear it to run without a cache.",
        },
      }

      const message = executionErrorDetailMessage(error)
      expect(message).toContain("Banding")
      expect(message).toMatch(/refresh/i)
      expect(message).toMatch(/clear it/i)
    })
  })
})
