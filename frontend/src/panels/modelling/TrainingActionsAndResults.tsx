import { useMemo } from "react"
import { Play, Loader2, AlertTriangle, RefreshCw, CheckCircle2, Database, XCircle } from "lucide-react"
import type { TrainResult, TrainProgress } from "../../stores/useNodeResultsStore"
import type { TrainEstimate, TrainEstimateUnavailable } from "../../api/types"
import type { NodeAddressEntry, RuntimeNodeKey } from "../../generated/api-contracts.generated"
import { keyText } from "../../utils/answerAddresses"
import { MODEL_COLORS } from "../../theme/colors"
import { TrainingProgress as TrainingProgressPanel } from "./TrainingProgress"
import ExecutionDiagnosticsSummary from "../../components/ExecutionDiagnosticsSummary"
import type { ExecutionMetrics } from "../../api/types"
import { EVALUATION_PREVIEW_FAILED } from "./evaluationPreview"

// The backend states a training job's peak as a fixed part and what each row adds,
// both measured for the model family, so the peak follows the rows training uses.
function trainingPeakMb(estimate: { fixed_mb: number; bytes_per_row: number }, rows: number): number {
  return estimate.fixed_mb + rows * estimate.bytes_per_row / (1024 * 1024)
}

function formatMb(mb: number): string {
  return mb < 1024 ? `${mb.toFixed(0)} MB` : `${(mb / 1024).toFixed(1)} GB`
}

function unavailableEstimateReason(
  unavailable: TrainEstimateUnavailable,
  nodeLabel: (key: RuntimeNodeKey) => string,
): string {
  return unavailable.reason === "row_count_unprovable"
    ? `The row count at "${nodeLabel(unavailable.blocking_node_id)}" can't be proven before it runs, so training memory can't be estimated.`
    : "The columns reaching this node can't be resolved before it runs, so training memory can't be estimated."
}

/** Joins named for a sentence: "a", "a" and "b", "a", "b" and "c". */
function joinNames(keys: readonly RuntimeNodeKey[], nodeLabel: (key: RuntimeNodeKey) => string): string {
  const names = keys.map((key) => `"${nodeLabel(key)}"`)
  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`
}

export type TrainingActionsAndResultsProps = {
  /** Current readiness issues, shown before submission. */
  validationMessages?: readonly string[]
  validationDestinations?: readonly string[]
  onValidationMessageClick?: (index: number) => void
  training: boolean
  trainProgress: TrainProgress | null
  estimatedRemainingSeconds?: number | null
  trainResult: TrainResult | null
  /** Why the last training failed, or null. */
  trainError: string | null
  isStale: boolean
  ramEstimate: TrainEstimate | null
  ramEstimateLoading: boolean
  ramEstimateError?: string | null
  /** The `error_code` the estimate was refused with, which tells a failed evaluation preview from a failed memory estimate. */
  ramEstimateErrorCode?: string | null
  /** The estimate is waiting for the pipeline's input-snapshot build to release the budget. */
  estimateWaiting?: boolean
  rowLimit: number | null
  /** The action that opens a node the estimate addresses, or null when it is not on this canvas. */
  nodeOpener?: (address: Pick<NodeAddressEntry, "occurrence" | "node_id">) => (() => void) | null
  terminalMetrics?: ExecutionMetrics | null
  terminalStatus?: string | null
  terminalReason?: string | null
  /** The training worker's traceback when it raised: the "job's error details" its message names. */
  terminalTraceback?: string | null
  /** True while the short start request is waiting for its cancellable job handle. */
  submitting?: boolean
  cancelling?: boolean
  tuningEnabled?: boolean
  onTrain: () => void
  onCancel: () => void
}

export function TrainingActionsAndResults({
  validationMessages = [],
  validationDestinations = [],
  onValidationMessageClick,
  training,
  trainProgress,
  estimatedRemainingSeconds = null,
  trainResult,
  trainError,
  isStale,
  ramEstimate,
  ramEstimateLoading,
  ramEstimateError = null,
  ramEstimateErrorCode = null,
  estimateWaiting = false,
  rowLimit,
  nodeOpener,
  terminalMetrics = null,
  terminalStatus = null,
  terminalReason = null,
  terminalTraceback = null,
  submitting = false,
  cancelling = false,
  tuningEnabled = false,
  onTrain,
  onCancel,
}: TrainingActionsAndResultsProps) {
  // Recalculate training MB and GPU VRAM reactively as row_limit changes
  const adjusted = useMemo(() => {
    // An unavailable estimate has no memory figure to scale.
    if (
      !ramEstimate || ramEstimate.total_rows == null || ramEstimate.bytes_per_row == null
      || ramEstimate.fixed_mb == null
    ) return null
    const sourceRows = ramEstimate.total_rows
    const hasUserLimit = rowLimit != null && rowLimit > 0

    // Effective rows for RAM: user limit, then RAM-safe limit, capped at source
    let rows = sourceRows
    if (hasUserLimit) rows = Math.min(rows, rowLimit)
    if (ramEstimate.safe_row_limit != null) rows = Math.min(rows, ramEstimate.safe_row_limit)

    const trainingMb = trainingPeakMb(
      { fixed_mb: ramEstimate.fixed_mb, bytes_per_row: ramEstimate.bytes_per_row },
      rows,
    )
    const isLimited = rows < sourceRows

    // A GLM the RAM limit binds on trains on every row in chunks instead.
    const chunked = ramEstimate.fit_mode === "out_of_core"
    // Amber when RAM requires downsampling, unless the user's limit
    // is already at or below the safe limit (they've preempted it)
    const wasDownsampled = !chunked && ramEstimate.was_downsampled
      && !(hasUserLimit && rowLimit <= (ramEstimate.safe_row_limit ?? sourceRows))

    // GPU VRAM: the server sized it at gpu_vram_rows, the rows training would
    // use when it estimated; rescale it to the rows training will use now.
    let gpuVramMb = ramEstimate.gpu_vram_estimated_mb ?? null
    const vramRows = ramEstimate.gpu_vram_rows
    if (gpuVramMb != null && vramRows != null && vramRows > 0 && rows !== vramRows) {
      gpuVramMb = gpuVramMb * rows / vramRows
    }

    return { rows, trainingMb, chunked, wasDownsampled, isLimited, gpuVramMb }
  }, [ramEstimate, rowLimit])
  // A row total resting on a join without a key contract is its worst case,
  // never a count to call "fits" or "will downsample".
  const unboundedJoins = ramEstimate && !ramEstimate.unavailable ? ramEstimate.unbounded_join_node_ids : []
  // The estimate addresses each node it names (a blocking node, a join without a key contract).
  const nodeLabel = (key: RuntimeNodeKey) => ramEstimate?.node_addresses[keyText(key)]?.label ?? ""

  const busy = submitting || training
  // Training would be refused while the snapshot build holds the budget.
  const trainBlocked = busy || estimateWaiting
  const trainIcon = submitting
    ? <Database size={14} className="animate-pulse" />
    : training
      ? <Loader2 size={14} className="animate-spin" />
      : <Play size={14} />
  const trainLabel = submitting
    ? `Preparing ${tuningEnabled ? "tuning" : "training"} data...`
    : training
      ? (trainProgress?.message || "Training...")
      : tuningEnabled
        ? "Tune & Train"
        : "Train Model"

  return (
    <>
      {/* Staleness indicator */}
      {isStale && (
        <div className="flex items-center gap-2 px-3 py-2 rounded-lg text-xs" style={{ background: "var(--warning-soft)", border: "1px solid var(--warning-border)" }}>
          <RefreshCw size={12} style={{ color: "var(--warning-strong)" }} className="shrink-0" />
        <span style={{ color: "var(--warning)" }}>Config changed since last training</span>
          <button
            onClick={onTrain}
            disabled={trainBlocked}
            className="ml-auto px-2 py-0.5 rounded text-[11px] font-medium"
            style={{ background: MODEL_COLORS.accentSoft, color: MODEL_COLORS.accent }}
          >
            Re-train
          </button>
        </div>
      )}

      {/* RAM Estimate */}
      {ramEstimateLoading && (
        <div
          role={estimateWaiting ? "status" : undefined}
          className="flex items-center gap-2 px-3 py-2 rounded-lg text-xs"
          style={{ background: "var(--model-accent-soft)", border: "1px solid var(--accent-soft-hover)" }}
        >
          <Loader2 size={12} className="animate-spin" style={{ color: MODEL_COLORS.accent }} />
          <span style={{ color: "var(--text-muted)" }}>
            {estimateWaiting ? "Waiting for the input snapshot to finish" : "Estimating dataset size..."}
          </span>
        </div>
      )}
      {ramEstimateError && !ramEstimateLoading && !ramEstimate && (
        <div className="flex items-center gap-2 px-3 py-2 rounded-lg text-xs" style={{ background: "var(--warning-soft-subtle)", border: "1px solid var(--warning-border)" }}>
          <AlertTriangle size={12} className="shrink-0" style={{ color: "var(--warning-strong)" }} />
          <div style={{ color: "var(--warning)" }}>
            {ramEstimateErrorCode === EVALUATION_PREVIEW_FAILED ? (
              // The server's message names the failed preview.
              <p className="break-words">{ramEstimateError}</p>
            ) : (
              <>
                <p className="font-medium">Memory estimate failed</p>
                <p className="mt-1 break-words">{ramEstimateError}</p>
              </>
            )}
          </div>
        </div>
      )}
      {ramEstimate?.unavailable && !ramEstimateLoading && (
        <div
          role="status"
          className="px-3 py-2.5 rounded-lg text-xs space-y-1.5"
          style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)" }}
        >
          <p className="font-medium" style={{ color: "var(--text-primary)" }}>Memory estimate unavailable</p>
          <p className="break-words" style={{ color: "var(--text-secondary)" }}>
            {unavailableEstimateReason(ramEstimate.unavailable, nodeLabel)}
          </p>
          <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-[11px] font-mono" style={{ color: "var(--text-secondary)" }}>
            {ramEstimate.total_rows != null && (
              <>
                <span>Source rows</span>
                <span style={{ color: "var(--text-primary)" }}>{ramEstimate.total_rows.toLocaleString()}</span>
              </>
            )}
            <span>Available RAM</span>
            <span style={{ color: "var(--text-primary)" }}>{formatMb(ramEstimate.available_mb)}</span>
          </div>
        </div>
      )}
      {ramEstimate && !ramEstimate.unavailable && !ramEstimateLoading && adjusted && unboundedJoins.length > 0 && (
        <div
          role="status"
          className="px-3 py-2.5 rounded-lg text-xs space-y-1.5"
          style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)" }}
        >
          <p className="font-medium" style={{ color: "var(--text-primary)" }}>Row count not proven</p>
          <p className="break-words" style={{ color: "var(--text-secondary)" }}>
            {`Up to ${ramEstimate.total_rows!.toLocaleString()} rows: ${joinNames(unboundedJoins, nodeLabel)} ${unboundedJoins.length === 1 ? "does not validate its join keys" : "do not validate their join keys"}. Validating ${unboundedJoins.length === 1 ? "them" : "each join's keys"} as m:1 bounds the rows by its base input.`}
          </p>
          <div className="flex flex-wrap gap-1.5">
            {unboundedJoins.map((key) => {
              const address = ramEstimate.node_addresses[keyText(key)]
              const open = address ? nodeOpener?.(address) ?? null : null
              return open && (
                <button
                  key={keyText(key)}
                  type="button"
                  onClick={open}
                  className="px-2 py-0.5 rounded text-[11px] font-medium"
                  style={{ background: MODEL_COLORS.accentSoft, color: MODEL_COLORS.accent }}
                >
                  {`Open "${nodeLabel(key)}"`}
                </button>
              )
            })}
          </div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-[11px] font-mono" style={{ color: "var(--text-secondary)" }}>
            <span>Rows (upper bound)</span>
            <span style={{ color: "var(--text-primary)" }}>{ramEstimate.total_rows!.toLocaleString()}</span>
            <span>RAM at upper bound</span>
            <span style={{ color: "var(--text-primary)" }}>{formatMb(trainingPeakMb({ fixed_mb: ramEstimate.fixed_mb!, bytes_per_row: ramEstimate.bytes_per_row! }, ramEstimate.total_rows!))}</span>
            {ramEstimate.safe_row_limit != null && (
              <>
                <span>Training row limit</span>
                <span style={{ color: "var(--text-primary)" }}>{ramEstimate.safe_row_limit.toLocaleString()}</span>
              </>
            )}
            {ramEstimate.fit_mode === "out_of_core" && (
              <>
                <span>Fit</span>
                <span style={{ color: "var(--text-primary)" }}>In chunks</span>
              </>
            )}
            <span>Available RAM</span>
            <span style={{ color: "var(--text-primary)" }}>{formatMb(ramEstimate.available_mb)}</span>
          </div>
        </div>
      )}
      {ramEstimate && !ramEstimate.unavailable && !ramEstimateLoading && adjusted && unboundedJoins.length === 0 && (
        <div className="px-3 py-2.5 rounded-lg text-xs space-y-1.5" style={{
          background: adjusted.wasDownsampled ? "var(--warning-soft-subtle)" : "var(--train-summary-success-bg)",
          border: `1px solid ${adjusted.wasDownsampled ? "var(--warning-border)" : "var(--train-summary-success-border)"}`,
        }}>
          <div className="flex items-center gap-2">
            {adjusted.wasDownsampled && <AlertTriangle size={12} className="shrink-0" style={{ color: "var(--warning-strong)" }} />}
            <span className="font-medium" style={{ color: adjusted.wasDownsampled ? "var(--warning)" : "var(--train-summary-success-text)" }}>
              {adjusted.chunked ? "Will train in chunks" : adjusted.wasDownsampled ? "Will downsample" : "Dataset fits in memory"}
            </span>
          </div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-[11px] font-mono" style={{ color: "var(--text-secondary)" }}>
            <span>Source rows</span>
            <span style={{ color: "var(--text-primary)" }}>{ramEstimate.total_rows!.toLocaleString()}</span>
            {adjusted.isLimited && (
              <>
                <span>Training rows</span>
                <span style={{ color: adjusted.wasDownsampled ? "var(--warning-strong)" : "var(--text-primary)" }}>{adjusted.rows.toLocaleString()}</span>
              </>
            )}
            <span>{adjusted.chunked ? "Est. in-memory RAM" : "Est. training RAM"}</span>
            <span style={{ color: "var(--text-primary)" }}>{formatMb(adjusted.trainingMb)}</span>
            <span>Available RAM</span>
            <span style={{ color: "var(--text-primary)" }}>{formatMb(ramEstimate.available_mb)}</span>
            {adjusted.gpuVramMb != null && (
              <>
                <span>Est. GPU VRAM</span>
                <span style={{ color: ramEstimate.gpu_vram_available_mb != null && adjusted.gpuVramMb > ramEstimate.gpu_vram_available_mb ? "var(--warning-strong)" : "var(--text-primary)" }}>
                  {formatMb(adjusted.gpuVramMb)}
                </span>
                {ramEstimate.gpu_vram_available_mb != null && (
                  <>
                    <span>GPU VRAM</span>
                    <span style={{ color: "var(--text-primary)" }}>
                      {formatMb(ramEstimate.gpu_vram_available_mb)}
                    </span>
                  </>
                )}
              </>
            )}
          </div>
          {adjusted.gpuVramMb != null && ramEstimate.gpu_vram_available_mb != null && adjusted.gpuVramMb > ramEstimate.gpu_vram_available_mb && (
            <div className="flex items-center gap-2 mt-1" style={{ color: "var(--warning-strong)" }}>
              <AlertTriangle size={12} className="shrink-0" />
              <span>
                GPU training needs ~{formatMb(adjusted.gpuVramMb)} but GPU has {formatMb(ramEstimate.gpu_vram_available_mb)} free. Select CPU and retry, or reduce rows/features.
              </span>
            </div>
          )}
        </div>
      )}

      {/* Actions */}
      <div className="pt-2" style={{ borderTop: "1px solid var(--border)" }}>
        <button
          onClick={onTrain}
          disabled={trainBlocked}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg text-xs font-medium transition-colors"
          style={{
            background: trainBlocked ? "var(--chrome-hover)" : MODEL_COLORS.accent,
            color: trainBlocked ? "var(--text-muted)" : "var(--text-on-accent)",
            opacity: trainBlocked ? 0.6 : 1,
          }}
        >
          {trainIcon}
          {trainLabel}
        </button>
        {validationMessages.length > 0 && !busy && (
          <div
            role="alert"
            className="mt-2 flex items-start gap-2 rounded-lg px-3 py-2 text-xs"
            style={{ background: "var(--warning-soft-subtle)", border: "1px solid var(--warning-border)" }}
          >
            <AlertTriangle size={12} className="mt-0.5 shrink-0" style={{ color: "var(--warning-strong)" }} />
            <div className="min-w-0" style={{ color: "var(--warning)" }}>
              <div className="font-medium">Complete before training</div>
              <ul className="mt-1 list-disc space-y-1 pl-4">
                {validationMessages.map((message, index) => (
                  <li key={message}>{message}
                    {onValidationMessageClick && <button type="button" className="ml-2 font-medium underline underline-offset-2" onClick={() => onValidationMessageClick(index)}>Go to {validationDestinations[index]}</button>}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}
        {training && (
          <button
            type="button"
            onClick={onCancel}
            disabled={cancelling}
            className="mt-2 w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg text-xs font-medium transition-colors"
            style={{
              background: "var(--danger-soft-subtle)",
              border: "1px solid var(--danger-border)",
              color: "var(--danger)",
              opacity: cancelling ? 0.6 : 1,
            }}
          >
            {cancelling
              ? <Loader2 size={14} className="animate-spin" />
              : <XCircle size={14} />}
            {cancelling ? "Cancelling..." : "Cancel training"}
          </button>
        )}
      </div>

      {/* Live Training Progress */}
      {trainProgress && <TrainingProgressPanel trainProgress={trainProgress} estimatedRemainingSeconds={estimatedRemainingSeconds} />}

      {/* Completion badge — results are in the preview panel below */}
      {trainResult && trainResult.status !== "error" && !training && !submitting && (
        <div className="flex items-center gap-2 px-3 py-2 rounded-lg text-xs" style={{ background: "var(--train-complete-bg)", border: "1px solid var(--train-complete-border)" }}>
          <CheckCircle2 size={12} style={{ color: "var(--train-complete-text)" }} className="shrink-0" />
          <span style={{ color: "var(--train-complete-text)" }}>
            Model trained - results in preview panel below
          </span>
        </div>
      )}

      {/* Error display — keep in config panel since there's no preview to show */}
      {trainError !== null && (
        <div className="px-3 py-2.5 rounded-lg text-xs space-y-1.5" style={{ background: "var(--danger-soft-subtle)", border: "1px solid var(--danger-border)" }}>
          <div className="flex items-start gap-2">
            <AlertTriangle size={14} className="shrink-0 mt-0.5" style={{ color: "var(--danger)" }} />
            <div className="space-y-1 min-w-0">
              <div className="font-semibold" style={{ color: "var(--danger)" }}>
                {terminalStatus === "cancelled" ? "Training cancelled" : "Training failed"}
              </div>
              <div style={{ color: "var(--danger-text-soft)", lineHeight: "1.5" }}>{trainError}</div>
              <ExecutionDiagnosticsSummary
                metrics={terminalMetrics}
                status={terminalStatus}
                terminalReason={terminalReason}
              />
              {terminalTraceback && (
                <details className="text-[11px]">
                  <summary className="cursor-pointer" style={{ color: "var(--text-muted)" }}>Error details</summary>
                  <pre
                    className="mt-1 max-h-64 overflow-auto rounded p-2 font-mono leading-4"
                    style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)", color: "var(--text-secondary)" }}
                  >
                    {terminalTraceback}
                  </pre>
                </details>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  )
}
