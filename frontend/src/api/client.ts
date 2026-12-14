/**
 * Typed API client for the Haute backend.
 *
 * Centralizes all fetch() calls with:
 * - Typed request/response interfaces
 * - AbortController support for request cancellation
 * - Configurable timeouts
 * - Consistent error handling via ApiError
 */

import { ticketIsLive, type KeyedTicket } from "./keyedWrites"
import { workbenchSampleField } from "./workbenchSample"
import type { NodeAddressPayload } from "../generated/api-contracts.generated"
import type { FrameTargetPayload } from "../utils/requestGateway"
import type { GlobalConstant } from "../utils/globalConstants"
import { REQUEST_INPUT_TYPES, isRequestInputType } from "../utils/nodeTypes"
import type {
  ApplyOptimiserRequest,
  ApplyOptimiserResponse,
  CacheClearResponse,
  CacheNodesResponse,
  CacheUsageResponse,
  DatabricksCatalogsResponse,
  DatabricksSchemasResponse,
  DatabricksTablesResponse,
  DatabricksWarehousesResponse,
  DissolveSubmodelResponse,
  EditorIdentityBatchRequest,
  EditorIdentityBatchResponse,
  ExplorePivotMembersResponse,
  ExplorePivotRunResponse,
  ExplorePivotStatusResponse,
  BrowseFilesResponse,
  FormSpec,
  ModelFileInspectionResponse,
  FrontierAutoRangeStartResponse,
  FrontierAutoRangeStatusResponse,
  FrontierSelectResponse,
  OptimiserSegmentIndexResponse,
  OptimiserSegmentsResponse,
  GitArchiveResponse,
  GitDeleteBranchResponse,
  GitCommitResponse,
  GitMilestonesResponse,
  GitVersionLabelsResponse,
  GitLedgerSavesResponse,
  GitWorkingBranchesResponse,
  GitRepairPairResponse,
  GitRestoreResponse,
  GitUndeleteResponse,
  GitCreateWorkingBranchResponse,
  GitPrefs,
  GitRemoteAccess,
  GitRemotesResponse,
  GitRemoteRefreshResponse,
  GitPushResponse,
  GitCiLockResponse,
  GitCiSecrets,
  GitFastForwardResponse,
  GitBranchAwayResponse,
  GitBringInCheck,
  GitBringInResponse,
  GitBindStorageResponse,
  GitForkStorageResponse,
  GitUpstreamStatus,
  GitCommitContext,
  GitGraphResponse,
  GitRestoreVersionResponse,
  GitSetIdentityResponse,
  GitSetWorkingBranchResponse,
  GitWorkingBranchResponse,
  GraphPayload,
  PreparedGraph,
  IoCapabilitiesResponse,
  JsonCacheInferResponse,
  ModellingGpuStatusResponse,
  InputCacheBuildRequest,
  InputCacheBuildResponse,
  InputCacheCancelResponse,
  InputCacheJobStatusResponse,
  InputCacheSnapshotResponse,
  InputCacheSourceRequest,
  MlflowDestinationKey,
  MlflowDestinationsResponse,
  MlflowSettingsResponse,
  MlflowSettingsUpdateRequest,
  PipelineRepairOptionsResponse,
  PipelineSettingsResponse,
  PipelineSettingsValues,
  MlflowTestConnectionRequest,
  MlflowTestConnectionResponse,
  MlflowExperiment,
  LogExperimentResponse,
  MlflowLogResponse,
  ModelSaveDestinationRequest,
  ModelSaveDestinationResponse,
  SaveCapture,
  SaveModelRequest,
  SaveModelResponse,
  MlflowModel,
  MlflowModelVersion,
  MlflowRun,
  NodeDataClearResponse,
  NodeDataPointResponse,
  BandingStatsResponse,
  RatingLevelsResponse,
  NodeDataProfileResponse,
  NodeDataRunResponse,
  NodeDataStatusResponse,
  LogOptimiserToMlflowRequest,
  OptimiserEstimate,
  OptimiserSolveResponse,
  OptimiserStatusResponse,
  OutputAssembleDryRunResponse,
  OutputDestinationResponse,
  PipelineGraph,
  PolarsFreeCodeColumnsResponse,
  PolarsStepsRenderResponse,
  PreviewInputsResponse,
  PreviewNodeResponse,
  PreviewProgress,
  PreviewProgressResponse,
  SaveOptimiserRequest,
  TraceSeedPlanEntry,
  SaveOptimiserResponse,
  SavePipelineResponse,
  SchemaResult,
  WriteOutputResponse,
  SubmodelCreateResponse,
  NodeInstanceCreateResponse,
  SubmodelGraphResponse,
  TraceResponse,
  TrainEstimate,
  TrainResponse,
  TrainStatusResponse,
  UtilityDeleteResponse,
  UtilityListResponse,
  UtilityReadResponse,
  UtilityWriteResult,
  GitMilestoneFork,
  GitPushRejection,
} from "./types"
import {
  explorePivotMembersFromContract,
  frontierAutoRangeStatusFromContract,
  optimiserStatusFromContract,
  explorePivotRunFromContract,
  explorePivotStatusFromContract,
  nodeDataStatusFromContract,
  writeOutputFromContract,
  isPlainObject,
  pipelineGraphFromContract,
  previewFromContract,
  withPipelineGraph,
  traceFromContract,
  type ExecutionMetricsValidator,
  type PipelineGraphValidator,
} from "../types/guards"
import { expectGeneratedContract } from "../types/generatedContractValidation"

// Generated response validators load with their first response, so none of
// them reaches the initial bundle.
const cacheValidators = () => import("../generated/api-contracts.cache.validators.mjs")
const databricksValidators = () => import("../generated/api-contracts.databricks.validators.mjs")
const editorValidators = () => import("../generated/api-contracts.editor.validators.mjs")
const exploreValidators = () => import("../generated/api-contracts.explore.validators.mjs")
const factorsValidators = () => import("../generated/api-contracts.factors.validators.mjs")
const gitValidators = () => import("../generated/api-contracts.git.validators.mjs")
const inputCacheValidators = () => import("../generated/api-contracts.input-cache.validators.mjs")
const ioValidators = () => import("../generated/api-contracts.io.validators.mjs")
const mlflowValidators = () => import("../generated/api-contracts.mlflow.validators.mjs")
const modellingValidators = () => import("../generated/api-contracts.modelling.validators.mjs")
const nodeDataValidators = () => import("../generated/api-contracts.node-data.validators.mjs")
const optimiserValidators = () => import("../generated/api-contracts.optimiser.validators.mjs")
const outputValidators = () => import("../generated/api-contracts.output.validators.mjs")
const pipelineValidators = () => import("../generated/api-contracts.pipeline.validators.mjs")
const previewValidators = () => import("../generated/api-contracts.preview.validators.mjs")
const traceValidators = () => import("../generated/api-contracts.trace.validators.mjs")
const sessionValidators = () => import("../generated/api-contracts.session.validators.mjs")
const utilityValidators = () => import("../generated/api-contracts.utility.validators.mjs")
const executionMetricsValidators = () =>
  import("../generated/api-contracts.execution-metrics.validators.mjs")
const pipelineGraphValidators = () => import("../generated/api-contracts.pipeline-graph.validators.mjs")

/** The shared execution-metrics validator, for a response that carries execution metrics. */
async function metricsValidator(): Promise<ExecutionMetricsValidator> {
  return (await executionMetricsValidators()).validateExecutionMetricsPayload
}

/** The shared pipeline-graph validator, for a response that answers with a canonical graph. */
async function graphValidator(): Promise<PipelineGraphValidator> {
  return (await pipelineGraphValidators()).validatePipelineGraph
}
import {
  parseRemoveBrokenConnectionApplyResponse,
  parseRemoveUnavailableNodeApplyResponse,
  parseRecoverUnavailableNodeApplyResponse,
  type RecoverUnavailableNodeApplyResponse,
  type RecoverUnavailableNodeRequest,
  type RemoveBrokenConnectionApplyResponse,
  type RemoveBrokenConnectionRequest,
  type RemoveUnavailableNodeApplyResponse,
  type RemoveUnavailableNodeRequest,
} from "../types/pipelineRepair"
import {
  parsePipelineEditorDocument,
  type PipelineEditorDocument,
} from "../types/pipelineDocument"

import { validateApiResponse } from "./responseValidation"
import {
  ApiTimeoutError,
  ForeignAnswerError,
  ServerUnreachableError,
  isGatewayAnswer,
  readJsonAnswer,
} from "./transportErrors"

export class ApiError extends Error {
  status: number
  detail?: string
  /** The parsed JSON error body when available, so callers can read a structured
   *  error payload (e.g. the push-rejection divergence data on a 409) instead of
   *  only the stringified `detail`. */
  body?: unknown
  /** The raw (pre-stringify) value extracted from the error body — either
   *  `body.detail` or the whole body. Consumed by execution diagnostics to read
   *  structured failure fields without re-parsing `detail`. */
  rawDetail?: unknown

  constructor(
    message: string,
    status: number,
    detail?: string,
    body?: unknown,
    rawDetail?: unknown,
  ) {
    super(message)
    this.name = "ApiError"
    this.status = status
    this.detail = detail
    this.body = body
    this.rawDetail = rawDetail
  }
}

export { ApiTimeoutError, ForeignAnswerError, ServerUnreachableError } from "./transportErrors"

export const HAUTE_SESSION_EXPIRED_EVENT = "haute:session-expired"
export const HAUTE_SESSION_EXPIRED_REASON = "Missing or invalid Haute session token"

export interface HauteSessionExpiredEventDetail {
  reason: string
}

export function isHauteSessionExpiredReason(reason: unknown): boolean {
  return typeof reason === "string" && reason.includes(HAUTE_SESSION_EXPIRED_REASON)
}

export function isHauteSessionExpiredError(err: unknown): boolean {
  return err instanceof ApiError &&
    err.status === 403 &&
    isHauteSessionExpiredReason(err.detail)
}

export function notifyHauteSessionExpired(reason = HAUTE_SESSION_EXPIRED_REASON): void {
  if (typeof window === "undefined") return
  window.dispatchEvent(
    new CustomEvent<HauteSessionExpiredEventDetail>(HAUTE_SESSION_EXPIRED_EVENT, {
      detail: { reason },
    }),
  )
}

// ---------------------------------------------------------------------------
// Retry policy, and writes by their kind
// ---------------------------------------------------------------------------
//
// Reads (GET, HEAD, OPTIONS) retry transient failures - network errors
// (TypeError from fetch) and 5xx responses - with exponential backoff + equal
// jitter, capped at the default retry policy (so up to maxRetries + 1 attempts
// total). 4xx responses are NOT retried because they indicate client bugs, not
// transient server issues.
//
// A write is sent by its kind, and no caller chooses. Every write (POST, PUT,
// PATCH, DELETE) is sent once: its answer can be lost after it landed, and a
// repeat of one that names the revision it replaces would name a revision that
// is gone, while one with no server-side deduplication would be made twice. A
// write given a retry policy is refused before it is sent. A keyed write, whose
// body names an operation key the server keeps an answer for, leaves only
// through `sendHeld`, which holds it while its fate is unknown and has it sent
// first, exactly, before anything newer on that hold.
//
// Backoff uses equal jitter: delay in [base*2^n / 2, base*2^n], giving growth
// without the pathological case of every client retrying in lockstep. With
// baseDelayMs=100 and maxRetries=3, the worst-case total backoff budget is
// 100 + 200 + 400 = 700ms - well under a 1s user-perceived latency ceiling.
//
// A caller-supplied AbortSignal cancels the retry loop immediately, including
// while sleeping between attempts. AbortError from fetch (user intent) is
// surfaced as-is and never retried.

export interface RetryPolicy {
  maxRetries?: number
  baseDelayMs?: number
}

export interface ApiClientOptions {
  signal?: AbortSignal
  /** Milliseconds before the browser gives up; `null` sets no browser deadline. */
  timeout?: number | null
  retry?: RetryPolicy
}

type ResolvedRetryPolicy = Required<RetryPolicy>
type RequestOptions = RequestInit & ApiClientOptions
/** A write's options: `keepalive` lets one sent as the page closes outlive it. */
type MutationOptions = Pick<ApiClientOptions, "signal" | "timeout"> & Pick<RequestInit, "keepalive">

// PAIRED INVARIANT with stores/singleFlight.ts: the retry loop's worst case
// (default 30s timeout × (maxRetries + 1) attempts + backoff ≈ 121s) must stay
// BELOW DEFAULT_STALE_PENDING_AFTER_MS (150s), so a slow network always
// surfaces the transport's specific ApiTimeoutError before the store-level
// stalled-request backstop fires. Raise that constant in step with any change
// that lengthens this budget.
const DEFAULT_RETRY_POLICY: ResolvedRetryPolicy = {
  maxRetries: 3,
  baseDelayMs: 100,
}

function requestHeaders(headers: HeadersInit | undefined): Record<string, string> {
  const resolved: Record<string, string> = {}
  if (headers instanceof Headers) {
    headers.forEach((value, key) => {
      resolved[key] = value
    })
  } else if (Array.isArray(headers)) {
    for (const [key, value] of headers) {
      resolved[key] = value
    }
  } else if (headers) {
    Object.assign(resolved, headers)
  }
  return resolved
}

/** Throw the `ApiError` a failed response maps to, as every request does. Exported for split endpoint modules. */
export async function throwApiError(response: Response, url: string = response.url): Promise<never> {
  let detail: string | undefined
  let body: unknown
  let rawDetail: unknown
  try {
    body = await response.json()
    const raw = (body as { detail?: unknown }).detail ?? body
    rawDetail = raw
    detail = typeof raw === "string" ? raw : JSON.stringify(raw)
  } catch {
    detail = response.statusText
    rawDetail = detail
  }
  // A gateway's page in Haute's place says nothing of Haute's: what it says goes to the console.
  if (isGatewayAnswer(response.status, body)) {
    throw new ForeignAnswerError(url, response.status, body ?? detail)
  }
  if (response.status === 403 && isHauteSessionExpiredReason(detail)) {
    notifyHauteSessionExpired(detail)
  }
  throw new ApiError(`HTTP ${response.status}`, response.status, detail, body, rawDetail)
}

let sessionBootstrap: Promise<void> | null = null
let activeBootstrapIsForced = false
let sessionBootstrapped = false

/** A server that accepts the connection but never answers must still reach the failure screen. */
export const SESSION_BOOTSTRAP_TIMEOUT_MS = 15_000

function performSessionBootstrap(): Promise<void> {
  const deadline = new AbortController()
  const timeoutId = setTimeout(() => deadline.abort(), SESSION_BOOTSTRAP_TIMEOUT_MS)
  const url = "/api/session/bootstrap"
  return fetchAnswer(url, {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    signal: deadline.signal,
  }).then(async (response) => {
    if (!response.ok) await throwApiError(response, url)
    sessionBootstrapped = true
  }).catch((error: unknown) => {
    if (deadline.signal.aborted && isAbortError(error)) {
      throw new ApiTimeoutError(url, SESSION_BOOTSTRAP_TIMEOUT_MS)
    }
    throw error
  }).finally(() => clearTimeout(timeoutId))
}

function trackSessionBootstrap(promise: Promise<void>, forced: boolean): Promise<void> {
  sessionBootstrap = promise
  activeBootstrapIsForced = forced
  promise.then(
    () => {
      if (sessionBootstrap === promise) {
        sessionBootstrap = null
        activeBootstrapIsForced = false
      }
    },
    () => {
      if (sessionBootstrap === promise) {
        sessionBootstrap = null
        activeBootstrapIsForced = false
      }
    },
  )
  return promise
}

/**
 * Establish the local UI's HttpOnly session cookie.
 *
 * The credential never enters JavaScript: the browser accepts it from the
 * same-origin response and sends it automatically on API and WebSocket
 * requests. Concurrent callers share one request.
 */
export function bootstrapHauteSession(force = false): Promise<void> {
  if (force) sessionBootstrapped = false
  if (sessionBootstrap) {
    if (!force || activeBootstrapIsForced) return sessionBootstrap
    const currentBootstrap = sessionBootstrap
    const forcedBootstrap = currentBootstrap.then(
      performSessionBootstrap,
      performSessionBootstrap,
    )
    return trackSessionBootstrap(forcedBootstrap, true)
  }
  if (sessionBootstrapped && !force) return Promise.resolve()
  return trackSessionBootstrap(performSessionBootstrap(), force)
}

const READ_METHODS = new Set(["GET", "HEAD", "OPTIONS"])

function isRead(method: string | undefined): boolean {
  return READ_METHODS.has((method ?? "GET").toUpperCase())
}

/** The body fields that name an operation key the server keeps an answer for. */
const OPERATION_KEY_FIELDS = ["operation", "operation_id"] as const

function namesOperationKey(body: unknown): boolean {
  return typeof body === "object" &&
    body !== null &&
    !Array.isArray(body) &&
    OPERATION_KEY_FIELDS.some((field) => typeof (body as Record<string, unknown>)[field] === "string")
}

/** How a request's body was checked for an operation key before it reached the transport. */
type BodyCheck = "unchecked" | "checked" | "keyed"

/** A write's JSON text that names an operation key: it leaves only through `sendHeld`. */
function stringNamesOperationKey(body: BodyInit | null | undefined): boolean {
  if (typeof body !== "string") return false
  try {
    return namesOperationKey(JSON.parse(body))
  } catch {
    return false
  }
}

function isAbortError(err: unknown): boolean {
  return typeof err === "object" &&
    err !== null &&
    (err as { name?: unknown }).name === "AbortError"
}

function shouldRetry(method: string | undefined, err: unknown): boolean {
  if (!isRead(method)) return false
  // User-initiated cancel: propagate immediately.
  if (isAbortError(err)) return false
  // No answer at all, or a gateway's in Haute's place, may be gone on the next attempt.
  if (err instanceof ServerUnreachableError) return true
  if (err instanceof ForeignAnswerError && err.status >= 500) return true
  // Server-side transient failure (5xx).
  if (err instanceof ApiError && err.status >= 500 && err.status < 600) return true
  return false
}

/**
 * Equal-jitter exponential backoff.
 *
 *   attempt 0 -> [BASE/2, BASE]            ~ [50,  100] ms
 *   attempt 1 -> [BASE,   BASE*2]          ~ [100, 200] ms
 *   attempt 2 -> [BASE*2, BASE*4]          ~ [200, 400] ms
 *
 * Worst-case sum for maxRetries=3, baseDelayMs=100 is 700ms.
 */
function resolveRetryPolicy(policy?: RetryPolicy): ResolvedRetryPolicy {
  const resolved = {
    ...DEFAULT_RETRY_POLICY,
    ...policy,
  }
  if (!Number.isInteger(resolved.maxRetries) || resolved.maxRetries < 0) {
    throw new Error("retry.maxRetries must be a non-negative integer")
  }
  if (!Number.isFinite(resolved.baseDelayMs) || resolved.baseDelayMs <= 0) {
    throw new Error("retry.baseDelayMs must be a positive finite number")
  }
  return resolved
}

function backoffDelayMs(attempt: number, policy: ResolvedRetryPolicy): number {
  const exp = policy.baseDelayMs * Math.pow(2, attempt)
  return exp / 2 + Math.random() * (exp / 2)
}

/**
 * Sleep for `ms` milliseconds, rejecting early with AbortError if `signal`
 * fires. Used between retry attempts so a caller's abort cancels the retry
 * loop without waiting out the backoff.
 */
function backoffSleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"))
      return
    }
    const onAbort = () => {
      clearTimeout(timer)
      reject(new DOMException("Aborted", "AbortError"))
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort)
      resolve()
    }, ms)
    signal?.addEventListener("abort", onAbort, { once: true })
  })
}

/**
 * Issue a single HTTP attempt. Owns its own AbortController so the timeout
 * guard and external-signal bridge remain scoped to one fetch; each retry gets
 * a fresh controller.
 */
async function attemptFetch<T>(
  url: string,
  fetchOptions: RequestInit,
  timeout: number | null,
  externalSignal: AbortSignal | undefined,
  read: (url: string, response: Response) => Promise<T>,
): Promise<T> {
  const controller = new AbortController()
  let abortSource: "timeout" | "external" | undefined
  const abortAttempt = (source: "timeout" | "external") => {
    abortSource ??= source
    controller.abort()
  }
  // A request the server bounds by its own time limit sets no browser timer.
  const timeoutId = timeout === null
    ? undefined
    : setTimeout(() => {
      abortAttempt("timeout")
    }, timeout)

  // If an external signal is provided, abort our controller when it fires.
  // We track the listener so we can remove it in the finally block below —
  // otherwise retry-loop one-shot listeners accumulate on the
  // caller's signal across retries before any of them fire.  The signal
  // itself typically lives at least as long as a user interaction, so
  // ambient listener pressure during a retry burst is worth avoiding.
  let externalAbortHandler: (() => void) | undefined
  if (externalSignal) {
    if (externalSignal.aborted) {
      abortAttempt("external")
    } else {
      externalAbortHandler = () => abortAttempt("external")
      externalSignal.addEventListener("abort", externalAbortHandler, { once: true })
    }
  }

  try {
    const res = await fetchAnswer(url, {
      ...fetchOptions,
      credentials: fetchOptions.credentials ?? "same-origin",
      headers: requestHeaders(fetchOptions.headers),
      signal: controller.signal,
    })
    if (!res.ok) {
      await throwApiError(res, url)
    }
    return await read(url, res)
  } catch (err) {
    // Only a timer can abort with "timeout", so a timeout is set here.
    if (abortSource === "timeout" && timeout !== null && isAbortError(err)) {
      throw new ApiTimeoutError(url, timeout)
    }
    throw err
  } finally {
    clearTimeout(timeoutId)
    if (externalAbortHandler) {
      externalSignal?.removeEventListener("abort", externalAbortHandler)
    }
  }
}

// Exported for split-chunk API modules (e.g. api/dispersion.ts): endpoints
// consumed only by lazy-loaded panels live outside this module so their code
// stays out of the initial bundle, but they share the same fetch machinery.
export function request<T>(url: string, options: RequestOptions = {}): Promise<T> {
  return requestWith(url, options, jsonOf<T>)
}

function jsonOf<T>(url: string, response: Response): Promise<T> {
  return readJsonAnswer(url, response) as Promise<T>
}

/**
 * The status a static file of the page's (a lazily loaded chunk) is answered with now, asked
 * past every cache; a request that gets no answer rejects as `ServerUnreachableError`, and
 * *signal* aborts it. No API call, so no session or retry.
 */
export async function staticFileStatus(url: string, signal: AbortSignal): Promise<number> {
  return (await fetchAnswer(url, { cache: "no-store", signal })).status
}

/**
 * The browser's `fetch`, the one the transport sends through: a request that gets no answer
 * at all rejects as `ServerUnreachableError`, and an abort stays the `AbortError` it is.
 */
async function fetchAnswer(url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init)
  } catch (error) {
    if (isAbortError(error)) throw error
    throw new ServerUnreachableError(url, error)
  }
}

/** `request` with a caller-supplied reader for a successful response (e.g. to read its headers). */
async function requestWith<T>(
  url: string,
  options: RequestOptions,
  read: (url: string, response: Response) => Promise<T>,
  bodyCheck: BodyCheck = "unchecked",
): Promise<T> {
  const { timeout = 30_000, signal: rawSignal, retry, ...fetchOptions } = options
  // Normalise RequestInit's `AbortSignal | null` to `AbortSignal | undefined`
  // so internal helpers can use a single optional shape.
  const externalSignal: AbortSignal | undefined = rawSignal ?? undefined
  const method = fetchOptions.method
  if (!isRead(method)) {
    if (retry !== undefined) {
      throw new Error(`A write is sent once: ${method} ${url} takes no retry policy.`)
    }
    if (bodyCheck === "unchecked" && stringNamesOperationKey(fetchOptions.body)) {
      throw new Error(`${url} names an operation key: a keyed write is sent through sendHeld.`)
    }
  }
  const retryPolicy = resolveRetryPolicy(isRead(method) ? retry : { maxRetries: 0 })

  let lastError: unknown
  for (let attempt = 0; attempt <= retryPolicy.maxRetries; attempt++) {
    // Honor external abort before issuing the next attempt.
    if (externalSignal?.aborted) {
      throw new DOMException("Aborted", "AbortError")
    }

    try {
      return await attemptFetch<T>(url, fetchOptions, timeout, externalSignal, read)
    } catch (err) {
      lastError = err
      // Non-retryable errors (AbortError, 4xx, non-idempotent method) short-circuit.
      if (!shouldRetry(method, err)) throw err
      // Out of budget - surface the last failure.
      if (attempt >= retryPolicy.maxRetries) throw err
      // Sleep before retrying; a caller-supplied signal cancels the sleep.
      await backoffSleep(backoffDelayMs(attempt, retryPolicy), externalSignal)
    }
  }
  // Unreachable: the loop either returns, throws inside the catch, or completes
  // the final iteration and throws via the `attempt >= maxRetries` guard.
  throw lastError
}

export function post<T>(url: string, body: unknown, options: MutationOptions = {}): Promise<T> {
  if (namesOperationKey(body)) {
    throw new Error(`${url} names an operation key: a keyed write is sent through sendHeld.`)
  }
  return requestWith<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    ...options,
  }, jsonOf<T>, "checked")
}

/** POST a keyed write's JSON `body`, once: only `sendHeld`'s `send` holds a live `ticket`. */
export function sendKeyed<T>(
  url: string,
  body: object,
  ticket: KeyedTicket,
  options: MutationOptions = {},
): Promise<T> {
  if (!ticketIsLive(ticket)) {
    throw new Error(`${url} is a keyed write: it is sent through sendHeld.`)
  }
  return requestWith<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    ...options,
  }, jsonOf<T>, "keyed")
}

/**
 * POST JSON and return the untouched response for non-JSON transports.
 * Split endpoint modules use this for authenticated SSE streams.
 */
export async function postRawStream(
  url: string,
  body: unknown,
  options: Pick<ApiClientOptions, "signal"> = {},
): Promise<Response> {
  if (namesOperationKey(body)) {
    throw new Error(`${url} names an operation key: a keyed write is sent through sendHeld.`)
  }
  const response = await fetchAnswer(url, {
    method: "POST",
    credentials: "same-origin",
    headers: requestHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
    signal: options.signal,
  })
  if (!response.ok) {
    await throwApiError(response, url)
  }
  return response
}

function del<T>(url: string, options: ApiClientOptions = {}): Promise<T> {
  return request<T>(url, { method: "DELETE", ...options })
}

// ---------------------------------------------------------------------------
// Pipeline endpoints
// ---------------------------------------------------------------------------

/** Response header naming the fingerprint of the editor document a load route returns. */
export const DOCUMENT_FINGERPRINT_HEADER = "x-haute-document-fingerprint"

export interface LoadedPipeline {
  /** The unvalidated editor document; narrow it with `parsePipelineEditorDocument`. */
  document: unknown
  /** The server's fingerprint of exactly this document, sent back on the first live-sync resync. */
  documentFingerprint: string
}

/** The response body with the document fingerprint its header names; a response without one breaks its contract. */
function readNamedDocument(caller: string) {
  return async (url: string, response: Response): Promise<{ body: unknown; documentFingerprint: string }> => {
    const body = await readJsonAnswer(url, response)
    const documentFingerprint = response.headers.get(DOCUMENT_FINGERPRINT_HEADER)?.trim() ?? ""
    if (!documentFingerprint) {
      throw new Error(`${caller}: response has no ${DOCUMENT_FINGERPRINT_HEADER} header`)
    }
    return { body, documentFingerprint }
  }
}

export async function loadPipeline(options: ApiClientOptions = {}): Promise<LoadedPipeline> {
  const { body, documentFingerprint } = await requestWith("/api/pipeline", options, readNamedDocument("loadPipeline"))
  return { document: body, documentFingerprint }
}

/** The editor document of the named pipeline, as `GET /api/pipeline/{name}` reads it now. */
export async function loadPipelineDocument(name: string, options: ApiClientOptions = {}): Promise<LoadedPipeline> {
  const { body, documentFingerprint } = await requestWith(
    `/api/pipeline/${encodeURIComponent(name)}`,
    options,
    readNamedDocument("loadPipelineDocument"),
  )
  return { document: body, documentFingerprint }
}

/** A write's parsed answer and the fingerprint of the editor document it carries. */
export interface WithDocumentFingerprint<T> {
  value: T
  documentFingerprint: string
}

/** POST a write whose answer carries an editor document named by its fingerprint header. */
async function postNamingDocument<T>(
  url: string,
  body: unknown,
  options: MutationOptions | undefined,
  parse: (data: unknown) => Promise<T>,
  caller: string,
): Promise<WithDocumentFingerprint<T>> {
  const named = await requestWith(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    ...options,
  }, readNamedDocument(caller))
  return { value: await parse(named.body), documentFingerprint: named.documentFingerprint }
}

const EDITOR_NODE_TYPES_WITHOUT_DEFAULT_INPUT = new Set<string>([
  ...REQUEST_INPUT_TYPES,
  "submodel",
  "submodelPort",
])

export async function resolveEditorNodeIdentities(
  payload: EditorIdentityBatchRequest,
  options?: MutationOptions,
): Promise<EditorIdentityBatchResponse> {
  const data = await post<unknown>("/api/pipeline/editor-identities", payload, options)
  const response = expectGeneratedContract(
    "EditorIdentitiesResponse",
    (await editorValidators()).validateEditorIdentitiesResponse,
    data,
  )
  if (
    response.identities.length !== payload.nodes.length
    || response.identities.some(
      (identity, index) => identity.node_id !== payload.nodes[index]?.node_id,
    )
  ) {
    throw new Error(
      "resolveEditorNodeIdentities: response identities must exactly match request node order",
    )
  }
  response.identities.forEach((identity, index) => {
    const requestNode = payload.nodes[index]
    if (!requestNode) {
      throw new Error("resolveEditorNodeIdentities: response identities must exactly match request node order")
    }
    const actualHandles = Object.keys(identity.source_handle_input_names)
    if (
      actualHandles.length !== requestNode.source_handles.length
      || requestNode.source_handles.some(
        (handle) => !Object.prototype.hasOwnProperty.call(
          identity.source_handle_input_names,
          handle,
        ),
      )
    ) {
      throw new Error(
        `resolveEditorNodeIdentities: source handles must exactly match the request for node ${requestNode.node_id}`,
      )
    }
    if (
      isRequestInputType(requestNode.node_type)
      && requestNode.source_handles.some(
        (handle) => identity.source_handle_input_names[handle] !== handle,
      )
    ) {
      throw new Error(
        `resolveEditorNodeIdentities: API frame identities must preserve raw source handles for node ${requestNode.node_id}`,
      )
    }
    const expectsNullDefault = EDITOR_NODE_TYPES_WITHOUT_DEFAULT_INPUT.has(
      requestNode.node_type,
    )
    if (
      (expectsNullDefault && identity.default_input_name !== null)
      || (!expectsNullDefault && identity.default_input_name === null)
    ) {
      throw new Error(
        `resolveEditorNodeIdentities: invalid default input identity for node ${requestNode.node_id}`,
      )
    }
  })
  return response
}

export function applyRemoveUnavailableNode(
  args: RemoveUnavailableNodeRequest,
  options?: MutationOptions,
): Promise<WithDocumentFingerprint<RemoveUnavailableNodeApplyResponse>> {
  return postNamingDocument("/api/pipeline/repair/remove/apply", {
    source_file: args.sourceFile,
    source_revision: args.sourceRevision,
    target_source_file: args.targetSourceFile,
    target_recovery_id: args.targetRecoveryId,
    delete_config: args.deleteConfig,
  }, options, parseRemoveUnavailableNodeApplyResponse, "applyRemoveUnavailableNode")
}

export function applyRecoverUnavailableNode(
  args: RecoverUnavailableNodeRequest,
  options?: MutationOptions,
): Promise<WithDocumentFingerprint<RecoverUnavailableNodeApplyResponse>> {
  return postNamingDocument("/api/pipeline/repair/recover/apply", {
    source_file: args.sourceFile,
    source_revision: args.sourceRevision,
    target_source_file: args.targetSourceFile,
    target_recovery_id: args.targetRecoveryId,
    action: args.action,
  }, options, parseRecoverUnavailableNodeApplyResponse, "applyRecoverUnavailableNode")
}

export interface RepairOptionsRequest {
  sourceFile: string
  sourceRevision: string
  targets: { sourceFile: string; recoveryId: string }[]
}

/** Which of Recover and Reset each named unavailable node admits: the server dry-runs
 *  each plan against the named revision and writes nothing. */
export function fetchRepairOptions(
  args: RepairOptionsRequest,
  options?: MutationOptions,
): Promise<PipelineRepairOptionsResponse> {
  return post<unknown>("/api/pipeline/repair/options", {
    source_file: args.sourceFile,
    source_revision: args.sourceRevision,
    targets: args.targets.map((target) => ({
      target_source_file: target.sourceFile,
      target_recovery_id: target.recoveryId,
    })),
  }, options).then(async (data) => expectGeneratedContract(
    "PipelineRepairOptionsResponse",
    (await editorValidators()).validatePipelineRepairOptionsResponse,
    data,
  ))
}

export function applyRemoveBrokenConnection(
  args: RemoveBrokenConnectionRequest,
  options?: MutationOptions,
): Promise<WithDocumentFingerprint<RemoveBrokenConnectionApplyResponse>> {
  return postNamingDocument("/api/pipeline/repair/connection/remove/apply", {
    source_file: args.sourceFile,
    source_revision: args.sourceRevision,
    target_source_file: args.targetSourceFile,
    target_connection_id: args.targetConnectionId,
  }, options, parseRemoveBrokenConnectionApplyResponse, "applyRemoveBrokenConnection")
}

export interface ScopedNodeSaveRequest {
  sourceFile: string
  sourceRevision: string
  targetSourceFile: string
  targetRecoveryId: string
  config: Record<string, unknown>
  /** The code saved for the node's steps, when they were not edited since the last save:
   * the node is written from it, its steps not read. */
  savedCode: string | null
  /** The node's step list as saved, for a node saved with unfinished steps that were not
   * edited: the node is written from it. */
  savedSteps: string | null
  /** The node's settings as saved, when they were not edited: the node is written from them. */
  savedSettings: string | null
  /** The node's settings as saved, when they were edited: each number the edit left as it was
   * keeps the spelling they give it. */
  settingsEditedFrom: string | null
}

/** Save one `scoped_editable` node in isolation while the document stays fenced. */
export function saveNodeScoped(
  args: ScopedNodeSaveRequest,
  options?: MutationOptions,
): Promise<WithDocumentFingerprint<PipelineEditorDocument>> {
  return postNamingDocument("/api/pipeline/node/save", {
    source_file: args.sourceFile,
    source_revision: args.sourceRevision,
    target_source_file: args.targetSourceFile,
    target_recovery_id: args.targetRecoveryId,
    config: args.config,
    saved_code: args.savedCode,
    saved_steps: args.savedSteps,
    saved_settings: args.savedSettings,
    settings_edited_from: args.settingsEditedFrom,
  }, options, parsePipelineEditorDocument, "saveNodeScoped")
}

export interface PreviewNodeArgs {
  graph: PreparedGraph
  /** The frame previewed, by address (`frameTargetPayload`): a node's output, one of its
   * frames (a multi-frame producer's `port_label`, part of the backend preview cache key) or
   * several of them (`port_labels`, each previewed from one run into `port_previews`), or an
   * occurrence's input or output port. */
  target: FrameTargetPayload
  rowLimit: number
  source?: string
  requestedPreviewColumns?: string[]
  /** A workbench form, saved or not, whose tables and sample every Workbench Input and
   * Workbench Output of the request takes in place of the form folder's. Sent as
   * `workbench_form`. */
  workbenchForm?: FormSpec
  /** False asks for the target's own result only (the workbench's pricing): no per-node
   * maps, timings or execution metrics, which the canvas reads from its own previews.
   * Sent as `canvas_details` only when false. */
  canvasDetails?: boolean
  /** Chosen by the caller so it can poll this request's step progress. */
  requestId?: string
  signal?: AbortSignal
  timeout?: number | null
}

export function previewNode(args: PreviewNodeArgs): Promise<PreviewNodeResponse> {
  const {
    graph,
    target,
    rowLimit,
    source,
    requestedPreviewColumns,
    workbenchForm,
    canvasDetails = true,
    requestId,
    signal,
    timeout = null,
  } = args
  return post<unknown>(
    "/api/pipeline/preview",
    {
      graph,
      target,
      row_limit: rowLimit,
      source: source ?? "live",
      ...(requestedPreviewColumns ? { requested_preview_columns: requestedPreviewColumns } : {}),
      // The form Preview prices, or else the sample the workbench view holds (specs/workbench).
      ...(workbenchForm !== undefined ? { workbench_form: workbenchForm } : workbenchSampleField()),
      ...(canvasDetails ? {} : { canvas_details: false }),
      ...(requestId !== undefined ? { request_id: requestId } : {}),
    },
    { signal, timeout },
  ).then(async (data) => previewFromContract(
    expectGeneratedContract("PreviewNodeResponse", (await previewValidators()).validatePreviewNodeResponse, data),
    await metricsValidator(),
  ))
}

/**
 * The step progress of this client's own preview *requestId*, or null when the
 * server holds none in flight under it (`idle`: not registered yet, or settled).
 * One quick attempt, no retries: the next poll asks again.
 */
export async function getPreviewProgress(
  requestId: string,
  options: { signal?: AbortSignal } = {},
): Promise<PreviewProgress | null> {
  const data = await request<unknown>(
    `/api/pipeline/preview/progress/${encodeURIComponent(requestId)}`,
    { ...options, timeout: 2_000, retry: { maxRetries: 0 } },
  )
  const progress = expectGeneratedContract(
    "PreviewProgressResponse",
    (await previewValidators()).validatePreviewProgressResponse,
    data,
  )
  return inFlight(progress) ? progress : null
}

function inFlight(progress: PreviewProgressResponse): progress is PreviewProgress {
  return progress.phase !== "idle"
}

export interface PreviewInputsArgs {
  graph: PreparedGraph
  /** The frame the preview reads, as `previewNode` names it. */
  target: FrameTargetPayload
  source?: string
  requestedPreviewColumns?: string[]
  signal?: AbortSignal
}

/**
 * The inputs a preview of `target` would read — snapshot-backed Data Inputs
 * and structured API Inputs — so only those are prepared before it. A preview
 * seeded from shared snapshots reads nothing above its seeds.
 */
export function previewInputs(args: PreviewInputsArgs): Promise<PreviewInputsResponse> {
  return post<unknown>(
    "/api/pipeline/preview/inputs",
    {
      graph: args.graph,
      target: args.target,
      source: args.source ?? "live",
      ...(args.requestedPreviewColumns
        ? { requested_preview_columns: args.requestedPreviewColumns }
        : {}),
      ...workbenchSampleField(),
    },
    // Bounded by the server's pipeline time limit, which answers 504.
    { signal: args.signal, timeout: null },
  ).then(async (data) => expectGeneratedContract(
    "PreviewInputsResponse",
    (await previewValidators()).validatePreviewInputsResponse,
    data,
  ))
}

export interface RenderPolarsStepsArgs {
  steps: unknown[]
  inputNames: string[]
  /** `input` for a Transform (the first step chooses an input), `frame` when `df` is already bound. */
  start: "input" | "frame"
  /** The pipeline's constants; given, the render checks every Constant operand against them. */
  globalConstants?: GlobalConstant[]
  signal?: AbortSignal
}

/** Render a low-code step list to the Polars code it stands for; it runs no authored code. */
export function renderPolarsSteps(args: RenderPolarsStepsArgs): Promise<PolarsStepsRenderResponse> {
  return post<unknown>(
    "/api/pipeline/polars-steps/render",
    {
      steps: args.steps,
      input_names: args.inputNames,
      start: args.start,
      ...(args.globalConstants === undefined ? {} : { global_constants: args.globalConstants }),
    },
    { signal: args.signal },
  ).then(async (data) => expectGeneratedContract("PolarsStepsRenderResponse", (await editorValidators()).validatePolarsStepsRenderResponse, data))
}

export interface ResolveFreeCodeColumnsArgs extends RenderPolarsStepsArgs {
  /** The node the steps belong to: the server runs one resolution per node, a newer one stopping an older. */
  nodeId: string
  /** The columns the editor knows for each eligible input. */
  inputColumns: Record<string, { name: string; dtype: string }[]>
  /** The columns the editor knows for a frame-mode surface's `df`; empty in `input` mode. */
  frameColumns: { name: string; dtype: string }[]
  /** The source the free code reads its constants for, and the constants' load error. */
  source: string
  globalConstantsError: string | null
}

/**
 * The columns of `df` after each free-code step, or why they are unknown. The
 * server runs the steps over empty frames in the preview worker with a short
 * deadline, so ask only after a successful render of a list with free code.
 */
export function resolveFreeCodeColumns(args: ResolveFreeCodeColumnsArgs): Promise<PolarsFreeCodeColumnsResponse> {
  return post<unknown>(
    "/api/pipeline/polars-steps/free-code-columns",
    {
      node_id: args.nodeId,
      steps: args.steps,
      input_names: args.inputNames,
      start: args.start,
      input_columns: args.inputColumns,
      frame_columns: args.frameColumns,
      global_constants: args.globalConstants ?? [],
      global_constants_error: args.globalConstantsError,
      source: args.source,
    },
    { signal: args.signal },
  ).then(async (data) => expectGeneratedContract("PolarsFreeCodeColumnsResponse", (await editorValidators()).validatePolarsFreeCodeColumnsResponse, data))
}

export interface RecoveryPreviewNodeArgs {
  sourceFile: string
  sourceRevision: string
  targetRecoveryId: string
  rowLimit: number
  source?: string
  requestedPreviewColumns?: string[]
  portLabel?: string
  requestId?: string
  signal?: AbortSignal
  timeout?: number | null
}

export function previewRecoveryNode(
  args: RecoveryPreviewNodeArgs,
): Promise<PreviewNodeResponse> {
  const {
    sourceFile,
    sourceRevision,
    targetRecoveryId,
    rowLimit,
    source,
    requestedPreviewColumns,
    portLabel,
    requestId,
    signal,
    timeout = null,
  } = args
  return post<unknown>(
    "/api/pipeline/recovery-preview",
    {
      source_file: sourceFile,
      source_revision: sourceRevision,
      target_recovery_id: targetRecoveryId,
      row_limit: rowLimit,
      source: source ?? "live",
      ...(requestedPreviewColumns ? { requested_preview_columns: requestedPreviewColumns } : {}),
      ...(portLabel !== undefined ? { port_label: portLabel } : {}),
      ...(requestId !== undefined ? { request_id: requestId } : {}),
    },
    { signal, timeout },
  ).then(async (data) => previewFromContract(
    expectGeneratedContract("PreviewNodeResponse", (await previewValidators()).validatePreviewNodeResponse, data),
    await metricsValidator(),
  ))
}

export function savePipeline(
  payload: {
    name: string
    description: string
    graph: GraphPayload
    preamble: string
    source_file: string
    base_revision: string | null
    sources?: string[]
    active_source?: string
    preserved_blocks: string[]
    /** The tab's live-sync connection: the save's broadcast leaves this tab out. */
    connection_id: string | null
    /** Makes a repeat of this save, after its answer was lost, write once. */
    operation: string
    /** The working branch this tab shows: the server refuses the save, writing nothing, when
     *  the project has moved to another branch since the tab learned of it. */
    working_branch: string | null
  },
  ticket: KeyedTicket,
  options?: MutationOptions,
): Promise<SavePipelineResponse> {
  return sendKeyed<unknown>("/api/pipeline/save", payload, ticket, options).then(async (data) =>
    expectGeneratedContract("SavePipelineResponse", (await pipelineValidators()).validateSavePipelineResponse, data))
}

export interface OutputAssembleDryRunArgs {
  graph: PreparedGraph
  /** The OUTPUT node, by address. */
  target: NodeAddressPayload
  /** The in-progress (volatile, unsaved) outputMapping to preview. The route
   * swaps this into the OUTPUT node's config, overriding whatever is on disk —
   * so the preview reflects the editor's CURRENT mapping, not the saved file. */
  outputMapping: Array<Record<string, unknown>>
  rowLimit?: number
  source?: string
  signal?: AbortSignal
  timeout?: number | null
}

/**
 * Assemble an OUTPUT node's response document from an UNSAVED outputMapping.
 *
 * Mirrors `POST /api/output-assemble/dry-run` (see
 * `src/haute/routes/output_assemble.py`): the route validates the volatile
 * mapping, swaps it into the target node's config, runs the graph up to that
 * node, and returns the rendered/pruned document. Structured failures arrive
 * as ApiError (422 mapping-invalid, 400 bad graph/node, 404 node-not-found,
 * 503 admission, 504 timeout, 500 internal); a run that completes but the node
 * itself errored returns 200 with `status: "error"` + `error`.
 */
export function outputAssembleDryRun(
  args: OutputAssembleDryRunArgs,
): Promise<OutputAssembleDryRunResponse> {
  const {
    graph,
    target,
    outputMapping,
    rowLimit,
    source,
    signal,
    timeout = null,
  } = args
  return post<unknown>(
    "/api/output-assemble/dry-run",
    {
      graph,
      target,
      output_mapping: outputMapping,
      ...(rowLimit !== undefined ? { row_limit: rowLimit } : {}),
      source: source ?? "live",
      ...workbenchSampleField(),
    },
    { signal, timeout },
  ).then(async (data) => expectGeneratedContract(
    "OutputAssembleDryRunResponse",
    (await outputValidators()).validateOutputAssembleDryRunResponse,
    data,
  ))
}

export interface TraceCellArgs {
  graph: PreparedGraph
  row_index: number
  /** The frame the row is from, by address: the target of the preview it was shown in. */
  target: FrameTargetPayload
  column?: string | null
  row_limit?: number
  source?: string
  row_values?: Record<string, unknown>
  /** The `seed_plan` of the preview being traced: the trace reads exactly
   * those generations, and none when it is empty. */
  seed_plan: TraceSeedPlanEntry[]
  signal?: AbortSignal
  timeout?: number | null
}

export function traceCell(args: TraceCellArgs): Promise<TraceResponse> {
  const { signal, timeout = null, ...payload } = args
  return post<unknown>("/api/pipeline/trace", { ...payload, ...workbenchSampleField() }, { signal, timeout }).then(async (data) =>
    traceFromContract(expectGeneratedContract("TraceResponse", (await traceValidators()).validateTraceResponse, data)))
}

export interface WriteOutputArgs {
  graph: PreparedGraph
  /** The Data Output node, by address. */
  target: NodeAddressPayload
  source?: string
  overwrite?: boolean
  signal?: AbortSignal
  timeout?: number | null
}

export interface ResolveOutputDestinationArgs {
  graph: PreparedGraph
  /** The Data Output node, by address. */
  target: NodeAddressPayload
  signal?: AbortSignal
  timeout?: number
}

export function resolveOutputDestination(
  args: ResolveOutputDestinationArgs,
): Promise<OutputDestinationResponse> {
  const { graph, target, signal, timeout = 30_000 } = args
  return post<unknown>(
    "/api/pipeline/output-destination",
    {
      graph,
      target,
    },
    { signal, timeout },
  ).then(async (data) => expectGeneratedContract(
    "OutputDestinationResponse",
    (await outputValidators()).validateOutputDestinationResponse,
    data,
  ))
}

export function writeOutput(args: WriteOutputArgs): Promise<WriteOutputResponse> {
  const {
    graph,
    target,
    source,
    overwrite,
    signal,
    timeout = null,
  } = args
  return post<unknown>(
    "/api/pipeline/write-output",
    {
      graph,
      target,
      source: source ?? "live",
      overwrite: overwrite ?? false,
    },
    { signal, timeout },
  ).then(async (data) => writeOutputFromContract(expectGeneratedContract(
    "WriteOutputResponse",
    (await outputValidators()).validateWriteOutputResponse,
    data,
  ), await metricsValidator()))
}

// ---------------------------------------------------------------------------
// Submodel endpoints
// ---------------------------------------------------------------------------

export function createSubmodel(
  payload: {
    name: string
    node_ids: string[]
    graph: GraphPayload
    preamble: string
    source_file: string
    pipeline_name: string
    pipeline_description?: string
    base_revision: string
    preserved_blocks: string[]
  },
  options?: { signal?: AbortSignal },
): Promise<SubmodelCreateResponse> {
  return post<unknown>("/api/submodel/create", payload, options).then(async (data) => withPipelineGraph(
    expectGeneratedContract("CreateSubmodelResponse", (await pipelineValidators()).validateCreateSubmodelResponse, data),
    await graphValidator(),
  ))
}

export function createNodeInstance(
  payload: Omit<Parameters<typeof createSubmodel>[0], "name" | "node_ids"> & { node_id: string },
  options?: { signal?: AbortSignal },
): Promise<NodeInstanceCreateResponse> {
  return post<unknown>("/api/submodel/instance", payload, options).then(async (data) => withPipelineGraph(
    expectGeneratedContract("CreateNodeInstanceResponse", (await pipelineValidators()).validateCreateNodeInstanceResponse, data),
    await graphValidator(),
  ))
}

/**
 * Loads the backend's canonical transport graph. The returned graph is not
 * editor-ready: callers must resolve its root and nested definition identities
 * before publishing it into live editor state.
 */
export function loadSubmodel(
  definitionId: string,
  parentSourceFile: string,
  options?: { signal?: AbortSignal },
): Promise<SubmodelGraphResponse> {
  return request<unknown>(
    `/api/submodel/${encodeURIComponent(definitionId)}?source_file=${encodeURIComponent(parentSourceFile)}`,
    options,
  ).then(async (data) => withPipelineGraph(
    expectGeneratedContract("SubmodelGraphResponse", (await pipelineValidators()).validateSubmodelGraphResponse, data),
    await graphValidator(),
  ))
}

export function dissolveSubmodel(
  payload: {
    instance_id: string
    graph: GraphPayload
    preamble: string
    source_file: string
    pipeline_name: string
    pipeline_description?: string
    base_revision: string
    preserved_blocks: string[]
  },
  options?: { signal?: AbortSignal },
): Promise<DissolveSubmodelResponse> {
  return post<unknown>("/api/submodel/dissolve", payload, options).then(async (data) => withPipelineGraph(
    expectGeneratedContract("DissolveSubmodelResponse", (await pipelineValidators()).validateDissolveSubmodelResponse, data),
    await graphValidator(),
  ))
}

// ---------------------------------------------------------------------------
// Schema endpoints
// ---------------------------------------------------------------------------

/** A Data Input's reader settings, which the schema is detected with instead of the path's defaults. */
export type SchemaReader = { format: string; arguments: Record<string, unknown> }

export function fetchSchema(
  path: string,
  options?: { signal?: AbortSignal },
  reader?: SchemaReader,
): Promise<SchemaResult> {
  const query = reader
    ? `&format=${encodeURIComponent(reader.format)}&arguments=${encodeURIComponent(JSON.stringify(reader.arguments))}`
    : ""
  return request<unknown>(`/api/schema?path=${encodeURIComponent(path)}${query}`, options).then(
    async (data) => expectGeneratedContract("SchemaResponse", (await ioValidators()).validateSchemaResponse, data),
  )
}

// ---------------------------------------------------------------------------
// Data In/Out format capabilities (dataInput / dataOutput node editors)
// ---------------------------------------------------------------------------

export function fetchIoCapabilities(
  options?: { signal?: AbortSignal },
): Promise<IoCapabilitiesResponse> {
  return request<unknown>("/api/io-capabilities", options).then(async (data) => expectGeneratedContract("IoCapabilitiesResponse", (await ioValidators()).validateIoCapabilitiesResponse, data))
}

// ---------------------------------------------------------------------------
// Cache inventory (the cache settings pane)
// ---------------------------------------------------------------------------

/**
 * Report every node of `graph` and everything else the store holds.
 *
 * Costs one point resolution per node on top of the store walk, so it is read
 * with the usage on open and on Refresh, never on a timer.
 */
/**
 * Clear the identities a report's row named — exactly what that row reported,
 * and nothing else. A digest the store no longer holds is reported as not
 * cleared rather than failing.
 */
export function clearCacheIdentities(
  digests: string[],
  options?: { signal?: AbortSignal },
): Promise<CacheClearResponse> {
  return post<unknown>("/api/cache/clear", { digests }, options).then(async (data) =>
    expectGeneratedContract("CacheClearResponse", (await cacheValidators()).validateCacheClearResponse, data),
  )
}

/**
 * The snapshot store's size and the automatic captures' share of its budget.
 *
 * One pass over the store and no point resolution; Pipeline settings reads it
 * with each read of the cached-data inventory.
 */
export function fetchCacheUsage(
  options?: { signal?: AbortSignal },
): Promise<CacheUsageResponse> {
  return request<unknown>("/api/cache/usage", options).then(async (data) =>
    expectGeneratedContract("CacheUsageResponse", (await cacheValidators()).validateCacheUsageResponse, data),
  )
}

export function fetchCacheNodes(
  payload: { graph: PreparedGraph; source: string },
  options?: { signal?: AbortSignal },
): Promise<CacheNodesResponse> {
  return post<unknown>("/api/cache/nodes", { ...payload, ...workbenchSampleField() }, options).then(async (data) =>
    expectGeneratedContract("CacheNodesResponse", (await cacheValidators()).validateCacheNodesResponse, data),
  )
}

// ---------------------------------------------------------------------------
// Input-cache endpoints
// ---------------------------------------------------------------------------

export function buildInputCache(
  payload: InputCacheBuildRequest,
  options?: { signal?: AbortSignal; timeout?: number },
): Promise<InputCacheBuildResponse> {
  return post<unknown>("/api/input-cache/build", payload, options).then(async (data) =>
    expectGeneratedContract("InputCacheBuildResponse", (await inputCacheValidators()).validateInputCacheBuildResponse, data),
  )
}

export function getInputCacheJob(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<InputCacheJobStatusResponse> {
  return request<unknown>(`/api/input-cache/jobs/${encodeURIComponent(jobId)}`, options).then(async (data) =>
    expectGeneratedContract("InputCacheJobStatusResponse", (await inputCacheValidators()).validateInputCacheJobStatusResponse, data),
  )
}

export function cancelInputCacheJob(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<InputCacheCancelResponse> {
  return del<unknown>(`/api/input-cache/jobs/${encodeURIComponent(jobId)}`, options).then(async (data) =>
    expectGeneratedContract("InputCacheCancelResponse", (await inputCacheValidators()).validateInputCacheCancelResponse, data),
  )
}

export function getInputCacheStatus(
  payload: InputCacheSourceRequest,
  options?: { signal?: AbortSignal },
): Promise<InputCacheSnapshotResponse> {
  return post<unknown>("/api/input-cache/status", payload, options).then(async (data) =>
    expectGeneratedContract("InputCacheSnapshotStatusResponse", (await inputCacheValidators()).validateInputCacheSnapshotStatusResponse, data),
  )
}

export function clearInputCache(
  payload: InputCacheSourceRequest,
  options?: { signal?: AbortSignal },
): Promise<InputCacheSnapshotResponse> {
  return post<unknown>("/api/input-cache/clear", payload, options).then(async (data) =>
    expectGeneratedContract("InputCacheSnapshotStatusResponse", (await inputCacheValidators()).validateInputCacheSnapshotStatusResponse, data),
  )
}

// ---------------------------------------------------------------------------
// Node data endpoints
// ---------------------------------------------------------------------------

export interface NodeDataArgs {
  graph: PreparedGraph
  /** The node, by address. */
  target: NodeAddressPayload
  source?: string
  signal?: AbortSignal
}

export function getNodeDataPoint(args: NodeDataArgs): Promise<NodeDataPointResponse> {
  const { signal, ...payload } = args
  return post<unknown>(
    "/api/node-data/point",
    {
      ...payload,
      source: payload.source ?? "live",
      ...workbenchSampleField(),
    },
    { signal },
  ).then(async (data) => expectGeneratedContract("NodeDataPointResponse", (await nodeDataValidators()).validateNodeDataPointResponse, data))
}

export function runNodeData(
  args: NodeDataArgs & { refresh?: boolean; timeout?: number },
): Promise<NodeDataRunResponse> {
  const { signal, timeout = 300_000, ...payload } = args
  return post<unknown>(
    "/api/node-data/run",
    {
      ...payload,
      source: payload.source ?? "live",
      ...workbenchSampleField(),
    },
    { signal, timeout },
  ).then(async (data) => expectGeneratedContract("NodeDataRunResponse", (await nodeDataValidators()).validateNodeDataRunResponse, data))
}

export function getNodeDataStatus(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<NodeDataStatusResponse> {
  return request<unknown>(`/api/node-data/status/${encodeURIComponent(jobId)}`, options).then(
    async (data) => {
      const { validateNodeDataStatusResponse } = await nodeDataValidators()
      const validateMetrics = await metricsValidator()
      return validateApiResponse("Could not read node data status", () => nodeDataStatusFromContract(
        expectGeneratedContract("NodeDataStatusResponse", validateNodeDataStatusResponse, data),
        validateMetrics,
      ))
    },
  )
}

export function cancelNodeData(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<NodeDataStatusResponse> {
  return post<unknown>(
    `/api/node-data/cancel/${encodeURIComponent(jobId)}`,
    {},
    options,
  ).then(async (data) => nodeDataStatusFromContract(
    expectGeneratedContract("NodeDataStatusResponse", (await nodeDataValidators()).validateNodeDataStatusResponse, data),
    await metricsValidator(),
  ))
}

export function getNodeDataProfile(args: NodeDataArgs): Promise<NodeDataProfileResponse> {
  const { signal, ...payload } = args
  return post<unknown>(
    "/api/node-data/profile",
    {
      ...payload,
      source: payload.source ?? "live",
      ...workbenchSampleField(),
    },
    { signal },
  ).then(async (data) => expectGeneratedContract("NodeDataProfileResponse", (await exploreValidators()).validateNodeDataProfileResponse, data))
}

export interface BandingStatsArgs extends NodeDataArgs {
  /** The factor in the editor, so counts follow what is being edited. */
  factor: Record<string, unknown>
  histogramBins?: number
  valueLimit?: number
}

export function getBandingStats(args: BandingStatsArgs): Promise<BandingStatsResponse> {
  const { signal, factor, histogramBins, valueLimit, ...payload } = args
  return post<unknown>(
    "/api/banding/stats",
    {
      ...payload,
      source: payload.source ?? "live",
      ...workbenchSampleField(),
      factor,
      ...(histogramBins === undefined ? {} : { histogram_bins: histogramBins }),
      ...(valueLimit === undefined ? {} : { value_limit: valueLimit }),
    },
    { signal },
  ).then(async (data) => expectGeneratedContract("BandingStatsResponse", (await factorsValidators()).validateBandingStatsResponse, data))
}

export interface RatingLevelsArgs {
  graph: PreparedGraph
  /** The node, by address. */
  target: NodeAddressPayload
  source?: string
  columns: string[]
  valueLimit?: number
  signal?: AbortSignal
}

export function getRatingLevels(args: RatingLevelsArgs): Promise<RatingLevelsResponse> {
  const { signal, columns, valueLimit, ...payload } = args
  return post<unknown>(
    "/api/rating/levels",
    {
      ...payload,
      source: payload.source ?? "live",
      ...workbenchSampleField(),
      columns,
      ...(valueLimit === undefined ? {} : { value_limit: valueLimit }),
    },
    { signal },
  ).then(async (data) => expectGeneratedContract("RatingLevelsResponse", (await factorsValidators()).validateRatingLevelsResponse, data))
}

export function clearNodeData(args: NodeDataArgs): Promise<NodeDataClearResponse> {
  const { signal, ...payload } = args
  return post<unknown>(
    "/api/node-data/clear",
    {
      ...payload,
      source: payload.source ?? "live",
      ...workbenchSampleField(),
    },
    { signal },
  ).then(async (data) => expectGeneratedContract("NodeDataClearResponse", (await nodeDataValidators()).validateNodeDataClearResponse, data))
}

// ---------------------------------------------------------------------------
// Explore endpoints
// ---------------------------------------------------------------------------

export interface RunExplorePivotArgs {
  graph: PreparedGraph
  /** The Explore node, by address. */
  target: NodeAddressPayload
  pivot: Record<string, unknown>
  source?: string
  signal?: AbortSignal
  timeout?: number
}

export function runExplorePivot(args: RunExplorePivotArgs): Promise<ExplorePivotRunResponse> {
  const { signal, timeout = 300_000, ...payload } = args
  return post<unknown>("/api/explore/pivots/run", {
    ...payload,
    source: payload.source ?? "live",
    ...workbenchSampleField(),
  }, { signal, timeout }).then(async (data) => explorePivotRunFromContract(
    expectGeneratedContract("ExplorePivotRunResponse", (await exploreValidators()).validateExplorePivotRunResponse, data),
    await metricsValidator(),
  ))
}

export function getExplorePivotStatus(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<ExplorePivotStatusResponse> {
  return request<unknown>(`/api/explore/pivots/status/${encodeURIComponent(jobId)}`, options)
    .then(async (data) => {
      const { validateExplorePivotStatusResponse } = await exploreValidators()
      const validateMetrics = await metricsValidator()
      return validateApiResponse("Could not read pivot status", () => explorePivotStatusFromContract(
        expectGeneratedContract("ExplorePivotStatusResponse", validateExplorePivotStatusResponse, data),
        validateMetrics,
      ))
    })
}

export function cancelExplorePivot(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<ExplorePivotStatusResponse> {
  return post<unknown>(`/api/explore/pivots/cancel/${encodeURIComponent(jobId)}`, {}, options)
    .then(async (data) => explorePivotStatusFromContract(
      expectGeneratedContract("ExplorePivotStatusResponse", (await exploreValidators()).validateExplorePivotStatusResponse, data),
      await metricsValidator(),
    ))
}

export interface FetchExplorePivotMembersArgs {
  graph: PreparedGraph
  /** The Explore node, by address. */
  target: NodeAddressPayload
  field: string
  source?: string
  search?: string | null
  signal?: AbortSignal
  timeout?: number
}

export function fetchExplorePivotMembers(
  args: FetchExplorePivotMembersArgs,
): Promise<ExplorePivotMembersResponse> {
  const { signal, timeout, ...payload } = args
  return post<unknown>("/api/explore/pivots/members", {
    ...payload,
    source: payload.source ?? "live",
    ...workbenchSampleField(),
  }, { signal, timeout }).then(async (data) => explorePivotMembersFromContract(
    expectGeneratedContract("ExplorePivotMembersResponse", (await exploreValidators()).validateExplorePivotMembersResponse, data),
  ))
}

// ---------------------------------------------------------------------------
// Modelling endpoints
// ---------------------------------------------------------------------------

/** Whether XGBoost can train on a GPU in the running server. */
export function fetchModellingGpuStatus(
  options?: { signal?: AbortSignal },
): Promise<ModellingGpuStatusResponse> {
  return request<unknown>("/api/modelling/gpu", options).then(async (data) => expectGeneratedContract("ModellingGpuStatusResponse", (await modellingValidators()).validateModellingGpuStatusResponse, data))
}


export function getTrainStatus(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<TrainStatusResponse> {
  return request<unknown>(`/api/modelling/train/status/${encodeURIComponent(jobId)}`, options)
    .then(async (data) => {
      const { parseTrainStatusResponse } = await import("../types/trainGuards")
      const validateMetrics = await metricsValidator()
      return validateApiResponse(
        "Could not read training status",
        () => parseTrainStatusResponse(data, validateMetrics),
      )
    })
}

export function cancelTrain(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<TrainStatusResponse> {
  return post<unknown>(
    `/api/modelling/train/cancel/${encodeURIComponent(jobId)}`,
    undefined,
    options,
  ).then(async (data) =>
    (await import("../types/trainGuards")).parseTrainStatusResponse(data, await metricsValidator()))
}

export interface TrainModelArgs {
  graph: PreparedGraph
  /** The modelling node, by address. */
  target: NodeAddressPayload
  source?: string
  signal?: AbortSignal
  timeout?: number
}

export function trainModel(args: TrainModelArgs): Promise<TrainResponse> {
  // Pipeline execution can take minutes for large datasets - use a 10-minute timeout
  const { signal, timeout = 600_000, ...payload } = args
  return post<unknown>(
    "/api/modelling/train",
    {
      ...payload,
      source: payload.source ?? "live",
    },
    { signal, timeout },
  ).then(async (data) => (await import("../types/trainGuards")).parseTrainResponse(data))
}

export function estimateTrainingRam(
  payload: { graph: PreparedGraph; target: NodeAddressPayload; source?: string },
  options?: { signal?: AbortSignal },
): Promise<TrainEstimate> {
  return post<unknown>("/api/modelling/estimate", { ...payload, source: payload.source ?? "live" }, { timeout: 30_000, ...options })
    .then(async (data) => (await import("../types/trainGuards")).parseTrainEstimateResponse(data))
}

export function logToMlflow(
  payload: {
    job_id: string
    experiment_name?: string | null
    /** `""` logs to the local folder. */
    destination: "" | MlflowDestinationKey
    /** One user action; a retry with the same ID returns the recorded run. */
    operation_id: string
  },
  ticket: KeyedTicket,
  options?: { signal?: AbortSignal },
): Promise<LogExperimentResponse> {
  return sendKeyed<unknown>("/api/modelling/mlflow/log", payload, ticket, { timeout: 600_000, ...options })
    .then(async (data) => expectGeneratedContract("LogExperimentResponse", (await modellingValidators()).validateLogExperimentResponse, data))
}

/** Resolves where "Save model to file" would write, without writing. */
export function resolveModelSaveDestination(
  payload: ModelSaveDestinationRequest,
  options?: { signal?: AbortSignal },
): Promise<ModelSaveDestinationResponse> {
  return post<unknown>("/api/modelling/save/destination", payload, { timeout: 30_000, ...options })
    .then(async (data) => expectGeneratedContract("ModelSaveDestinationResponse", (await modellingValidators()).validateModelSaveDestinationResponse, data))
}

/** Copies a completed training job's model and feature contract to a project file. */
export function saveTrainedModel(
  payload: SaveModelRequest,
  options?: { signal?: AbortSignal },
): Promise<SaveModelResponse> {
  return post<unknown>("/api/modelling/save", payload, { timeout: 600_000, ...options })
    .then(async (data) => expectGeneratedContract("SaveModelResponse", (await modellingValidators()).validateSaveModelResponse, data))
}

// ---------------------------------------------------------------------------
// Optimiser endpoints
// ---------------------------------------------------------------------------

export interface SolveOptimiserArgs {
  graph: PreparedGraph
  /** The optimiser node, by address. */
  target: NodeAddressPayload
  /** The toolbar's active source; under `live` the solve runs on the one non-live source. */
  source: string
  signal?: AbortSignal
  timeout?: number
}

export function solveOptimiser(args: SolveOptimiserArgs): Promise<OptimiserSolveResponse> {
  const { signal, timeout = 300_000, ...payload } = args
  return post<unknown>("/api/optimiser/solve", payload, { signal, timeout })
    .then(async (data) => expectGeneratedContract("OptimiserSolveResponse", (await optimiserValidators()).validateOptimiserSolveResponse, data))
}

export interface EstimateOptimiserSolveArgs {
  graph: PreparedGraph
  /** The optimiser node, by address. */
  target: NodeAddressPayload
  source?: string
  signal?: AbortSignal
  timeout?: number | null
}

export function estimateOptimiserSolve(
  args: EstimateOptimiserSolveArgs,
): Promise<OptimiserEstimate> {
  const { signal, timeout = null, ...payload } = args
  return post<unknown>(
    "/api/optimiser/estimate",
    {
      ...payload,
      source: payload.source ?? "live",
    },
    { signal, timeout },
  ).then(async (data) => expectGeneratedContract("OptimiserEstimateResponse", (await optimiserValidators()).validateOptimiserEstimateResponse, data))
}

export function getOptimiserStatus(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<OptimiserStatusResponse> {
  return request<unknown>(`/api/optimiser/solve/status/${encodeURIComponent(jobId)}`, options)
    .then(async (data) => {
      const { validateOptimiserStatusResponse } = await optimiserValidators()
      const validateMetrics = await metricsValidator()
      return validateApiResponse("Could not read optimiser status", () => optimiserStatusFromContract(
        expectGeneratedContract("OptimiserStatusResponse", validateOptimiserStatusResponse, data),
        validateMetrics,
      ))
    })
}

/** Cancel a running solve, including its efficient-frontier phase. */
export function cancelOptimiserSolve(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<OptimiserStatusResponse> {
  return post<unknown>(`/api/optimiser/solve/cancel/${encodeURIComponent(jobId)}`, undefined, options)
    .then(async (data) => {
      const { validateOptimiserStatusResponse } = await optimiserValidators()
      const validateMetrics = await metricsValidator()
      return validateApiResponse("Could not read optimiser status", () => optimiserStatusFromContract(
        expectGeneratedContract("OptimiserStatusResponse", validateOptimiserStatusResponse, data),
        validateMetrics,
      ))
    })
}

export function applyOptimiser(
  payload: ApplyOptimiserRequest,
  options?: { signal?: AbortSignal },
): Promise<ApplyOptimiserResponse> {
  return post<unknown>("/api/optimiser/apply", payload, { timeout: 120_000, ...options })
    .then(async (data) => expectGeneratedContract("OptimiserApplyResponse", (await optimiserValidators()).validateOptimiserApplyResponse, data))
}

export function saveOptimiser(
  payload: SaveOptimiserRequest,
  options?: { signal?: AbortSignal },
): Promise<SaveOptimiserResponse> {
  return post<unknown>("/api/optimiser/save", payload, options).then(async (data) => expectGeneratedContract("OptimiserSaveResponse", (await optimiserValidators()).validateOptimiserSaveResponse, data))
}

export function logOptimiserToMlflow(
  payload: LogOptimiserToMlflowRequest,
  options?: { signal?: AbortSignal },
): Promise<MlflowLogResponse> {
  return post<unknown>("/api/optimiser/mlflow/log", payload, options).then(async (data) => expectGeneratedContract("OptimiserMlflowLogResponse", (await optimiserValidators()).validateOptimiserMlflowLogResponse, data))
}

export interface StartOptimiserFrontierAutoRangeArgs {
  graph: PreparedGraph
  /** The optimiser node, by address. */
  target: NodeAddressPayload
  /** The toolbar's active source, as a solve takes it. */
  source: string
  signal?: AbortSignal
  timeout?: number
}

export function startOptimiserFrontierAutoRange(
  args: StartOptimiserFrontierAutoRangeArgs,
): Promise<FrontierAutoRangeStartResponse> {
  const { signal, timeout, ...payload } = args
  return post<unknown>("/api/optimiser/frontier/auto-range/start", payload, { signal, timeout })
    .then(async (data) => expectGeneratedContract("OptimiserFrontierAutoRangeStartResponse", (await optimiserValidators()).validateOptimiserFrontierAutoRangeStartResponse, data))
}

export function getOptimiserFrontierAutoRangeStatus(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<FrontierAutoRangeStatusResponse> {
  return request<unknown>(
    `/api/optimiser/frontier/auto-range/status/${encodeURIComponent(jobId)}`,
    options,
  ).then(async (data) => frontierAutoRangeStatusFromContract(
    expectGeneratedContract("OptimiserFrontierAutoRangeStatusResponse", (await optimiserValidators()).validateOptimiserFrontierAutoRangeStatusResponse, data),
    await metricsValidator(),
  ))
}

export function cancelOptimiserFrontierAutoRange(
  jobId: string,
  options?: { signal?: AbortSignal },
): Promise<FrontierAutoRangeStatusResponse> {
  return post<unknown>(
    `/api/optimiser/frontier/auto-range/cancel/${encodeURIComponent(jobId)}`,
    {},
    options,
  ).then(async (data) => frontierAutoRangeStatusFromContract(
    expectGeneratedContract("OptimiserFrontierAutoRangeStatusResponse", (await optimiserValidators()).validateOptimiserFrontierAutoRangeStatusResponse, data),
    await metricsValidator(),
  ))
}

export function selectFrontierPoint(
  payload: {
    job_id: string
    point_index: number
    include_ratebook_tables?: boolean
    /** Also answer the point's adjustment report, materialising its choices (online). */
    include_adjustments?: boolean
    /** Also answer the point's convergence trace, read from the job with no solver work. */
    include_history?: boolean
  },
  options?: { signal?: AbortSignal },
): Promise<FrontierSelectResponse> {
  return post<unknown>("/api/optimiser/frontier/select", payload, options).then(async (data) => expectGeneratedContract("OptimiserFrontierSelectResponse", (await optimiserValidators()).validateOptimiserFrontierSelectResponse, data))
}

/** One segment key's breakdown of the target's chosen scenarios (the solved result, or a point). */
export function getOptimiserSegments(
  payload: {
    job_id: string
    /** `null` for the solved result. */
    point_index: number | null
    key: string
    /** `"quotes"`, or a value column (`optimal_objective`, `optimal_<constraint>`). */
    weight: string
  },
  options?: { signal?: AbortSignal },
): Promise<OptimiserSegmentsResponse> {
  return post<unknown>("/api/optimiser/segments", payload, { timeout: 120_000, ...options }).then(async (data) => expectGeneratedContract("OptimiserSegmentsResponse", (await optimiserValidators()).validateOptimiserSegmentsResponse, data))
}

/** The target's segment keys ranked by adjustment spread. */
export function getOptimiserSegmentIndex(
  params: { job_id: string; point_index: number | null },
  options?: { signal?: AbortSignal },
): Promise<OptimiserSegmentIndexResponse> {
  const query = new URLSearchParams({ job_id: params.job_id })
  if (params.point_index !== null) query.set("point_index", String(params.point_index))
  // One query per key: a heavy request, never retried behind the caller's back.
  return request<unknown>(`/api/optimiser/segments/index?${query}`, { timeout: 300_000, retry: { maxRetries: 0 }, ...options }).then(async (data) => expectGeneratedContract("OptimiserSegmentIndexResponse", (await optimiserValidators()).validateOptimiserSegmentIndexResponse, data))
}

// ---------------------------------------------------------------------------
// Databricks endpoints
// ---------------------------------------------------------------------------

export function getWarehouses(
  options?: { signal?: AbortSignal },
): Promise<DatabricksWarehousesResponse> {
  return request<unknown>("/api/databricks/warehouses", options)
    .then(async (data) => expectGeneratedContract("WarehouseListResponse", (await databricksValidators()).validateWarehouseListResponse, data))
}

export function getCatalogs(
  options?: { signal?: AbortSignal },
): Promise<DatabricksCatalogsResponse> {
  return request<unknown>("/api/databricks/catalogs", options)
    .then(async (data) => expectGeneratedContract("CatalogListResponse", (await databricksValidators()).validateCatalogListResponse, data))
}

export function getSchemas(
  catalog: string,
  options?: { signal?: AbortSignal },
): Promise<DatabricksSchemasResponse> {
  return request<unknown>(`/api/databricks/schemas?catalog=${encodeURIComponent(catalog)}`, options)
    .then(async (data) => expectGeneratedContract("SchemaListResponse", (await databricksValidators()).validateSchemaListResponse, data))
}

export function getTables(
  catalog: string,
  schema: string,
  options?: { signal?: AbortSignal },
): Promise<DatabricksTablesResponse> {
  return request<unknown>(`/api/databricks/tables?catalog=${encodeURIComponent(catalog)}&schema=${encodeURIComponent(schema)}`, options)
    .then(async (data) => expectGeneratedContract("TableListResponse", (await databricksValidators()).validateTableListResponse, data))
}

// ---------------------------------------------------------------------------
// JSON schema inference
// ---------------------------------------------------------------------------

/**
 * Request budget for complete *Infer Tables* schema discovery.
 *
 * The shared client timeout is 30 seconds, but a multi-GB structured input can
 * legitimately take minutes to scan. We keep inference complete by default
 * and give it the same budget as a table snapshot build. A hidden head sample is
 * unsafe: a wholly new field appearing after the sample is ignored by build,
 * not rejected as a type widening, so it would disappear without warning.
 */
export const JSON_CACHE_INFER_TIMEOUT_MS = 1_800_000

/**
 * Sniff a v2 schema mapping from a structured input file.
 * Drives the ApiInputEditor's *Infer Tables* button.
 *
 * Returns a v2-shaped ``tables`` array; the caller stitches it into the
 * apiInput's existing ``path`` + ``contract``.
 */
export function inferJsonCacheSchema(
  payload: { path: string; sample_size?: number },
  options?: { signal?: AbortSignal; timeout?: number },
): Promise<JsonCacheInferResponse> {
  return post<unknown>(
    "/api/json-cache/infer",
    payload,
    { timeout: JSON_CACHE_INFER_TIMEOUT_MS, ...options },
  ).then(async (data) => expectGeneratedContract(
    "JsonCacheInferResponse",
    (await inputCacheValidators()).validateJsonCacheInferResponse,
    data,
  ))
}

// ---------------------------------------------------------------------------
// Pipeline settings (the project's .haute/pipeline-settings.json on this machine)
// ---------------------------------------------------------------------------

export function getPipelineSettings(
  options?: { signal?: AbortSignal },
): Promise<PipelineSettingsResponse> {
  return request<unknown>("/api/pipeline-settings", options).then(async (data) => expectGeneratedContract("PipelineSettingsResponse", (await editorValidators()).validatePipelineSettingsResponse, data))
}

/** Change the keys in `changes`; `null` restores a key to automatic. */
export function patchPipelineSettings(
  changes: Partial<PipelineSettingsValues>,
  options?: { signal?: AbortSignal },
): Promise<PipelineSettingsResponse> {
  return request<unknown>("/api/pipeline-settings", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(changes),
    ...options,
  }).then(async (data) => expectGeneratedContract("PipelineSettingsResponse", (await editorValidators()).validatePipelineSettingsResponse, data))
}

// ---------------------------------------------------------------------------
// MLflow endpoints (connection surface + discovery for the model editors)
// ---------------------------------------------------------------------------

export function getMlflowDestinations(
  probe: boolean,
  options?: { signal?: AbortSignal },
): Promise<MlflowDestinationsResponse> {
  return request<unknown>(`/api/mlflow/destinations?probe=${probe ? "true" : "false"}`, options)
    .then(async (data) => expectGeneratedContract("MlflowDestinationsResponse", (await mlflowValidators()).validateMlflowDestinationsResponse, data))
}

export function getMlflowSettings(
  options?: { signal?: AbortSignal },
): Promise<MlflowSettingsResponse> {
  return request<unknown>("/api/mlflow/settings", options).then(async (data) => expectGeneratedContract("MlflowSettingsResponse", (await mlflowValidators()).validateMlflowSettingsResponse, data))
}

export function putMlflowSettings(
  payload: MlflowSettingsUpdateRequest,
  options?: { signal?: AbortSignal },
): Promise<MlflowSettingsResponse> {
  return request<unknown>("/api/mlflow/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    ...options,
  }).then(async (data) => expectGeneratedContract("MlflowSettingsResponse", (await mlflowValidators()).validateMlflowSettingsResponse, data))
}

export function testMlflowConnection(
  payload: MlflowTestConnectionRequest = { destination: "" },
  options?: { signal?: AbortSignal },
): Promise<MlflowTestConnectionResponse> {
  return post<unknown>("/api/mlflow/test-connection", payload, options ?? {})
    .then(async (data) => expectGeneratedContract("MlflowTestConnectionResponse", (await mlflowValidators()).validateMlflowTestConnectionResponse, data))
}

// Discovery is destination-scoped: `""` means the local folder and is sent as
// an absent query param, which the backend also reads as the local folder.
function destinationQuery(destination: string): string {
  return destination === "" ? "" : `destination=${encodeURIComponent(destination)}`
}

export function getExperiments(
  destination: string,
  options?: { signal?: AbortSignal },
): Promise<MlflowExperiment[]> {
  const query = destinationQuery(destination)
  return request<unknown>(`/api/mlflow/experiments${query === "" ? "" : `?${query}`}`, options)
    .then(async (data) => expectGeneratedContract("MlflowExperimentList", (await mlflowValidators()).validateMlflowExperimentList, data))
}

export function getRuns(
  experimentId: string,
  artifactFilter: string | undefined,
  destination: string,
  options?: { signal?: AbortSignal },
): Promise<MlflowRun[]> {
  const params = new URLSearchParams({ experiment_id: experimentId })
  if (artifactFilter) params.set("artifact_filter", artifactFilter)
  if (destination !== "") params.set("destination", destination)
  return request<unknown>(`/api/mlflow/runs?${params.toString()}`, options).then(async (data) => expectGeneratedContract("MlflowRunList", (await mlflowValidators()).validateMlflowRunList, data))
}

export function getModels(
  destination: string,
  options?: { signal?: AbortSignal },
): Promise<MlflowModel[]> {
  const query = destinationQuery(destination)
  return request<unknown>(`/api/mlflow/models${query === "" ? "" : `?${query}`}`, options)
    .then(async (data) => expectGeneratedContract("MlflowModelList", (await mlflowValidators()).validateMlflowModelList, data))
}

export function getModelVersions(
  modelName: string,
  destination: string,
  options?: { signal?: AbortSignal },
): Promise<MlflowModelVersion[]> {
  const query = destinationQuery(destination)
  return request<unknown>(
    `/api/mlflow/model-versions?model_name=${encodeURIComponent(modelName)}${query === "" ? "" : `&${query}`}`,
    options,
  ).then(async (data) => expectGeneratedContract("MlflowModelVersionList", (await mlflowValidators()).validateMlflowModelVersionList, data))
}

// ---------------------------------------------------------------------------
// File browsing
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Utility endpoints
// ---------------------------------------------------------------------------


export function listUtilityFiles(
  options?: { signal?: AbortSignal },
): Promise<UtilityListResponse> {
  return request<unknown>("/api/utility", options).then(async (data) => expectGeneratedContract("UtilityListResponse", (await utilityValidators()).validateUtilityListResponse, data))
}

export function readUtilityFile(
  module: string,
  options?: { signal?: AbortSignal },
): Promise<UtilityReadResponse> {
  return request<unknown>(`/api/utility/${encodeURIComponent(module)}`, options).then(async (data) => expectGeneratedContract("UtilityReadResponse", (await utilityValidators()).validateUtilityReadResponse, data))
}

export function createUtilityFile(
  payload: { name: string; content?: string },
  options?: { signal?: AbortSignal },
): Promise<UtilityWriteResult> {
  return post<unknown>("/api/utility", payload, options).then(async (data) => expectGeneratedContract("UtilityWriteResponse", (await utilityValidators()).validateUtilityWriteResponse, data))
}

/** Save *content* over the module, if it is still the *revision* the panel read or last saved. */
export function updateUtilityFile(
  module: string,
  content: string,
  revision: string,
  options?: { signal?: AbortSignal },
): Promise<UtilityWriteResult> {
  return request<unknown>(`/api/utility/${encodeURIComponent(module)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content, revision }),
    ...options,
  }).then(async (data) => expectGeneratedContract("UtilityWriteResponse", (await utilityValidators()).validateUtilityWriteResponse, data))
}

/** Delete the module, if it is still the *revision* the panel read or last saved. */
export function deleteUtilityFile(
  module: string,
  revision: string,
  options?: { signal?: AbortSignal },
): Promise<UtilityDeleteResponse> {
  const query = new URLSearchParams({ revision })
  return del<unknown>(`/api/utility/${encodeURIComponent(module)}?${query}`, options).then(async (data) => expectGeneratedContract("UtilityDeleteResponse", (await utilityValidators()).validateUtilityDeleteResponse, data))
}

// ---------------------------------------------------------------------------
// File browsing
// ---------------------------------------------------------------------------

export function listFiles(
  dir: string,
  extensions?: string,
  options?: { signal?: AbortSignal },
): Promise<BrowseFilesResponse> {
  const params = new URLSearchParams({ dir })
  if (extensions) params.set("extensions", extensions)
  return request<unknown>(`/api/files?${params.toString()}`, options).then(async (data) => expectGeneratedContract("BrowseFilesResponse", (await sessionValidators()).validateBrowseFilesResponse, data))
}

/** What a project model file scores as, loaded and bound as Model Scoring loads it. */
export function inspectModelFile(
  path: string,
  featureContractPath?: string,
  options?: { signal?: AbortSignal },
): Promise<ModelFileInspectionResponse> {
  const params = new URLSearchParams({ path })
  if (featureContractPath) params.set("feature_contract_path", featureContractPath)
  return request<unknown>(`/api/model-file?${params.toString()}`, options).then(async (data) => expectGeneratedContract("ModelFileInspectionResponse", (await sessionValidators()).validateModelFileInspectionResponse, data))
}

export function readJson<T = unknown>(
  path: string,
  options?: { signal?: AbortSignal; timeout?: number },
): Promise<T> {
  return post<T>("/api/pipeline/read-json", { path }, options)
}

// ---------------------------------------------------------------------------
// Git endpoints
// ---------------------------------------------------------------------------

export function getWorkingBranch(
  options?: { signal?: AbortSignal },
): Promise<GitWorkingBranchResponse> {
  return request<unknown>("/api/git/working-branch", options).then(async (data) => expectGeneratedContract("GitWorkingBranchResponse", (await gitValidators()).validateGitWorkingBranchResponse, data))
}

/**
 * Write HEAD's version of the files a git action left out of step (a file another
 * program held open), once the analyst has closed them; answers the readiness after.
 */
export function retryInterruptedGit(
  options?: { signal?: AbortSignal },
): Promise<GitWorkingBranchResponse> {
  return post<unknown>("/api/git/interrupted/retry", {}, options).then(async (data) => expectGeneratedContract("GitWorkingBranchResponse", (await gitValidators()).validateGitWorkingBranchResponse, data))
}

/**
 * Forget the notice that a git action changed requirements.lock.txt, once the analyst has
 * read it; answers the readiness after.
 */
export function dismissLockNotice(
  options?: { signal?: AbortSignal },
): Promise<GitWorkingBranchResponse> {
  return post<unknown>("/api/git/lock-notice/dismiss", {}, options).then(async (data) => expectGeneratedContract("GitWorkingBranchResponse", (await gitValidators()).validateGitWorkingBranchResponse, data))
}

/**
 * Have CI make the package lock: the setting, the CI files for it and, where the project
 * locks an older Haute, the haute requirement raised, recorded as one save, from a tab
 * showing *workingBranch*: refused 409 `branch_changed` when the project has moved off it.
 */
export function turnOnCiLock(
  workingBranch: string,
  options?: { signal?: AbortSignal },
): Promise<GitCiLockResponse> {
  return post<unknown>("/api/git/ci-lock", { working_branch: workingBranch }, options).then(async (data) => expectGeneratedContract("GitCiLockResponse", (await gitValidators()).validateGitCiLockResponse, data))
}

/** Not now: the offer to have CI make the package lock waits for the next server start. */
export function dismissCiLockOffer(
  options?: { signal?: AbortSignal },
): Promise<GitWorkingBranchResponse> {
  return post<unknown>("/api/git/ci-lock/dismiss", {}, options).then(async (data) => expectGeneratedContract("GitWorkingBranchResponse", (await gitValidators()).validateGitWorkingBranchResponse, data))
}

// The server bounds each step of a Push, Set from .env, Catch up, Spin off and every fetch (git's, gh's
// and Databricks' own timeouts; a fetch may wait out a credential helper renewing what it
// holds for up to 60 seconds), and a first publication runs several: a browser deadline would report a
// failure while the push, the secrets or the moved branches still land.
const UNBOUNDED_BY_THE_BROWSER = { timeout: null }

/** What the analyst chose for the files an operation that replaces the project's files was
 *  refused over (409 `unrecorded_files`): the operation asked again with it records them as
 *  a save or puts them back first (`clearingTheWay` asks). */
export interface GitSettleUnrecorded {
  choice: "record" | "put-back"
  files: string[]
  /** The refusal's token: what the files were when the analyst was asked. */
  token: string
}

/** The options of an operation that replaces the project's files. */
export interface ReplacingFilesOptions {
  signal?: AbortSignal
  settle?: GitSettleUnrecorded
}

function settled(settle: GitSettleUnrecorded | undefined): { settle?: GitSettleUnrecorded } {
  return settle === undefined ? {} : { settle }
}

export function setWorkingBranch(
  branch: string,
  create: boolean,
  { settle, remote, ...options }: ReplacingFilesOptions & { remote?: string } = {},
): Promise<GitSetWorkingBranchResponse> {
  // Opening a teammate's branch reads the remote's tips first, behind any fetch running.
  const opening = remote === undefined ? {} : { remote }
  return post<unknown>(
    "/api/git/working-branch",
    { branch, create, ...opening, ...settled(settle) },
    remote === undefined ? options : { ...UNBOUNDED_BY_THE_BROWSER, ...options },
  ).then(async (data) => expectGeneratedContract("GitSetWorkingBranchResponse", (await gitValidators()).validateGitSetWorkingBranchResponse, data))
}

/** Bind this clone's state volume to a remote for durable storage (hosted mode only). */
export function bindGitStorage(
  remoteUrl: string,
  options?: { signal?: AbortSignal },
): Promise<GitBindStorageResponse> {
  return post<unknown>("/api/git/storage/bind", { remote_url: remoteUrl }, options).then(async (data) => expectGeneratedContract("GitBindStorageResponse", (await gitValidators()).validateGitBindStorageResponse, data))
}

/** Fork a held uc:// location's published state into an empty one. */
export function forkGitStorage(
  sourceUrl: string,
  targetUrl: string,
  options?: { signal?: AbortSignal },
): Promise<GitForkStorageResponse> {
  return post<unknown>(
    "/api/git/storage/fork",
    { source_url: sourceUrl, target_url: targetUrl },
    options,
  ).then(async (data) => expectGeneratedContract("GitForkStorageResponse", (await gitValidators()).validateGitForkStorageResponse, data))
}

/** Measure this fork against the parent it was forked from. On demand only:
 *  the server downloads the parent's whole stored bundle to answer. */
export function checkGitUpstream(
  options?: { signal?: AbortSignal },
): Promise<GitUpstreamStatus> {
  return post<unknown>("/api/git/storage/upstream/check", {}, options).then(async (data) => expectGeneratedContract("GitUpstreamStatusResponse", (await gitValidators()).validateGitUpstreamStatusResponse, data))
}

/** Catch this fork up to its parent's tips, fast-forward only. */
export function pullGitUpstream(
  { settle, ...options }: ReplacingFilesOptions = {},
): Promise<GitFastForwardResponse> {
  return post<unknown>("/api/git/storage/upstream/pull", settled(settle), options).then(async (data) => expectGeneratedContract("GitFastForwardResponse", (await gitValidators()).validateGitFastForwardResponse, data))
}

/** Clear a finished bind result once the dialog has shown it. */
export function acknowledgeGitBind(
  options?: { signal?: AbortSignal },
): Promise<GitWorkingBranchResponse> {
  return post<unknown>("/api/git/storage/bind/ack", {}, options).then(async (data) => expectGeneratedContract("GitWorkingBranchResponse", (await gitValidators()).validateGitWorkingBranchResponse, data))
}

/** Retry a failed sync to the bound remote and return refreshed readiness. */
export function retryGitStorageSync(
  options?: { signal?: AbortSignal },
): Promise<GitWorkingBranchResponse> {
  return post<unknown>("/api/git/storage/retry", {}, options).then(async (data) => expectGeneratedContract("GitWorkingBranchResponse", (await gitValidators()).validateGitWorkingBranchResponse, data))
}

export function setGitIdentity(
  userName: string,
  userEmail: string,
  setGlobal: boolean,
  options?: { signal?: AbortSignal },
): Promise<GitSetIdentityResponse> {
  return post<unknown>(
    "/api/git/identity",
    { user_name: userName, user_email: userEmail, set_global: setGlobal },
    options,
  ).then(async (data) => expectGeneratedContract("GitSetIdentityResponse", (await gitValidators()).validateGitSetIdentityResponse, data))
}

/** Capture on the save ledger the files earlier writes reported uncaptured, as they are on
 *  disk now. Capturing again what is already captured commits nothing, so a retry is safe. */
export function captureFiles(
  paths: string[],
  workingBranch: string | null,
  options?: { signal?: AbortSignal },
): Promise<SaveCapture> {
  return post<unknown>("/api/git/capture", { paths, working_branch: workingBranch }, options).then(async (data) => expectGeneratedContract("SaveCapture", (await gitValidators()).validateSaveCapture, data))
}

export function commitMilestone(
  message: string,
  versionLabel: string | null,
  options?: { signal?: AbortSignal; allowFork?: boolean },
): Promise<GitCommitResponse> {
  return post<unknown>(
    "/api/git/commit",
    { message, version_label: versionLabel, allow_fork: options?.allowFork ?? false },
    { signal: options?.signal },
  ).then(async (data) => expectGeneratedContract("GitCommitResponse", (await gitValidators()).validateGitCommitResponse, data))
}

export function getMilestones(
  limit?: number,
  branch?: string | null,
  options?: { signal?: AbortSignal },
): Promise<GitMilestonesResponse> {
  const p = new URLSearchParams()
  // Explicit `=== undefined` (not truthiness) so a caller-supplied `limit` of 0
  // is forwarded and rejected loudly by the backend (Query(ge=1)) rather than
  // silently swapped for the default.
  if (limit !== undefined) p.set("limit", String(limit))
  if (branch) p.set("branch", branch)
  const qs = p.toString()
  return request<unknown>(`/api/git/milestones${qs ? `?${qs}` : ""}`, options).then(async (data) => expectGeneratedContract("GitMilestonesResponse", (await gitValidators()).validateGitMilestonesResponse, data))
}

/** The version labels taken, the clone's own and those the last fetch brought, newest first. */
export function getVersionLabels(options?: { signal?: AbortSignal }): Promise<GitVersionLabelsResponse> {
  return request<unknown>("/api/git/version-labels", options).then(async (data) => expectGeneratedContract("GitVersionLabelsResponse", (await gitValidators()).validateGitVersionLabelsResponse, data))
}

export function getMilestoneSaves(
  sha: string,
  options?: { signal?: AbortSignal },
): Promise<GitLedgerSavesResponse> {
  return request<unknown>(
    `/api/git/milestones/${encodeURIComponent(sha)}/saves`,
    options,
  ).then(async (data) => expectGeneratedContract("GitLedgerSavesResponse", (await gitValidators()).validateGitLedgerSavesResponse, data))
}

export function getPendingSaves(
  branch?: string | null,
  options?: { signal?: AbortSignal },
): Promise<GitLedgerSavesResponse> {
  const qs = branch ? `?branch=${encodeURIComponent(branch)}` : ""
  return request<unknown>(`/api/git/pending-saves${qs}`, options).then(async (data) => expectGeneratedContract("GitLedgerSavesResponse", (await gitValidators()).validateGitLedgerSavesResponse, data))
}

/** Whole-forest topology for the graph rail: every working pair's spine plus
 *  ancestry-derived fork attachments. Chrome, not history — callers fetch it
 *  best-effort and degrade to no rail on transport or parser failure. */
export function getGitGraph(
  limit?: number,
  options?: { signal?: AbortSignal },
): Promise<GitGraphResponse> {
  const qs = limit !== undefined ? `?limit=${limit}` : ""
  return request<unknown>(`/api/git/graph${qs}`, options).then(async (data) => expectGeneratedContract("GitGraphResponse", (await gitValidators()).validateGitGraphResponse, data))
}

export function gitArchiveBranch(
  branch: string,
  { settle, ...options }: ReplacingFilesOptions = {},
): Promise<GitArchiveResponse> {
  return post<unknown>("/api/git/archive", { branch, ...settled(settle) }, options).then(async (data) => expectGeneratedContract("GitArchiveResponse", (await gitValidators()).validateGitArchiveResponse, data))
}

/** A branch as a delete's confirmation showed it: the server refuses the delete when the
 *  branch has moved, or become or stopped being the current one, since. */
export interface GitBranchSeen {
  tip: string
  ledger_tip: string | null
  is_current: boolean
  is_checked_out: boolean
}

export function gitDeleteBranch(
  branch: string,
  seen: GitBranchSeen,
  confirm = false,
  options?: { signal?: AbortSignal },
): Promise<GitDeleteBranchResponse> {
  return request<unknown>("/api/git/branches", {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ branch, confirm, seen }),
    ...options,
  }).then(async (data) => expectGeneratedContract("GitDeleteBranchResponse", (await gitValidators()).validateGitDeleteBranchResponse, data))
}

export function getWorkingBranches(
  options?: { signal?: AbortSignal },
): Promise<GitWorkingBranchesResponse> {
  return request<unknown>("/api/git/working-branches", options).then(async (data) => expectGeneratedContract("GitWorkingBranchesResponse", (await gitValidators()).validateGitWorkingBranchesResponse, data))
}

/** Refresh: fetch every remote and list the teammates' branches again; a remote that
 *  could not be reached is named in `unreachable`. */
export function refreshRemoteBranches(
  options?: { signal?: AbortSignal },
): Promise<GitRemoteRefreshResponse> {
  return post<unknown>("/api/git/remote-branches/refresh", {}, { ...UNBOUNDED_BY_THE_BROWSER, ...options }).then(async (data) => expectGeneratedContract("GitRemoteRefreshResponse", (await gitValidators()).validateGitRemoteRefreshResponse, data))
}

export function restoreBranch(
  branch: string,
  options?: { signal?: AbortSignal },
): Promise<GitRestoreResponse> {
  return post<unknown>("/api/git/restore", { branch }, options).then(async (data) => expectGeneratedContract("GitRestoreResponse", (await gitValidators()).validateGitRestoreResponse, data))
}

/** Restore a deleted pair from its trash entry (the inverse of delete —
 *  pure ref/state ops, so it's instant and safe to drive from Undo), under
 *  `asName` when its own name is taken again. */
export function undeleteBranch(
  id: string,
  asName: string | null = null,
  options?: { signal?: AbortSignal },
): Promise<GitUndeleteResponse> {
  return post<unknown>("/api/git/undelete", { id, as_name: asName }, options).then(async (data) => expectGeneratedContract("GitUndeleteResponse", (await gitValidators()).validateGitUndeleteResponse, data))
}

/** Make whole a pair a crash split, as readiness lists it in `broken_pairs`: refs only. */
export function repairBranchPair(
  ledger: string,
  options?: { signal?: AbortSignal },
): Promise<GitRepairPairResponse> {
  return post<unknown>("/api/git/repair-pair", { ledger }, options).then(async (data) => expectGeneratedContract("GitRepairPairResponse", (await gitValidators()).validateGitRepairPairResponse, data))
}

export function createWorkingBranch(
  name: string,
  opts: { at?: string | null; move?: boolean; switch?: boolean; fromRemote?: string | null } = {},
  { settle, ...options }: ReplacingFilesOptions = {},
): Promise<GitCreateWorkingBranchResponse> {
  return post<unknown>(
    "/api/git/working-branches",
    { name, at: opts.at ?? null, move: opts.move ?? false, switch: opts.switch ?? false, from_remote: opts.fromRemote ?? null, ...settled(settle) },
    // From a remote it fetches, which the server bounds, as it does Catch up's.
    opts.fromRemote ? { ...UNBOUNDED_BY_THE_BROWSER, ...options } : options,
  ).then(async (data) => expectGeneratedContract("GitCreateWorkingBranchResponse", (await gitValidators()).validateGitCreateWorkingBranchResponse, data))
}

export function getGitPrefs(
  options?: { signal?: AbortSignal },
): Promise<GitPrefs> {
  return request<unknown>("/api/git/prefs", options).then(async (data) => expectGeneratedContract("GitPrefs", (await gitValidators()).validateGitPrefs, data))
}

export function setGitPrefs(
  prefs: GitPrefs,
  options?: { signal?: AbortSignal },
): Promise<GitPrefs> {
  return post<unknown>("/api/git/prefs", prefs, options).then(async (data) => expectGeneratedContract("GitPrefs", (await gitValidators()).validateGitPrefs, data))
}

/** Configured remotes + the working branch's ahead/behind vs each (S16). */
export function getGitRemotes(
  options?: { signal?: AbortSignal },
): Promise<GitRemotesResponse> {
  return request<unknown>("/api/git/remotes", options).then(async (data) => expectGeneratedContract("GitRemotesResponse", (await gitValidators()).validateGitRemotesResponse, data))
}

/** Whether *remote* answers, needs the analyst to sign in, or could not be reached: the
 *  server's prompt-free check, which fetches nothing and answers within its own deadline. */
export function getGitRemoteAccess(
  remote: string,
  options?: { signal?: AbortSignal },
): Promise<GitRemoteAccess> {
  return request<unknown>(`/api/git/remote-access?remote=${encodeURIComponent(remote)}`, options).then(async (data) => expectGeneratedContract("GitRemoteAccess", (await gitValidators()).validateGitRemoteAccess, data))
}

/** Sign in to *remote*: the server's credential helper may open its sign-in window, and the
 *  server waits up to five minutes for the analyst to finish there. */
export function gitSignIn(
  remote: string,
  options?: { signal?: AbortSignal },
): Promise<GitRemoteAccess> {
  return post<unknown>("/api/git/sign-in", { remote }, { ...UNBOUNDED_BY_THE_BROWSER, ...options }).then(async (data) => expectGeneratedContract("GitRemoteAccess", (await gitValidators()).validateGitRemoteAccess, data))
}

/** Read a 409 push-rejection body; a body with another discriminator reads as null. */
export async function parseGitPushRejection(detail: unknown): Promise<GitPushRejection | null> {
  if (!isPlainObject(detail) || detail.status !== "rejected_diverged") return null
  return expectGeneratedContract("GitPushRejection", (await gitValidators()).validateGitPushRejection, detail)
}

/** Read a 409 milestone-fork body; a body with another discriminator reads as null. */
export async function parseGitMilestoneFork(detail: unknown): Promise<GitMilestoneFork | null> {
  if (!isPlainObject(detail) || detail.status !== "would_fork") return null
  return expectGeneratedContract("GitMilestoneFork", (await gitValidators()).validateGitMilestoneFork, detail)
}


/** Deliberately publish branch history to a remote, bootstrapping its default branch when needed (S16/S33). */
export function gitPush(
  remote: string,
  options?: { signal?: AbortSignal },
): Promise<GitPushResponse> {
  return post<unknown>("/api/git/push", { remote }, { ...UNBOUNDED_BY_THE_BROWSER, ...options }).then(async (data) => expectGeneratedContract("GitPushResponse", (await gitValidators()).validateGitPushResponse, data))
}

/** Set the deploy's GitHub secrets the remote's repository lacks, from `.env` (the push
 *  panel's Set from .env); a secret the repository has is never overwritten. */
export function gitSetCiSecrets(
  remote: string,
  options?: { signal?: AbortSignal },
): Promise<GitCiSecrets> {
  return post<unknown>("/api/git/ci-secrets", { remote }, { ...UNBOUNDED_BY_THE_BROWSER, ...options }).then(async (data) => expectGeneratedContract("GitCiSecrets", (await gitValidators()).validateGitCiSecrets, data))
}

/** Catch the working pair up to a remote by fast-forward only (P7 D1/D2) — a
 *  conflict-free ref advance, never a merge. */
export function gitFastForward(
  remote: string,
  { settle, ...options }: ReplacingFilesOptions = {},
): Promise<GitFastForwardResponse> {
  return post<unknown>("/api/git/fast-forward", { remote, ...settled(settle) }, { ...UNBOUNDED_BY_THE_BROWSER, ...options }).then(async (data) => expectGeneratedContract("GitFastForwardResponse", (await gitValidators()).validateGitFastForwardResponse, data))
}

/** What bringing in *remote*'s latest default would do: the server fetches, then works the
 *  merge out without changing the project. Saves since the last milestone are 409
 *  `pending_saves`. */
export function checkBringIn(
  remote: string,
  options?: { signal?: AbortSignal },
): Promise<GitBringInCheck> {
  return post<unknown>("/api/git/bring-in/check", { remote }, { ...UNBOUNDED_BY_THE_BROWSER, ...options }).then(async (data) => expectGeneratedContract("GitBringInCheck", (await gitValidators()).validateGitBringInCheck, data))
}

/** What a Bring in sends back: the branch, its tip and the default's commit the Check
 *  showed, and the choice for every conflict. */
export interface BringInChoices {
  working_branch: string
  default_branch: string
  default_sha: string
  working_sha: string
  choices: { id: string; take: "yours" | "theirs" }[]
  whole_pipelines: "yours" | "theirs" | null
}

/** Bring the checked default's commit into the working branch as one milestone. A merged
 *  pipeline that does not load is 400 `git_merge_unloadable`. */
export function bringIn(
  remote: string,
  body: BringInChoices,
  { settle, ...options }: ReplacingFilesOptions = {},
): Promise<GitBringInResponse> {
  return post<unknown>("/api/git/bring-in", { remote, ...body, ...settled(settle) }, { ...UNBOUNDED_BY_THE_BROWSER, ...options }).then(async (data) => expectGeneratedContract("GitBringInResponse", (await gitValidators()).validateGitBringInResponse, data))
}

/** Set the local fork aside under a dated name and adopt the remote (P7 M3) —
 *  both lineages kept, never a merge. */
export function gitBranchAway(
  remote: string,
  { settle, ...options }: ReplacingFilesOptions = {},
): Promise<GitBranchAwayResponse> {
  return post<unknown>("/api/git/branch-away", { remote, ...settled(settle) }, { ...UNBOUNDED_BY_THE_BROWSER, ...options }).then(async (data) => expectGeneratedContract("GitBranchAwayResponse", (await gitValidators()).validateGitBranchAwayResponse, data))
}

/**
 * Read-only view of a commit's pipeline (S11): materialise the pipeline file
 * `sourceFile` as it stood at `sha` and parse it to the same graph shape the
 * editor loads. Backs the side-by-side comparison view. No checkout — the
 * working tree is untouched.
 */
export function getCommitPipeline(
  sha: string,
  sourceFile: string,
  options?: { signal?: AbortSignal },
): Promise<PipelineGraph> {
  return request<unknown>(
    `/api/git/show/${encodeURIComponent(sha)}?source_file=${encodeURIComponent(sourceFile)}`,
    options,
  ).then(async (data) => pipelineGraphFromContract(await graphValidator(), data))
}

/** A commit's breadcrumb context — nearest ancestor milestone + distance (S11).
 *  `base` adds the commit delta `base..sha` (the historic↔current span). */
export function getCommitContext(
  sha: string,
  options?: { signal?: AbortSignal; base?: string },
): Promise<GitCommitContext> {
  const query = options?.base ? `?base=${encodeURIComponent(options.base)}` : ""
  return request<unknown>(
    `/api/git/commit-context/${encodeURIComponent(sha)}${query}`,
    options,
  ).then(async (data) => expectGeneratedContract("GitCommitContext", (await gitValidators()).validateGitCommitContext, data))
}

/**
 * Restore an earlier version of the current branch as one new save on it: what is
 * on disk is recorded first, then the restore, then the files are rewritten. The
 * branch is not left and the saves since stay in the history.
 */
export function restoreVersion(
  sha: string,
  options?: { signal?: AbortSignal },
): Promise<GitRestoreVersionResponse> {
  return post<unknown>("/api/git/restore-version", { sha }, options).then(async (data) => expectGeneratedContract("GitRestoreVersionResponse", (await gitValidators()).validateGitRestoreVersionResponse, data))
}
