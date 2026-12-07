import { useEffect, useId, useMemo, useState } from "react"
import {
  ArrowLeft,
  ChartColumn,
  ChartColumnStacked,
  ChartLine,
} from "lucide-react"

import useNodeDataStore, { profileForConsumer, slotForConsumer } from "../../stores/useNodeDataStore"
import useNodeResultsStore, { explorePivotResultKey } from "../../stores/useNodeResultsStore"
import useSettingsStore from "../../stores/useSettingsStore"
import { exploreDataView } from "../explore/exploreDataView"
import useUIStore from "../../stores/useUIStore"
import { ColourButton, CommittedTextField, ValidatedTextField } from "../../components/form"
import { NODE_GROUP_COLORS } from "../../theme/colors"
import {
  applyChartPreset,
  CHART_AXES,
  CHART_LEGEND_POSITIONS,
  CHART_MARKS,
  CHART_NUMBER_FORMATS,
  CHART_ORIENTATIONS,
  CHART_PRESETS,
  chartStackingMode,
  createExploreChart,
  detectChartPreset,
  exploreChartSeriesLabel,
  parseExploreCharts,
  reconcileValueEncodings,
  renameChartStackGroup,
  seedValueEncodings,
  setChartStacking,
  setChartStyleAxis,
  setSecondaryAxisEnabled,
  type ChartAxis,
  type ChartAxisConfig,
  type ChartMark,
  type ChartOrientation,
  type ChartPreset,
  type ChartSeriesOverride,
  type ChartStackingMode,
  type ChartStyle,
  type ExploreChartConfig,
} from "../explore/chartConfig"
import { adaptPivotChartData, type ChartSeriesData } from "../explore/chartData"
import {
  isPivotResultFresh,
  isPivotConfigured,
  parseExplorePivots,
  pivotCalculationIdentity,
  pivotOutputs,
  type ExplorePivotConfig,
  type PivotResultFreshnessEntry,
} from "../explore/pivotConfig"
import { INPUT_STYLE } from "./_shared"
import type { OnUpdateConfig } from "./_shared"
import useConfirmedConfigUpdate from "./useConfirmedConfigUpdate"
import { useRequestKind } from "../../hooks/useRequestKind"
import { answer, under } from "../../utils/answers"
import {
  ExploreConfigCard,
  ExploreConfigCardEmptyState,
  ExploreConfigCardListHeader,
} from "./ExploreConfigCardList"
import { useGraph, useResultKey } from "../useGraph"
import type { SimpleNode } from "../editors/_shared"
import useAutoUpdateExplorePivots from "../explore/useAutoUpdateExplorePivots"
import useExplorePivotActions from "../explore/useExplorePivotActions"
import { apiErrorMessage } from "../../api/errors"
import { readNumberDraft } from "../../utils/numberRule"

type ChartAxisChange = Partial<
  Pick<ChartAxisConfig, "title" | "minimum" | "maximum" | "number_format">
>

type Props = {
  config: Record<string, unknown>
  onUpdate: OnUpdateConfig
  nodeId: string
  /**
   * Hash of the node's current data identity (graph + source), or null when
   * unknown. The shared point and its profile are read only for that identity,
   * so a source switch or a rewiring cannot label the previous point's data as
   * this one's.
   */
  currentConfigHash: string | null
  onShowPivots?: () => void
}

/**
 * Mounts the shared per-pivot auto-update scheduler for the configured
 * chart's resolved source, so opening Configure refreshes an already-stale
 * source even when neither result pane is mounted. Claim-serialised with
 * any mounted pane.
 */
function ConfigureSourceScheduler({
  node,
  pivot,
  currentConfigHash,
}: {
  node: SimpleNode
  pivot: ExplorePivotConfig
  currentConfigHash: string | null
}) {
  const graph = useGraph()
  // The shared profile of the data this Explore node reads, if one exists for
  // the version it currently reads under its current identity.
  const activeSource = useSettingsStore((s) => s.activeSource)
  // Kept under the node's result key: inside a submodel, this occurrence's.
  const consumerKey = useResultKey(node.id)
  const profileEntry = useNodeDataStore((s) => profileForConsumer(s, consumerKey, currentConfigHash))
  const slot = useNodeDataStore((s) => slotForConsumer(s, consumerKey, currentConfigHash))
  const report = exploreDataView(
    profileEntry?.profile,
    slot?.dataVersion,
    slot?.producerLabel,
    activeSource,
  )
  const { resultKey: nodeKey, submitting, updatePivot } = useExplorePivotActions({
    node,
    allNodes: graph.allNodes,
    edges: graph.edges,
    submodels: graph.submodels,
    preamble: graph.preamble,
  })
  const pivots = useMemo(() => [pivot], [pivot])
  useAutoUpdateExplorePivots({
    nodeKey,
    pivots,
    report,
    submitting,
    updatePivot,
  })
  return null
}

function SourceSchedulerMount({
  nodeId,
  pivot,
  currentConfigHash,
}: {
  nodeId: string
  pivot: ExplorePivotConfig
  currentConfigHash: string | null
}) {
  const graph = useGraph()
  const node = graph.allNodes.find((candidate) => candidate.id === nodeId)
  if (!node) return null
  return (
    <ConfigureSourceScheduler
      node={node}
      pivot={pivot}
      currentConfigHash={currentConfigHash}
    />
  )
}
const PRESET_LABELS: Readonly<Record<ChartPreset, string>> = {
  clustered_columns: "Clustered columns",
  stacked_columns: "Stacked columns",
  hundred_percent_stacked_columns: "100% stacked columns",
  combo: "Combo",
}
const PRESET_ICONS: Readonly<Record<ChartPreset, typeof ChartColumn>> = {
  clustered_columns: ChartColumn,
  stacked_columns: ChartColumnStacked,
  hundred_percent_stacked_columns: ChartColumnStacked,
  combo: ChartLine,
}
const MARK_LABELS: Readonly<Record<ChartMark, string>> = {
  column: "Column",
  line: "Line",
  area: "Area",
}
const AXIS_LABELS: Readonly<Record<ChartAxis, string>> = {
  primary: "Primary",
  secondary: "Secondary",
}
const ORIENTATION_LABELS: Readonly<Record<ChartOrientation, string>> = {
  vertical: "Vertical columns",
  horizontal: "Horizontal bars",
}

type PivotSourceStatus =
  | "unconfigured"
  | "loading"
  | "error"
  | "not_calculated"
  | "ready"
  | "stale"

function pivotSourceStatus(
  pivot: ExplorePivotConfig,
  entry: (PivotResultFreshnessEntry & { error?: string }) | undefined,
  hasActiveJob: boolean,
  currentDataVersion: string | null,
): PivotSourceStatus {
  if (!isPivotConfigured(pivot)) return "unconfigured"
  if (hasActiveJob) return "loading"
  if (entry?.error && !entry.result) return "error"
  if (!entry?.result) return "not_calculated"
  return isPivotResultFresh(entry, currentDataVersion, pivotCalculationIdentity(pivot))
    ? "ready"
    : "stale"
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-[11px]" style={{ color: "var(--text-secondary)" }}>
      <span>{label}</span>
      {children}
    </label>
  )
}

function ConfigError({ error }: { error: string }) {
  return (
    <div data-testid="explore-charts-config" className="px-4 py-3">
      <div
        role="alert"
        className="rounded-lg px-3 py-2 text-xs"
        style={{
          color: "var(--danger)",
          background: "var(--danger-soft)",
          border: "1px solid var(--danger-border)",
        }}
      >
        {error}
      </div>
    </div>
  )
}

/** Renaming one style's stack group: the refusal a name would meet, and the rename. */
type GroupRename = {
  validate: (name: string) => string | null
  commit: (name: string) => void
}

function StyleControls({
  style,
  suffix,
  multiGroup,
  secondaryEnabled,
  onChange,
  onAxisChange,
  onStackingChange,
  groupRename,
}: {
  style: ChartStyle
  suffix: string
  multiGroup: boolean
  secondaryEnabled: boolean
  onChange: (change: Partial<ChartStyle>) => void
  onAxisChange: (axis: ChartAxis) => void
  onStackingChange: (mode: ChartStackingMode) => void
  groupRename: GroupRename
}) {
  const control = "rounded px-1.5 py-1 text-xs"
  return (
    <div
      className="grid grid-cols-2 gap-2 rounded p-2"
      style={{ background: "var(--bg-input)", border: "1px solid var(--border)" }}
    >
      <Field label={`Chart type for ${suffix}`}>
        <select
          aria-label={`Chart type for ${suffix}`}
          className={control}
          style={INPUT_STYLE}
          value={style.mark}
          onChange={(e) => onChange({ mark: e.target.value as ChartMark })}
        >
          {CHART_MARKS.map((mark) => (
            <option key={mark} value={mark}>{MARK_LABELS[mark]}</option>
          ))}
        </select>
      </Field>
      <Field label={`Axis for ${suffix}`}>
        <select
          aria-label={`Axis for ${suffix}`}
          className={control}
          style={INPUT_STYLE}
          value={style.axis}
          onChange={(e) => onAxisChange(e.target.value as ChartAxis)}
        >
          {CHART_AXES.filter(
            (axis) => axis === "primary" || secondaryEnabled,
          ).map((axis) => (
            <option key={axis} value={axis}>{AXIS_LABELS[axis]}</option>
          ))}
        </select>
      </Field>
      <Field label={`Stacking for ${suffix}`}>
        <select
          aria-label={`Stacking for ${suffix}`}
          className={control}
          style={INPUT_STYLE}
          value={chartStackingMode(style)}
          onChange={(e) => onStackingChange(e.target.value as ChartStackingMode)}
        >
          <option value="none">None</option>
          <option value="stacked">Stacked</option>
          <option value="normalized">100% stacked</option>
        </select>
      </Field>
      {multiGroup && style.stack_group !== null ? (
        <StackGroupInput
          suffix={suffix}
          group={style.stack_group}
          validate={groupRename.validate}
          onRename={groupRename.commit}
        />
      ) : (
        <div aria-hidden="true" />
      )}
      <ColourControl
        suffix={suffix}
        value={style.color}
        onCommit={(color) => onChange({ color })}
      />
      <label className="text-[11px]">
        <input
          type="checkbox"
          aria-label={`Markers for ${suffix}`}
          checked={style.markers}
          onChange={(e) => onChange({ markers: e.target.checked })}
        />{" "}
        Markers for {suffix}
      </label>
      <label className="text-[11px]">
        <input
          type="checkbox"
          aria-label={`Data labels for ${suffix}`}
          checked={style.data_labels}
          onChange={(e) => onChange({ data_labels: e.target.checked })}
        />{" "}
        Data labels for {suffix}
      </label>
    </div>
  )
}

/** A labelled `ValidatedTextField`, for the chart's typed values that can be refused. */
function ValidatedField({
  label,
  dataTestId,
  value,
  validate,
  onCommit,
  className,
  placeholder,
  inputMode,
}: {
  label: string
  dataTestId: string
  value: string
  validate: (candidate: string) => string | null
  onCommit: (next: string) => void
  className: string
  placeholder?: string
  inputMode?: "decimal"
}) {
  const id = useId()
  return (
    <div className="flex flex-col gap-1 text-[11px]" style={{ color: "var(--text-secondary)" }}>
      <label htmlFor={id}>{label}</label>
      <ValidatedTextField
        id={id}
        dataTestId={dataTestId}
        value={value}
        validate={validate}
        onCommit={onCommit}
        containerClassName=""
        className={className}
        style={INPUT_STYLE}
        placeholder={placeholder}
        inputMode={inputMode}
      />
    </div>
  )
}

function StackGroupInput({
  suffix,
  group,
  validate,
  onRename,
}: {
  suffix: string
  group: string
  validate: (name: string) => string | null
  onRename: (name: string) => void
}) {
  return (
    <ValidatedField
      label={`Stack group for ${suffix}`}
      dataTestId={`chart-stack-group-${suffix}`}
      value={group}
      validate={validate}
      onCommit={onRename}
      className="rounded px-1.5 py-1 text-xs"
    />
  )
}

function AxisFields({
  axis,
  config,
  updateAxis,
}: {
  axis: "primary" | "secondary"
  config: ChartAxisConfig
  updateAxis: (
    axis: "primary" | "secondary",
    change: ChartAxisChange,
  ) => void
}) {
  const prefix = axis === "primary" ? "Primary" : "Secondary"
  return (
    <div className="grid grid-cols-2 gap-2">
      <Field label={`${prefix} axis title`}>
        <CommittedTextField
          className="rounded px-2 py-1 text-xs"
          style={INPUT_STYLE}
          value={config.title}
          onCommit={(title) => updateAxis(axis, { title })}
        />
      </Field>
      <Field label={`${prefix} number format`}>
        <select
          aria-label={`${prefix} number format`}
          className="rounded px-2 py-1 text-xs"
          style={INPUT_STYLE}
          value={config.number_format}
          onChange={(e) => updateAxis(axis, {
            number_format: e.target.value as ChartAxisConfig["number_format"],
          })}
        >
          {CHART_NUMBER_FORMATS.map((f) => (
            <option key={f} value={f}>
              {f === "inherit" ? "General (automatic)" : f}
            </option>
          ))}
        </select>
      </Field>
      <AxisBoundInput
        axis={axis}
        bound="minimum"
        value={config.minimum}
        other={config.maximum}
        onCommit={(value) => updateAxis(axis, { minimum: value })}
      />
      <AxisBoundInput
        axis={axis}
        bound="maximum"
        value={config.maximum}
        other={config.minimum}
        onCommit={(value) => updateAxis(axis, { maximum: value })}
      />
    </div>
  )
}

function AxisFormattingBox({
  title,
  axis,
  config,
  updateAxis,
}: {
  title: string
  axis: "primary" | "secondary"
  config: ChartAxisConfig
  updateAxis: (
    axis: "primary" | "secondary",
    change: ChartAxisChange,
  ) => void
}) {
  return (
    <div
      role="group"
      aria-label={title}
      className="flex flex-col gap-2 rounded p-2"
      style={{ background: "var(--bg-input)", border: "1px solid var(--border)" }}
    >
      <div className="text-xs font-semibold" style={{ color: "var(--text-primary)" }}>
        {title}
      </div>
      <AxisFields axis={axis} config={config} updateAxis={updateAxis} />
    </div>
  )
}

function ValueSeriesOverrides({
  valueName,
  series,
  overrides,
  multiGroup,
  secondaryEnabled,
  onCreateOverride,
  onRemoveOverride,
  onStyleChange,
  onAxisChange,
  onStackingChange,
  groupRename,
}: {
  valueName: string
  series: ChartSeriesData[]
  overrides: readonly ChartSeriesOverride[]
  multiGroup: boolean
  secondaryEnabled: boolean
  onCreateOverride: (series: ChartSeriesData) => void
  onRemoveOverride: (overrideId: string) => void
  onStyleChange: (overrideId: string, change: Partial<ChartStyle>) => void
  onAxisChange: (overrideId: string, axis: ChartAxis) => void
  onStackingChange: (overrideId: string, mode: ChartStackingMode) => void
  groupRename: (overrideId: string) => GroupRename
}) {
  const [open, setOpen] = useState(false)
  return (
    <div className="mt-1">
      <button
        type="button"
        aria-expanded={open}
        aria-label={`Series overrides for ${valueName}`}
        onClick={() => setOpen((visible) => !visible)}
        className="text-[10px] font-semibold"
        style={{ color: "var(--text-secondary)" }}
      >
        {open ? "▾" : "▸"} Series overrides ({series.length})
      </button>
      {open && (
        <div className="mt-1 flex flex-col gap-2 pl-3">
          {series.map((entry) => {
            const override = overrides.find(
              (candidate) => candidate.series_key === entry.key,
            )
            return override ? (
              <div key={entry.key} role="group" aria-label={`Override ${entry.name}`}>
                <div className="flex items-center justify-between gap-2">
                  <div className="text-xs font-semibold">{entry.name}</div>
                  <button
                    type="button"
                    aria-label={`Reset ${entry.name} to Value default`}
                    onClick={() => onRemoveOverride(override.id)}
                    className="text-[10px] font-semibold"
                    style={{ color: "var(--text-secondary)" }}
                  >
                    Use Value default
                  </button>
                </div>
                <StyleControls
                  style={override}
                  suffix={`${entry.name} exact series`}
                  multiGroup={multiGroup}
                  secondaryEnabled={secondaryEnabled}
                  onChange={(change) => onStyleChange(override.id, change)}
                  onAxisChange={(axis) => onAxisChange(override.id, axis)}
                  onStackingChange={(mode) => onStackingChange(override.id, mode)}
                  groupRename={groupRename(override.id)}
                />
              </div>
            ) : (
              <div
                key={entry.key}
                className="flex items-center justify-between text-xs"
              >
                <span>{entry.name}</span>
                <button
                  type="button"
                  aria-label={`Override ${entry.name}`}
                  onClick={() => onCreateOverride(entry)}
                >
                  Override {entry.name}
                </button>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

function ColourControl({
  suffix,
  value,
  onCommit,
}: {
  suffix: string
  value: string | null
  onCommit: (value: string | null) => void
}) {
  return (
    // Not a Field's label, whose press on the open swatches' padding would press the button.
    <div className="col-span-2 flex flex-col items-start gap-1 text-[11px]" style={{ color: "var(--text-secondary)" }}>
      <span aria-hidden="true">Colour for {suffix}</span>
      <ColourButton name={suffix} value={value} onCommit={onCommit} />
    </div>
  )
}

function AxisBoundInput({
  axis,
  bound,
  value,
  other,
  onCommit,
}: {
  axis: "primary" | "secondary"
  bound: "minimum" | "maximum"
  value: number | null
  other: number | null
  onCommit: (value: number | null) => void
}) {
  // Read by the one grammar for a typed number (specs/frontend-shared, "Typed numbers").
  const parse = (draft: string): number | null => {
    const read = readNumberDraft(draft)
    return read.ok ? read.value : null
  }
  const validate = (draft: string): string | null => {
    const read = readNumberDraft(draft)
    if (!read.ok) return read.problem
    const next = read.value
    if (next === null) return null
    if (other !== null && (bound === "minimum" ? next >= other : other >= next)) {
      return "Axis minimum must be less than maximum."
    }
    return null
  }
  return (
    <ValidatedField
      label={`${axis === "primary" ? "Primary" : "Secondary"} ${bound}`}
      dataTestId={`chart-axis-${axis}-${bound}`}
      value={value === null ? "" : String(value)}
      validate={validate}
      onCommit={(draft) => {
        const next = parse(draft)
        if (next !== value) onCommit(next)
      }}
      className="rounded px-2 py-1 text-xs"
      placeholder="Automatic"
      inputMode="decimal"
    />
  )
}

export default function ExploreChartsConfig({
  config,
  onUpdate,
  nodeId,
  currentConfigHash,
  onShowPivots,
}: Props) {
  const configuredId = useUIStore(
    (s) => s.exploreConfiguredChartIds[nodeId] ?? null,
  )
  const setExploreConfiguredChart = useUIStore((s) => s.setExploreConfiguredChart)
  const [message, setMessage] = useState<string | null>(null)
  const pivotResults = useNodeResultsStore((s) => s.pivotResults)
  const pivotJobs = useNodeResultsStore((s) => s.pivotJobs)
  // Kept under the node's result key: inside a submodel, this occurrence's.
  const nodeKey = useResultKey(nodeId)
  const retainedProfile = useNodeDataStore((s) => profileForConsumer(s, nodeKey, currentConfigHash))
  // Parsing deep-clones every card and this editor re-renders on pivot
  // polling ticks, so parse once per config identity, as the Charts pane does.
  const parsedCharts = useMemo(() => parseExploreCharts(config), [config])
  const parsedPivots = useMemo(() => parseExplorePivots(config), [config])
  const confirmThenCurrent = useConfirmedConfigUpdate(config, onUpdate)
  // A question answered once the editor has gone changes nothing.
  const life = useRequestKind()
  const configuredChartExists =
    !parsedCharts.ok ||
    configuredId === null ||
    parsedCharts.charts.some(({ id }) => id === configuredId)
  useEffect(() => {
    // A stored subview id whose card was deleted (from any surface) clears
    // itself so a later card reusing the id cannot reopen unexpectedly.
    if (!configuredChartExists) setExploreConfiguredChart(nodeId, null)
  }, [configuredChartExists, nodeId, setExploreConfiguredChart])
  // Charts are stale against the data version their pivot was calculated from,
  // so the current version is what a card compares itself with.
  const currentDataVersion = retainedProfile?.dataVersion ?? null
  if (!parsedCharts.ok) return <ConfigError error={parsedCharts.error} />
  if (!parsedPivots.ok) return <ConfigError error={parsedPivots.error} />
  const charts = parsedCharts.charts,
    pivots = parsedPivots.pivots
  const persistedChart = configuredId
    ? charts.find((c) => c.id === configuredId)
    : undefined
  const commit = (next: ExploreChartConfig) =>
    onUpdate(
      "charts",
      charts.map((c) => (c.id === next.id ? next : c)),
    )
  // A deletion asks first, then removes the card from the config as it stands
  // once answered, so an edit made while the dialog was open survives it.
  const deleteChart = async (target: ExploreChartConfig) => {
    await answer([under(life)], confirmThenCurrent({ title: `Delete ${target.name}?`, confirm: "Delete", danger: true }), {
      ok: (current) => {
        const state = current && parseExploreCharts(current.config)
        if (!current || !state?.ok) return
        if (useUIStore.getState().exploreConfiguredChartIds[nodeId] === target.id) {
          setExploreConfiguredChart(nodeId, null)
        }
        current.onUpdate("charts", state.charts.filter((candidate) => candidate.id !== target.id))
      },
    })
  }

  if (!persistedChart)
    return (
      <div data-testid="explore-charts-config" className="px-4 py-3 flex flex-col gap-3">
        <ExploreConfigCardListHeader
          title="Charts"
          description="Toggle charts shown in the visualisation area."
          addLabel="Add Chart"
          onAdd={() => onUpdate("charts", [...charts, createExploreChart(charts)])}
        />
        {charts.length === 0 ? (
          <ExploreConfigCardEmptyState>
            No charts yet. Add one to start building the visualisation area.
          </ExploreConfigCardEmptyState>
        ) : (
          <div className="flex flex-col gap-2">
            {charts.map((c) => (
              <ExploreConfigCard
                key={c.id}
                name={c.name}
                enabled={c.enabled}
                onEnabledChange={(enabled) =>
                  onUpdate(
                    "charts",
                    charts.map((x) => (x.id === c.id ? { ...x, enabled } : x)),
                  )
                }
                onDelete={() => void deleteChart(c)}
                onConfigure={() => {
                  setMessage(null)
                  setExploreConfiguredChart(nodeId, c.id)
                }}
              />
            ))}
          </div>
        )}
      </div>
    )

  const pivot =
    persistedChart.pivot_id === null
      ? null
      : (pivots.find((p) => p.id === persistedChart.pivot_id) ?? null)
  const sourceMissing = persistedChart.pivot_id !== null && !pivot
  // The editor view reconciles pivot Values the persisted chart does not yet
  // encode; any committed edit persists the seeded encodings as one step.
  const chart = pivot
    ? reconcileValueEncodings(persistedChart, pivot)
    : persistedChart
  const persistedEncodingIds = new Set(
    persistedChart.value_encodings.map(({ id }) => id),
  )
  const updateStyle = (
    collection: "value_encodings" | "series_overrides",
    id: string,
    change: Partial<ChartStyle>,
  ) =>
    commit({
      ...chart,
      [collection]: chart[collection].map((item) =>
        item.id === id ? { ...item, ...change } : item,
      ),
    })
  const commitStacking = (styleId: string, mode: ChartStackingMode) => {
    const next = setChartStacking(chart, styleId, mode)
    if (next !== chart) commit(next)
  }
  const commitStyleAxis = (styleId: string, axis: ChartAxis) => {
    const next = setChartStyleAxis(chart, styleId, axis)
    if (next !== chart) commit(next)
  }
  const groupRename = (styleId: string): GroupRename => ({
    validate: (name) => {
      const next = renameChartStackGroup(chart, styleId, name)
      return typeof next === "string" ? next : null
    },
    commit: (name) => {
      const next = renameChartStackGroup(chart, styleId, name)
      if (typeof next !== "string" && next !== chart) commit(next)
    },
  })
  const multiGroup =
    new Set(
      [...chart.value_encodings, ...chart.series_overrides]
        .map(({ stack_group }) => stack_group)
        .filter((group): group is string => group !== null),
    ).size > 1
  const detectedPreset = detectChartPreset(chart)
  const sourcedFrom = (base: ExploreChartConfig, source: ExplorePivotConfig) => ({
    ...base,
    pivot_id: source.id,
    value_encodings: seedValueEncodings(source),
    series_overrides: [],
  })
  const selectPivot = async (id: string) => {
    const next = pivots.find((p) => p.id === id)
    if (!next) return
    if (
      chart.pivot_id === null ||
      (chart.value_encodings.length === 0 && chart.series_overrides.length === 0)
    ) {
      commit(sourcedFrom(chart, next))
      return
    }
    await answer([under(life)], confirmThenCurrent({
      title: "Change the source Pivot?",
      text: "Changing the source Pivot resets chart mappings and series overrides.",
      confirm: "Change",
    }), {
      ok: (current) => {
        // The chart and the Pivot as they stand once answered: either may have
        // been edited, or deleted, while the dialog was open.
        const currentCharts = current && parseExploreCharts(current.config)
        const currentPivots = current && parseExplorePivots(current.config)
        if (!current || !currentCharts?.ok || !currentPivots?.ok) return
        const source = currentPivots.pivots.find((p) => p.id === id)
        const target = currentCharts.charts.find((c) => c.id === chart.id)
        if (!source || !target) return
        current.onUpdate(
          "charts",
          currentCharts.charts.map((c) => (c.id === target.id ? sourcedFrom(target, source) : c)),
        )
      },
    })
  }
  let data: ReturnType<typeof adaptPivotChartData> | null = null
  let dataError: string | null = null
  let sourceStatus: PivotSourceStatus = "unconfigured"
  if (pivot) {
    const key = explorePivotResultKey(nodeKey, pivot.id)
    const entry = pivotResults[key]
    sourceStatus = pivotSourceStatus(
      pivot,
      entry,
      Boolean(pivotJobs[key]),
      currentDataVersion,
    )
    if (sourceStatus === "ready" && entry?.result) {
      try {
        data = adaptPivotChartData(chart, pivot, entry.result)
      } catch (e) {
        dataError = apiErrorMessage(e, "Could not adapt Pivot data.")
      }
    }
  }
  // A refused name stays in the box, with the reason above it.
  const nameCommit = (name: string): { ok: boolean } => {
    const trimmed = name.trim()
    if (!trimmed) {
      setMessage("Chart name cannot be blank.")
      return { ok: false }
    }
    if (charts.some((c) => c.id !== chart.id && c.name.trim().toLowerCase() === trimmed.toLowerCase())) {
      setMessage("Chart name must be unique.")
      return { ok: false }
    }
    setMessage(null)
    if (trimmed !== chart.name) commit({ ...chart, name: trimmed })
    return { ok: true }
  }
  const updateAxis = (axis: "primary" | "secondary", change: ChartAxisChange) =>
    commit({ ...chart, axes: { ...chart.axes, [axis]: { ...chart.axes[axis], ...change } } })
  const firstUnused = () => {
    const ids = new Set([
      ...chart.value_encodings.map((encoding) => encoding.id),
      ...chart.series_overrides.map((override) => override.id),
    ])
    let n = 1
    while (ids.has(`override_${n}`)) n++
    return `override_${n}`
  }
  return (
    <div data-testid="explore-charts-config" className="px-4 py-3 flex flex-col gap-4">
      <button
        type="button"
        aria-label="Back to charts"
        onClick={() => setExploreConfiguredChart(nodeId, null)}
        className="self-start text-xs"
        style={{ color: "var(--text-secondary)" }}
      >
        <ArrowLeft size={13} className="inline" /> Back to charts
      </button>
      <h3 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>
        Configure {chart.name}
      </h3>
      {message && (
        <div role="alert" className="text-xs" style={{ color: "var(--danger)" }}>
          {message}
        </div>
      )}
      <Field label="Chart name">
        <CommittedTextField
          key={chart.id}
          aria-label="Chart name"
          value={chart.name}
          className="rounded px-2 py-1 text-xs"
          style={INPUT_STYLE}
          onCommit={nameCommit}
          onKeyDown={(e) => {
            // Enter leaves the box, which commits it once.
            if (e.key === "Enter") {
              e.preventDefault()
              e.currentTarget.blur()
            }
          }}
        />
      </Field>
      {pivots.length === 0 ? (
        <div
          className="rounded p-3 text-xs"
          style={{
            background: "var(--bg-input)",
            border: "1px solid var(--border)",
            color: "var(--text-muted)",
          }}
        >
          This chart requires a Pivot.{" "}
          <button
            type="button"
            onClick={onShowPivots}
            className="font-semibold"
            style={{ color: NODE_GROUP_COLORS.explore }}
          >
            Go to Pivots
          </button>
        </div>
      ) : (
        <Field label="Source pivot">
          <select
            aria-label="Source pivot"
            value={chart.pivot_id ?? ""}
            className="rounded px-2 py-1 text-xs"
            style={INPUT_STYLE}
            onChange={(e) => void selectPivot(e.target.value)}
          >
            <option value="" disabled>
              Select a Pivot
            </option>
            {pivots.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.enabled ? "" : " (Hidden)"}
              </option>
            ))}
          </select>
        </Field>
      )}
      {sourceMissing && (
        <div role="alert" className="text-xs" style={{ color: "var(--danger)" }}>
          The selected source Pivot no longer exists. Choose another Pivot.
        </div>
      )}
      {pivot && (
        <>
          <SourceSchedulerMount
            nodeId={nodeId}
            pivot={pivot}
            currentConfigHash={currentConfigHash}
          />
          {!isPivotConfigured(pivot) ? (
            <div role="alert" className="text-xs" style={{ color: "var(--danger)" }}>
              Add at least one Value or calculated field to the source Pivot before configuring this chart.
            </div>
          ) : (
            <>
              <div className="flex flex-col gap-1">
                <span className="text-[11px]" style={{ color: "var(--text-secondary)" }}>
                  Chart type
                </span>
                <div
                  role="group"
                  aria-label="Chart type"
                  className="flex flex-wrap items-center gap-1"
                >
                  {CHART_PRESETS.map((p) => {
                    const Icon = PRESET_ICONS[p]
                    const active = detectedPreset === p
                    return (
                      <button
                        key={p}
                        type="button"
                        aria-pressed={active}
                        onClick={() => commit(applyChartPreset(chart, p, pivot))}
                        className="focus-ring inline-flex items-center gap-1 rounded px-1.5 py-1 text-[10px] font-semibold"
                        style={{
                          border: `1px solid ${active ? NODE_GROUP_COLORS.explore : "var(--border)"}`,
                          color: active
                            ? NODE_GROUP_COLORS.explore
                            : "var(--text-secondary)",
                        }}
                      >
                        <Icon size={12} aria-hidden="true" />
                        {PRESET_LABELS[p]}
                      </button>
                    )
                  })}
                </div>
              </div>
              <div className="flex flex-col gap-1">
                <span className="text-[11px]" style={{ color: "var(--text-secondary)" }}>
                  Orientation
                </span>
                <div
                  role="group"
                  aria-label="Orientation"
                  className="flex items-center gap-1"
                >
                  {CHART_ORIENTATIONS.map((orientation) => {
                    const active = chart.orientation === orientation
                    return (
                      <button
                        key={orientation}
                        type="button"
                        aria-pressed={active}
                        onClick={() =>
                          active ? undefined : commit({ ...chart, orientation })
                        }
                        className="focus-ring rounded px-1.5 py-1 text-[10px] font-semibold"
                        style={{
                          border: `1px solid ${active ? NODE_GROUP_COLORS.explore : "var(--border)"}`,
                          color: active
                            ? NODE_GROUP_COLORS.explore
                            : "var(--text-secondary)",
                        }}
                      >
                        {ORIENTATION_LABELS[orientation]}
                      </button>
                    )
                  })}
                </div>
              </div>
              <AxisFormattingBox
                title="Primary axis"
                axis="primary"
                config={chart.axes.primary}
                updateAxis={updateAxis}
              />
              <div
                role="group"
                aria-label="Secondary axis"
                className="flex flex-col gap-2 rounded p-2"
                style={{
                  background: "var(--bg-input)",
                  border: "1px solid var(--border)",
                }}
              >
                <label
                  className="flex items-center gap-2 text-xs font-semibold"
                  style={{ color: "var(--text-primary)" }}
                >
                  <input
                    type="checkbox"
                    aria-label="Use secondary axis"
                    checked={chart.axes.secondary.enabled}
                    onChange={(e) =>
                      commit(setSecondaryAxisEnabled(chart, e.target.checked))
                    }
                  />
                  Secondary axis
                </label>
                {chart.axes.secondary.enabled && (
                  <AxisFields
                    axis="secondary"
                    config={chart.axes.secondary}
                    updateAxis={updateAxis}
                  />
                )}
              </div>
              <div
                role="group"
                aria-label="Legend"
                className="flex flex-col gap-2 rounded p-2"
                style={{
                  background: "var(--bg-input)",
                  border: "1px solid var(--border)",
                }}
              >
                <label
                  className="flex items-center gap-2 text-xs font-semibold"
                  style={{ color: "var(--text-primary)" }}
                >
                  <input
                    type="checkbox"
                    aria-label="Show legend"
                    checked={chart.legend.visible}
                    onChange={(e) =>
                      commit({
                        ...chart,
                        legend: { ...chart.legend, visible: e.target.checked },
                      })
                    }
                  />
                  Legend
                </label>
                {chart.legend.visible && (
                  <Field label="Legend position">
                    <select
                      aria-label="Legend position"
                      className="rounded px-2 py-1 text-xs"
                      style={INPUT_STYLE}
                      value={chart.legend.position}
                      onChange={(e) =>
                        commit({
                          ...chart,
                          legend: {
                            ...chart.legend,
                            position: e.target
                              .value as ExploreChartConfig["legend"]["position"],
                          },
                        })
                      }
                    >
                      {CHART_LEGEND_POSITIONS.map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </Field>
                )}
              </div>
              {pivotOutputs(pivot).map((value) => {
                const encoding = chart.value_encodings.find((x) => x.value_id === value.id)
                if (!encoding) return null
                const valueSeries =
                  data?.series.filter((series) => series.valueId === value.id) ?? []
                const hasOverrides = valueSeries.some((series) =>
                  chart.series_overrides.some(
                    (override) => override.series_key === series.key,
                  ),
                )
                return (
                  <div key={value.id}>
                    <div
                      className="mb-1 text-xs font-semibold"
                      style={{ color: "var(--text-primary)" }}
                    >
                      {value.display_name}
                    </div>
                    {!persistedEncodingIds.has(encoding.id) && (
                      <div
                        className="mb-1 text-[10px]"
                        style={{ color: "var(--text-muted)" }}
                      >
                        New Value from the source Pivot - defaults applied.
                      </div>
                    )}
                    <StyleControls
                      style={encoding}
                      suffix={value.display_name}
                      multiGroup={multiGroup}
                      secondaryEnabled={chart.axes.secondary.enabled}
                      onChange={(change) => updateStyle("value_encodings", encoding.id, change)}
                      onAxisChange={(axis) => commitStyleAxis(encoding.id, axis)}
                      onStackingChange={(mode) => commitStacking(encoding.id, mode)}
                      groupRename={groupRename(encoding.id)}
                    />
                    {(pivot.columns.length > 0 || hasOverrides) &&
                      valueSeries.length > 0 && (
                        <ValueSeriesOverrides
                          valueName={value.display_name}
                          series={valueSeries}
                          overrides={chart.series_overrides}
                          multiGroup={multiGroup}
                          secondaryEnabled={chart.axes.secondary.enabled}
                          onCreateOverride={(series) =>
                            commit({
                              ...chart,
                              series_overrides: [
                                ...chart.series_overrides,
                                {
                                  id: firstUnused(),
                                  series_key: series.key,
                                  mark: series.style.mark,
                                  axis: series.style.axis,
                                  stack_group: series.style.stack_group,
                                  stack_normalize: series.style.stack_normalize,
                                  color: series.style.color,
                                  data_labels: series.style.data_labels,
                                  markers: series.style.markers,
                                },
                              ],
                            })
                          }
                          onRemoveOverride={(overrideId) =>
                            commit({
                              ...chart,
                              series_overrides: chart.series_overrides.filter(
                                (candidate) => candidate.id !== overrideId,
                              ),
                            })
                          }
                          onStyleChange={(overrideId, change) =>
                            updateStyle("series_overrides", overrideId, change)
                          }
                          onAxisChange={commitStyleAxis}
                          onStackingChange={commitStacking}
                          groupRename={groupRename}
                        />
                      )}
                  </div>
                )
              })}
            </>
          )}
          <div className="grid grid-cols-2 gap-2">
            <Field label="Category label rotation">
              <select
                aria-label="Category label rotation"
                className="rounded px-2 py-1 text-xs"
                style={INPUT_STYLE}
                value={chart.category.label_rotation}
                onChange={(e) =>
                  commit({
                    ...chart,
                    category: { ...chart.category, label_rotation: Number(e.target.value) },
                  })
                }
              >
                {[-90, -45, 0, 45, 90].map((x) => (
                  <option key={x} value={x}>
                    {x}
                  </option>
                ))}
              </select>
            </Field>
            <label className="text-xs">
              <input
                type="checkbox"
                checked={chart.category.include_grand_total}
                onChange={(e) =>
                  commit({
                    ...chart,
                    category: { ...chart.category, include_grand_total: e.target.checked },
                  })
                }
              />{" "}
              Include grand total
            </label>
          </div>
          {!data && !dataError && sourceStatus === "loading" && (
            <div role="status" className="text-xs" style={{ color: "var(--text-muted)" }}>
              The source Pivot is updating. Series will refresh when it completes.
            </div>
          )}
          {!data && !dataError && sourceStatus === "stale" && (
            <div className="text-xs" style={{ color: "var(--warning)" }}>
              The source Pivot result is out of date. Update it to refresh its series.
            </div>
          )}
          {!data && !dataError && sourceStatus === "error" && (
            <div className="text-xs" style={{ color: "var(--danger)" }}>
              The source Pivot failed. Update it before configuring series overrides.
            </div>
          )}
          {!data &&
            !dataError &&
            (sourceStatus === "not_calculated" || sourceStatus === "unconfigured") && (
            <div className="text-xs" style={{ color: "var(--text-muted)" }}>
              Update the source Pivot to discover its series.
            </div>
            )}
          {dataError && (
            <div role="alert" className="text-xs" style={{ color: "var(--danger)" }}>
              {dataError}
            </div>
          )}
          {data && (
            <div className="flex flex-col gap-2">
              {data.dormantOverrideIds.length > 0 && (
                <div role="status" className="text-xs" style={{ color: "var(--text-muted)" }}>
                  Series formatting kept for series not currently shown:{" "}
                  {chart.series_overrides
                    .filter(({ id }) => data.dormantOverrideIds.includes(id))
                    .map(({ series_key }) =>
                      exploreChartSeriesLabel(series_key, pivot),
                    )
                    .join(", ")}
                  .
                </div>
              )}
              {data.dormantEncodingIds.length > 0 && (
                <div role="status" className="text-xs" style={{ color: "var(--text-muted)" }}>
                  Value formatting kept for Values no longer in the source
                  Pivot:{" "}
                  {chart.value_encodings
                    .filter(({ id }) => data.dormantEncodingIds.includes(id))
                    .map(
                      ({ value_id }) =>
                        pivotOutputs(pivot).find(({ id }) => id === value_id)
                          ?.display_name ?? "a removed Value",
                    )
                    .join(", ")}
                  .
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  )
}
