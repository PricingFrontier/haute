import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import {
  makeCanonicalGraph,
  makeCanonicalNode,
  makePreviewResponse as makeCompletePreviewResponse,
  makeTraceResult,
  nodeTarget,
  preparedGraph,
} from "../../test-utils/factories"
import { loadUiContractFixture } from "../../testSupport/uiContractFixtures"
import { apiErrorMessage } from "../errors"
import {
  ApiError,
  ApiTimeoutError,
  ForeignAnswerError,
  ServerUnreachableError,
  post,
  request,
  sendKeyed,
  SESSION_BOOTSTRAP_TIMEOUT_MS,
  getPreviewProgress,
  HAUTE_SESSION_EXPIRED_EVENT,
  bootstrapHauteSession,
  loadPipeline,
  previewNode,
  estimateOptimiserSolve,
  previewInputs,
  previewRecoveryNode,
  savePipeline,
  traceCell,
  resolveOutputDestination,
  writeOutput,
  buildInputCache,
  getInputCacheJob,
  cancelInputCacheJob,
  getInputCacheStatus,
  clearInputCache,
  fetchSchema,
  trainModel,
  solveOptimiser,
  listFiles,
  createSubmodel,
  createNodeInstance,
  dissolveSubmodel,
  loadSubmodel,
  getMlflowDestinations,
  getExperiments,
  getRuns,
  getTrainStatus,
  cancelTrain,
  estimateTrainingRam,
  getWarehouses,
  getCatalogs,
  gitArchiveBranch,
  gitDeleteBranch,
  getMilestones,
  getVersionLabels,
  getMilestoneSaves,
  getPendingSaves,
  getGitGraph,
  commitMilestone,
  getWorkingBranches,
  getGitRemotes,
  getGitRemoteAccess,
  gitPush,
  gitSetCiSecrets,
  gitSignIn,
  gitFastForward,
  gitPipelineSignIn,
  gitBranchAway,
  restoreBranch,
  undeleteBranch,
  getWorkingBranch,
  setWorkingBranch,
  setGitIdentity,
  setGitPrefs,
  getCommitPipeline,
  getCommitContext,
  createWorkingBranch,
  restoreVersion,
  retryInterruptedGit,
  listUtilityFiles,
  readUtilityFile,
  createUtilityFile,
  updateUtilityFile,
  deleteUtilityFile,
  applyRemoveBrokenConnection,
  applyRemoveUnavailableNode,
  getPipelineSettings,
  patchPipelineSettings,
  getMlflowSettings,
  putMlflowSettings,
  testMlflowConnection,
} from "../client"
import { sentHeld } from "../../testSupport/keyedWrites"
import { makeExecutionMetricsFixture } from "../../testSupport/executionMetricsFixture"
import { makeGitWorkingBranch, makeInputCacheSnapshot, makeWriteOutput } from "../../test-utils/factories"
import { makePipelineEditorDocument } from "../../testSupport/pipelineDocumentFixture"

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

let mockFetch: ReturnType<typeof vi.fn>

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? "OK" : "Error",
    headers: new Headers(headers),
    json: () => Promise.resolve(body),
  })
}

const DOCUMENT_FINGERPRINT = "doc-fp"

/** A pipeline load response: the document plus the fingerprint header the server names. */
function pipelineResponse(body: unknown) {
  return jsonResponse(body, 200, { "x-haute-document-fingerprint": DOCUMENT_FINGERPRINT })
}

function errorResponse(status: number, body?: unknown) {
  return Promise.resolve({
    ok: false,
    status,
    statusText: "Error",
    json: body !== undefined
      ? () => Promise.resolve(body)
      : () => Promise.reject(new Error("no body")),
  })
}

const dummyGraph = {
  nodes: [{
    id: "n1",
    type: "polars",
    position: { x: 0, y: 0 },
    data: { nodeType: "polars" },
  }],
  edges: [],
  preserved_blocks: [],
  source_revision: "revision-graph",
}

/** The same graph, sent to a function that runs the pipeline. */
const preparedDummyGraph = preparedGraph(dummyGraph)

function makePreviewResponse() {
  return makeCompletePreviewResponse({
    row_count: 1,
    column_count: 1,
    columns: [{ name: "x", dtype: "Int64" }],
    available_columns: [{ name: "x", dtype: "Int64" }],
    preview: [{ x: 1 }],
  })
}

function makeSavePipelineResponse() {
  return {
    status: "saved",
    file: "pipe.py",
    pipeline_name: "test",
    source_revision: "revision-save",
    document_fingerprint: "fingerprint-save",
    saved_parts: [],
    warnings: [],
    git_sha: null,
    identity_required: false,
    uncaptured: [],
  }
}

function makeTraceResponse() {
  return {
    status: "ok",
    trace: makeTraceResult({
      target_node_id: "n1",
      row_index: 0,
      column: null,
      output_value: 1,
      steps: [],
      row_id_column: null,
      row_id_value: null,
      total_nodes_in_pipeline: 1,
      nodes_in_trace: 1,
      execution_ms: 0,
      waterfall: null,
      omissions: [],
      correlation_diagnostics: [],
      generated_at: "2026-07-23T12:00:00+00:00",
      pipeline_source: null,
      execution_origin: "fresh_execution",
    }),
  }
}

function makeSchemaResponse() {
  return {
    path: "data/example.parquet",
    columns: [],
    row_count: 1,
    row_count_estimated: false,
    column_count: 0,
    preview: [],
  }
}

function makeTrainResponse(overrides: Record<string, unknown> = {}) {
  return {
    status: "started",
    job_id: "job-1",
    diagnostic_metrics: {},
    final_test_metrics: {},
    feature_importance: [],
    model_path: "",
    development_rows: 0,
    final_test_rows: 0,
    diagnostics_set: "development",
    features: [],
    cat_features: [],
    error: null,
    best_iteration: null,
    loss_history: [],
    loss_history_truncated: false,
    validation_loss_history: [],
    validation_loss_history_truncated: false,
    double_lift: [],
    shap_summary: [],
    shap_beeswarm: [],
    shap_curves: [],
    shap_link: null,
    feature_importance_loss: [],
    ave_per_feature: [],
    residuals_histogram: [],
    residuals_stats: {},
    actual_vs_predicted: [],
    lorenz_curve: [],
    lorenz_curve_perfect: [],
    pdp_data: [],
    warning: null,
    total_source_rows: null,
    glm_coefficients: [],
    glm_relativities: [],
    glm_fit_statistics: {},
    glm_inference: null,
    glm_smooth_terms: [],
    glm_regularization: null,
    ebm_terms: [],
    tboost_tables: null,
    diagnostics_errors: [],
    feature_selection: null,
    final_tree_count: null,
    fit_evidence: null,
    ...overrides,
  }
}

function makeTrainStatusResponse(overrides: Record<string, unknown> = {}) {
  return {
    status: "running",
    progress: 0.1,
    message: "working",
    iteration: 1,
    total_iterations: 10,
    train_loss: {},
    train_loss_history: [],
    train_loss_history_truncated: false,
    elapsed_seconds: 1,
    result: null,
    warning: null,
    terminal_reason: null,
    execution_metrics: null,
    feature_selection: null,
    error_code: null,
    http_status_code: null,
    error_detail: null,
    worker_remote_traceback: null,
    phase: null,
    trial_index: null,
    trial_count: null,
    fold_index: null,
    fold_count: null,
    completed_fits: null,
    total_fits: null,
    best_objective: null,
    export_receipts: { mlflow: [], model_files: [] },
    ...overrides,
  }
}

function makeSubmodelCreateResponse(overrides: Record<string, unknown> = {}) {
  return {
    status: "ok",
    submodel_file: "pricing.py",
    parent_file: "main.py",
    source_revision: "revision-create",
    moved: [],
    graph: makeCanonicalGraph({ nodes: [makeCanonicalNode("n1")], source_revision: "revision-create" }),
    ...overrides,
  }
}

function makeSubmodelGraphResponse(overrides: Record<string, unknown> = {}) {
  return {
    status: "ok",
    submodel_name: "pricing",
    definition_id: "definition_pricing",
    submodel_file: "modules/pricing.py",
    graph: makeCanonicalGraph({ nodes: [makeCanonicalNode("n1")] }),
    ...overrides,
  }
}

function makeDissolveSubmodelResponse(overrides: Record<string, unknown> = {}) {
  return {
    status: "ok",
    instance_id: "pricing",
    definition_id: "definition_pricing",
    source_revision: "revision-dissolve",
    moved: [],
    graph: makeCanonicalGraph({ nodes: [makeCanonicalNode("n1")], source_revision: "revision-dissolve" }),
    ...overrides,
  }
}

function makeTrainEstimateResponse(overrides: Record<string, unknown> = {}) {
  return {
    total_rows: 1000,
    safe_row_limit: 5000,
    estimated_mb: 12.5,
    training_mb: 25,
    available_mb: 512,
    bytes_per_row: 256, fixed_mb: 0,
    was_downsampled: false,
    unbounded_join_node_ids: [],
    fit_mode: "in_memory",
    warning: null,
    gpu_vram_estimated_mb: null, gpu_vram_rows: null,
    gpu_vram_available_mb: null,
    gpu_warning: null,
    unavailable: null,
    node_addresses: {},
    ...overrides,
  }
}

function makeSolveOptimiserResponse(overrides: Record<string, unknown> = {}) {
  return {
    status: "started",
    job_id: "opt-job-1",
    error: null,
    ...overrides,
  }
}

function makeWorkingBranchResponse(overrides: Record<string, unknown> = {}) {
  return {
    working_branch: "dev",
    state: "ready",
    errors: [],
    current_branch: "dev-save",
    last_save_sha: "abc1234",
    eligible_branches: ["dev"],
    identity_set: true,
    user_name: "Test User",
    user_email: "test@example.com",
    head_sha: "abc1234def5678",
    storage: "unsupported",
    storage_remote: null,
    storage_forked_from: null,
    sync: null,
    storage_bind: null,
    broken_pairs: [],
    lock_notice: null,
    ci_lock_offer: false,
    ...overrides,
  }
}


// ---------------------------------------------------------------------------
// Setup / Teardown
// ---------------------------------------------------------------------------

beforeEach(() => {
  mockFetch = vi.fn()
  globalThis.fetch = mockFetch as unknown as typeof fetch
})
afterEach(() => {
  vi.restoreAllMocks()
})
// ═══════════════════════════════════════════════════════════════════════════
// request() core function — tested through loadPipeline (a GET wrapper that also reads the fingerprint header)
// ═══════════════════════════════════════════════════════════════════════════

describe("request() core via loadPipeline", () => {
  it("makes a GET request to the correct URL", async () => {
    mockFetch.mockReturnValue(pipelineResponse({
      nodes: [], edges: [], preserved_blocks: [], source_revision: null,
    }))
    await loadPipeline()
    expect(mockFetch).toHaveBeenCalledTimes(1)
    const [url] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/pipeline")
  })

  it("uses browser-managed same-origin credentials", async () => {
    mockFetch.mockReturnValue(pipelineResponse({
      nodes: [], edges: [], preserved_blocks: [], source_revision: null,
    }))

    await loadPipeline()

    const [, options] = mockFetch.mock.calls[0]
    expect(options.credentials).toBe("same-origin")
  })

  it("bootstraps one HttpOnly-cookie session for concurrent callers", async () => {
    mockFetch.mockReturnValue(jsonResponse({ ok: true }))

    await Promise.all([
      bootstrapHauteSession(true),
      bootstrapHauteSession(true),
    ])

    expect(mockFetch).toHaveBeenCalledTimes(1)
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/session/bootstrap",
      expect.objectContaining({
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
      }),
    )
    const [, options] = mockFetch.mock.calls[0]
    expect(options.headers).toBeUndefined()
    expect(options.body).toBeUndefined()
  })

  it("queues a forced refresh behind an in-flight normal bootstrap", async () => {
    let resolveNormal!: (response: Response) => void
    mockFetch
      .mockReturnValueOnce(errorResponse(503, { detail: "reset bootstrap state" }))
      .mockImplementationOnce(() => new Promise<Response>((resolve) => {
        resolveNormal = resolve
      }))
      .mockReturnValueOnce(jsonResponse({ ok: true }))

    await expect(bootstrapHauteSession(true)).rejects.toThrow(ApiError)
    const normalBootstrap = bootstrapHauteSession()
    const forcedRefresh = bootstrapHauteSession(true)

    expect(mockFetch).toHaveBeenCalledTimes(2)
    resolveNormal(await jsonResponse({ ok: true }) as Response)
    await normalBootstrap
    await forcedRefresh

    expect(mockFetch).toHaveBeenCalledTimes(3)
    expect(mockFetch.mock.calls[2][0]).toBe("/api/session/bootstrap")
  })

  it("gives up on a bootstrap the server never answers at its deadline, aborting the request", async () => {
    vi.useFakeTimers()
    try {
      let signal: AbortSignal | undefined
      mockFetch.mockImplementationOnce((_url: string, init: RequestInit) => {
        signal = init.signal ?? undefined
        return new Promise<Response>((_, reject) => {
          signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")))
        })
      })
      const bootstrap = bootstrapHauteSession(true)
      const outcome = expect(bootstrap).rejects.toThrow(ApiTimeoutError)
      await vi.advanceTimersByTimeAsync(SESSION_BOOTSTRAP_TIMEOUT_MS)
      await outcome
      expect(signal?.aborted).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })

  it("retries a normal bootstrap after a forced refresh fails", async () => {
    mockFetch
      .mockReturnValueOnce(jsonResponse({ ok: true }))
      .mockReturnValueOnce(errorResponse(503, { detail: "temporarily unavailable" }))
      .mockReturnValueOnce(jsonResponse({ ok: true }))

    await bootstrapHauteSession(true)
    await expect(bootstrapHauteSession(true)).rejects.toThrow(ApiError)
    await bootstrapHauteSession()

    expect(mockFetch).toHaveBeenCalledTimes(3)
  })

  it("does not ask again once a session is established", async () => {
    mockFetch.mockReturnValue(jsonResponse({ ok: true }))

    await bootstrapHauteSession(true)
    expect(mockFetch).toHaveBeenCalledTimes(1)

    // The cookie is already held. Callers guard themselves with a bootstrap,
    // so asking again would put a round trip in front of every one of them.
    await bootstrapHauteSession()
    await bootstrapHauteSession()

    expect(mockFetch).toHaveBeenCalledTimes(1)
  })

  it("returns parsed JSON on success", async () => {
    const data = {
      nodes: [{ id: "1" }],
      edges: [],
      preserved_blocks: [],
      source_revision: null,
    }
    mockFetch.mockReturnValue(pipelineResponse(data))
    const result = await loadPipeline()
    expect(result).toEqual({ document: data, documentFingerprint: DOCUMENT_FINGERPRINT })
  })

  it("rejects a pipeline load that names no document fingerprint, without retrying", async () => {
    mockFetch.mockReturnValue(jsonResponse({ nodes: [], edges: [] }))
    await expect(loadPipeline()).rejects.toThrow(
      "loadPipeline: response has no x-haute-document-fingerprint header",
    )
    expect(mockFetch).toHaveBeenCalledTimes(1)
  })

  it("returns an unknown-node-shaped payload unchanged for recovery ingestion", async () => {
    const data = {
      nodes: [{
        id: "legacy",
        type: "removedNodeType",
        position: { x: 0, y: 0 },
        data: { label: "Legacy", nodeType: "removedNodeType" },
      }],
      edges: [],
    }
    mockFetch.mockReturnValue(pipelineResponse(data))
    await expect(loadPipeline()).resolves.toEqual({
      document: data,
      documentFingerprint: DOCUMENT_FINGERPRINT,
    })
  })

  it("throws ApiError with status and detail on 4xx response", async () => {
    mockFetch.mockReturnValue(errorResponse(422, { detail: "Validation failed" }))
    await expect(loadPipeline()).rejects.toThrow(ApiError)
    try {
      await loadPipeline()
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError)
      expect((err as ApiError).status).toBe(422)
      expect((err as ApiError).detail).toBe("Validation failed")
    }
  })

  it("emits a session-expired event for local session token mismatches", async () => {
    const listener = vi.fn()
    window.addEventListener(HAUTE_SESSION_EXPIRED_EVENT, listener)
    mockFetch.mockReturnValue(errorResponse(403, {
      detail: "Missing or invalid Haute session token",
    }))

    await expect(getMlflowDestinations(false)).rejects.toThrow(ApiError)

    expect(listener).toHaveBeenCalledTimes(1)
    const event = listener.mock.calls[0][0] as CustomEvent<{ reason: string }>
    expect(event.detail.reason).toBe("Missing or invalid Haute session token")

    window.removeEventListener(HAUTE_SESSION_EXPIRED_EVENT, listener)
  })

  it("throws ApiError with status and detail on 5xx response", async () => {
    mockFetch.mockReturnValue(errorResponse(500, { detail: "Internal server error" }))
    await expect(loadPipeline()).rejects.toThrow(ApiError)
  })

  const pipelineSettingsBody = {
    path: ".haute/pipeline-settings.json",
    settings: {
      chunk_rows: null,
      caching: false,
      cache_size_gb: null,
      preview_memory_gb: 8,
      kept_free_gb: null,
      in_memory: null,
      pipeline_time_limit_minutes: null,
      modelling_time_limit_minutes: null,
      optimisation_time_limit_minutes: null,
    },
    automatic: {
      chunk_rows: 500_000,
      caching: true,
      cache_size_gb: 20,
      preview_memory_gb: 10.3,
      kept_free_gb: 2,
      in_memory: false,
      pipeline_time_limit_minutes: 30,
      modelling_time_limit_minutes: 60,
      optimisation_time_limit_minutes: null,
    },
  }

  it("getPipelineSettings issues a GET and parses the response", async () => {
    mockFetch.mockReturnValue(jsonResponse(pipelineSettingsBody))

    const result = await getPipelineSettings()

    const [url, init] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/pipeline-settings")
    expect(init?.method ?? "GET").toBe("GET")
    expect(result.settings.preview_memory_gb).toBe(8)
    expect(result.automatic.optimisation_time_limit_minutes).toBeNull()
  })

  it("getPipelineSettings rejects a malformed response", async () => {
    mockFetch.mockReturnValue(
      jsonResponse({
        ...pipelineSettingsBody,
        settings: { ...pipelineSettingsBody.settings, caching: "no" },
      }),
    )
    await expect(getPipelineSettings()).rejects.toThrow(
      /PipelineSettingsResponse: invalid contract at \/settings\/caching/,
    )
    mockFetch.mockReturnValue(jsonResponse({ settings: pipelineSettingsBody.settings }))
    await expect(getPipelineSettings()).rejects.toThrow(/PipelineSettingsResponse: invalid contract/)
  })

  it("patchPipelineSettings sends only the changed keys and parses the response", async () => {
    mockFetch.mockReturnValue(jsonResponse(pipelineSettingsBody))

    const result = await patchPipelineSettings({ preview_memory_gb: 8, chunk_rows: null })

    const [url, init] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/pipeline-settings")
    expect(init.method).toBe("PATCH")
    expect(JSON.parse(init.body as string)).toEqual({ preview_memory_gb: 8, chunk_rows: null })
    expect(result.settings.caching).toBe(false)
  })

  it("putMlflowSettings issues a PUT with the JSON payload and parses the response", async () => {
    const settingsBody = {
      section_present: true,
      tracking_uri: "http://localhost:5000",
      folder: "team-runs",
      resolved_folder: "C:/proj/team-runs",
      detail: "",
    }
    mockFetch.mockReturnValue(jsonResponse(settingsBody))

    const result = await putMlflowSettings({
      tracking_uri: "http://localhost:5000",
      folder: "team-runs",
    })

    const [url, init] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/mlflow/settings")
    expect(init.method).toBe("PUT")
    expect(JSON.parse(init.body as string)).toEqual({
      tracking_uri: "http://localhost:5000",
      folder: "team-runs",
    })
    expect(result.resolved_folder).toBe("C:/proj/team-runs")
  })

  it("getMlflowSettings issues a GET and parses the response", async () => {
    mockFetch.mockReturnValue(jsonResponse({
      section_present: false,
      tracking_uri: "",
      folder: "",
      resolved_folder: "C:/proj/mlruns",
      detail: "",
    }))

    const result = await getMlflowSettings()

    const [url, init] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/mlflow/settings")
    expect(init?.method ?? "GET").toBe("GET")
    expect(result.resolved_folder).toBe("C:/proj/mlruns")
  })

  it("testMlflowConnection POSTs the candidate payload and parses the result", async () => {
    mockFetch.mockReturnValue(jsonResponse({ ok: true, category: "", detail: "" }))

    const result = await testMlflowConnection({
      destination: "server",
      tracking_uri: "http://localhost:6000",
    })

    const [url, init] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/mlflow/test-connection")
    expect(init.method).toBe("POST")
    expect(JSON.parse(init.body as string)).toEqual({
      destination: "server",
      tracking_uri: "http://localhost:6000",
    })
    expect(result.ok).toBe(true)
  })

  it("getExperiments scopes discovery to the requested destination", async () => {
    mockFetch.mockReturnValue(jsonResponse([{ experiment_id: "1", name: "pricing" }]))

    await getExperiments("local")

    const [url] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/mlflow/experiments?destination=local")
  })

  it("getRuns omits the destination param for the local folder", async () => {
    mockFetch.mockReturnValue(jsonResponse([]))

    await getRuns("1", "optimiser", "")

    const [url] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/mlflow/runs?experiment_id=1&artifact_filter=optimiser")
    expect(url).not.toContain("destination")
  })

  it("uses statusText as detail when an error's body is not JSON", async () => {
    mockFetch.mockReturnValue(errorResponse(500))
    const err = await getMlflowDestinations(false).catch((error: unknown) => error)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).detail).toBe("Error")
  })

  it("says a request that got no answer could not reach the server, not the browser's words", async () => {
    mockFetch.mockRejectedValue(new TypeError("Failed to fetch"))
    const error = await getMlflowDestinations(false).catch((err: unknown) => err)
    expect(error).toBeInstanceOf(ServerUnreachableError)
    expect(apiErrorMessage(error)).toBe("Haute's server could not be reached.")
    // The browser's own words stay for the console.
    expect((error as Error).cause).toEqual(new TypeError("Failed to fetch"))
  })

  it("passes AbortController signal to fetch", async () => {
    mockFetch.mockReturnValue(pipelineResponse({
      nodes: [], edges: [], preserved_blocks: [], source_revision: null,
    }))
    await loadPipeline()
    const [, options] = mockFetch.mock.calls[0]
    expect(options.signal).toBeInstanceOf(AbortSignal)
  })

  it("loadPipeline surfaces 404 instead of inventing an empty graph", async () => {
    mockFetch.mockReturnValue(errorResponse(404, { detail: "Not found" }))
    await expect(loadPipeline()).rejects.toMatchObject({
      name: "ApiError",
      status: 404,
      detail: "Not found",
    })
  })
})
// ═══════════════════════════════════════════════════════════════════════════
// POST requests — tested through specific endpoints
// ═══════════════════════════════════════════════════════════════════════════

// ═══════════════════════════════════════════════════════════════════════════
// Per-endpoint contract tests
// ═══════════════════════════════════════════════════════════════════════════

describe("endpoint contracts", () => {
  beforeEach(() => {
    mockFetch.mockImplementation((url: string) => {
      if (url === "/api/pipeline/preview") return jsonResponse(makePreviewResponse())
      if (url === "/api/pipeline/recovery-preview") return jsonResponse(makePreviewResponse())
      if (url === "/api/pipeline/save") return jsonResponse(makeSavePipelineResponse())
      if (url === "/api/pipeline/write-output") return jsonResponse({ status: "ok", message: "Written", row_count: 3, path: "out.parquet", format: "parquet" })
      if (url === "/api/pipeline/trace") return jsonResponse(makeTraceResponse())
      if (url.startsWith("/api/schema")) return jsonResponse(makeSchemaResponse())
      if (url === "/api/modelling/train") return jsonResponse(makeTrainResponse())
      if (url === "/api/modelling/train/status/job-123") return jsonResponse(makeTrainStatusResponse())
      if (url === "/api/modelling/train/cancel/job-123") return jsonResponse(makeTrainStatusResponse({ status: "cancelled", terminal_reason: "cancelled" }))
      if (url === "/api/modelling/estimate") return jsonResponse(makeTrainEstimateResponse())
      if (url === "/api/optimiser/solve") return jsonResponse(makeSolveOptimiserResponse())
      if (url === "/api/submodel/create") return jsonResponse(makeSubmodelCreateResponse())
      if (url === "/api/submodel/dissolve") return jsonResponse(makeDissolveSubmodelResponse())
      if (url.startsWith("/api/submodel/pricing?")) return jsonResponse(makeSubmodelGraphResponse())
      if (url === "/api/databricks/warehouses") return jsonResponse({ warehouses: [] })
      if (url === "/api/databricks/catalogs") return jsonResponse({ catalogs: [] })
      return jsonResponse({})
    })
  })

  it("previewNode sends the caller's request id so it can poll its progress", async () => {
    await previewNode({ graph: preparedGraph({ nodes: [], edges: [] }), target: nodeTarget("n1"), rowLimit: 5, requestId: "req-1" })

    const [, init] = mockFetch.mock.calls.find(([url]) => url === "/api/pipeline/preview")!
    expect(JSON.parse(init.body as string).request_id).toBe("req-1")
  })

  it("getPreviewProgress reads a running request and an idle one as nothing to show", async () => {
    mockFetch.mockReturnValueOnce(jsonResponse({ request_id: "req-1", phase: "running", done: 1, total: 2, label: "Caching join" }))
    await expect(getPreviewProgress("req-1")).resolves.toEqual({
      request_id: "req-1", phase: "running", done: 1, total: 2, label: "Caching join",
    })
    expect(mockFetch.mock.calls.at(-1)?.[0]).toBe("/api/pipeline/preview/progress/req-1")

    mockFetch.mockReturnValueOnce(jsonResponse({ request_id: "req-1", phase: "idle", done: null, total: null, label: null }))
    await expect(getPreviewProgress("req-1")).resolves.toBeNull()
  })

  it("getPreviewProgress reads no status as an absence: a 404 is a failed poll", async () => {
    mockFetch.mockReturnValueOnce(jsonResponse({ detail: "Not Found" }, 404))
    await expect(getPreviewProgress("req-1")).rejects.toMatchObject({ status: 404 })
  })

  it("previewNode posts to /api/pipeline/preview with correct body", async () => {
    await previewNode({ graph: preparedDummyGraph, target: nodeTarget("node1"), rowLimit: 50, source: "live" })
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/pipeline/preview")
    expect(opts.method).toBe("POST")
    const body = JSON.parse(opts.body)
    expect(body.graph).toEqual(dummyGraph)
    expect(body.target).toEqual({ kind: "node", occurrence: null, node_id: "node1", port_label: null })
    expect(body).not.toHaveProperty("node_id")
    expect(body.row_limit).toBe(50)
    expect(body.source).toBe("live")
  })

  it("previewRecoveryNode sends the recovery fence and optional frame context", async () => {
    await previewRecoveryNode({
      sourceFile: "rating/main.py",
      sourceRevision: "revision-2",
      targetRecoveryId: "transform@12",
      rowLimit: 50,
      source: "staging",
      requestedPreviewColumns: ["premium"],
      portLabel: "rated",
      timeout: 2_000,
    })
    await previewRecoveryNode({
      sourceFile: "rating/main.py",
      sourceRevision: "revision-2",
      targetRecoveryId: "transform@12",
      rowLimit: 50,
    })

    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/pipeline/recovery-preview")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({
      source_file: "rating/main.py",
      source_revision: "revision-2",
      target_recovery_id: "transform@12",
      row_limit: 50,
      source: "staging",
      requested_preview_columns: ["premium"],
      port_label: "rated",
    })
    expect(JSON.parse(mockFetch.mock.calls[1][1].body)).toEqual({
      source_file: "rating/main.py",
      source_revision: "revision-2",
      target_recovery_id: "transform@12",
      row_limit: 50,
      source: "live",
    })
  })

  it("savePipeline posts to /api/pipeline/save", async () => {
    const payload = {
      name: "test",
      description: "desc",
      graph: dummyGraph,
      preamble: "",
      source_file: "pipe.py",
      base_revision: "rev-1",
      preserved_blocks: [],
      connection_id: "tab-1",
      operation: "save-test-operation",
      working_branch: "dev",
    }
    await sentHeld((ticket) => savePipeline(payload, ticket))
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/pipeline/save")
    expect(opts.method).toBe("POST")
    const body = JSON.parse(opts.body)
    expect(body.name).toBe("test")
    expect(body.source_file).toBe("pipe.py")
    expect(body.base_revision).toBe("rev-1")
    expect(body.connection_id).toBe("tab-1")
    expect(body.operation).toBe("save-test-operation")
    expect(body.working_branch).toBe("dev")
  })

  it("sends source-preservation concurrency metadata for pipeline and submodel writes", async () => {
    await sentHeld((ticket) => savePipeline({
      name: "test", description: "desc", graph: dummyGraph, preamble: "",
      source_file: "pipe.py", base_revision: "rev-1", preserved_blocks: ["import polars as pl"],
      connection_id: null,
      operation: "save-test-operation",
      working_branch: null,
    }, ticket))
    await createSubmodel({
      name: "pricing", node_ids: ["n1"], graph: dummyGraph, preamble: "",
      source_file: "pipe.py", pipeline_name: "test", base_revision: "rev-1",
      preserved_blocks: ["import polars as pl"],
    })
    await dissolveSubmodel({
      instance_id: "pricing", graph: dummyGraph, preamble: "", source_file: "pipe.py",
      pipeline_name: "test", base_revision: "rev-1", preserved_blocks: ["import polars as pl"],
    })

    expect(JSON.parse(String(mockFetch.mock.calls[0][1]?.body))).toMatchObject({
      base_revision: "rev-1", preserved_blocks: ["import polars as pl"],
    })
    expect(JSON.parse(String(mockFetch.mock.calls[1][1]?.body))).toMatchObject({
      base_revision: "rev-1", preserved_blocks: ["import polars as pl"],
    })
    expect(JSON.parse(String(mockFetch.mock.calls[2][1]?.body))).toMatchObject({
      base_revision: "rev-1", preserved_blocks: ["import polars as pl"],
    })
  })

  it("encodes the parent source file when loading a submodel", async () => {
    await loadSubmodel("pricing", "pipelines/main.py")

    expect(mockFetch.mock.calls[0][0]).toBe("/api/submodel/pricing?source_file=pipelines%2Fmain.py")
  })

  it("traceCell posts to /api/pipeline/trace with correct body", async () => {
    const seedPlan = [{
      node_id: "join",
      port_label: null,
      identity_digest: "a".repeat(64),
      generation_id: "generation-1",
    }]
    await traceCell({ graph: preparedDummyGraph, row_index: 0, target: nodeTarget("n1"), seed_plan: seedPlan })
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/pipeline/trace")
    expect(opts.method).toBe("POST")
    const body = JSON.parse(opts.body)
    expect(body.row_index).toBe(0)
    expect(body.target).toEqual(nodeTarget("n1"))
    expect(body).not.toHaveProperty("target_node_id")
    expect(body.seed_plan).toEqual(seedPlan)
  })

  it("resolveOutputDestination posts to the backend path authority", async () => {
    mockFetch.mockReturnValue(
      jsonResponse({
        path: "outputs/report.csv",
        format: "csv",
        suffix_mismatch: false,
      }),
    )
    await resolveOutputDestination({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "sink1" } })
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/pipeline/output-destination")
    expect(JSON.parse(opts.body)).toEqual({
      graph: dummyGraph,
      target: { occurrence: null, node_id: "sink1" },
    })
  })

  it("writeOutput posts to /api/pipeline/write-output", async () => {
    mockFetch.mockReturnValue(jsonResponse(makeWriteOutput()))
    await writeOutput({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "sink1" } })
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/pipeline/write-output")
    const body = JSON.parse(opts.body)
    expect(body.target).toEqual({ occurrence: null, node_id: "sink1" })
    expect(body).not.toHaveProperty("node_id")
    expect(body.source).toBe("live")
    expect(body.overwrite).toBe(false)
  })

  it("fetchSchema GETs /api/schema with encoded path", async () => {
    await fetchSchema("data/test file.csv")
    const [url] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/schema?path=data%2Ftest%20file.csv")
  })

  it("fetchSchema sends a Data Input's reader settings", async () => {
    await fetchSchema("claims.csv", undefined, { format: "csv", arguments: { separator: ";" } })
    const [url] = mockFetch.mock.calls[0]
    const params = new URL(url, "http://localhost").searchParams
    expect(params.get("path")).toBe("claims.csv")
    expect(params.get("format")).toBe("csv")
    expect(JSON.parse(params.get("arguments") ?? "")).toEqual({ separator: ";" })
  })

  it("trainModel posts to /api/modelling/train with default source", async () => {
    await trainModel({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "model1" } })
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/modelling/train")
    const body = JSON.parse(opts.body)
    expect(body.target).toEqual({ occurrence: null, node_id: "model1" })
    expect(body).not.toHaveProperty("node_id")
    expect(body.source).toBe("live")
  })

  it("solveOptimiser posts to /api/optimiser/solve with the active source", async () => {
    await solveOptimiser({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "opt1" }, source: "backtest" })
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/optimiser/solve")
    const body = JSON.parse(opts.body)
    expect(body.target).toEqual({ occurrence: null, node_id: "opt1" })
    expect(body).not.toHaveProperty("node_id")
    expect(body.source).toBe("backtest")
  })

  it("listFiles GETs /api/files with dir and optional extensions", async () => {
    mockFetch.mockReturnValue(jsonResponse({ dir: "data", items: [] }))
    await listFiles("data", ".csv,.parquet")
    const [url] = mockFetch.mock.calls[0]
    expect(url).toContain("/api/files?")
    expect(url).toContain("dir=data")
    expect(url).toContain("extensions=.csv%2C.parquet")
  })

  it("createNodeInstance sends the canonical node, graph and revision and requires its identities", async () => {
    const payload = { node_id: "calc", graph: dummyGraph, source_file: "pipe.py", base_revision: "revision-parent",
      preamble: "", pipeline_name: "main", preserved_blocks: [] }
    const response = { status: "ok", graph: makeCanonicalGraph({ nodes: [makeCanonicalNode("n1")] }), owner_name: "calc", instance_name: "calc_2",
      definition_id: "calc", source_revision: "revision-parent", moved: [] }
    mockFetch.mockReturnValue(jsonResponse(response))
    expect(await createNodeInstance(payload)).toEqual(expect.objectContaining(response))
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/submodel/instance")
    expect(JSON.parse(opts.body)).toEqual(payload)
    for (const field of ["graph", "owner_name", "instance_name", "definition_id", "source_revision", "moved"]) {
      mockFetch.mockReturnValue(jsonResponse({ ...response, [field]: undefined }))
      await expect(createNodeInstance(payload)).rejects.toThrow()
    }
  })

  it("createSubmodel posts to /api/submodel/create", async () => {
    const payload = {
      name: "sub1",
      node_ids: ["n1", "n2"],
      graph: dummyGraph,
      preamble: "",
      source_file: "pipe.py",
      pipeline_name: "main",
      base_revision: "revision-parent",
      preserved_blocks: [],
    }
    await createSubmodel(payload)
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/submodel/create")
    const body = JSON.parse(opts.body)
    expect(body.name).toBe("sub1")
    expect(body.node_ids).toEqual(["n1", "n2"])
  })

  it("getTrainStatus GETs /api/modelling/train/status/{jobId}", async () => {
    await getTrainStatus("job-123")
    const [url] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/modelling/train/status/job-123")
  })

  it("cancelTrain POSTs to /api/modelling/train/cancel/{jobId}", async () => {
    const result = await cancelTrain("job-123")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/modelling/train/cancel/job-123")
    expect(opts.method).toBe("POST")
    expect(result.status).toBe("cancelled")
  })

  it("estimateTrainingRam posts to /api/modelling/estimate", async () => {
    await estimateTrainingRam({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "m1" } })
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/modelling/estimate")
    expect(opts.method).toBe("POST")
  })

  it("getWarehouses GETs /api/databricks/warehouses", async () => {
    await getWarehouses()
    const [url] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/databricks/warehouses")
  })

  it("getCatalogs GETs /api/databricks/catalogs", async () => {
    await getCatalogs()
    const [url] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/databricks/catalogs")
  })
})
// ═══════════════════════════════════════════════════════════════════════════
// Git endpoints
// ═══════════════════════════════════════════════════════════════════════════

describe("git endpoints", () => {
  beforeEach(() => {
    mockFetch.mockReturnValue(jsonResponse({}))
  })

  it("gitArchiveBranch POSTs to /api/git/archive with branch body", async () => {
    const data = { archived_as: "archive/old-branch" }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await gitArchiveBranch("old-branch")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/archive")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ branch: "old-branch" })
    expect(result).toEqual(data)
  })

  it("gitDeleteBranch DELETEs /api/git/branches with branch body", async () => {
    const data = {
      status: "deleted",
      branch: "stale-branch",
      trash_id: "stale-branch@20261027T131400Z",
    }
    mockFetch.mockReturnValue(jsonResponse(data))
    const seen = { tip: "a".repeat(40), ledger_tip: null, is_current: false, is_checked_out: false }
    const result = await gitDeleteBranch("stale-branch", seen)
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/branches")
    expect(opts.method).toBe("DELETE")
    expect(opts.headers["Content-Type"]).toBe("application/json")
    expect(JSON.parse(opts.body)).toEqual({ branch: "stale-branch", confirm: false, seen })
    expect(result).toEqual(data)
  })

  it("gitDeleteBranch sends confirm=true when overriding the unmerged guard", async () => {
    mockFetch.mockReturnValue(jsonResponse({ status: "deleted", branch: "wip", trash_id: "wip@20261027T131400Z" }))
    const seen = { tip: "a".repeat(40), ledger_tip: null, is_current: false, is_checked_out: false }
    await gitDeleteBranch("wip", seen, true)
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toEqual({ branch: "wip", confirm: true, seen })
  })

  it("getGitRemotes GETs /api/git/remotes and parses per-leg divergence", async () => {
    const data = {
      remotes: [
        {
          name: "origin",
          url: "git@example.com:x.git",
          working: { status: "ahead", ahead: 2, behind: 0 },
          ledger: { status: "behind", ahead: 0, behind: 1 },
          default_branch: "main",
          pipeline_sign_in: true,
        },
        // A remote with no leg detail has null legs.
        { name: "backup", url: null, working: null, ledger: null, default_branch: null, pipeline_sign_in: false },
      ],
      working_branch: "dev",
    }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getGitRemotes()
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/remotes")
    expect(result.remotes[0].working).toEqual({ status: "ahead", ahead: 2, behind: 0 })
    expect(result.remotes[0].ledger).toEqual({ status: "behind", ahead: 0, behind: 1 })
    expect(result.remotes[1].working).toBeNull()
    expect(result.remotes[1].ledger).toBeNull()
    expect(result.remotes.map((r) => r.default_branch)).toEqual(["main", null])
    expect(result.remotes.map((r) => r.pipeline_sign_in)).toEqual([true, false])
  })

  it("gitPush POSTs /api/git/push with the remote", async () => {
    const data = loadUiContractFixture("git_push_response")
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await gitPush("origin")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/push")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ remote: "origin" })
    expect(result).toEqual(data)
  })

  it("gitPush rejects a success payload without required bootstrap metadata", async () => {
    mockFetch.mockReturnValue(
      jsonResponse({
        remote: "origin",
        working_branch: "dev",
        working_sha: "3f2a9c41d07b5e8a6c1f4b2d9e0a7c53b8d6f1e2",
        ledger_branch: "dev-save",
        pushed_refs: ["dev", "dev-save"],
      }),
    )

    await expect(gitPush("origin")).rejects.toThrow(/default_branch/i)
  })

  it("gitSetCiSecrets POSTs /api/git/ci-secrets with the remote", async () => {
    const data = {
      repository: "acme/motor",
      state: "ready",
      missing: [],
      newly_set: ["DATABRICKS_RATING_TOKEN"],
      problem: null,
    }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await gitSetCiSecrets("origin")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/ci-secrets")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ remote: "origin" })
    expect(result).toEqual(data)
  })

  it("gitSetCiSecrets rejects a state outside ready, missing and unknown", async () => {
    mockFetch.mockReturnValue(
      jsonResponse({
        repository: "acme/motor",
        state: "partial",
        missing: [],
        newly_set: [],
        problem: null,
      }),
    )

    await expect(gitSetCiSecrets("origin")).rejects.toThrow(/state/i)
  })

  it("getGitRemoteAccess GETs /api/git/remote-access with the remote in the query", async () => {
    const data = {
      remote: "team/origin",
      host: "dev.azure.com",
      state: "sign_in",
      message: "Sign in to dev.azure.com to reach 'team/origin', then try again.",
    }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getGitRemoteAccess("team/origin")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/remote-access?remote=team%2Forigin")
    expect(opts.method ?? "GET").toBe("GET")
    expect(result).toEqual(data)
  })

  it("getGitRemoteAccess rejects a state outside ready, sign_in and unreachable", async () => {
    mockFetch.mockReturnValue(
      jsonResponse({ remote: "origin", host: null, state: "signed_out", message: null }),
    )

    await expect(getGitRemoteAccess("origin")).rejects.toThrow(/state/i)
  })

  it("gitSignIn POSTs /api/git/sign-in with the remote", async () => {
    const data = { remote: "origin", host: "dev.azure.com", state: "ready", message: null }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await gitSignIn("origin")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/sign-in")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ remote: "origin" })
    expect(result).toEqual(data)
  })

  it("gitPipelineSignIn POSTs /api/git/pipeline-sign-in with the remote and returns the remotes", async () => {
    const data = {
      remotes: [{ name: "origin", url: null, working: null, ledger: null, default_branch: null, pipeline_sign_in: false }],
      working_branch: "dev",
    }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await gitPipelineSignIn("origin")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/pipeline-sign-in")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ remote: "origin" })
    expect(result).toEqual(data)
  })

  it("getWorkingBranches GETs /api/git/working-branches", async () => {
    const data = { current: "demo", deleted: [], remote_branches: [], remotes: [], branches: [] }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getWorkingBranches()
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/working-branches")
    expect(result).toEqual(data)
  })

  it("restoreBranch POSTs to /api/git/restore with branch body", async () => {
    mockFetch.mockReturnValue(jsonResponse({ restored_as: "demo" }))
    const result = await restoreBranch("archive/demo")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/restore")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ branch: "archive/demo" })
    expect(result).toEqual({ restored_as: "demo" })
  })

  it("undeleteBranch POSTs the trash entry to /api/git/undelete and parses {status, branch}", async () => {
    mockFetch.mockReturnValue(jsonResponse({ status: "restored", branch: "demo" }))
    const result = await undeleteBranch("demo@20261027T131400Z")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/undelete")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ id: "demo@20261027T131400Z", as_name: null })
    expect(result).toEqual({ status: "restored", branch: "demo" })
  })

  it("undeleteBranch sends the other name to restore under", async () => {
    mockFetch.mockReturnValue(jsonResponse({ status: "restored", branch: "demo-restored" }))
    await undeleteBranch("demo@20261027T131400Z", "demo-restored")
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toEqual({
      id: "demo@20261027T131400Z",
      as_name: "demo-restored",
    })
  })

  // Milestone / ledger-history endpoints (P3 commit + milestones; P5a saves)

  it("getMilestones GETs /api/git/milestones without limit", async () => {
    const data = { working_branch: "pricing-dev", entries: [] }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getMilestones()
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/milestones")
    expect(result).toEqual(data)
  })

  it("getMilestones GETs /api/git/milestones with a limit param", async () => {
    mockFetch.mockReturnValue(jsonResponse({ working_branch: null, entries: [] }))
    await getMilestones(10)
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/milestones?limit=10")
  })

  it("getMilestones forwards an explicit limit of 0 (does not drop it via truthiness)", async () => {
    // limit=0 is invalid backend-side (Query(ge=1)); forwarding it lets the
    // backend reject loudly rather than silently substituting the default.
    mockFetch.mockReturnValue(jsonResponse({ working_branch: null, entries: [] }))
    await getMilestones(0)
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/milestones?limit=0")
  })

  it("getVersionLabels GETs /api/git/version-labels", async () => {
    const data = { labels: [{ label: "2.0", timestamp: "2026-12-03T10:00:00+00:00", message: "Banding" }] }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getVersionLabels()
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/version-labels")
    expect(result).toEqual(data)
  })

  it("getMilestoneSaves GETs /api/git/milestones/{sha}/saves", async () => {
    const data = { saves: [] }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getMilestoneSaves("abc123")
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/milestones/abc123/saves")
    expect(result).toEqual(data)
  })

  it("getMilestoneSaves URL-encodes the sha path segment", async () => {
    mockFetch.mockReturnValue(jsonResponse({ saves: [] }))
    await getMilestoneSaves("weird/ sha")
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/milestones/weird%2F%20sha/saves")
  })

  it("getPendingSaves GETs /api/git/pending-saves", async () => {
    const data = { saves: [] }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getPendingSaves()
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/pending-saves")
    expect(result).toEqual(data)
  })

  it("getGitGraph GETs /api/git/graph without a limit param", async () => {
    const data = { working_branch: "pricing-dev", order: [], branches: [] }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getGitGraph()
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/graph")
    expect(result).toEqual(data)
  })

  it("getGitGraph GETs /api/git/graph with a limit param", async () => {
    mockFetch.mockReturnValue(jsonResponse({ working_branch: null, order: [], branches: [] }))
    await getGitGraph(25)
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/graph?limit=25")
  })

  it("getGitGraph sends an explicit limit of 0 (falsy but defined)", async () => {
    mockFetch.mockReturnValue(jsonResponse({ working_branch: null, order: [], branches: [] }))
    await getGitGraph(0)
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/graph?limit=0")
  })

  it("commitMilestone POSTs to /api/git/commit with snake_case body", async () => {
    const data = {
      sha: "deadbeef",
      short_sha: "deadbee",
      working_branch: "pricing-dev",
      version_label: "2.0",
      checks_left_to_ci: false,
    }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await commitMilestone("My milestone", "2.0")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/commit")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({
      message: "My milestone",
      version_label: "2.0",
      allow_fork: false,
    })
    expect(result).toEqual(data)
  })
})

// ═══════════════════════════════════════════════════════════════════════════
// Git remote catch-up + read-only history endpoints (P6/P7)
// ═══════════════════════════════════════════════════════════════════════════

describe("git remote catch-up + history endpoints", () => {
  beforeEach(() => {
    mockFetch.mockReturnValue(jsonResponse({}))
  })

  it("getWorkingBranch GETs /api/git/working-branch and parses the readiness signal", async () => {
    const data = makeWorkingBranchResponse({ last_save_sha: "abc1234", user_name: "U", user_email: "u@x.y" })
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getWorkingBranch()
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/working-branch")
    expect(result.state).toBe("ready")
    expect(result.working_branch).toBe("dev")
  })

  it("setWorkingBranch POSTs /api/git/working-branch with branch + create", async () => {
    const data = { working_branch: "fresh", state: "ready", last_save_sha: null }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await setWorkingBranch("fresh", true)
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/working-branch")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ branch: "fresh", create: true })
    expect(result.working_branch).toBe("fresh")
  })

  it("setGitIdentity POSTs /api/git/identity with snake_case body", async () => {
    const data = { user_name: "Ada", user_email: "ada@x.y", scope: "local" }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await setGitIdentity("Ada", "ada@x.y", false)
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/identity")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({
      user_name: "Ada",
      user_email: "ada@x.y",
      set_global: false,
    })
    expect(result.scope).toBe("local")
  })

  it("setGitPrefs POSTs /api/git/prefs with the prefs body", async () => {
    const data = { skip_switch_confirm: true }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await setGitPrefs({ skip_switch_confirm: true })
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/prefs")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ skip_switch_confirm: true })
    expect(result.skip_switch_confirm).toBe(true)
  })

  it("gitFastForward POSTs /api/git/fast-forward and reports the advanced refs", async () => {
    const data = {
      remote: "origin",
      working_branch: "dev",
      fast_forwarded: ["dev", "dev-save"],
      labels_added: [],
    }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await gitFastForward("origin")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/fast-forward")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ remote: "origin" })
    expect(result.fast_forwarded).toEqual(["dev", "dev-save"])
  })

  it("gitBranchAway POSTs /api/git/branch-away and reports the set-aside name", async () => {
    const data = { working_branch: "dev", set_aside_as: "dev-2026-06-21" }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await gitBranchAway("origin")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/branch-away")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ remote: "origin" })
    expect(result.set_aside_as).toBe("dev-2026-06-21")
  })

  it("getCommitPipeline GETs /api/git/show/{sha} for the source file and parses the graph", async () => {
    mockFetch.mockReturnValue(jsonResponse(makeCanonicalGraph({ nodes: [makeCanonicalNode("n1")] })))
    const result = await getCommitPipeline("abc123", "pipelines/rating.py")
    expect(mockFetch.mock.calls[0][0]).toBe(
      "/api/git/show/abc123?source_file=pipelines%2Frating.py",
    )
    expect(result.nodes).toHaveLength(1)
  })

  it("getCommitPipeline URL-encodes the sha path segment", async () => {
    mockFetch.mockReturnValue(jsonResponse(makeCanonicalGraph()))
    await getCommitPipeline("weird/ sha", "rating.py")
    expect(mockFetch.mock.calls[0][0]).toBe("/api/git/show/weird%2F%20sha?source_file=rating.py")
  })

  it("getCommitContext GETs /api/git/commit-context/{sha} without a base", async () => {
    const data = {
      sha: "a".repeat(40),
      short_sha: "aaaaaaaa",
      message: "Milestone 1",
      timestamp: "2026-06-21T00:00:00Z",
      is_root: false,
      is_milestone: true,
      version_label: "1.0",
      nearest_milestone: {
        sha: "a".repeat(40),
        short_sha: "aaaaaaaa",
        message: "Milestone 1",
        version_label: "1.0",
        is_root: false,
      },
      distance: 0,
      delta_from_base: null,
    }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getCommitContext("a".repeat(40))
    expect(mockFetch.mock.calls[0][0]).toBe(`/api/git/commit-context/${"a".repeat(40)}`)
    expect(result.distance).toBe(0)
    expect(result.nearest_milestone.message).toBe("Milestone 1")
  })

  it("getCommitContext appends the base query param when provided", async () => {
    const data = {
      sha: "b".repeat(40),
      short_sha: "bbbbbbbb",
      message: "save",
      timestamp: "2026-06-21T00:00:00Z",
      is_root: false,
      is_milestone: false,
      version_label: null,
      nearest_milestone: {
        sha: "a".repeat(40),
        short_sha: "aaaaaaaa",
        message: "Milestone 1",
        version_label: null,
        is_root: false,
      },
      distance: 3,
      delta_from_base: 2,
    }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await getCommitContext("b".repeat(40), { base: "a".repeat(40) })
    expect(mockFetch.mock.calls[0][0]).toBe(
      `/api/git/commit-context/${"b".repeat(40)}?base=${"a".repeat(40)}`,
    )
    expect(result.delta_from_base).toBe(2)
  })

  it("retryInterruptedGit POSTs /api/git/interrupted/retry and answers the readiness", async () => {
    const data = makeGitWorkingBranch({ state: "ready" })
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await retryInterruptedGit()
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/interrupted/retry")
    expect(opts.method).toBe("POST")
    expect(result.state).toBe("ready")
  })

  it("createWorkingBranch POSTs the fork point and whether to open the branch", async () => {
    const data = { working_branch: "idea", moved: false, switched: true, last_save_sha: null }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await createWorkingBranch("idea", { at: "a".repeat(40), switch: true })
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/working-branches")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ name: "idea", at: "a".repeat(40), move: false, switch: true, from_remote: null })
    expect(result.switched).toBe(true)
  })

  it("createWorkingBranch names the remote whose default branch the new branch starts from", async () => {
    mockFetch.mockReturnValue(jsonResponse({ working_branch: "next", moved: false, switched: true, last_save_sha: "c".repeat(40) }))
    await createWorkingBranch("next", { fromRemote: "origin" })
    const [, opts] = mockFetch.mock.calls[0]
    expect(JSON.parse(opts.body)).toEqual({ name: "next", at: null, move: false, switch: false, from_remote: "origin" })
  })

  it("restoreVersion POSTs /api/git/restore-version with the sha", async () => {
    const data = {
      sha: "b".repeat(40),
      short_sha: "bbbbbbbb",
      restored_from: "a".repeat(40),
      working_branch: "dev",
    }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await restoreVersion("a".repeat(40))
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/git/restore-version")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ sha: "a".repeat(40) })
    expect(result.restored_from).toBe("a".repeat(40))
  })
})

// ═══════════════════════════════════════════════════════════════════════════
// Utility endpoints
// ═══════════════════════════════════════════════════════════════════════════

describe("utility endpoints", () => {
  beforeEach(() => {
    mockFetch.mockReturnValue(jsonResponse({}))
  })

  it("listUtilityFiles GETs /api/utility", async () => {
    const data = { files: [{ name: "helpers", module: "helpers" }] }
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await listUtilityFiles()
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/utility")
    expect(opts.method).toBeUndefined()
    expect(result).toEqual(data)
  })

  it("readUtilityFile GETs /api/utility/{module} with encoded module", async () => {
    const data = loadUiContractFixture("utility_read_response")
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await readUtilityFile("my helpers")
    const [url] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/utility/my%20helpers")
    expect(result).toEqual(data)
  })

  it("createUtilityFile POSTs to /api/utility with name and content", async () => {
    const data = loadUiContractFixture("utility_write_response")
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await createUtilityFile({ name: "utils", content: "code" })
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/utility")
    expect(opts.method).toBe("POST")
    expect(JSON.parse(opts.body)).toEqual({ name: "utils", content: "code" })
    expect(result).toEqual(data)
  })

  it("createUtilityFile POSTs with name only when content is omitted", async () => {
    mockFetch.mockReturnValue(jsonResponse(loadUiContractFixture("utility_write_response")))
    await createUtilityFile({ name: "empty" })
    const [, opts] = mockFetch.mock.calls[0]
    expect(JSON.parse(opts.body)).toEqual({ name: "empty" })
  })

  it("updateUtilityFile PUTs the content and the revision it was made against", async () => {
    const data = loadUiContractFixture("utility_write_response")
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await updateUtilityFile("helpers", "updated", "12-34")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/utility/helpers")
    expect(opts.method).toBe("PUT")
    expect(opts.headers["Content-Type"]).toBe("application/json")
    expect(JSON.parse(opts.body)).toEqual({ content: "updated", revision: "12-34" })
    expect(result).toEqual(data)
  })

  it("deleteUtilityFile DELETEs /api/utility/{module} at the revision it was read", async () => {
    const data = loadUiContractFixture("utility_delete_response")
    mockFetch.mockReturnValue(jsonResponse(data))
    const result = await deleteUtilityFile("old-util", "12-34")
    const [url, opts] = mockFetch.mock.calls[0]
    expect(url).toBe("/api/utility/old-util?revision=12-34")
    expect(opts.method).toBe("DELETE")
    expect(result).toEqual(data)
  })
})

// ═══════════════════════════════════════════════════════════════════════════
// request() edge cases
// ═══════════════════════════════════════════════════════════════════════════

describe("request() edge cases", () => {
  it("creates an AbortController and passes its signal to fetch", async () => {
    mockFetch.mockReturnValue(jsonResponse(makeWorkingBranchResponse()))
    await getWorkingBranch()
    const [, opts] = mockFetch.mock.calls[0]
    expect(opts.signal).toBeInstanceOf(AbortSignal)
  })

  it("extracts string detail from error response", async () => {
    mockFetch.mockReturnValue(errorResponse(400, { detail: "bad request" }))
    try {
      await getWorkingBranch()
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError)
      expect((err as ApiError).status).toBe(400)
      expect((err as ApiError).detail).toBe("bad request")
    }
  })

  it("JSON-stringifies nested detail object from error response", async () => {
    const nestedDetail = { field: "name", error: "required" }
    mockFetch.mockReturnValue(errorResponse(422, { detail: nestedDetail }))
    try {
      await getWorkingBranch()
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError)
      expect((err as ApiError).detail).toBe(JSON.stringify(nestedDetail))
    }
  })

  it("preserves structured detail objects on ApiError for execution diagnostics", async () => {
    const structuredDetail = {
      message: "Training rejected by admission control",
      terminal_reason: "memory_limited",
      execution_metrics: makeExecutionMetricsFixture({
        profile: "training_prep",
        terminal_reason: "memory_limited",
      }),
    }
    mockFetch.mockReturnValue(errorResponse(507, { detail: structuredDetail }))

    try {
      await getWorkingBranch()
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError)
      expect((err as ApiError).detail).toBe(JSON.stringify(structuredDetail))
      expect((err as ApiError).rawDetail).toEqual(structuredDetail)
    }
  })

  it("uses raw body as detail when detail key is absent", async () => {
    const body = { message: "something went wrong" }
    mockFetch.mockReturnValue(errorResponse(500, body))
    try {
      await getWorkingBranch()
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError)
      expect((err as ApiError).detail).toBe(JSON.stringify(body))
    }
  })

  it("raises a gateway status whose body is not JSON as an answer not Haute's, with that status", async () => {
    mockFetch.mockReturnValue(errorResponse(502))
    const err = await getWorkingBranch().catch((error: unknown) => error)
    expect(err).toBeInstanceOf(ForeignAnswerError)
    expect((err as ForeignAnswerError).status).toBe(502)
  })

  it("raises a request that got no answer as no HTTP answer, whatever the browser called it", async () => {
    mockFetch.mockRejectedValue(new TypeError("Network request failed"))
    const error = await getWorkingBranch().catch((err: unknown) => err)
    expect(error).not.toBeInstanceOf(ApiError)
    expect(error).toBeInstanceOf(ServerUnreachableError)
    expect(apiErrorMessage(error, "unknown error")).toBe("Haute's server could not be reached.")
  })

  it("says an answer that is not JSON where JSON was due did not come from Haute", async () => {
    // A proxy's sign-in page, sent with 200 once a session has run out.
    mockFetch.mockImplementation(() => Promise.resolve(new Response("<!DOCTYPE html><html>Sign in</html>", {
      status: 200,
      headers: { "Content-Type": "text/html" },
    })))
    const error = await getWorkingBranch().catch((err: unknown) => err)
    expect(error).toBeInstanceOf(ForeignAnswerError)
    expect(apiErrorMessage(error)).toBe("Something between this page and Haute's server answered in its place.")
    expect(apiErrorMessage(error)).not.toContain("JSON")
  })

  it.each([502, 503, 504])("says a gateway's %i page did not come from Haute, with its status", async (status) => {
    mockFetch.mockImplementation(() => Promise.resolve(new Response("<html>Bad Gateway</html>", {
      status,
      statusText: "Bad Gateway",
      headers: { "Content-Type": "text/html" },
    })))
    const error = await post("/api/pipeline/rename", { name: "main" }).catch((err: unknown) => err)
    expect(error).toBeInstanceOf(ForeignAnswerError)
    expect(apiErrorMessage(error, "unknown error")).toBe(
      `Something between this page and Haute's server answered in its place (HTTP ${status}).`,
    )
  })

  it("shows a detail Haute sends with a 503 as it is", async () => {
    mockFetch.mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ detail: "The pipeline is busy." }), {
      status: 503,
      headers: { "Content-Type": "application/json" },
    })))
    const error = await getWorkingBranch().catch((err: unknown) => err)
    expect(error).toBeInstanceOf(ApiError)
    expect(apiErrorMessage(error)).toBe("The pipeline is busy.")
  })

  it("says how long a timeout waited, in seconds when the wait is whole seconds", () => {
    // This message reaches the user verbatim, so a two-minute wait must not
    // read "120000 ms" and a one-second wait must not read "1 seconds".
    const message = (timeoutMs: number) =>
      new ApiTimeoutError("/api/pipeline/preview", timeoutMs).message

    expect(message(120_000)).toBe("Haute's server did not answer within 120 seconds.")
    expect(message(1000)).toBe("Haute's server did not answer within 1 second.")
    // Not a whole number of seconds, and under a second: reported as given.
    expect(message(1500)).toBe("Haute's server did not answer within 1500 ms.")
    expect(message(500)).toBe("Haute's server did not answer within 500 ms.")
    expect(apiErrorMessage(new ApiTimeoutError("/api/pipeline/save", 1000), "unknown error"))
      .toBe("Haute's server did not answer within 1 second.")
  })

  it("surfaces client-side request timeouts as ApiTimeoutError, not AbortError", async () => {
    vi.useFakeTimers()
    try {
      mockFetch.mockImplementation((_url: string, options?: RequestInit) =>
        new Promise((_resolve, reject) => {
          const signal = options?.signal as AbortSignal | undefined
          signal?.addEventListener(
            "abort",
            () => reject(new DOMException("Aborted", "AbortError")),
            { once: true },
          )
        }),
      )

      const promise = previewNode({ graph: preparedDummyGraph, target: nodeTarget("node1"), rowLimit: 50, timeout: 5 })
      promise.catch(() => {})

      expect(mockFetch).toHaveBeenCalledTimes(1)
      vi.advanceTimersByTime(5)

      await expect(promise).rejects.toBeInstanceOf(ApiTimeoutError)
      await expect(promise).rejects.toMatchObject({
        name: "ApiTimeoutError",
        timeoutMs: 5,
        url: "/api/pipeline/preview",
      })
    } finally {
      vi.useRealTimers()
    }
  })

  it("sets no browser deadline on calls the server bounds by the pipeline time limit", async () => {
    vi.useFakeTimers()
    try {
      mockFetch.mockImplementation((_url: string, options?: RequestInit) =>
        new Promise((_resolve, reject) => {
          const signal = options?.signal as AbortSignal | undefined
          signal?.addEventListener(
            "abort",
            () => reject(new DOMException("Aborted", "AbortError")),
            { once: true },
          )
        }),
      )
      const controller = new AbortController()
      const signal = controller.signal
      const calls = [
        previewNode({ graph: preparedDummyGraph, target: nodeTarget("node1"), rowLimit: 50, signal }),
        previewInputs({ graph: preparedDummyGraph, target: nodeTarget("node1"), signal }),
        traceCell({ graph: preparedDummyGraph, row_index: 0, target: nodeTarget("node1"), seed_plan: [], signal }),
        writeOutput({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "out" }, signal }),
        estimateOptimiserSolve({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "opt" }, signal }),
      ]
      const settled = calls.map(() => false)
      calls.forEach((call, index) => {
        call.then(
          () => { settled[index] = true },
          () => { settled[index] = true },
        )
      })

      // An hour passes: the server's limit, not the browser, ends these.
      await vi.advanceTimersByTimeAsync(60 * 60 * 1000)
      expect(settled).toEqual(calls.map(() => false))

      controller.abort()
      for (const call of calls) {
        await expect(call).rejects.toMatchObject({ name: "AbortError" })
      }
    } finally {
      vi.useRealTimers()
    }
  })

  it("lets a slow Push and Set from .env answer: the server bounds their every step", async () => {
    vi.useFakeTimers()
    try {
      const pushBody = loadUiContractFixture("git_push_response")
      const secretsBody = {
        repository: "acme/motor",
        state: "ready",
        missing: [],
        newly_set: [],
        problem: null,
      }
      mockFetch.mockImplementation(
        (url: string, options?: RequestInit) =>
          new Promise((resolve, reject) => {
            const signal = options?.signal as AbortSignal | undefined
            signal?.addEventListener(
              "abort",
              () => reject(new DOMException("Aborted", "AbortError")),
              { once: true },
            )
            // A first publication setting the secrets can take minutes.
            setTimeout(
              () => resolve(jsonResponse(url === "/api/git/push" ? pushBody : secretsBody)),
              5 * 60 * 1000,
            )
          }),
      )

      const push = gitPush("origin")
      const secrets = gitSetCiSecrets("origin")
      await vi.advanceTimersByTimeAsync(5 * 60 * 1000)

      await expect(push).resolves.toEqual(pushBody)
      await expect(secrets).resolves.toEqual(secretsBody)
    } finally {
      vi.useRealTimers()
    }
  })

  it("lets a slow Sign in answer, and keeps the deadline on the access check", async () => {
    // Sign in waits on the analyst in the helper's window, or on Microsoft's page, up to the
    // server's five minutes; the access check answers within the server's own 20 seconds.
    vi.useFakeTimers()
    try {
      const body = { remote: "origin", host: "dev.azure.com", state: "ready", message: null }
      const listed = { remotes: [], working_branch: "dev" }
      mockFetch.mockImplementation(
        (url: string, options?: RequestInit) =>
          new Promise((resolve, reject) => {
            const signal = options?.signal as AbortSignal | undefined
            signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true })
            setTimeout(() => resolve(jsonResponse(url === "/api/git/pipeline-sign-in" ? listed : body)), 4 * 60 * 1000)
          }),
      )
      const signIn = gitSignIn("origin")
      const pipelineSignIn = gitPipelineSignIn("origin")
      const check = getGitRemoteAccess("origin")
      const checkOutcome = check.then(() => "answered", () => "timed out")
      await vi.advanceTimersByTimeAsync(4 * 60 * 1000)
      await expect(signIn).resolves.toEqual(body)
      await expect(pipelineSignIn).resolves.toEqual(listed)
      await expect(checkOutcome).resolves.toBe("timed out")
    } finally {
      vi.useRealTimers()
    }
  })

  it("waits for a write recorded with git however long it takes, and for nothing else", async () => {
    // The server carries one through whether or not the browser waits: on a slow computer
    // Commit took 33 seconds, and the 30-second deadline called a milestone that landed a failure.
    vi.useFakeTimers()
    try {
      const milestone = { sha: "a".repeat(40), short_sha: "aaaaaaa", working_branch: "dev", version_label: null, checks_left_to_ci: false }
      mockFetch.mockImplementation(
        (_url: string, options?: RequestInit) =>
          new Promise((resolve, reject) => {
            const signal = options?.signal as AbortSignal | undefined
            signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true })
            setTimeout(() => resolve(jsonResponse(milestone)), 10 * 60 * 1000)
          }),
      )
      const outcome = (sent: Promise<unknown>) => sent.then(() => "answered", (error: Error) => error.name)
      const commit = commitMilestone("New bands", null)
      const recorded = [
        sentHeld((ticket) => sendKeyed("/api/pipeline/save", { operation: "save-1" }, ticket)),
        request("/api/git/branches", { method: "DELETE" }),
        request("/api/utility/rates", { method: "PUT" }),
        post("/api/assistant/changes/undo", {}),
      ].map(outcome)
      const others = [
        request("/api/git/milestones", { retry: { maxRetries: 0 } }),
        request("/api/workbench/form", { retry: { maxRetries: 0 } }),
        post("/api/cache/clear", {}),
        // A caller's own deadline is kept.
        post("/api/git/commit", {}, { timeout: 5_000 }),
      ].map(outcome)
      await vi.advanceTimersByTimeAsync(10 * 60 * 1000)
      await expect(commit).resolves.toEqual(milestone)
      await expect(Promise.all(recorded)).resolves.toEqual(recorded.map(() => "answered"))
      await expect(Promise.all(others)).resolves.toEqual(others.map(() => "ApiTimeoutError"))
    } finally {
      vi.useRealTimers()
    }
  })

  it("lets a slow Catch up and Spin off answer: the server bounds their fetch", async () => {
    // Their fetch may wait out a credential helper's sign-in, up to the server's 60
    // seconds: a 30-second browser deadline would report a failure the server then undoes.
    vi.useFakeTimers()
    try {
      const fastForwardBody = {
        remote: "origin",
        working_branch: "dev",
        fast_forwarded: ["dev"],
        labels_added: [],
      }
      const branchAwayBody = { working_branch: "dev", set_aside_as: "dev-2026-11-02" }
      mockFetch.mockImplementation(
        (url: string, options?: RequestInit) =>
          new Promise((resolve, reject) => {
            const signal = options?.signal as AbortSignal | undefined
            signal?.addEventListener(
              "abort",
              () => reject(new DOMException("Aborted", "AbortError")),
              { once: true },
            )
            setTimeout(
              () =>
                resolve(
                  jsonResponse(url === "/api/git/fast-forward" ? fastForwardBody : branchAwayBody),
                ),
              45 * 1000,
            )
          }),
      )

      const caughtUp = gitFastForward("origin")
      const spunOff = gitBranchAway("origin")
      await vi.advanceTimersByTimeAsync(45 * 1000)

      await expect(caughtUp).resolves.toEqual(fastForwardBody)
      await expect(spunOff).resolves.toEqual(branchAwayBody)
    } finally {
      vi.useRealTimers()
    }
  })

  it("preserves caller-initiated aborts as AbortError", async () => {
    mockFetch.mockImplementation((_url: string, options?: RequestInit) =>
      new Promise((_resolve, reject) => {
        const signal = options?.signal as AbortSignal | undefined
        signal?.addEventListener(
          "abort",
          () => reject(new DOMException("Aborted", "AbortError")),
          { once: true },
        )
      }),
    )

    const controller = new AbortController()
    const promise = previewNode({
      graph: preparedDummyGraph,
      target: nodeTarget("node1"),
      rowLimit: 50,
      signal: controller.signal,
      timeout: 30_000,
    })
    promise.catch(() => {})

    controller.abort()

    await expect(promise).rejects.toMatchObject({ name: "AbortError" })
    await expect(promise).rejects.not.toBeInstanceOf(ApiTimeoutError)
  })

  it("does not reclassify delayed caller abort rejection after the timeout fires", async () => {
    vi.useFakeTimers()
    try {
      let rejectFetch!: (reason: unknown) => void
      mockFetch.mockImplementation((_url: string, options?: RequestInit) =>
        new Promise((_resolve, reject) => {
          rejectFetch = reject
          const signal = options?.signal as AbortSignal | undefined
          signal?.addEventListener(
            "abort",
            () => {
              setTimeout(() => reject(new DOMException("Aborted", "AbortError")), 20)
            },
            { once: true },
          )
        }),
      )

      const controller = new AbortController()
      const promise = previewNode({
        graph: preparedDummyGraph,
        target: nodeTarget("node1"),
        rowLimit: 50,
        signal: controller.signal,
        timeout: 10,
      })
      promise.catch(() => {})

      controller.abort()
      vi.advanceTimersByTime(10)
      vi.advanceTimersByTime(10)
      expect(rejectFetch).toBeDefined()

      await expect(promise).rejects.toMatchObject({ name: "AbortError" })
      await expect(promise).rejects.not.toBeInstanceOf(ApiTimeoutError)
    } finally {
      vi.useRealTimers()
    }
  })
})

// ═══════════════════════════════════════════════════════════════════════════
// No request carries streaming_chunk_size: it is a single server-owned
// setting (the pipeline settings' chunk rows), never part of a per-request
// payload. Regression coverage for pipeline / modelling / optimiser
// endpoints that used to accept it.
// ═══════════════════════════════════════════════════════════════════════════

describe("no request carries streaming_chunk_size", () => {
  beforeEach(() => {
    mockFetch.mockImplementation((url: string) => {
      if (url === "/api/pipeline/preview") return jsonResponse(makePreviewResponse())
      if (url === "/api/pipeline/trace") return jsonResponse(makeTraceResponse())
      if (url === "/api/pipeline/write-output") return jsonResponse({ status: "ok" })
      if (url === "/api/modelling/train") return jsonResponse(makeTrainResponse())
      if (url === "/api/optimiser/solve") return jsonResponse(makeSolveOptimiserResponse())
      if (url === "/api/optimiser/estimate") return jsonResponse({})
      return jsonResponse({})
    })
  })

  it("previewNode body omits streaming_chunk_size", async () => {
    await previewNode({ graph: preparedDummyGraph, target: nodeTarget("node1"), rowLimit: 50, source: "live" })
    const [, opts] = mockFetch.mock.calls[0]
    expect(JSON.parse(opts.body)).not.toHaveProperty("streaming_chunk_size")
  })

  it("traceCell body omits streaming_chunk_size", async () => {
    await traceCell({ graph: preparedDummyGraph, row_index: 0, target: nodeTarget("n1"), seed_plan: [] })
    const [, opts] = mockFetch.mock.calls[0]
    expect(JSON.parse(opts.body)).not.toHaveProperty("streaming_chunk_size")
  })

  it("writeOutput body omits streaming_chunk_size", async () => {
    mockFetch.mockReturnValue(jsonResponse(makeWriteOutput()))
    await writeOutput({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "sink1" }, source: "live" })
    const [, opts] = mockFetch.mock.calls[0]
    expect(JSON.parse(opts.body)).not.toHaveProperty("streaming_chunk_size")
  })

  it("trainModel body omits streaming_chunk_size", async () => {
    await trainModel({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "model1" } })
    const [, opts] = mockFetch.mock.calls[0]
    expect(JSON.parse(opts.body)).not.toHaveProperty("streaming_chunk_size")
  })

  it("solveOptimiser body omits streaming_chunk_size", async () => {
    await solveOptimiser({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "opt1" }, source: "live" })
    const [, opts] = mockFetch.mock.calls[0]
    expect(JSON.parse(opts.body)).not.toHaveProperty("streaming_chunk_size")
  })

  it("estimateOptimiserSolve body omits streaming_chunk_size", async () => {
    const { estimateOptimiserSolve } = await import("../client")
    mockFetch.mockReturnValue(jsonResponse(loadUiContractFixture("optimiser_estimate_response")))
    await estimateOptimiserSolve({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "opt1" } })
    const [, opts] = mockFetch.mock.calls[0]
    expect(JSON.parse(opts.body)).not.toHaveProperty("streaming_chunk_size")
  })

  it("startOptimiserFrontierAutoRange body omits streaming_chunk_size", async () => {
    const { startOptimiserFrontierAutoRange } = await import("../client")
    mockFetch.mockReturnValue(jsonResponse({ status: "started", job_id: "range-job-1", error: null }))
    await startOptimiserFrontierAutoRange({ graph: preparedDummyGraph, target: { occurrence: null, node_id: "opt1" }, source: "live" })
    const [, opts] = mockFetch.mock.calls[0]
    expect(JSON.parse(opts.body)).not.toHaveProperty("streaming_chunk_size")
  })

  it("uses the exact input-cache V1 paths, methods, and request bodies", async () => {
    const source = { schema_version: 1 as const, config: { path: "data.csv" } }
    mockFetch.mockReturnValueOnce(jsonResponse({ schema_version: 1, job_id: "job / 1", identity_digest: "digest", status: "running", joined: false, forced: false, build_class: "admitted_eager" }))
    const started = await buildInputCache({ ...source, refresh: true })
    expect(started.build_class).toBe("admitted_eager")
    expect(mockFetch.mock.calls[0][0]).toBe("/api/input-cache/build")
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toEqual({ ...source, refresh: true })

    mockFetch.mockReturnValueOnce(jsonResponse({ schema_version: 1, job_id: "job / 1", identity_digest: "digest", status: "running", terminal_reason: null, message: "", refresh: false, build_class: "bounded", progress: { phase: "queued", rows: 0, batches: 0, bytes: 0, elapsed_seconds: 0 }, snapshot: null, error_code: null }))
    await getInputCacheJob("job / 1")
    expect(mockFetch.mock.calls[1][0]).toBe("/api/input-cache/jobs/job%20%2F%201")

    mockFetch.mockReturnValueOnce(jsonResponse({ schema_version: 1, job_id: "job / 1", cancellation_requested: true, status: "running" }))
    await cancelInputCacheJob("job / 1")
    expect(mockFetch.mock.calls[2][0]).toBe("/api/input-cache/jobs/job%20%2F%201")
    expect(mockFetch.mock.calls[2][1].method).toBe("DELETE")

    const snapshot = makeInputCacheSnapshot()
    mockFetch.mockReturnValueOnce(jsonResponse(snapshot))
    await getInputCacheStatus(source)
    expect(mockFetch.mock.calls[3][0]).toBe("/api/input-cache/status")
    expect(JSON.parse(mockFetch.mock.calls[3][1].body)).toEqual(source)
    mockFetch.mockReturnValueOnce(jsonResponse(snapshot))
    await clearInputCache(source)
    expect(mockFetch.mock.calls[4][0]).toBe("/api/input-cache/clear")
    expect(JSON.parse(mockFetch.mock.calls[4][1].body)).toEqual(source)
  })

  it("reads the snapshot store's size with a GET and rejects a malformed reply", async () => {
    const { fetchCacheUsage } = await import("../client")
    const usage = { schema_version: 1, total_bytes: 2048, automatic_bytes: 1024, automatic_budget_bytes: 4096 }
    mockFetch.mockReturnValueOnce(jsonResponse(usage))
    await expect(fetchCacheUsage()).resolves.toEqual(usage)
    expect(mockFetch.mock.calls[0][0]).toBe("/api/cache/usage")
    expect(mockFetch.mock.calls[0][1]?.method ?? "GET").toBe("GET")

    mockFetch.mockReturnValueOnce(jsonResponse({ ...usage, automatic_bytes: -1 }))
    await expect(fetchCacheUsage()).rejects.toThrow("automatic_bytes")
  })

  it("sends the exact scoped node-save body and parses the authoritative document", async () => {
    const { saveNodeScoped } = await import("../client")
    mockFetch.mockReturnValueOnce(jsonResponse(makePipelineEditorDocument(), 200, { "x-haute-document-fingerprint": "fp-saved" }))
    const { value: document, documentFingerprint } = await saveNodeScoped({
      sourceFile: "main.py",
      sourceRevision: "rev-1",
      targetSourceFile: "main.py",
      targetRecoveryId: "node@10",
      config: { path: "data/quotes.parquet" },
      savedCode: "df = df",
      savedSteps: null,
      savedSettings: null,
      settingsEditedFrom: '{"path":"data/old.parquet","rate":1.0}',
    })
    expect(mockFetch.mock.calls.at(-1)?.[0]).toBe("/api/pipeline/node/save")
    expect(JSON.parse(mockFetch.mock.calls.at(-1)?.[1].body)).toEqual({
      source_file: "main.py",
      source_revision: "rev-1",
      target_source_file: "main.py",
      target_recovery_id: "node@10",
      config: { path: "data/quotes.parquet" },
      saved_code: "df = df",
      saved_steps: null,
      saved_settings: null,
      settings_edited_from: '{"path":"data/old.parquet","rate":1.0}',
    })
    expect(document.document_kind).toBe("haute.pipeline_editor_document")
    expect(documentFingerprint).toBe("fp-saved")
  })

  it.each([
    ["saveNodeScoped", () => import("../client").then(({ saveNodeScoped }) => saveNodeScoped({
      sourceFile: "main.py", sourceRevision: "rev-1", targetSourceFile: "main.py", targetRecoveryId: "node@10", config: {}, savedCode: null, savedSteps: null, savedSettings: null, settingsEditedFrom: null,
    }))],
    ["applyRemoveUnavailableNode", () => applyRemoveUnavailableNode({
      sourceFile: "main.py", sourceRevision: "rev-1", targetSourceFile: "main.py", targetRecoveryId: "broken@10", deleteConfig: false,
    })],
  ])("%s refuses an answer that names no document fingerprint", async (caller, call) => {
    mockFetch.mockReturnValueOnce(jsonResponse(makePipelineEditorDocument()))
    await expect(call()).rejects.toThrow(`${caller}: response has no x-haute-document-fingerprint header`)
  })

  const at = { sourceFile: "main.py", sourceRevision: "rev-1", targetSourceFile: "main.py" }
  const repaired = (kind: string) => ({
    repair_kind: kind, applied_artifacts: ["main.py"],
    changes: [{ path: "main.py", operation: "update", description: "Repair it.", diff: "-broken", diff_truncated: false }],
    document: makePipelineEditorDocument(),
    field_changes: [], completeness: [], previous_config: null,
  })
  it.each([
    ["a node save", makePipelineEditorDocument(), () => import("../client").then(({ saveNodeScoped }) => saveNodeScoped({
      ...at, targetRecoveryId: "node@10", config: {}, savedCode: null, savedSteps: null, savedSettings: null, settingsEditedFrom: null,
    }))],
    ["a removal", repaired("remove_unavailable_node"), () => applyRemoveUnavailableNode({ ...at, targetRecoveryId: "broken@10", deleteConfig: false })],
    ["a recovery", repaired("recover_node"), () => import("../client").then(({ applyRecoverUnavailableNode }) => applyRecoverUnavailableNode({
      ...at, targetRecoveryId: "broken@10", action: "recover",
    }))],
    ["a connection's removal", repaired("remove_connection"), () => applyRemoveBrokenConnection({ ...at, targetConnectionId: "edge:abc" })],
  ])("waits for %s behind a slow Save, however long it takes", async (_what, body, call) => {
    vi.useFakeTimers()
    try {
      mockFetch.mockImplementationOnce((_url: string, options?: RequestInit) => new Promise((resolve, reject) => {
        options?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true })
        setTimeout(() => resolve(jsonResponse(body, 200, { "x-haute-document-fingerprint": "fp-late" })), 10 * 60 * 1000)
      }))
      const answer = call().then((saved) => saved.documentFingerprint, (error: Error) => error.message)
      await vi.advanceTimersByTimeAsync(10 * 60 * 1000)
      await expect(answer).resolves.toBe("fp-late")
    } finally {
      vi.useRealTimers()
    }
  })

  it("sends the exact remove-repair request body and parses the authoritative response", async () => {
    const request = { sourceFile: "main.py", sourceRevision: "rev-1", targetSourceFile: "main.py", targetRecoveryId: "broken@10", deleteConfig: false }
    mockFetch.mockReturnValueOnce(jsonResponse({
      repair_kind: "remove_unavailable_node", applied_artifacts: ["main.py"],
      changes: [{ path: "main.py", operation: "update", description: "Remove broken.", diff: "-broken", diff_truncated: false }],
      document: makePipelineEditorDocument(), field_changes: [], completeness: [], previous_config: null,
    }, 200, { "x-haute-document-fingerprint": "fp-repaired" }))
    const { value: response, documentFingerprint } = await applyRemoveUnavailableNode(request)
    expect(mockFetch.mock.calls.at(-1)?.[0]).toBe("/api/pipeline/repair/remove/apply")
    expect(JSON.parse(mockFetch.mock.calls.at(-1)?.[1].body)).toEqual({
      source_file: "main.py", source_revision: "rev-1", target_source_file: "main.py", target_recovery_id: "broken@10", delete_config: false,
    })
    expect(response.changes[0].path).toBe("main.py")
    expect(documentFingerprint).toBe("fp-repaired")
  })

  it("sends the exact connection-removal request body and parses its response", async () => {
    const request = { sourceFile: "main.py", sourceRevision: "rev-1", targetSourceFile: "modules/inputs.py", targetConnectionId: "edge:abc" }
    mockFetch.mockReturnValueOnce(jsonResponse({
      repair_kind: "remove_connection", applied_artifacts: ["modules/inputs.py"],
      changes: [{ path: "modules/inputs.py", operation: "update", description: "Remove the broken connection.", diff: "-connect", diff_truncated: false }],
      document: makePipelineEditorDocument(), field_changes: [], completeness: [], previous_config: null,
    }, 200, { "x-haute-document-fingerprint": "fp-repaired" }))
    const { value: response } = await applyRemoveBrokenConnection(request)
    expect(mockFetch.mock.calls.at(-1)?.[0]).toBe("/api/pipeline/repair/connection/remove/apply")
    expect(JSON.parse(mockFetch.mock.calls.at(-1)?.[1].body)).toEqual({
      source_file: "main.py", source_revision: "rev-1", target_source_file: "modules/inputs.py", target_connection_id: "edge:abc",
    })
    expect(response.repair_kind).toBe("remove_connection")
  })
})
