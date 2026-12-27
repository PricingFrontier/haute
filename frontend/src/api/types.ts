/** Shared API response/request types for the Haute backend. */

import type { RuntimeNodeKey } from "../generated/api-contracts.generated"
import type { toCanonicalGraphPayload } from "../utils/graphSnapshot"

// Re-export canonical types from their source locations
import type {
  PipelineEdge,
  PipelineGraph,
} from "../types/node"
import type {
  EvaluationPreviewPayload as EvaluationPreview,
  ExplorePivotMemberOption as GeneratedExplorePivotMemberOption,
  ExplorePivotMembersResponse as GeneratedExplorePivotMembersResponse,
  ExplorePivotPath as GeneratedExplorePivotPath,
  ExplorePivotResult as GeneratedExplorePivotResult,
  ExplorePivotRunResponse as GeneratedExplorePivotRunResponse,
  ExplorePivotStatusResponse as GeneratedExplorePivotStatusResponse,
  MlflowDestinationEntry as GeneratedMlflowDestinationEntry,
  NodeDataStatusResponse as GeneratedNodeDataStatusResponse,
  CreateNodeInstanceResponse as GeneratedCreateNodeInstanceResponse,
  CreateSubmodelResponse as GeneratedCreateSubmodelResponse,
  DissolveSubmodelResponse as GeneratedDissolveSubmodelResponse,
  PreviewNodeResponse as GeneratedPreviewNodeResponse,
  PreviewProgressResponse,
  EditorIdentityRequestNode as GeneratedEditorIdentityRequestNode,
  OptimiserApplyRequest as GeneratedOptimiserApplyRequest,
  OptimiserQuoteFilters as GeneratedOptimiserQuoteFilters,
  SubmodelGraphResponse as GeneratedSubmodelGraphResponse,
  TraceResponse as GeneratedTraceResponse,
  WriteOutputResponse as GeneratedWriteOutputResponse,
  OptimiserFrontierAutoRangeStatusResponse as GeneratedOptimiserFrontierAutoRangeStatusResponse,
  OptimiserFrontierResponse as GeneratedOptimiserFrontierResponse,
  OptimiserSolveResult as GeneratedOptimiserSolveResult,
  OptimiserStatusResponse as GeneratedOptimiserStatusResponse,
  TrainEstimateResponse as GeneratedTrainEstimateResponse,
  TrainResponse as GeneratedTrainResponse,
  TrainStatusResponse as GeneratedTrainStatusResponse,
} from "../generated/api-contracts.generated"
import type {
  ExecutionMemoryPressureEventPayload,
  ExecutionMetricsPayload,
  ExecutionStrategyBoundaryCollectionPayload as GeneratedExecutionStrategyCollection,
  ExecutionStrategyBoundaryPayload as GeneratedExecutionStrategyBoundary,
  ExecutionStrategyDiagnosticPayload as GeneratedExecutionStrategyDiagnostic,
  ExecutionStrategyProjectionCausePayload as GeneratedExecutionStrategyProjectionCause,
  ExecutionStrategyProvenancePayload as GeneratedExecutionStrategyProvenance,
  ExecutionStrategyReasonPayload as GeneratedExecutionStrategyReason,
} from "../generated/api-contracts.generated"
export type { PipelineGraph } from "../types/node"

/** A prospective node to name; the editor always sends its source handles. */
export type EditorIdentityRequestNode = GeneratedEditorIdentityRequestNode & { source_handles: string[] }

export interface EditorIdentityBatchRequest {
  nodes: EditorIdentityRequestNode[]
  /** The document's naming context, as save receives it; the response then lists its violations. */
  graph?: ReturnType<typeof toCanonicalGraphPayload> & { preserved_blocks?: string[] }
  /** Give each node, in order, the first free name instead of reporting a collision. */
  allocate?: boolean
}

// Editor identities, Polars step rendering and pipeline settings are generated.
export type {
  EditorIdentitiesResponse as EditorIdentityBatchResponse,
  EditorIdentityResponseNode as EditorNodeIdentity,
  PipelineRepairOption,
  PipelineRepairOptionsResponse,
  PipelineSettingsResponse,
  PipelineSettingsValues,
  PolarsFreeCodeColumnsResponse,
  PolarsStepsRenderResponse,
} from "../generated/api-contracts.generated"
export type ExecutionMemoryPressureEvent = ExecutionMemoryPressureEventPayload

export type ExecutionStrategyBoundary = GeneratedExecutionStrategyBoundary

export type ExecutionStrategyReason = GeneratedExecutionStrategyReason & {
  topological_rank: number | null
  node_id: RuntimeNodeKey | null
  operator: string | null
}

export type ExecutionStrategyProvenance = GeneratedExecutionStrategyProvenance

export type ExecutionStrategyProjectionCause = GeneratedExecutionStrategyProjectionCause

export type ExecutionStrategyBoundedCollection<T> = {
  state: GeneratedExecutionStrategyCollection["state"]
  total_count: GeneratedExecutionStrategyCollection["total_count"]
  items: T[]
  [key: string]: unknown
}

export type ExecutionStrategyDiagnostic = GeneratedExecutionStrategyDiagnostic & {
  boundaries: ExecutionStrategyBoundedCollection<ExecutionStrategyBoundary>
  reasons: ExecutionStrategyBoundedCollection<ExecutionStrategyReason>
  provenance: ExecutionStrategyBoundedCollection<ExecutionStrategyProvenance>
}

/**
 * The execution metrics a response carries, checked through the shared execution-metrics
 * validator, with the strategy diagnostic in the shape `parseExecutionStrategyDiagnostic` gives it.
 */
export type ExecutionMetrics = Omit<ExecutionMetricsPayload, "execution_strategy"> & {
  execution_strategy: ExecutionStrategyDiagnostic | null
}

// The preview, the inputs it reads and its progress are generated; its execution metrics
// are checked through the shared module.
export type PreviewNodeResponse = Omit<GeneratedPreviewNodeResponse, "execution_metrics"> & {
  execution_metrics: ExecutionMetrics | null
}

export type {
  NodeMemoryInfo as NodeMemory,
  NodeTimingInfo as NodeTiming,
  JsonCacheInferResponse,
  PreviewInputsResponse,
  PreviewProgressResponse,
  PreviewSeedPlanEntry,
  SchemaResponse as SchemaResult,
  SchemaWarning,
} from "../generated/api-contracts.generated"

/** A preview's step progress while it is in flight: every answer of the poll but `idle`. */
export type PreviewProgress = Omit<PreviewProgressResponse, "phase"> & {
  phase: Exclude<PreviewProgressResponse["phase"], "idle">
}

/** One generation a trace reads: an entry of the preview's `seed_plan`. */
export type { TraceSeedPlanEntry } from "../generated/api-contracts.generated"

// The save and the submodel actions are generated; a graph they answer with is the
// editor's React Flow graph (`withPipelineGraph`).
type WithEditorGraph<T> = Omit<T, "graph"> & { graph: PipelineGraph }
export type SubmodelCreateResponse = WithEditorGraph<GeneratedCreateSubmodelResponse>
export type NodeInstanceCreateResponse = WithEditorGraph<GeneratedCreateNodeInstanceResponse>
export type SubmodelGraphResponse = WithEditorGraph<GeneratedSubmodelGraphResponse>
export type DissolveSubmodelResponse = WithEditorGraph<GeneratedDissolveSubmodelResponse>
export type { SavePipelineResponse } from "../generated/api-contracts.generated"

export type TraceResponse = Omit<GeneratedTraceResponse, "trace"> & {
  trace: import("../types/trace").TraceResult
}

// The output write, its destination and the OUTPUT dry run are generated.
export type WriteOutputResponse = Omit<GeneratedWriteOutputResponse, "execution_metrics"> & {
  execution_metrics: ExecutionMetrics | null
}

export type {
  OutputAssembleDryRunResponse,
  OutputDestinationResponse,
} from "../generated/api-contracts.generated"

// ---------------------------------------------------------------------------
// Data In/Out capabilities (GET /api/io-capabilities)
// ---------------------------------------------------------------------------

/**
 * One format's capabilities from the dataInput/dataOutput registry.
 * Mirrors `IoFormatCapability` in `src/haute/schemas.py` so the frontend
 * never hard-codes registry knowledge: its grouping, input/output modes,
 * accepted arguments, execution guarantees, and unavailable engines.
 */
export type {
  IoCapabilitiesResponse,
  IoCapabilityGroup,
  IoFieldCapability,
  IoFormatCapability,
} from "../generated/api-contracts.generated"

// ---------------------------------------------------------------------------
// The workbench (GET /api/workbench, GET /api/workbench/tables, GET and PUT
// /api/workbench/form, whose form is the file's canonical shape, and GET
// /api/workbench/params, a params file's header and a column's values)
// ---------------------------------------------------------------------------

export type {
  ChargedAmounts,
  ChartWidget,
  CollectionWidget,
  ColumnLook,
  Condition,
  ConditionGroup,
  CsvExport,
  CsvImport,
  EntryCharge,
  ExcelCellsExport,
  ExcelExport,
  ExcelImport,
  ExportBlock,
  ExportCell,
  ExportColumnText,
  ExportWidget,
  FieldRef,
  FormSchema,
  FormSpec,
  HeadingWidget,
  ImportWidget,
  Page,
  RowCount,
  RowsCondition,
  RowTest,
  RowTotal,
  SchemaColumn,
  SchemaTable,
  Section,
  ShowWhen,
  HttpImport,
  SqlImport,
  TableInputWidget,
  TextBoxWidget,
  Theme,
  TrueFalseText,
  WorkbenchAppEditing,
  WorkbenchAppEditingResponse,
  WorkbenchAppAmendmentAnswer,
  WorkbenchAppAmendmentCheck,
  WorkbenchAppFormResponse,
  WorkbenchAppImportRequest,
  WorkbenchAppPeopleResponse,
  WorkbenchAppPriceRequest,
  WorkbenchAppQuoteEntry,
  WorkbenchImportResponse,
  WorkbenchAppPoliciesResponse,
  WorkbenchAppPolicyArchive,
  WorkbenchAppPolicyEntries,
  WorkbenchAppPolicyEntry,
  WorkbenchAppPolicyQuote,
  WorkbenchAppPolicyStep,
  WorkbenchAppPolicyResponse,
  WorkbenchAppPolicyRow,
  WorkbenchAppPriceResponse,
  WorkbenchAppQuote,
  WorkbenchAppQuoteActivityEntry,
  WorkbenchAppQuoteActivityResponse,
  WorkbenchAppQuoteReopen,
  WorkbenchAppQuoteBind,
  WorkbenchAppQuoteUndo,
  WorkbenchAppQuoteAssign,
  WorkbenchAppQuoteChange,
  WorkbenchAppQuoteChanged,
  WorkbenchAppQuoteChangeResponse,
  WorkbenchAppQuoteCreateRequest,
  WorkbenchAppQuoteAmendRequest,
  WorkbenchAppQuoteAmendResponse,
  WorkbenchAppQuoteAmending,
  WorkbenchAppQuoteNote,
  WorkbenchAppQuoteOutcome,
  WorkbenchAppQuoteResponse,
  WorkbenchAppQuoteSaveRequest,
  WorkbenchAppQuoteSource,
  WorkbenchAppQuoteStore,
  WorkbenchAppRelatedQuote,
  WorkbenchAppReleaseResponse,
  WorkbenchCatalogueTable,
  WorkbenchColumn,
  WorkbenchFormResponse,
  WorkbenchFormSaveResponse,
  WorkbenchParamFileResponse,
  WorkbenchStatusResponse,
  WorkbenchStoreCatalogueResponse,
  WorkbenchStoreCompareResponse,
  WorkbenchStoreDifference,
  WorkbenchStoreExtra,
  WorkbenchStoreRename,
  WorkbenchStoreSqlResponse,
  WorkbenchTable,
  WorkbenchTablesResponse,
  WorkbenchTestQuoteMove,
  WorkbenchTestQuoteOpenResponse,
  WorkbenchTestQuoteRunResponse,
  WorkbenchTestQuotesAcceptResponse,
  WorkbenchTestQuotesResponse,
  WorkbenchTestQuoteSummary,
  WorkbenchTestQuoteTarget,
  WorkbenchTestQuoteWriteResponse,
} from "../generated/api-contracts.generated"

// ---------------------------------------------------------------------------
// Cache-inventory contracts (/api/cache)
// ---------------------------------------------------------------------------

// The cache-inventory responses are generated.
export type {
  CacheClearResponse,
  CacheNodeEntry,
  CacheNodesResponse,
  CacheUsageResponse,
} from "../generated/api-contracts.generated"

// ---------------------------------------------------------------------------
// Input-cache contracts (/api/input-cache)
// ---------------------------------------------------------------------------

// The input-cache requests are generated, as the routes read them.
export type {
  InputCacheBuildRequest,
  InputCacheSourceRequest,
} from "../generated/api-contracts.generated"

// The input-cache responses are generated.
export type {
  InputCacheBuildResponse,
  InputCacheCancelResponse,
  InputCacheJobStatusResponse,
  InputCacheSnapshotStatusResponse as InputCacheSnapshotResponse,
} from "../generated/api-contracts.generated"

// ---------------------------------------------------------------------------
// Graph payload — internal to the API client layer
// ---------------------------------------------------------------------------

import type { Node } from "@xyflow/react"
import type { GlobalConstant } from "../utils/globalConstants"

/** Graph payload accepted by most pipeline endpoints. */
export type GraphPayload = {
  nodes: Node[]
  edges: PipelineEdge[]
  submodels?: Record<string, unknown>
  preamble?: string
  global_constants?: GlobalConstant[]
  global_constants_error?: string | null
}

declare const preparedGraphBrand: unique symbol

/**
 * The graph a request that runs the pipeline sends: only the request gateway makes
 * one (`utils/requestGateway.ts`), so no caller sends a graph it built itself.
 */
export type PreparedGraph = GraphPayload & { readonly [preparedGraphBrand]: true }

// ---------------------------------------------------------------------------
// OUTPUT assemble dry-run (/api/output-assemble/dry-run)
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Modelling types
// ---------------------------------------------------------------------------

// Generated from the backend response models (scripts/generate_api_contracts.py).
export type {
  DispersionEstimateResponse as DispersionEstimateStart,
  DispersionEstimateStatusResponse as DispersionEstimateStatus,
  EvaluationPreviewPayload as EvaluationPreview,
  GpuFamilyStatus,
  LogExperimentResponse,
  ModellingGpuStatusResponse,
  ModelSaveDestinationResponse,
  SaveModelResponse,
} from "../generated/api-contracts.generated"
export type {
  MlflowDestinationEntry,
  MlflowDestinationsResponse,
  MlflowExperimentSummary as MlflowExperiment,
  MlflowModelSummary as MlflowModel,
  MlflowModelVersionSummary as MlflowModelVersion,
  MlflowRunSummary as MlflowRun,
  MlflowSettingsResponse,
  MlflowTestConnectionResponse,
} from "../generated/api-contracts.generated"

/** The three tracking destinations; a request's `""` means the local folder. */
export type MlflowDestinationKey = GeneratedMlflowDestinationEntry["key"]

export type {
  MlflowSettingsUpdateRequest,
  MlflowTestConnectionRequest,
} from "../generated/api-contracts.generated"

/** Why a training estimate cannot size its input: one reason from a closed set. */
export type TrainEstimateUnavailable =
  | { reason: "row_count_unprovable"; blocking_node_id: RuntimeNodeKey }
  | { reason: "schema_unresolvable"; blocking_node_id: null }

/**
 * The generated estimate with its cross-field rules applied by
 * `parseTrainEstimateResponse`: the reason is the discriminated union above,
 * and an omitted evaluation preview is null. Memory figures are null exactly
 * when `unavailable` is set; `total_rows` only for `row_count_unprovable`.
 */
export type TrainEstimate = Omit<GeneratedTrainEstimateResponse, "unavailable" | "evaluation_preview"> & {
  unavailable: TrainEstimateUnavailable | null
  evaluation_preview: EvaluationPreview | null
}

export type DispersionParam = "theta" | "var_power"

export interface TrainFeatureImportanceRow {
  feature: string
  importance: number
}

export interface TrainDoubleLiftRow {
  decile: number
  actual: number
  predicted: number
  count: number
}

export interface TrainShapSummaryRow {
  feature: string
  mean_abs_shap: number
}

export interface TrainAveBin {
  label: string
  exposure: number
  avg_actual: number
  avg_predicted: number
}

export interface TrainAvePerFeatureRow {
  feature: string
  type: string
  bins: TrainAveBin[]
}

export interface TrainResidualHistogramRow {
  bin_center: number
  count: number
  weighted_count: number
}

export interface ActualVsPredictedRow {
  actual: number
  predicted: number
  weight: number
}

export interface LorenzCurvePoint {
  cum_weight_frac: number
  cum_actual_frac: number
}

export interface PdpGridPoint {
  value: number | string | null
  avg_prediction: number
}

export interface PdpFeatureRow {
  feature: string
  type: string
  grid: PdpGridPoint[]
  error?: string
  error_type?: string
}

/** Inference fields are null when `glm_inference.valid` is false. */
export interface GlmCoefficientRow {
  feature: string
  coefficient: number
  std_error: number | null
  z_value: number | null
  p_value: number | null
  significance: string | null
}

/** Bounds are null when inference is not valid. */
export interface GlmRelativityRow {
  feature: string
  relativity: number
  ci_lower: number | null
  ci_upper: number | null
}

export interface GlmInference {
  /** RustyStats' inference status, or `singular_design`. */
  status: string
  valid: boolean
  /** `model` or the robust type (HC0 to HC3) when valid; null otherwise. */
  standard_errors: string | null
  /** Why statistics are unavailable; null when valid. */
  reason: string | null
}

export interface GlmSmoothTerm {
  term: string
  k: number
  edf: number
  lambda: number
}

export interface GlmRegularization {
  penalty: "ridge" | "lasso" | "elastic_net"
  mode: "cross_validation" | "fixed"
  /** The penalty RustyStats applied. */
  alpha: number
  l1_ratio: number | null
  n_nonzero: number
  cv_folds: number | null
  cv_selection: string | null
  cv_seed: number | null
}

export interface TrainDiagnosticsError {
  diagnostic: string
  error: string
  error_type: string
}

export interface TrainFeatureSelectionExcludedColumn {
  column: string
  reason: "target" | "weight" | "offset" | "fold" | "identifier" | "evaluation" | "not_selected" | "not_in_formula"
}

export interface TrainFeatureSelectionCollection<T> {
  state: "available" | "truncated"
  total_count: number
  items: T[]
}

export interface TrainFeatureSelection {
  schema_version: 1
  mode: "explicit" | "glm_terms"
  feature_count: number
  detail_state: "available" | "truncated"
  features: TrainFeatureSelectionCollection<string>
  retained_metadata: TrainFeatureSelectionCollection<TrainFeatureSelectionExcludedColumn>
  excluded_columns: TrainFeatureSelectionCollection<TrainFeatureSelectionExcludedColumn>
}

/** One axis of an EBM term: the missing bin first, then categories or value bins. */
export interface EbmTermAxis {
  feature: string
  type: "nominal" | "continuous"
  labels: string[]
  cuts?: number[]
}

/** An EBM main effect (scores per bin) or pairwise interaction (a score grid). */
export interface EbmTerm {
  term: string
  features: string[]
  kind: "main" | "interaction"
  importance: number
  axes: EbmTermAxis[]
  scores: number[] | number[][]
}

/** A table's values nested one array level per axis, in axis order. */
export type NestedNumbers = number | NestedNumbers[]

/** One rating table of a t-boost model; ``scores`` are link-scale. */
export interface TBoostTable {
  term: string
  features: string[]
  order: number
  importance: number
  axes: EbmTermAxis[]
  scores: NestedNumbers[]
  /** ``exp`` of the scores under a log link, else null. */
  relativities: NestedNumbers[] | null
  /** Training mass per cell: the sum of weight times offset. */
  support: NestedNumbers[]
}

/** An effect over t-boost's dense-cell budget, which has no table. */
export interface TBoostFactoredEffect {
  term: string
  features: string[]
  importance: number
}

/** A t-boost model's rating tables, ranked by importance. */
export interface TBoostTables {
  link: "identity" | "log" | "logit"
  base_value: number
  tables: TBoostTable[]
  factored: TBoostFactoredEffect[]
}

// The training contracts are generated (scripts/generate_api_contracts.py).
export type {
  EvaluationMetricSummaryPayload as EvaluationMetricSummary,
  EvaluationReportPayload as EvaluationReport,
  MlflowExportReceipt,
  ModelFileExportReceipt,
  TrainExportReceipts,
  TrainShapBeeswarmFeature,
  TrainShapCurveFeature,
  TrainShapCurvePoint,
  TuningReportPayload as TuningReport,
} from "../generated/api-contracts.generated"

/**
 * Fields the server model leaves as open objects (diagnostic rows, loss history)
 * or that the UI reshapes (feature selection); `parseTrainResponse` gives them
 * these shapes on top of the generated structure.
 */
type TrainResponseUiFields = {
  feature_importance: TrainFeatureImportanceRow[]
  loss_history: Array<{ iteration: number; [key: string]: number }>
  validation_loss_history: Array<{ iteration: number; [key: string]: number }>
  double_lift: TrainDoubleLiftRow[]
  shap_summary: TrainShapSummaryRow[]
  feature_importance_loss: TrainFeatureImportanceRow[]
  ave_per_feature: TrainAvePerFeatureRow[]
  residuals_histogram: TrainResidualHistogramRow[]
  actual_vs_predicted: ActualVsPredictedRow[]
  lorenz_curve: LorenzCurvePoint[]
  lorenz_curve_perfect: LorenzCurvePoint[]
  pdp_data: PdpFeatureRow[]
  glm_coefficients: GlmCoefficientRow[]
  glm_relativities: GlmRelativityRow[]
  glm_inference: GlmInference | null
  glm_smooth_terms: GlmSmoothTerm[]
  glm_regularization: GlmRegularization | null
  ebm_terms: EbmTerm[]
  tboost_tables: TBoostTables | null
  diagnostics_errors: TrainDiagnosticsError[]
  feature_selection: TrainFeatureSelection | null
}

export type TrainResponse = Omit<GeneratedTrainResponse, keyof TrainResponseUiFields> & TrainResponseUiFields

type TrainStatusUiFields = {
  train_loss_history: Array<{ iteration: number; [key: string]: number }>
  result: TrainResponse | null
  execution_metrics: ExecutionMetrics | null
  feature_selection: TrainFeatureSelection | null
}

export type TrainStatusResponse = Omit<GeneratedTrainStatusResponse, keyof TrainStatusUiFields> & TrainStatusUiFields

// ---------------------------------------------------------------------------
// Explore types
// ---------------------------------------------------------------------------

// The profile's column and overview statistics are generated with the node-data
// responses that carry them.
export type {
  ExploreColumnStat,
  
  ExploreHistogram,
  ExploreOverviewSummary,
} from "../generated/api-contracts.generated"

/** Lightweight descriptor of a materialised Explore cache entry. */
export const NODE_DATA_POINT_KINDS = ["data_input", "api_input_table", "node_output"] as const

export type NodeDataPointKind = (typeof NODE_DATA_POINT_KINDS)[number]

export const NODE_DATA_POINT_STATES = [
  "current",
  "stale",
  "partial",
  "missing",
  "building",
  "corrupt",
] as const

export type NodeDataPointState = (typeof NODE_DATA_POINT_STATES)[number]

/** A generation's column set: every column, or exactly the named ones. */
export type NodeDataColumns = "all" | string[]

export type NodeDataRetention = "pinned" | "automatic"

// The node-data responses are generated, and with them the point the banding,
// rating-level and data-profile responses carry.
export type {
  BandingHistogramBin,
  BandingStatsResponse,
  NodeDataClearResponse,
  NodeDataGeneration,
  
  NodeDataPointResponse,
  NodeDataProfile,
  NodeDataProfileResponse,
  NodeDataRunResponse,
  
  RatingLevelsResponse,
} from "../generated/api-contracts.generated"

export type NodeDataStatusResponse = Omit<GeneratedNodeDataStatusResponse, "execution_metrics"> & {
  execution_metrics: ExecutionMetrics | null
}

export type ExplorePivotMemberKey =
  | { kind: "null" | "nan"; value: null }
  | { kind: "string" | "integer" | "date" | "datetime" | "time" | "decimal"; value: string }
  | { kind: "boolean"; value: boolean }
  | { kind: "float"; value: number }

export type {
  ExplorePivotFailure,
} from "../generated/api-contracts.generated"

// The pivot responses are generated; the UI narrows each member key to the
// value its kind carries and parses execution metrics with the shared parser.
export type ExplorePivotPath = Omit<GeneratedExplorePivotPath, "members"> & {
  members: ExplorePivotMemberKey[]
}

export type ExplorePivotMemberOption = Omit<GeneratedExplorePivotMemberOption, "key"> & {
  key: ExplorePivotMemberKey
}

export type ExplorePivotResult = Omit<
  GeneratedExplorePivotResult,
  "row_paths" | "column_paths" | "execution_metrics"
> & {
  row_paths: ExplorePivotPath[]
  column_paths: ExplorePivotPath[]
  execution_metrics: ExecutionMetrics | null
}

export type ExplorePivotRunResponse = Omit<GeneratedExplorePivotRunResponse, "result"> & {
  result: ExplorePivotResult | null
}

export type ExplorePivotStatusResponse = Omit<
  GeneratedExplorePivotStatusResponse,
  "result" | "execution_metrics"
> & {
  result: ExplorePivotResult | null
  execution_metrics: ExecutionMetrics | null
}

export type ExplorePivotMembersResponse = Omit<GeneratedExplorePivotMembersResponse, "members"> & {
  members: ExplorePivotMemberOption[]
}

export type {
  ModelSaveDestinationRequest,
  SaveModelRequest,
} from "../generated/api-contracts.generated"

// ---------------------------------------------------------------------------
// Optimiser types
// ---------------------------------------------------------------------------

// The optimiser responses are generated, frontier points and factor-table rows
// included; the status responses parse execution metrics with the shared parser.
export type {
  OptimiserApplyResponse as ApplyOptimiserResponse,
  OptimiserAdjustmentBar,
  OptimiserAdjustmentReport,
  OptimiserAdjustmentWeighting,
  OptimiserBisectionProbe,
  OptimiserDiagnosticError,
  OptimiserEffectiveBound,
  OptimiserFactorTableRow,
  OptimiserInputSummary,
  OptimiserOnlineFrontierPoint,
  OptimiserQuoteColumn,
  OptimiserRatebookCdTrace,
  OptimiserRatebookCdTraceRecord,
  OptimiserRatebookFrontierPoint,
  OptimiserEstimateResponse as OptimiserEstimate,
  OptimiserFrontierAutoRangeStartResponse as FrontierAutoRangeStartResponse,
  OptimiserFrontierPointSummary as FrontierPointSummary,
  OptimiserFrontierSelectResponse as FrontierSelectResponse,
  OptimiserHistoryEntry,
  OptimiserMlflowLogResponse as MlflowLogResponse,
  OptimiserSaveResponse as SaveOptimiserResponse,
  
  OptimiserSegmentIndexResponse,
  OptimiserSegmentKey,
  OptimiserSegmentRow,
  OptimiserSegmentsResponse,
  OptimiserSolveResponse,
} from "../generated/api-contracts.generated"

/** The Quotes explorer's filters (OPT-V12), combined with AND, as the apply route reads them. */
export type OptimiserQuoteFilters = Required<GeneratedOptimiserQuoteFilters>

/** A Quotes page's query beyond its target, always fully specified so one query has one cache key. */
export type OptimiserApplyQuery = Required<
  Omit<GeneratedOptimiserApplyRequest, "job_id" | "point_index" | "filters">
> & { filters: OptimiserQuoteFilters }

/** Omitting `point_index` pages the job's own solve; a number, that frontier point. */
export type ApplyOptimiserRequest = OptimiserApplyQuery
  & Pick<GeneratedOptimiserApplyRequest, "job_id" | "point_index">

export type {
  OptimiserMlflowLogRequest as LogOptimiserToMlflowRequest,
  OptimiserSaveRequest as SaveOptimiserRequest,
} from "../generated/api-contracts.generated"

/** A typed frontier row: price-contour's point, per-constraint columns as maps. */
export type FrontierPoint = GeneratedOptimiserFrontierResponse["points"][number]

export type FrontierResponse = GeneratedOptimiserFrontierResponse

/** A solve's frontier as the results store keeps it. */
export type FrontierData = Omit<FrontierResponse, "status">

export const JOB_STATUS_VALUES = [
  "running",
  "completed",
  "error",
  "cancelled",
  "superseded",
  "timed_out",
  "memory_limited",
  "contract_error",
] as const

export type JobStatus = typeof JOB_STATUS_VALUES[number]

export const FAILED_JOB_STATUSES: ReadonlySet<JobStatus> = new Set([
  "error",
  "cancelled",
  "superseded",
  "timed_out",
  "memory_limited",
  "contract_error",
])

export const TERMINAL_JOB_STATUSES: ReadonlySet<JobStatus> = new Set([
  "completed",
  ...FAILED_JOB_STATUSES,
])

export type FrontierAutoRangeStatusResponse = Omit<
  GeneratedOptimiserFrontierAutoRangeStatusResponse,
  "execution_metrics"
> & {
  execution_metrics: ExecutionMetrics | null
}

export type OptimiserSolveResult = Omit<GeneratedOptimiserSolveResult, "frontier"> & {
  frontier: FrontierResponse | null
}

export type OptimiserStatusResponse = Omit<
  GeneratedOptimiserStatusResponse,
  "result" | "frontier" | "execution_metrics"
> & {
  result: OptimiserSolveResult | null
  frontier: FrontierResponse | null
  execution_metrics: ExecutionMetrics | null
}

// ---------------------------------------------------------------------------
// Databricks types
// ---------------------------------------------------------------------------

// Generated from the backend response models (scripts/generate_api_contracts.py).
export type {
  CatalogListResponse as DatabricksCatalogsResponse,
  SchemaListResponse as DatabricksSchemasResponse,
  TableListResponse as DatabricksTablesResponse,
  WarehouseListResponse as DatabricksWarehousesResponse,
} from "../generated/api-contracts.generated"

// ---------------------------------------------------------------------------
// MLflow browser types
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// File browsing types
// ---------------------------------------------------------------------------

export type {
  BrowseFilesResponse,
  FileItem as FileListItem,
  ModelFileInspectionResponse,
  ProjectFileDeleteResponse,
  ProjectFileEntry,
  ProjectFileWriteResponse,
  ProjectFolderResponse,
} from "../generated/api-contracts.generated"

/** The Files panel's two places: the pipeline folder's versioned files/, and the project root's local files/. */
export type ProjectFilePlace = import("../generated/api-contracts.generated").ProjectFolderResponse["place"]

// ---------------------------------------------------------------------------
// Utility types
// ---------------------------------------------------------------------------

// Generated from the backend response models (scripts/generate_api_contracts.py).
export type {
  UtilityDeleteResponse,
  UtilityFileItem as UtilityFile,
  UtilityListResponse,
  UtilityReadResponse,
  UtilityWriteResponse as UtilityWriteResult,
} from "../generated/api-contracts.generated"

// ---------------------------------------------------------------------------
// Git types
// ---------------------------------------------------------------------------

// Generated from the backend response models (scripts/generate_api_contracts.py).
export type {
  GitArchiveResponse,
  GitBindStorageResponse,
  GitBranchAwayResponse,
  GitBringInCheck,
  GitBringInResponse,
  GitBrokenPair,
  GitLockNotice,
  GitCiPipeline,
  GitCiLockResponse,
  GitCiSecrets,
  GitCommitContext,
  GitCommitRef,
  GitCommitResponse,
  GitCreateWorkingBranchResponse,
  GitDeleteBranchResponse,
  GitDeletedBranch,
  GitFastForwardResponse,
  GitFileChange,
  GitKnownRemote,
  GitForkStorageResponse,
  GitGraphBranch,
  GitGraphEntry,
  GitGraphResponse,
  GitLedgerSave,
  GitLedgerSavesResponse,
  GitManagedBranch,
  GitMergeConflict,
  GitConflictSide,
  GitMilestoneEntry,
  GitMilestonesResponse,
  GitPrefs,
  GitPushResponse,
  GitRemote,
  GitRemoteAccess,
  GitRemoteBranch,
  GitRemoteLeg,
  GitRemoteRefreshResponse,
  GitRemotesResponse,
  GitRepairPairResponse,
  GitRestoreResponse,
  GitRestoreVersionResponse,
  GitSetIdentityResponse,
  GitSetWorkingBranchResponse,
  GitStorageBind,
  GitUndeleteResponse,
  GitVersionLabel,
  GitVersionLabelsResponse,
  GitWorkingBranchesResponse,
  GitWorkingBranchResponse,
  GitUpstreamStatusResponse as GitUpstreamStatus,
  SaveCapture,
} from "../generated/api-contracts.generated"

// The 409 advisory bodies of a diverged push and a forking milestone.
export type { GitMilestoneFork, GitPushRejection } from "../generated/api-contracts.generated"
