import { useRequestScope } from "../panels/useGraph"
/**
 * Pipeline settings pane (ModalShell-based), per
 * `specs/frontend-shared/low-level.md` ("Pipeline settings"): the calculation
 * mode, the preview row limit, the project's pipeline settings (chunk rows,
 * caching, cache size, preview memory, kept-free memory, in memory and the time limits,
 * kept in `.haute/pipeline-settings.json`), then the cached-data inventory.
 */
import { useCallback, useEffect, useState } from "react"
import { Loader2, RefreshCw, RotateCcw, TriangleAlert, X } from "lucide-react"

import CacheStoreSize from "./CacheStoreSize"
import { NumberField, type NumberRule } from "./form"
import ModalShell from "./ModalShell"
import ToggleButtonGroup from "./ToggleButtonGroup"
import { clearCacheIdentities, fetchCacheNodes } from "../api/client"
import { apiErrorMessage } from "../api/errors"
import { useRequestKind } from "../hooks/useRequestKind"
import type { CacheNodeEntry, CacheNodesResponse } from "../api/types"
import type { CacheOwnerEntry, RuntimeNodeKey } from "../generated/api-contracts.generated"
import { keyText } from "../utils/answerAddresses"
import { formatByteSize } from "../utils/formatBytes"
import { formatDuration } from "../utils/formatValue"
import { answer, newest, under } from "../utils/answers"
import { preparePipelineRequest } from "../utils/requestGateway"
import useSettingsStore, {
  MAX_CHUNK_ROWS,
  MAX_PREVIEW_ROWS,
  MIN_CHUNK_ROWS,
  MIN_PREVIEW_ROWS,
  type PipelineSettingKey,
} from "../stores/useSettingsStore"
import useUIStore, { type CalculationMode } from "../stores/useUIStore"

/** What each point state is called, and whether it wants the user's attention. */
const STATE_LABELS: Record<NonNullable<CacheNodeEntry["state"]>, string> = {
  current: "Cached",
  stale: "Out of date",
  partial: "Some columns",
  missing: "Not cached",
  building: "Caching",
  corrupt: "Unreadable",
}

function stateColor(state: CacheNodeEntry["state"]): string {
  if (state === "current") return "var(--success)"
  if (state === "stale" || state === "partial") return "var(--warning-strong)"
  if (state === "corrupt") return "var(--danger)"
  return "var(--text-muted)"
}

/** A node's label, with its occurrence's when it is a child of one: "Banding 1 in pricing". */
function withOccurrence(label: string, occurrenceLabel: string | null): string {
  return occurrenceLabel === null ? label : `${label} in ${occurrenceLabel}`
}

/** A stored owner the pipeline no longer holds, by what its data recorded. */
function recordedOwnerName(owner: CacheOwnerEntry): string {
  const recorded = owner.owner
  if (!recorded) return owner.label
  return withOccurrence(recorded.label, recorded.occurrence === null ? null : recorded.occurrence_label ?? recorded.occurrence)
}

/** When it was cached, short enough for a column: "19 Sep 23:10". */
function formatCachedAt(seconds: number | null): string {
  if (seconds === null) return "-"
  return new Date(seconds * 1000).toLocaleString([], {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  })
}

/** The one grid the header and every row share, so the columns line up. */
const ROW_GRID =
  "grid grid-cols-[minmax(0,1fr)_84px_68px_104px_52px_20px] items-baseline gap-x-2"

function TableHeader() {
  return (
    <div
      className={`${ROW_GRID} px-2.5 pb-1 text-[9px] font-semibold uppercase tracking-wide`}
      style={{ color: "var(--text-muted)" }}
    >
      <span>Node</span>
      <span>Status</span>
      <span className="text-right">Size</span>
      <span className="text-right">Cached</span>
      <span className="text-right">Time</span>
      <span aria-hidden="true" />
    </div>
  )
}

function SectionRow({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="px-2.5 py-1 mt-1 text-[9px] font-semibold uppercase tracking-wide"
      style={{ color: "var(--text-muted)", background: "var(--chrome-hover)" }}
    >
      {children}
    </div>
  )
}

function CacheRow({
  name,
  detail,
  status,
  statusColor,
  sizeBytes,
  cachedAt,
  buildSeconds,
  rows,
  onClear,
  clearing,
  testId,
}: {
  name: string
  detail?: string
  status: string
  statusColor: string
  sizeBytes: number
  cachedAt: number | null
  buildSeconds: number | null
  rows: number | null
  /** Absent when the row carries nothing: there is then nothing to clear. */
  onClear?: () => void
  clearing?: boolean
  testId?: string
}) {
  return (
    <div
      className={`${ROW_GRID} px-2.5 py-1 rounded hover:bg-[var(--chrome-hover)] group`}
      data-testid={testId}
    >
      <div className="min-w-0">
        <span className="text-[11px] truncate block" style={{ color: "var(--text-primary)" }}>
          {name}
        </span>
        {detail && (
          <span
            className="text-[9px] font-mono truncate block"
            style={{ color: "var(--text-muted)" }}
          >
            {detail}
          </span>
        )}
      </div>
      <span className="text-[10px] truncate" style={{ color: statusColor }}>
        {status}
      </span>
      <span
        className="text-[10px] font-mono tabular-nums text-right"
        style={{ color: "var(--text-secondary)" }}
        title={rows === null ? undefined : `${rows.toLocaleString()} rows`}
      >
        {sizeBytes > 0 ? formatByteSize(sizeBytes) : "-"}
      </span>
      <span
        className="text-[10px] font-mono tabular-nums text-right whitespace-nowrap"
        style={{ color: "var(--text-muted)" }}
      >
        {formatCachedAt(cachedAt)}
      </span>
      <span
        className="text-[10px] font-mono tabular-nums text-right"
        style={{ color: "var(--text-muted)" }}
      >
        {buildSeconds === null ? "-" : formatDuration(buildSeconds)}
      </span>
      {onClear ? (
        <button
          data-testid={testId ? `${testId}-clear` : undefined}
          onClick={onClear}
          disabled={clearing}
          /* Always visible, not revealed on hover: a control nobody can see is
             a control nobody knows they have. It is dimmed until the row is
             hovered so a long table does not read as a column of red. It shows
             only on a row that carries bytes, so it always has something to do
             and always does exactly what the row reports. */
          className="justify-self-end rounded p-0.5 transition-opacity opacity-50 group-hover:opacity-100 focus-visible:opacity-100 disabled:opacity-30"
          style={{ color: "var(--danger)" }}
          aria-label={`Clear the cache for ${name}`}
          title={`Clear the cache for ${name} - ${formatByteSize(sizeBytes)}`}
        >
          {clearing ? (
            <Loader2 size={12} className="animate-spin" aria-hidden="true" />
          ) : (
            <X size={12} aria-hidden="true" />
          )}
        </button>
      ) : (
        <span aria-hidden="true" />
      )}
    </div>
  )
}

/** One labelled numeric setting: label and hint on the left, field on the right. */
function NumberSetting({
  id,
  label,
  hint,
  children,
}: {
  id: string
  label: string
  hint: string
  children: React.ReactNode
}) {
  return (
    <div className="flex items-center justify-between gap-4 px-2.5 py-1.5">
      <div className="flex flex-col gap-0.5 min-w-0">
        <label htmlFor={id} className="text-[11px] font-medium" style={{ color: "var(--text-primary)" }}>
          {label}
        </label>
        <span className="text-[10px]" style={{ color: "var(--text-muted)" }}>{hint}</span>
      </div>
      {children}
    </div>
  )
}

const NUMBER_INPUT_CLASS =
  "toolbar-number-input shrink-0 w-28 px-1.5 h-[26px] text-[12px] font-mono rounded text-right focus:outline-none disabled:opacity-50"
/** The unit and Auto/reset columns beside a pipeline setting's field, so fields without them line up. */
// gap (6) + unit (24) + gap (6) + Auto/reset (36)
const FIELD_TAIL_WIDTH = "72px"
const NUMBER_INPUT_STYLE = {
  background: "var(--chrome-hover)",
  border: "1px solid var(--chrome-border)",
  color: "var(--text-primary)",
}

/** The settings a switch edits. */
type SwitchSettingKey = "caching" | "in_memory"

/** The settings a number field edits: every key but the switches. */
type NumericSettingKey = Exclude<PipelineSettingKey, SwitchSettingKey>

/** A figure to one decimal place, as the dialog shows it. */
const roundedFigure = (value: number): number => Math.round(value * 10) / 10

/** At most one decimal place, without a trailing ".0". */
function formatFigure(value: number): string {
  return String(roundedFigure(value))
}

const MAX_TIME_LIMIT_MINUTES = 10_080

/** Each numeric setting's accepted range: a draft outside it is refused at the field in words. */
const RULES: Record<NumericSettingKey, NumberRule> = {
  chunk_rows: { integer: true, min: MIN_CHUNK_ROWS, max: MAX_CHUNK_ROWS },
  cache_size_gb: { min: 0, exclusiveMin: true },
  preview_memory_gb: { min: 0, exclusiveMin: true },
  kept_free_gb: { min: 0 },
  pipeline_time_limit_minutes: { min: 0, exclusiveMin: true, max: MAX_TIME_LIMIT_MINUTES },
  modelling_time_limit_minutes: { min: 0, exclusiveMin: true, max: MAX_TIME_LIMIT_MINUTES },
  optimisation_time_limit_minutes: { min: 0, exclusiveMin: true, max: MAX_TIME_LIMIT_MINUTES },
}

/**
 * One pipeline setting: the set value, or the automatic figure with an "Auto"
 * marker. An empty commit or the reset button restores automatic.
 */
function PipelineSettingField({
  settingKey,
  label,
  hint,
  unit,
  disabled = false,
}: {
  settingKey: NumericSettingKey
  label: string
  hint: string
  unit?: string
  disabled?: boolean
}) {
  const loaded = useSettingsStore((s) => s.pipelineSettings)
  const save = useSettingsStore((s) => s.savePipelineSetting)
  const set = loaded?.settings[settingKey] ?? null
  const automatic = loaded?.automatic[settingKey] ?? null
  const shown = set ?? automatic
  // The figure as it is shown, to one decimal place; a blur that leaves it commits nothing.
  const shownFigure = loaded === null || shown === null ? null : roundedFigure(shown)
  const id = `pipeline-settings-${settingKey.replace(/_/g, "-")}`
  const unavailable = loaded === null || disabled

  // A blank restores automatic.
  const commit = useCallback((next: number | null) => {
    if (next === null) {
      if (set !== null) void save(settingKey, null)
      return
    }
    void save(settingKey, next)
  }, [save, set, settingKey])

  return (
    <NumberSetting id={id} label={label} hint={hint}>
      <div className="flex flex-wrap items-center justify-end gap-1.5 shrink-0">
        <NumberField
          id={id}
          data-testid={id}
          {...RULES[settingKey]}
          value={shownFigure}
          placeholder={loaded !== null && shown === null ? "No limit" : undefined}
          disabled={unavailable}
          onCommit={commit}
          className={NUMBER_INPUT_CLASS}
          style={NUMBER_INPUT_STYLE}
          problemTestId={`${id}-problem`}
          problemClassName="order-last basis-full text-right text-[10px]"
        />
        <span className="w-6 text-[11px]" style={{ color: "var(--text-muted)" }}>{unit}</span>
        {set !== null ? (
          <button
            type="button"
            data-testid={`${id}-reset`}
            onClick={() => void save(settingKey, null)}
            disabled={unavailable}
            className="toolbar-btn w-9 h-[22px] rounded flex items-center justify-center"
            aria-label={`Use automatic ${label}`}
            title={
              automatic === null
                ? "Use automatic: no limit"
                : `Use automatic: ${formatFigure(automatic)}${unit ? ` ${unit}` : ""}`
            }
          >
            <RotateCcw size={11} aria-hidden="true" />
          </button>
        ) : (
          <span
            data-testid={`${id}-auto`}
            className="w-9 text-center text-[10px]"
            style={{ color: "var(--text-muted)", visibility: loaded === null ? "hidden" : undefined }}
          >
            Auto
          </span>
        )}
      </div>
    </NumberSetting>
  )
}

function SettingsGroup({ testId, children }: { testId: string; children: React.ReactNode }) {
  return (
    <section
      className="flex flex-col rounded-lg py-1"
      style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)" }}
      data-testid={testId}
    >
      {children}
    </section>
  )
}

function PreviewSettings() {
  const rowLimit = useSettingsStore((s) => s.rowLimit)
  const setRowLimit = useSettingsStore((s) => s.setRowLimit)

  return (
    <SettingsGroup testId="pipeline-settings-preview">
      <NumberSetting
        id="pipeline-settings-rows"
        label="Preview rows"
        hint="Rows shown in a node preview."
      >
        <div className="flex flex-wrap items-center justify-end shrink-0">
        <NumberField
          id="pipeline-settings-rows"
          integer
          min={MIN_PREVIEW_ROWS}
          max={MAX_PREVIEW_ROWS}
          required
          value={rowLimit}
          onCommit={(next) => { if (next !== null) setRowLimit(next) }}
          className={NUMBER_INPUT_CLASS}
          style={{ ...NUMBER_INPUT_STYLE, marginRight: FIELD_TAIL_WIDTH }}
          problemTestId="pipeline-settings-rows-problem"
          problemClassName="basis-full text-right text-[10px]"
        />
        </div>
      </NumberSetting>
      <PipelineSettingField
        settingKey="chunk_rows"
        label="Chunk rows"
        hint="Rows per streaming chunk. Lower this if a wide dataset runs out of memory."
      />
    </SettingsGroup>
  )
}

/**
 * One switch setting: label and hint on the left, the switch on the right. It
 * shows the setting when it is set and the automatic value when it is not, saves
 * at each toggle, and is disabled until the settings load.
 */
function SwitchSetting({
  settingKey,
  label,
  hint,
}: {
  settingKey: SwitchSettingKey
  label: string
  hint: string
}) {
  const loaded = useSettingsStore((s) => s.pipelineSettings)
  const save = useSettingsStore((s) => s.savePipelineSetting)
  const on = loaded === null ? null : (loaded.settings[settingKey] ?? loaded.automatic[settingKey])
  const id = `pipeline-settings-${settingKey.replace(/_/g, "-")}`

  return (
    <div className="flex items-center justify-between gap-4 px-2.5 py-1.5">
      <div className="flex flex-col gap-0.5 min-w-0">
        <span id={`${id}-label`} className="text-[11px] font-medium" style={{ color: "var(--text-primary)" }}>
          {label}
        </span>
        <span className="text-[10px]" style={{ color: "var(--text-muted)" }}>
          {hint}
        </span>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={on === true}
        aria-labelledby={`${id}-label`}
        data-testid={`${id}-switch`}
        disabled={on === null}
        onClick={() => {
          if (on !== null) void save(settingKey, !on)
        }}
        className="shrink-0 relative w-9 h-5 rounded-full transition-colors disabled:opacity-50"
        style={{
          background: on ? "var(--accent)" : "var(--chrome-border)",
          marginRight: FIELD_TAIL_WIDTH,
        }}
      >
        <span
          aria-hidden="true"
          className="absolute top-0.5 w-4 h-4 rounded-full transition-[left]"
          style={{ left: on ? "18px" : "2px", background: "var(--bg-elevated)" }}
        />
      </button>
    </div>
  )
}

function CachingSettings() {
  const loaded = useSettingsStore((s) => s.pipelineSettings)
  const caching = loaded === null ? null : (loaded.settings.caching ?? loaded.automatic.caching)

  return (
    <SettingsGroup testId="pipeline-settings-caching">
      <SwitchSetting
        settingKey="caching"
        label="Caching"
        hint="Previews and runs reuse and store node results."
      />
      <PipelineSettingField
        settingKey="cache_size_gb"
        label="Cache size"
        hint="Disk kept for automatically cached results."
        unit="GB"
        disabled={caching === false}
      />
    </SettingsGroup>
  )
}

function MemorySettings() {
  return (
    <SettingsGroup testId="pipeline-settings-memory">
      <PipelineSettingField
        settingKey="preview_memory_gb"
        label="Previews"
        hint="Memory one preview may use."
        unit="GB"
      />
      <PipelineSettingField
        settingKey="kept_free_gb"
        label="Kept free"
        hint="Memory left for the system and other apps."
        unit="GB"
      />
      <SwitchSetting
        settingKey="in_memory"
        label="In memory"
        hint="Previews hold their data in memory. Faster when the data is small. On in a workbench unless switched off."
      />
    </SettingsGroup>
  )
}

function TimeLimitSettings() {
  return (
    <SettingsGroup testId="pipeline-settings-time-limits">
      <PipelineSettingField
        settingKey="pipeline_time_limit_minutes"
        label="Pipeline"
        hint="Previews, Data Output runs, imports, cache builds and Explore."
        unit="min"
      />
      <PipelineSettingField
        settingKey="modelling_time_limit_minutes"
        label="Modelling"
        hint="Training runs."
        unit="min"
      />
      <PipelineSettingField
        settingKey="optimisation_time_limit_minutes"
        label="Optimisation"
        hint="Optimiser solves and frontier ranges."
        unit="min"
      />
    </SettingsGroup>
  )
}

const CALCULATION_MODES: { key: CalculationMode; label: string; hint: string; testId: string }[] = [
  {
    key: "automatic",
    label: "Automatic",
    hint: "Clicking a node calculates its preview.",
    testId: "calculation-mode-automatic",
  },
  {
    key: "manual",
    label: "Manual",
    hint: "Clicking a node shows its last result. Press Refresh (Ctrl+Enter) to calculate.",
    testId: "calculation-mode-manual",
  },
]

function CalculationSettings() {
  const calculationMode = useUIStore((s) => s.calculationMode)
  const setCalculationMode = useUIStore((s) => s.setCalculationMode)

  return (
    <ToggleButtonGroup
      ariaLabel="Calculation"
      testId="pipeline-settings-calculation"
      value={calculationMode}
      onChange={setCalculationMode}
      accentColor="var(--accent)"
      options={CALCULATION_MODES}
    />
  )
}

function SectionHeading({ children }: { children: React.ReactNode }) {
  return (
    <h3 className="text-[11px] font-semibold" style={{ color: "var(--text-secondary)" }}>
      {children}
    </h3>
  )
}

export default function PipelineSettingsModal({ onClose }: { onClose: () => void }) {
  const requestScope = useRequestScope()
  const [nodes, setNodes] = useState<CacheNodesResponse | null>(null)
  // The labels of the occurrences in the pipeline the inventory was read for, by instance id.
  const [occurrenceLabels, setOccurrenceLabels] = useState<ReadonlyMap<string, string>>(() => new Map())
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  // The row being cleared, so its own control shows the work and no other row
  // is disabled by it.
  const [clearing, setClearing] = useState<string | null>(null)
  // The inventory read asked for last is the one shown; a pane closed reads nothing more.
  const reads = useRequestKind()
  // A clear answers while the pane is open.
  const pane = useRequestKind()

  const activeSource = useSettingsStore((s) => s.activeSource)
  const loadPipelineSettings = useSettingsStore((s) => s.loadPipelineSettings)
  const settingsError = useSettingsStore((s) => s.pipelineSettingsError)
  const settingsPath = useSettingsStore((s) => s.pipelineSettings?.path ?? null)

  // Load when the pane opens, every time it opens.
  useEffect(() => {
    void loadPipelineSettings()
  }, [loadPipelineSettings])

  // The report names its rows by key, each addressed in the answer: a child of an
  // occurrence by its label and its occurrence's.
  const nodeName = (key: RuntimeNodeKey) => {
    const address = nodes?.node_addresses[keyText(key)]
    if (!address) return ""
    return withOccurrence(
      address.label,
      address.occurrence === null ? null : occurrenceLabels.get(address.occurrence) ?? address.occurrence,
    )
  }

  const request = useCallback(
    (signal: AbortSignal) => {
      // Prepared at the moment of the request rather than subscribed to: a
      // subscription would make any edit, websocket resync or load re-issue the
      // request while the pane is open. The whole pipeline goes, also from inside
      // an open submodel, so every cached node is listed.
      const { graph } = preparePipelineRequest(requestScope)
      const labels = new Map(graph.nodes.map((node) => [node.id, String(node.data.label || node.id)]))
      return fetchCacheNodes({ graph, source: activeSource }, { signal })
        .then((answered) => ({ answered, labels }))
    },
    [activeSource, requestScope],
  )

  const read = useCallback(() => {
    void answer([newest(reads)], request, {
      ok: ({ answered, labels }) => {
        setNodes(answered)
        setOccurrenceLabels(labels)
        setLoading(false)
      },
      failed: (cause) => {
        // Keep the last good inventory beside the explicit error.
        setError(apiErrorMessage(cause, "Could not read cached data."))
        setLoading(false)
      },
    })
  }, [reads, request])

  const refresh = useCallback(() => {
    // Refresh is disabled while a read is in flight, so there is nothing to
    // supersede today; the newest read wins anyway, which keeps this correct on
    // its own terms rather than on the button's.
    setLoading(true)
    setError(null)
    read()
  }, [read])

  const clearRow = useCallback(
    (rowKey: string, digests: string[]) => {
      if (digests.length === 0) return
      setError(null)
      void answer([under(pane)], clearCacheIdentities(digests), {
        // Re-read rather than patch the row: the server owns the inventory.
        ok: () => read(),
        failed: (cause) => setError(apiErrorMessage(cause, "Could not clear that cache.")),
      }, { inFlight: (flying) => setClearing(flying ? rowKey : null) })
    },
    [pane, read],
  )

  useEffect(() => {
    // The opening read sets no state of its own: the pane already starts
    // loading with no error, and only the response changes that. The read in
    // flight when the pane closes, whichever it is, ends with it.
    read()
  }, [read])

  return (
    <ModalShell ariaLabel="Pipeline settings" onClose={onClose} width="w-[620px]" testId="pipeline-settings">
      <div className="flex flex-col gap-3 p-4 max-h-[85vh]">
        <h2 className="text-[13px] font-semibold shrink-0" style={{ color: "var(--text-primary)" }}>
          Pipeline settings
        </h2>

        {/* Everything below the title scrolls: a large pipeline's node list is
            longer than any viewport. No child may shrink, or the flex column
            squeezes the clipped node list instead of scrolling to it. */}
        <div className="flex flex-col gap-3 overflow-y-auto -mr-1 pr-1 [&>*]:shrink-0">
        <div className="flex flex-col gap-1.5">
          <SectionHeading>Calculation</SectionHeading>
          <CalculationSettings />
        </div>

        {settingsError && (
          <p
            data-testid="pipeline-settings-error"
            role="alert"
            className="rounded-md px-2.5 py-2 text-[11px] flex items-start gap-1.5"
            style={{
              background: "var(--danger-soft)",
              color: "var(--danger-text)",
              border: "1px solid var(--danger-border)",
            }}
          >
            <TriangleAlert size={13} className="shrink-0 mt-px" aria-hidden="true" />
            {settingsError}
          </p>
        )}

        <div className="flex flex-col gap-1.5">
          <SectionHeading>Preview</SectionHeading>
          <PreviewSettings />
        </div>

        <div className="flex flex-col gap-1.5">
          <SectionHeading>Caching</SectionHeading>
          <CachingSettings />
        </div>

        <div className="flex flex-col gap-1.5">
          <SectionHeading>Memory</SectionHeading>
          <MemorySettings />
        </div>

        <div className="flex flex-col gap-1.5">
          <SectionHeading>Time limits</SectionHeading>
          <TimeLimitSettings />
          {settingsPath && (
            <p
              data-testid="pipeline-settings-path"
              className="text-[10px] px-0.5"
              style={{ color: "var(--text-muted)" }}
            >
              Saved in <span className="font-mono">{settingsPath}</span>
            </p>
          )}
        </div>

        <div className="flex items-center justify-between gap-3">
          <div className="flex items-baseline gap-2 min-w-0">
            <SectionHeading>Cached data</SectionHeading>
            {/* Each inventory read, including the one after a clear, reads the
                store's size again. */}
            <CacheStoreSize refreshKey={nodes} />
          </div>
          <button
            data-testid="cache-usage-refresh"
            onClick={refresh}
            disabled={loading}
            className="toolbar-btn shrink-0 px-2 py-1 text-[11px] font-medium rounded-md flex items-center gap-1"
            title="Refresh cached data"
          >
            {loading
              ? <Loader2 size={12} className="animate-spin" aria-hidden="true" />
              : <RefreshCw size={12} aria-hidden="true" />}
            Refresh
          </button>
        </div>

        {error && (
          <p
            data-testid="cache-usage-error"
            role="alert"
            className="rounded-md px-2.5 py-2 text-[11px] flex items-start gap-1.5"
            style={{
              background: "var(--danger-soft)",
              color: "var(--danger-text)",
              border: "1px solid var(--danger-border)",
            }}
          >
            <TriangleAlert size={13} className="shrink-0 mt-px" aria-hidden="true" />
            {error}
          </p>
        )}

        {!nodes && !error && (
          <p className="text-[11px] py-6 text-center" style={{ color: "var(--text-muted)" }}>
            Loading cached data…
          </p>
        )}

        {nodes && (
          <section
            className="flex flex-col rounded-lg py-2 overflow-hidden"
            style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)" }}
            data-testid="cache-node-list"
          >
            <TableHeader />
            {nodes.nodes.length === 0 && (
              <p className="text-[11px] px-2.5 py-1" style={{ color: "var(--text-muted)" }}>
                This pipeline has no nodes.
              </p>
            )}
            {nodes.nodes.map((node) => (
              <CacheRow
                key={keyText(node.node_id)}
                testId={`cache-node-${keyText(node.node_id)}`}
                name={nodeName(node.node_id)}
                detail={
                  node.unavailable_reason
                    ?? (node.reads_from
                      ? `reads ${nodeName(node.reads_from)}`
                      : node.shares_snapshot_with.length > 0
                        ? `${node.size_bytes > 0 ? "shared with" : "same source as"} ${node.shares_snapshot_with
                            .map(nodeName)
                            .join(", ")}`
                        : undefined)
                }
                /* "Cached" would be a lie for a direct read: there is no cache,
                   the file is scanned where it lies. */
                status={
                  node.reads_directly
                    ? "Read directly"
                    : node.state === null
                      ? "-"
                      : STATE_LABELS[node.state]
                }
                statusColor={node.reads_directly ? "var(--text-muted)" : stateColor(node.state)}
                rows={node.row_count}
                sizeBytes={node.size_bytes}
                cachedAt={node.newest_created_at}
                buildSeconds={node.build_seconds}
                onClear={
                  node.identity_digests.length > 0
                    ? () => clearRow(keyText(node.node_id), node.identity_digests)
                    : undefined
                }
                clearing={clearing === keyText(node.node_id)}
              />
            ))}

            {nodes.other.length > 0 && (
              <>
                <SectionRow>Not in this pipeline</SectionRow>
                {nodes.other.map((owner, index) => (
                  <CacheRow
                    key={`${owner.bucket}:${owner.pipeline ?? ""}:${owner.label}:${owner.source ?? ""}:${index}`}
                    testId={`cache-other-${owner.label}`}
                    name={recordedOwnerName(owner)}
                    detail={
                      owner.bucket === "node_output"
                        ? [owner.pipeline, owner.source].filter(Boolean).join(" · ")
                        : owner.source ?? "input snapshot"
                    }
                    status="Stored"
                    statusColor="var(--text-muted)"
                    rows={owner.row_count}
                    sizeBytes={owner.size_bytes}
                    cachedAt={owner.newest_created_at}
                    buildSeconds={owner.build_seconds}
                    onClear={
                      owner.identity_digests.length > 0
                        ? () => clearRow(`other:${index}`, owner.identity_digests)
                        : undefined
                    }
                    clearing={clearing === `other:${index}`}
                  />
                ))}
              </>
            )}

            {nodes.unattributed_bytes > 0 && (
              <p
                className="text-[10px] px-2.5 pt-2 leading-relaxed"
                style={{ color: "var(--text-muted)" }}
                data-testid="cache-node-footnotes"
              >
                {formatByteSize(nodes.unattributed_bytes)} could not be attributed to any node.
              </p>
            )}
          </section>
        )}
        </div>
      </div>
    </ModalShell>
  )
}
