/** A schema column's details: its label, help, rules, format, allowed values and default (specs/workbench). */
import { Fragment, useId } from "react"
import type { SchemaColumn, SchemaTable } from "../../api/types"
import { COMPACT_FIELD_CLASS, CommittedTextField, ConfigCheckbox, INPUT_STYLE, NumberField } from "../../components/form"
import { takesRule, typedOn } from "../../utils/entryTyping"
import { type CoverEnds, ENTRY_DETAILS, isOutputColumn, QUOTE_DETAILS, QUOTE_DETAILS_NAME, tableColumns, TRANSACTION_NAME } from "../../utils/quoteIdentity"
import { PIVOT_DECIMAL_PLACES_MAX, PIVOT_NUMBER_FORMATS } from "../../panels/explore/pivotConfig"
import { NUMBER_FORMAT_LABELS } from "../../panels/explore/pivotNumberFormat"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import { DAYS_MAX } from "../../utils/sheetVisibility"
import { FULL_TERM_PREMIUM, isMoney } from "../../utils/transactionDetails"
import { columnDefaults, setAmendDays, setCoverEnds } from "../../utils/workbenchForm"
import { isNumeric } from "../columnTypes"
import { AllowedField } from "./AllowedField"
import { DefaultField } from "./DefaultField"
import { IndexKindSelect } from "./IndexControl"

const DECIMAL_PLACES = Array.from({ length: PIVOT_DECIMAL_PLACES_MAX + 1 }, (_, places) => places)

/**
 * A column's label, group and help; whether it needs a value before a quote is marked final,
 * in an input or an output table, or, a True/false output, whether it is a validation, with
 * the message an underwriter reads while it fails; in an input table, what a new quote starts with in it (in a
 * one-row table), what an empty cell shows and the other rules its value must meet; for a
 * number, how the sheets show it. The index's kind is chosen here too. Always filled, it takes no Required, range or
 * default: a typed one among the inputs takes what an empty cell shows, an index of values
 * the allowed values that give its rows, and an Integer one other than numbered its format.
 * A column of Haute's shows the rules it takes alone (`takesRule`), and the format of every amount
 * of `transaction_details` is chosen on the premium. Two settings of the whole form are chosen on
 * the column each is of: when cover ends on the policy's `expiry_date`, and, on
 * `transaction_type`, for how long a bound quote can be amended.
 * The boxes hold no hint text: the docs say what each is.
 */
export function ColumnDetails({
  table,
  column,
  managed,
  readOnly,
  set,
}: {
  table: SchemaTable
  column: SchemaColumn
  managed: boolean
  /** In Preview: every field shows its value and none takes a change. */
  readOnly: boolean
  set: (patch: Partial<SchemaColumn>) => void
}) {
  // The index takes no rules, nor does a column the app sets.
  const input = !isOutputColumn(table, column) && column.index === null && !managed
  // A True/false output may be a validation, which the pipeline fills and marking a quote
  // final needs true: it takes Validation in Required's place.
  const validatable = isOutputColumn(table, column) && column.type === "bool" && column.index === null && !managed
  // Required, which marking a quote final checks, an output takes too.
  const requirable = column.index === null && takesRule(table, column, "required") && !(validatable && column.validation)
  const takesText = column.type !== "bool" && column.type !== "date"
  // What an empty cell shows: an input's an underwriter types, a typed index's among them.
  const placeholder = takesText && ((input && typedOn(table, column.name)?.length !== 0) || (column.index === "typed" && !isOutputColumn(table, column)))
  // Allowed values: an input's, and an index of values', which give its rows.
  const allowed = takesText && ((input && takesRule(table, column, "options")) || column.index === "values")
  // The groups the table's columns are in, offered as one is typed.
  const groupsId = useId()
  const groups = [...new Set(tableColumns(table).map((other) => other.group).filter((group) => group !== ""))]
  // General with automatic decimal places shows a number as it is, separators and all.
  const grouped = column.number_format !== "general" || column.decimal_places !== null
  // Every amount shows its numbers as the premium does, always to some decimal places.
  const premium = isMoney(table, column.name) && column.name === FULL_TERM_PREMIUM
  const formatted = isNumeric(column.type) && column.index !== "numbered" && (premium || !isMoney(table, column.name))
  return (
    <fieldset
      disabled={readOnly}
      className="mr-12 ml-7 grid max-w-[32rem] min-w-0 grid-cols-[4.75rem_minmax(0,1fr)] items-center gap-x-2 gap-y-1 rounded-md px-2 py-1.5 text-[11px]"
      style={{ border: "1px solid var(--border)", background: "var(--bg-base)" }}
    >
      {column.index !== null && (
        <>
          <span style={{ color: "var(--text-muted)" }}>Index values</span>
          <IndexKindSelect tableId={table.name} column={column} />
        </>
      )}
      <span style={{ color: "var(--text-muted)" }}>Label</span>
      <CommittedTextField
        aria-label={`Label of ${column.name}`}
        value={column.label}
        onCommit={(label) => set({ label })}
        className={`${COMPACT_FIELD_CLASS} w-full`}
        style={INPUT_STYLE}
      />
      <span style={{ color: "var(--text-muted)" }}>Group</span>
      <CommittedTextField
        aria-label={`Group of ${column.name}`}
        value={column.group}
        list={groupsId}
        onCommit={(group) => set({ group: group.trim() })}
        className={`${COMPACT_FIELD_CLASS} w-full`}
        style={INPUT_STYLE}
      />
      <datalist id={groupsId}>
        {groups.map((group) => (
          <option key={group} value={group} />
        ))}
      </datalist>
      <span style={{ color: "var(--text-muted)" }}>Help</span>
      <CommittedTextField
        aria-label={`Help of ${column.name}`}
        value={column.help}
        onCommit={(help) => set({ help })}
        className={`${COMPACT_FIELD_CLASS} w-full`}
        style={INPUT_STYLE}
      />
      {formatted && (
        <>
          <span style={{ color: "var(--text-muted)" }}>Format</span>
          <div className="flex items-center gap-1.5">
            <select
              aria-label={`Format of ${column.name}`}
              value={column.number_format}
              onChange={(e) => set({ number_format: e.target.value as SchemaColumn["number_format"] })}
              className={COMPACT_FIELD_CLASS}
              style={INPUT_STYLE}
            >
              {PIVOT_NUMBER_FORMATS.map((format) => (
                <option key={format} value={format}>
                  {NUMBER_FORMAT_LABELS[format]}
                </option>
              ))}
            </select>
            <select
              aria-label={`Decimal places of ${column.name}`}
              value={column.decimal_places ?? "automatic"}
              onChange={(e) => set({ decimal_places: e.target.value === "automatic" ? null : Number(e.target.value) })}
              title="Decimal places"
              className={COMPACT_FIELD_CLASS}
              style={INPUT_STYLE}
            >
              {!premium && <option value="automatic">Auto decimals</option>}
              {DECIMAL_PLACES.map((places) => (
                <option key={places} value={places}>
                  {places} {places === 1 ? "decimal" : "decimals"}
                </option>
              ))}
            </select>
            <ConfigCheckbox
              label="Separators (1,000)"
              checked={grouped && column.use_grouping}
              // Ticked under General, as an Explore pivot does, it becomes a Number.
              onChange={(useGrouping) => set(useGrouping && !grouped ? { number_format: "number", use_grouping: true } : { use_grouping: useGrouping })}
            />
          </div>
        </>
      )}
      {table.name === QUOTE_DETAILS_NAME && column.name === QUOTE_DETAILS.expiry_date && (
        <>
          <span style={{ color: "var(--text-muted)" }}>Cover ends</span>
          <CoverEndsSelect />
        </>
      )}
      {table.name === TRANSACTION_NAME && column.name === ENTRY_DETAILS.transaction_type && (
        <>
          <span style={{ color: "var(--text-muted)" }}>Amend for</span>
          <AmendDaysField />
        </>
      )}
      {input &&
        table.rows === "one" &&
        takesRule(table, column, "default_value") &&
        columnDefaults(table, column).map(([setting, name]) => (
          <Fragment key={setting}>
            <span style={{ color: "var(--text-muted)" }}>{name}</span>
            <DefaultField column={column} setting={setting} name={name} set={set} />
          </Fragment>
        ))}
      {placeholder && (
        <>
          <span style={{ color: "var(--text-muted)" }}>Placeholder</span>
          <CommittedTextField
            aria-label={`Placeholder of ${column.name}`}
            value={column.placeholder}
            onCommit={(placeholder) => set({ placeholder })}
            className={`${COMPACT_FIELD_CLASS} w-full`}
            style={INPUT_STYLE}
          />
        </>
      )}
      {requirable && (
        <>
          <span style={{ color: "var(--text-muted)" }}>Required</span>
          <ConfigCheckbox label={`${column.name} is required`} labelHidden checked={column.required} onChange={(required) => set({ required })} />
        </>
      )}
      {validatable && (
        <>
          <span style={{ color: "var(--text-muted)" }}>Validation</span>
          <ConfigCheckbox
            label={`${column.name} is a validation`}
            labelHidden
            checked={column.validation}
            // A validation is required already; one no longer a validation holds no message.
            onChange={(validation) => set(validation ? { validation, required: false } : { validation, validation_message: "" })}
          />
        </>
      )}
      {validatable && column.validation && (
        <>
          <span style={{ color: "var(--text-muted)" }}>Message</span>
          <CommittedTextField
            aria-label={`Validation message of ${column.name}`}
            value={column.validation_message}
            onCommit={(message) => set({ validation_message: message })}
            className={`${COMPACT_FIELD_CLASS} w-full`}
            style={INPUT_STYLE}
          />
        </>
      )}
      {input && isNumeric(column.type) && takesRule(table, column, "min") && (
        <>
          <span style={{ color: "var(--text-muted)" }}>Range</span>
          <div className="flex items-center gap-1.5">
            <NumberField
              data-testid={`schema-column-${column.name}-min`}
              value={column.min}
              onCommit={(next) => set({ min: next })}
              containerClassName="w-24"
              className={`${COMPACT_FIELD_CLASS} w-full`}
              style={INPUT_STYLE}
              problemTestId={`schema-column-${column.name}-min-error`}
              problemClassName="mt-0.5 block text-[10px] leading-snug"
            />
            <span style={{ color: "var(--text-muted)" }}>to</span>
            <NumberField
              data-testid={`schema-column-${column.name}-max`}
              value={column.max}
              onCommit={(next) => set({ max: next })}
              containerClassName="w-24"
              className={`${COMPACT_FIELD_CLASS} w-full`}
              style={INPUT_STYLE}
              problemTestId={`schema-column-${column.name}-max-error`}
              problemClassName="mt-0.5 block text-[10px] leading-snug"
            />
          </div>
        </>
      )}
      {allowed && (
        <>
          <span style={{ color: "var(--text-muted)" }}>Allowed</span>
          <AllowedField tableId={table.name} column={column} set={set} />
        </>
      )}
    </fieldset>
  )
}

/** When cover ends on a policy's expiry date (`setCoverEnds`), each choice one edit; the containing fieldset turns it off in Preview. */
function CoverEndsSelect() {
  const coverEnds = useWorkbenchFormStore((s) => s.form?.cover_ends)
  const change = useWorkbenchFormStore((s) => s.change)
  return (
    <select
      aria-label="When cover ends on expiry_date"
      value={coverEnds}
      onChange={(e) => {
        const chosen = e.target.value as CoverEnds
        change((f) => setCoverEnds(f, chosen))
      }}
      className={`${COMPACT_FIELD_CLASS} w-full`}
      style={INPUT_STYLE}
    >
      <option value="end_of_day">End of the day</option>
      <option value="start_of_day">Start of the day</option>
    </select>
  )
}

/** For how many days after it is bound a quote can be amended (`setAmendDays`), 0 for none; the containing fieldset turns it off in Preview. */
function AmendDaysField() {
  const days = useWorkbenchFormStore((s) => s.form?.amend_days)
  const change = useWorkbenchFormStore((s) => s.change)
  return (
    <div className="flex items-start gap-1.5">
      <NumberField
        aria-label="Days a bound quote can be amended for"
        integer
        required
        min={0}
        max={DAYS_MAX}
        unit="days"
        value={days}
        onCommit={(next) => {
          if (next !== null) change((f) => setAmendDays(f, next))
        }}
        containerClassName="w-24"
        className={`${COMPACT_FIELD_CLASS} w-full`}
        style={INPUT_STYLE}
        problemClassName="mt-0.5 block text-[10px] leading-snug"
      />
      <span className="py-1" style={{ color: "var(--text-muted)" }}>
        days after binding
      </span>
    </div>
  )
}
