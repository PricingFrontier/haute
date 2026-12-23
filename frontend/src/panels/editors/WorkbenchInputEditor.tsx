import type { ReactNode } from "react"
import type { WorkbenchTable } from "../../api/types"
import ConfigCheckbox from "../../components/form/ConfigCheckbox"
import useWorkbenchStore from "../../stores/useWorkbenchStore"
import { apiInputLabelIssue, apiInputLabelIssueMessage } from "../../utils/apiInputPorts"
import { NODE_TYPES } from "../../utils/nodeTypes"
import { readsPreviousVersion, workbenchNodeTables } from "../../utils/workbenchTables"
import type { OnUpdateConfig } from "./_shared"

const SECTION_LABEL = "text-[11px] font-bold uppercase tracking-[0.08em]"

/**
 * The Workbench Input's panel (specs/workbench): its one setting, Previous version, and the
 * tables the newest fetch of the project's workbench gave, each table's inputs by its port's
 * name, then with the setting on the previous version's, read-only, with whatever stops that
 * name being a port.
 * It reads no file: previews run on the workbench's sample quote, a table it gives no
 * rows being one row of nulls. Nothing of the tables is in the node, and nothing here
 * edits them.
 */
export default function WorkbenchInputEditor({
  config,
  onUpdate,
  reservedFrameLabels,
}: {
  config: Record<string, unknown>
  onUpdate: OnUpdateConfig
  reservedFrameLabels: ReadonlySet<string>
}) {
  const workbench = useWorkbenchStore((state) => state.tables)
  const data = { nodeType: NODE_TYPES.WORKBENCH_INPUT, config }
  const tables = workbenchNodeTables(data, workbench)
  const ports = tables.map((table) => table.port)

  return (
    <div className="px-4 py-3 space-y-3" data-testid="workbench-input-editor">
      <ConfigCheckbox
        checked={readsPreviousVersion(data)}
        onChange={(on) => onUpdate("previous_version", on)}
        label="Previous version"
      />
      <section data-testid="workbench-input-tables" className="space-y-1.5">
        <WorkbenchTablesHeader empty={tables.length === 0} />
        {tables.map((table, index) => (
          <WorkbenchTableCard
            key={`${index}:${table.port}`}
            table={table}
            issue={tableLabelIssue(ports, index, reservedFrameLabels)}
          />
        ))}
      </section>
    </div>
  )
}

/** What stops `names[index]`, a table's port's name, being a port, or null. */
// eslint-disable-next-line react-refresh/only-export-components
export function tableLabelIssue(
  names: readonly string[],
  index: number,
  reservedFrameLabels: ReadonlySet<string>,
): string | null {
  return apiInputLabelIssueMessage(
    apiInputLabelIssue(
      names[index],
      names.filter((_, other) => other !== index),
      reservedFrameLabels,
    ),
  )
}

/**
 * The title of a workbench node's tables, the way to the workbench's view while the
 * workbench is enabled, and a note while there are none.
 */
export function WorkbenchTablesHeader({ empty }: { empty: boolean }) {
  const enabled = useWorkbenchStore((state) => state.enabled)
  return (
    <>
      <div className="flex items-baseline justify-between gap-2">
        <h3 className={SECTION_LABEL} style={{ color: "var(--text-muted)" }}>
          Tables from the workbench
        </h3>
        {enabled && (
          <button
            type="button"
            data-testid="edit-in-workbench"
            onClick={() => useWorkbenchStore.getState().showView("workbench")}
            className="quiet-action focus-ring shrink-0 rounded px-1 py-0.5 text-[11px] font-medium"
          >
            Edit in Workbench
          </button>
        )}
      </div>
      {empty && (
        <p className="text-[11px]" style={{ color: "var(--text-muted)" }}>
          No tables yet.
        </p>
      )}
    </>
  )
}

/**
 * One of a workbench node's tables, read-only: its port's name, its rows per quote and its
 * columns, which `children` shows in place of the plain list where a node says more of
 * them (the Workbench Output, each column's fill). A table without columns has no frame,
 * so no port, and says so.
 */
export function WorkbenchTableCard({
  table,
  issue,
  children,
}: {
  table: WorkbenchTable
  issue: string | null
  children?: ReactNode
}) {
  return (
    <div
      data-testid={`workbench-table-${table.port}`}
      className="rounded-md border px-2 py-1.5 text-xs"
      style={{ borderColor: issue ? "var(--warning)" : "var(--border)", background: "var(--bg-elevated)" }}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-mono font-semibold truncate">{table.port}</span>
        <span className="shrink-0 text-[11px]" style={{ color: "var(--text-muted)" }}>
          {table.rows === "one" ? "one per quote" : "many per quote"}
        </span>
      </div>
      {issue && (
        <p role="alert" className="mt-0.5 text-[11px]" style={{ color: "var(--warning)" }}>
          {issue}
        </p>
      )}
      {table.columns.length === 0 ? (
        <p className="mt-0.5 text-[11px]" style={{ color: "var(--text-muted)" }}>
          No columns yet, so no port.
        </p>
      ) : children ?? (
        <ul className="mt-1 space-y-0.5">
          {table.columns.map((column) => (
            <li key={column.name} className="flex items-baseline justify-between gap-2">
              <span className="font-mono truncate">{column.name}</span>
              <span className="shrink-0 font-mono text-[11px]" style={{ color: "var(--text-muted)" }}>
                {column.type}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
