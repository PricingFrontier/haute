/**
 * The charge panel of an MTA or a cancellation (specs/workbench), in the underwriter app and in
 * Preview alike, above the sheets and part of none: when the change takes effect, an MTA's rates
 * with what each charges in all, its lines (`chargeRows`) and their total, why the premium is
 * typed over, what an MTA changed, and what the underwriter is told of it. Its boxes are the
 * cells of `transaction_details`, which a sheet may hold too, and take typing when the sheets do;
 * what is worked out is dimmed while it is for other values, as a price is.
 */
import type { ReactNode } from "react"
import type { EntryCharge, FormSpec, SchemaColumn, SchemaTable } from "../api/types"
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../stores/useWorkbenchPreviewStore"
import useWorkbenchViewStore from "../stores/useWorkbenchViewStore"
import { changedText } from "../utils/changeWords"
import { chargeRows, turned, turnedText, type ChargeRow, type DatedEntry } from "../utils/chargeRows"
import { dayText } from "../utils/isoDate"
import type { PolicyChange } from "../utils/policyChange"
import { ENTRY_DETAILS, RATES_BASES, tableColumns, transactionType, type RatesBasis } from "../utils/quoteIdentity"
import { cellKey } from "../utils/sheetValues"
import { columnKey } from "../utils/sheetVisibility"
import { FEE, FULL_TERM_PREMIUM, isTransaction, OVERRIDE_REASON, PREMIUM_OVERRIDE, REFUND_FEES, TOTAL_CHARGED } from "../utils/transactionDetails"
import type { SampleValue } from "../utils/workbenchForm"
import { Cell, FieldLabel } from "./sheet/Cell"
import { fieldLabel, shown, type Fillable } from "./sheet/fieldCells"
import { useQuoteValues, useSampleValues, type SheetValues } from "./useSheetValues"

const MUTED = { color: "var(--text-muted)" }
const WARNING = { color: "var(--warning)" }
const BOX = { border: "1px solid var(--border)" }
const HEAD = "h-6 px-2 text-right text-[11px] font-medium"
const AMOUNT = "h-7 px-2 text-right tabular-nums"
/** A rule above a line, on its cells: a row held in view does not keep its own. */
const RULED = "[&>*]:border-t [&>*]:border-[var(--border)]"
/** What stays in view while the entries of a long term scroll by: the heads, and the totals with their boxes. */
const HELD = "sticky z-10 bg-[var(--bg-panel)]"

export default function ChargePanel() {
  const form = useWorkbenchFormStore((s) => s.form)
  const previewing = useWorkbenchViewStore((s) => s.mode === "preview")
  const underwriterApp = useWorkbenchViewStore((s) => s.underwriterApp)
  const quote = useWorkbenchPreviewStore((s) => s.quote)
  const opened = useWorkbenchPreviewStore((s) => s.opened)
  if (form === null || !previewing) return null
  const change = transactionType(underwriterApp ? quote : form.sample)
  if (change === "quote") return null
  return underwriterApp ? <QuotePanel key={`${change} ${opened}`} form={form} change={change} /> : <SamplePanel key={change} form={form} change={change} />
}

interface PanelProps {
  form: FormSpec
  change: PolicyChange
}

const QuotePanel = (props: PanelProps) => <Panel {...props} values={useQuoteValues()} />
const SamplePanel = (props: PanelProps) => <Panel {...props} values={useSampleValues()} />

/** The column `name` of `table`, asked for as a field `required` is. */
function fieldOf(table: SchemaTable, name: string, required = false): Fillable {
  const column = tableColumns(table).find((candidate) => candidate.name === name) as SchemaColumn
  return { table, column: required ? { ...column, required } : column }
}

function Panel({ form, change, values }: PanelProps & { values: SheetValues }) {
  const table = form.schema.tables.find(isTransaction) as SchemaTable
  const { price, basis, rows, readOnly, locked } = values
  const charge = price?.charge ?? null
  const stale = price !== null && price.basis !== basis
  const typed = rows[table.name]?.[0] ?? {}
  const refunds = change === "cancellation"
  const isOff = (name: string) => readOnly || locked.has(columnKey(table.name, name))
  /** A box of the panel, holding what its cell does, or a refund for the charge it stores. */
  const box = (found: Fillable, { refund = false }: { refund?: boolean } = {}) => {
    const value = typed[found.column.name]
    const turn = (given: SampleValue): SampleValue => (refund && typeof given === "string" ? turnedText(given) : given)
    return (
      <Cell
        found={found}
        value={value === undefined ? undefined : turn(value)}
        onChange={(given) => values.setCell(table.name, 0, found.column.name, turn(given))}
        label={fieldLabel(found)}
        height="h-6"
        box={found.column.type === "bool" ? null : BOX}
        font={null}
        problem={values.problems[cellKey(table.name, 0, found.column.name)] ?? null}
        disabled={isOff(found.column.name)}
      />
    )
  }
  const boxOf = (of: ChargeRow["of"]): ReactNode =>
    of === "premium" ? box(fieldOf(table, PREMIUM_OVERRIDE), { refund: refunds }) : of === "fee" ? box(fieldOf(table, FEE)) : null
  const lines = chargeRows(change, charge)
  const line = (row: ChargeRow) => (
    <Line key={rowId(row)} row={row} table={table} refunds={refunds} stale={stale}>
      {boxOf(row.of)}
    </Line>
  )
  const field = (found: Fillable, width: string) => (
    <Labelled label={<FieldLabel found={found} />} width={width}>
      {box(found)}
    </Labelled>
  )
  const tick = (found: Fillable) => (
    <label className="flex h-6 items-center gap-1.5">
      {box(found)}
      {fieldLabel(found)}
    </label>
  )

  return (
    <section
      aria-label={refunds ? "What the cancellation refunds" : "What the MTA charges"}
      data-testid="charge-panel"
      className="mx-4 mt-2 flex max-h-[45vh] shrink-0 flex-wrap items-start gap-x-8 gap-y-2 overflow-y-auto rounded-md px-3 py-2 text-xs"
      style={{ background: "var(--bg-panel)", border: "1px solid var(--border)", color: "var(--text-primary)" }}
    >
      <div className="flex min-w-[260px] flex-1 flex-col gap-2">
        {refunds ? (
          <>
            {tick(fieldOf(table, ENTRY_DETAILS.cancelled_from_inception))}
            <div className="flex flex-wrap gap-x-3 gap-y-2">
              {field(fieldOf(table, ENTRY_DETAILS.effective_date, true), "w-36")}
              {field(fieldOf(table, ENTRY_DETAILS.cancellation_reason, true), "w-56")}
            </div>
            {tick(fieldOf(table, REFUND_FEES))}
          </>
        ) : (
          <div className="flex flex-wrap gap-x-6 gap-y-2">
            {field(fieldOf(table, ENTRY_DETAILS.effective_date, true), "w-36")}
            <Rates
              label={fieldLabel(fieldOf(table, ENTRY_DETAILS.rates_basis))}
              chosen={typed[ENTRY_DETAILS.rates_basis]}
              onChoose={(rates) => values.setCell(table.name, 0, ENTRY_DETAILS.rates_basis, rates)}
              disabled={isOff(ENTRY_DETAILS.rates_basis)}
              charge={charge}
              total={fieldOf(table, TOTAL_CHARGED)}
              stale={stale}
            />
          </div>
        )}
        {(typed[PREMIUM_OVERRIDE] ?? "") !== "" && field(fieldOf(table, OVERRIDE_REASON, true), "w-full")}
        {charge !== null && (
          <div className="flex flex-col gap-1.5" style={{ opacity: stale ? 0.5 : 1 }}>
            {!refunds && charge.changed.length > 0 && (
              <details data-testid="what-changed">
                <summary className="cursor-pointer">
                  What changed <span className="tabular-nums" style={MUTED}>{charge.changed.length}</span>
                </summary>
                <ul className="flex flex-col pl-3" style={{ color: "var(--text-secondary)" }}>
                  {charge.changed.map((each, at) => (
                    <li key={at}>{changedText(form, each)}</li>
                  ))}
                </ul>
              </details>
            )}
            {charge.notices.map((notice) => (
              <p key={notice} style={WARNING}>
                {notice}
              </p>
            ))}
          </div>
        )}
      </div>
      <div className="flex min-w-[380px] flex-[2] flex-col items-start gap-1">
        <table className="w-full max-w-[680px] border-separate border-spacing-0" aria-label={refunds ? "Refund" : "Charge"}>
          <thead className={`${HELD} -top-2`} style={MUTED}>
            <tr className="[&>*]:border-b [&>*]:border-[var(--border)]">
              {refunds ? <th aria-label="Amount" /> : <th className="px-2 text-left text-[11px] font-medium">In date order</th>}
              {(refunds ? ["Charged so far", "Refund"] : ["Full term before", "Full term after", "Charge"]).map((head) => (
                <th key={head} className={HEAD}>
                  {head}
                </th>
              ))}
              <th className={`${HEAD} w-36`}>Override</th>
            </tr>
          </thead>
          <tbody>{lines.filter(isEntry).map(line)}</tbody>
          <tbody className={`${HELD} -bottom-2`}>
            {lines.filter((row) => !isEntry(row)).map(line)}
            <Total charge={charge} table={table} refunds={refunds} stale={stale} />
          </tbody>
        </table>
      </div>
    </section>
  )
}

function Labelled({ label, width, children }: { label: ReactNode; width: string; children: ReactNode }) {
  return (
    <div className={`flex flex-col gap-0.5 ${width}`}>
      <span className="text-[11px]" style={MUTED}>
        {label}
      </span>
      {children}
    </div>
  )
}

/** Which day's rates an MTA is at, each with what it charges in all, or why that is not known. */
function Rates({
  label,
  chosen,
  onChoose,
  disabled,
  charge,
  total,
  stale,
}: {
  label: string
  chosen: SampleValue | undefined
  onChoose: (rates: RatesBasis) => void
  disabled: boolean
  charge: EntryCharge | null
  total: Fillable
  stale: boolean
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex min-w-[210px] flex-col">
      <span className="text-[11px]" style={MUTED}>
        {label}
      </span>
      {RATES_BASES.map((rates) => {
        const own = charge?.rates_basis === rates
        const other = charge?.other?.rates_basis === rates ? charge.other : null
        const amount = own ? charge.total : (other?.total ?? null)
        return (
          <label key={rates} className="flex min-h-6 items-center gap-1.5">
            <input type="radio" name="rates-basis" checked={chosen === rates} onChange={() => onChoose(rates)} disabled={disabled} style={{ accentColor: "var(--accent)" }} />
            {rates}
            {amount !== null && (
              <span className="ml-auto pl-3 tabular-nums" style={{ opacity: stale ? 0.5 : 1 }} data-testid={`rates-total-${rates}`}>
                {shown(amount, total)}
              </span>
            )}
            {other !== null && other.why !== null && (
              <span className="pl-3 text-[11px]" style={WARNING}>
                {other.why}
              </span>
            )}
          </label>
        )
      })}
    </div>
  )
}

/** Whether a line is an entry of an MTA's term. */
const isEntry = ({ of }: ChargeRow): boolean => typeof of !== "string"

/** What tells a line from the panel's others. */
const rowId = ({ of }: ChargeRow): string => (typeof of === "string" ? of : `entry-${of.entry ?? "own"}`)

/** What an entry of an MTA's term is called, by the day it took effect. */
function entryLabel({ entry, from }: DatedEntry): string {
  const name = entry === null ? "This MTA" : entry === "quote" ? "Quote" : `Option ${entry}`
  return from === null ? name : `${name}, from ${dayText(from)}`
}

function lineLabel(of: ChargeRow["of"], fee: string, refunds: boolean): string {
  if (typeof of !== "string") return entryLabel(of)
  const labels = { "to-be-charged": "Total to be charged", "so-far": "Charged so far", premium: refunds ? "Return premium" : "This MTA charges", fee, "fee-refunded": `${fee} refunded` }
  return labels[of]
}

/** A line: what it was, what it is, what it comes to, and its box, its children; and why it could not be worked out while nothing is typed over it. */
function Line({ row, table, refunds, stale, children }: { row: ChargeRow; table: SchemaTable; refunds: boolean; stale: boolean; children: ReactNode }) {
  const entry = typeof row.of === "string" ? null : row.of
  const fee = fieldOf(table, FEE)
  const found = row.of === "fee" || row.of === "fee-refunded" ? fee : fieldOf(table, FULL_TERM_PREMIUM)
  const dim = { opacity: stale ? 0.5 : 1 }
  // The term's entries are one block, and so is what they come to with what it was charged of that.
  // A cancellation's first line follows the heads, which have a rule below them.
  const ruled = entry === null && row.of !== "so-far" && !(refunds && row.of === "premium")
  const weight = !refunds && row.of === "premium" ? "font-semibold" : "font-normal"
  return (
    <tr
      data-testid={`charge-${rowId(row)}`}
      className={ruled ? `${weight} ${RULED}` : weight}
      style={entry?.entry === null ? { background: "var(--accent-soft)" } : undefined}
    >
      <th scope="row" className={`px-2 py-1 text-left ${weight}`} style={entry === null ? undefined : dim}>
        {lineLabel(row.of, fieldLabel(fee), refunds)}
        {row.soFar !== undefined && (
          <span className="pl-2 text-[11px]" style={{ ...MUTED, ...dim }}>
            {shown(row.soFar, found)} charged so far
          </span>
        )}
        {row.why !== null && (
          <span className="block text-[11px] font-normal" style={{ ...WARNING, ...dim }}>
            Could not be worked out: {row.why}
          </span>
        )}
      </th>
      {row.held.map((amount, at) => (
        <td key={at} className={AMOUNT} style={{ ...(entry === null ? { color: "var(--text-secondary)" } : {}), ...dim }}>
          {amount === undefined ? "" : shown(amount, found)}
        </td>
      ))}
      <td className={AMOUNT} style={dim} data-testid={`charged-${rowId(row)}`}>
        {shown(row.comes, found)}
      </td>
      <td className="py-0.5 pl-2">{children}</td>
    </tr>
  )
}

/** What the change charges in all, or a cancellation gives back. */
function Total({ charge, table, refunds, stale }: { charge: EntryCharge | null; table: SchemaTable; refunds: boolean; stale: boolean }) {
  const total = charge?.total ?? null
  const pays = !refunds || (total !== null && total > 0)
  return (
    <tr className="font-semibold [&>*]:border-t [&>*]:border-[var(--border-bright)]">
      <th scope="row" className="px-2 py-1 text-left font-semibold">
        {!refunds ? "Total" : pays ? "Total to pay" : "Total refunded"}
      </th>
      <td colSpan={refunds ? 1 : 2} />
      <td className={AMOUNT} style={{ opacity: stale ? 0.5 : 1 }} data-testid="charge-total">
        {shown(pays ? total : turned(total), fieldOf(table, TOTAL_CHARGED))}
      </td>
      <td />
    </tr>
  )
}
