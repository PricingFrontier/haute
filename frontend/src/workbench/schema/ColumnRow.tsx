/**
 * A schema column's row under Keys, Inputs or Outputs: its type and name, its
 * summary to their right, dragged or moved within its block or into the other, removed and opened
 * for its details or where it is used (specs/workbench).
 */
import { Eye, SlidersHorizontal, X } from "lucide-react"
import { useRef, type KeyboardEvent } from "react"
import type { FormSpec, SchemaColumn, SchemaTable } from "../../api/types"
import { COMPACT_FIELD_CLASS, CommittedTextField, IconSelect, INPUT_STYLE } from "../../components/form"
import type { RowDrag } from "../../hooks/useListReorder"
import { altArrowMove, type RefocusAfterMove } from "../../hooks/useRefocusAfterMove"
import { confirmed } from "../../stores/useQuestionStore"
import useToastStore from "../../stores/useToastStore"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchViewStore, { type SchemaDetails } from "../../stores/useWorkbenchViewStore"
import useStoreCompareStore from "../../stores/useStoreCompareStore"
import { type Block, isManagedDetail, isQuoteKey, referenceName, tableColumns, tableReference } from "../../utils/quoteIdentity"
import { fieldNameProblem, isHauteColumn, isMadeColumn, madeFor } from "../../utils/transactionAmounts"
import {
  buttonUses,
  keptUses,
  changeSchemaColumnType,
  conditionUses,
  fieldUses,
  INDEX_TYPES,
  moveSchemaColumn,
  nameTaken,
  referenceNameProblem,
  renameReference,
  sampleHolds,
  removeSchemaColumn,
  updateSchemaColumn,
} from "../../utils/workbenchForm"
import { COLUMN_TYPES, COLUMN_TYPE_OPTIONS } from "../columnTypes"
import { ColumnDatabaseDetails, ColumnDatabaseStatus } from "../ColumnDatabaseDetails"
import { ColumnDetails } from "./ColumnDetails"
import { ColumnUses } from "./ColumnUses"
import { DragGrip } from "./DragGrip"
import { IconButton } from "./IconButton"
import { COLUMN_NAME_WIDTH, columnSummary, type Fresh, keptBy, LOCKED_FIELD_STYLE, MARKER_STYLE, usedBy } from "./schemaText"

/** The types the index can be given: Integer and Text alone. */
const INDEX_TYPE_OPTIONS = COLUMN_TYPE_OPTIONS.filter((option) => INDEX_TYPES.has(option.value))

/** Key name cells share a light blue border. */
const KEY_BORDER = "1px solid var(--text-accent)"

interface ColumnRowProps {
  form: FormSpec
  table: SchemaTable
  column: SchemaColumn
  /** The block holding it, the table's inputs or its outputs. */
  block: Block
  /** Its place in its block. */
  index: number
  /** The table's columns' name fields, one focused again after Alt+arrows moves it. */
  refocus: RefocusAfterMove<HTMLInputElement>
  fresh: Fresh
  details: SchemaDetails["view"] | null
  onToggleDetails: (view: SchemaDetails["view"]) => void
  onInsertAfter: () => void
  /** In Haute's quote_details table: the column's type is fixed, as is its name but the quote's reference's, and it stays. */
  locked: boolean
  /** In Preview: the column shows as it is, its details too, nothing in it changed. */
  readOnly: boolean
  /** While the schema is searched: the column is not moved, nor does Enter add the next. */
  filtering: boolean
  /** Its part in dragging the table's columns into a new order; none for the quote's identity, the index or in quote_details, which stay. */
  drag: RowDrag | undefined
}

export function ColumnRow({ form, table, column, block, index, refocus, fresh, details, onToggleDetails, onInsertAfter, locked, readOnly, filtering, drag }: ColumnRowProps) {
  const change = useWorkbenchFormStore((s) => s.change)
  const addToast = useToastStore((s) => s.addToast)
  const schemaColumnRenamed = useWorkbenchViewStore((s) => s.schemaColumnRenamed)
  const database = useStoreCompareStore((s) => s.environment)
  const row = useRef<HTMLDivElement>(null)
  const shown = fieldUses(form, table.name, column.name).length
  const tested = conditionUses(form, table.name, column.name).length
  // An Export of cells keeps it, as a problem, so it is counted apart.
  const kept = keptUses(form, table.name, column.name).length
  const used = buttonUses(form, table.name, column.name).length - kept
  const uses = shown + tested + used
  // A column a sheet shows, a condition tests or an Import or an Export uses is removed once the question is answered yes.
  const remove = async () => {
    const taken = uses > 0 ? [`${usedBy(shown, tested, used).replace(/^./, (first) => first.toUpperCase())}; removing it takes it out of ${uses === 1 ? "that" : "them"} too.`] : []
    const text = [...taken, ...(kept > 0 ? [keptBy(kept, "it")] : [])].join(" ")
    if (uses + kept > 0 && !(await confirmed({ title: `Remove column ${column.name}?`, text, confirm: "Remove", danger: true }))) return
    change((f) => removeSchemaColumn(f, table.name, column.name))
  }
  const { label, icon: Icon, color } = COLUMN_TYPES[column.type]
  // A column the underwriter app sets takes no rules.
  const managed = isManagedDetail(table, column)
  // The quote's reference and option are Haute's: they take no label or rule, and stay.
  const identity = isQuoteKey(table, column)
  const keyColumn = identity || column.index !== null
  // An amount of transaction_details, which is a Decimal, and a column of Haute's own there, which stays.
  const amount = column.charge !== null
  // One Haute makes beside the amounts, which takes no label or rule either.
  const made = isMadeColumn(table, column)
  const standard = isHauteColumn(table, column.name) || made
  // Its type stays, and it stays: in quote_details, the quote's identity, a column of Haute's, and in Preview.
  const fixed = locked || readOnly || identity || standard
  // The quote's reference is named once, in quote_details: its name there takes typing while
  // building, and every table's head follows. Every other fixed column's name stays as well.
  const reference = locked && column.name === tableReference(table)
  const nameFixed = fixed && !(reference && !readOnly)
  const summary = columnSummary(table, column)
  // The columns Haute makes for a table's amounts, after them, are rows of a group of their own.
  const length = table[block].filter((other) => !isMadeColumn(table, other)).length
  // The index is an Integer or Text alone.
  const typeOptions = column.index === null ? COLUMN_TYPE_OPTIONS : INDEX_TYPE_OPTIONS
  const set = (patch: Partial<SchemaColumn>) => change((f) => updateSchemaColumn(f, table.name, column.name, patch))

  // A name the reference cannot take is refused saying why, the name left as it was; one it
  // can is every table's head and every use of it at once, in one undo step.
  const nameReference = (name: string) => {
    const problem = referenceNameProblem(form, name)
    if (problem !== null) {
      addToast("error", problem)
      return
    }
    change((f) => renameReference(f, name))
    for (const held of form.schema.tables) {
      if (tableReference(held) === column.name) schemaColumnRenamed(held.name, column.name, name)
    }
  }

  // Enter in the last column's name of its block adds the next column there, and in any other
  // only commits it; Alt+Up and Alt+Down move this one within its block.
  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (fixed || filtering) return
    if (e.key === "Enter") {
      e.preventDefault()
      if (index === length - 1) onInsertAfter()
      return
    }
    const to = altArrowMove(e, "vertical", index, length)
    if (to === null) return
    // Its name field takes the focus again in its new place.
    refocus.moved(column.name)
    change((f) => moveSchemaColumn(f, table.name, column.name, block, to))
  }

  return (
    <div
      ref={row}
      className="flex flex-col gap-1 rounded"
      data-testid={`schema-column-${column.name}`}
      onDragOver={drag?.onOver}
      onDrop={drag?.onDrop}
      data-drop-target={drag?.target ? "true" : undefined}
      style={{ opacity: drag?.dragging ? 0.5 : 1, boxShadow: drag?.target ? "0 -2px 0 0 var(--accent)" : undefined }}
    >
      <div className="group flex items-stretch gap-1 rounded">
        <DragGrip drag={drag} image={row} />
        {fixed || amount ? (
          // Haute's columns keep their types, and an amount its own.
          <span className={`relative flex w-6 shrink-0 items-center justify-center rounded-md ${color}`} style={MARKER_STYLE} title={label}>
            <Icon size={12} aria-hidden="true" />
          </span>
        ) : (
          <IconSelect
            icon={Icon}
            value={column.type}
            options={typeOptions}
            onChange={(type) => change((f) => changeSchemaColumnType(f, table.name, column.name, type))}
            ariaLabel={`Type of ${column.name}`}
            title={`${label} (change the type)`}
            className={`w-6 rounded-md ${color}`}
            style={MARKER_STYLE}
          />
        )}
        <CommittedTextField
          ref={refocus.register(column.name)}
          aria-label="Column name"
          aria-keyshortcuts={fixed || filtering ? undefined : "Alt+ArrowUp Alt+ArrowDown"}
          value={column.name}
          onCommit={(name) => {
            if (name === column.name) return
            if (reference) {
              nameReference(name)
              return
            }
            const taken = amount
              ? fieldNameProblem(table, name, referenceName(form), column.name)
              : nameTaken(tableColumns(table).map((other) => other.name), name, column.name) ? `${table.name} already has a column named ${name}` : null
            const held = [name, ...(amount ? madeFor(name) : [])].find((each) => sampleHolds(form, table.name, each))
            if (taken !== null || held !== undefined) {
              addToast("error", taken ?? `The sample already holds values under ${held} in ${table.name}`)
              return
            }
            set({ name })
            schemaColumnRenamed(table.name, column.name, name)
          }}
          {...fresh}
          readOnly={nameFixed}
          onKeyDown={onKeyDown}
          title={(identity || standard) && nameFixed ? "Haute's column" : undefined}
          className={`${COMPACT_FIELD_CLASS} ${COLUMN_NAME_WIDTH} font-mono`}
          style={{ ...(nameFixed && (identity || locked || standard) ? LOCKED_FIELD_STYLE : INPUT_STYLE), border: keyColumn ? KEY_BORDER : INPUT_STYLE.border }}
        />
        {identity || made ? (
          // The quote's identity, and a column Haute makes, has no label or rules to open.
          <span className="size-5 shrink-0" aria-hidden="true" />
        ) : (
          <IconButton
            icon={SlidersHorizontal}
            onClick={() => onToggleDetails("config")}
            aria-expanded={details === "config"}
            aria-label={`Label and rules of ${column.name}`}
            title="Label, help, rules and format"
            className="self-center"
            style={{ color: details === "config" ? "var(--text-primary)" : "var(--text-muted)" }}
          />
        )}
        <IconButton
          icon={Eye}
          onClick={() => onToggleDetails("uses")}
          aria-expanded={details === "uses"}
          aria-label={`Where ${column.name} is used`}
          title="Where it's used"
          className="self-center"
          style={{ color: details === "uses" ? "var(--text-primary)" : "var(--text-muted)" }}
        />
        {fixed || column.index ? (
          // The index has no remove: the operations give it and take it away.
          <span className="size-5 shrink-0" aria-hidden="true" />
        ) : (
          <IconButton
            icon={X}
            onClick={() => void remove()}
            aria-label={`Remove column ${column.name}`}
            title="Remove column"
            className="icon-danger-btn self-center"
          />
        )}
        {database !== null ? <ColumnDatabaseStatus table={table.name} column={column.name} open={details === "database"} onOpen={() => onToggleDetails("database")} /> : summary && (
          // To the right of the name and its buttons, on one line: cut short, whole in its title, as the pane narrows.
          <p
            className="min-w-0 flex-1 self-center truncate text-[11px]"
            style={{ color: "var(--text-muted)" }}
            title={summary}
            data-testid={`schema-column-${column.name}-summary`}
          >
            {summary}
          </p>
        )}
      </div>
      {details === "database" && <ColumnDatabaseDetails table={table} column={column} readOnly={readOnly} />}
      {details === "config" && !identity && !made && <ColumnDetails table={table} column={column} managed={managed} readOnly={readOnly} set={set} />}
      {details === "uses" && <ColumnUses form={form} table={table} column={column} />}
    </div>
  )
}
