/**
 * The charge panel of an MTA or a cancellation (specs/workbench), in the underwriter app and in
 * Preview alike, above the sheets and part of none: when the change takes effect, an MTA's rates
 * with what each charges in all, a line for each amount, the total, why anything is typed over,
 * what an MTA changed, and what the underwriter is told of it. Its boxes are the cells of
 * quote_details and `transaction_details`, which a sheet may hold too, and take typing when the
 * sheets do; what is worked out is dimmed while it is for other values, as a price is.
 */
import { useState, type ReactNode } from "react"
import type { EntryCharge, FormSpec, SchemaColumn, SchemaTable } from "../api/types"
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../stores/useWorkbenchPreviewStore"
import useWorkbenchViewStore from "../stores/useWorkbenchViewStore"
import { changedText } from "../utils/changeWords"
import { chargeRows, turned, turnedText, type ChargeRow } from "../utils/chargeRows"
import type { PolicyChange } from "../utils/policyChange"
import { ENTRY_DETAILS, RATES_BASES, transactionType, type RatesBasis } from "../utils/quoteIdentity"
import { cellKey } from "../utils/sheetValues"
import { columnKey } from "../utils/sheetVisibility"
import { isAmounts, madeFor, OVERRIDE_REASON, PREMIUM, REFUND_FEES, TOTAL_CHARGED } from "../utils/transactionAmounts"
import type { SampleValue } from "../utils/workbenchForm"
import { Cell, FieldLabel } from "./sheet/Cell"
import { fieldLabel, shown, type Fillable } from "./sheet/fieldCells"
import { useQuoteValues, useSampleValues, type SheetValues } from "./useSheetValues"

const MUTED = { color: "var(--text-muted)" }
const WARNING = { color: "var(--warning)" }
const BOX = { border: "1px solid var(--border)" }
const HEAD = "h-6 px-2 text-right text-[11px] font-medium"
const AMOUNT = "h-7 px-2 text-right tabular-nums"

export default function ChargePanel() {
  const form = useWorkbenchFormStore((s) => s.form)
  const previewing = useWorkbenchViewStore((s) => s.mode === "preview")
  const underwriterApp = useWorkbenchViewStore((s) => s.underwriterApp)
  const quote = useWorkbenchPreviewStore((s) => s.quote)
  const opened = useWorkbenchPreviewStore((s) => s.opened)
  if (form === null || !previewing) return null
  const change = transactionType(underwriterApp ? quote : form.sample)
  if (change === "new") return null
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
  const column = table.inputs.find((candidate) => candidate.name === name) as SchemaColumn
  return { table, column: required ? { ...column, required } : column }
}

function Panel({ form, change, values }: PanelProps & { values: SheetValues }) {
  const [added, setAdded] = useState<ReadonlySet<string>>(new Set())
  const amounts = form.schema.tables.find(isAmounts) as SchemaTable
  const { price, basis, rows, readOnly, locked } = values
  const charge = price?.charge ?? null
  const stale = price !== null && price.basis !== basis
  const typed = rows[amounts.name]?.[0] ?? {}
  const { counted, outside, more } = chargeRows(amounts, change, charge, typed, added)
  const off = (table: string, column: string) => readOnly || locked.has(columnKey(table, column))
  const isTypedOver = [...counted, ...outside].some(({ field }) => (typed[madeFor(field.name)[0]] ?? "") !== "")
  // One more can be given back or charged while what is typed over takes typing.
  const adds = more.filter((field) => !off(amounts.name, madeFor(field.name)[0]))
  const refunds = change === "cancellation"
  /** A box of the panel, holding what its cell does, or a refund for the charge it stores. */
  const box = (found: Fillable, { label = fieldLabel(found), refund = false }: { label?: string; refund?: boolean } = {}) => {
    const value = rows[found.table.name]?.[0]?.[found.column.name]
    const turn = (given: SampleValue): SampleValue => (refund && typeof given === "string" ? turnedText(given) : given)
    return (
      <Cell
        found={found}
        value={value === undefined ? undefined : turn(value)}
        onChange={(given) => values.setCell(found.table.name, 0, found.column.name, turn(given))}
        label={label}
        height="h-6"
        box={found.column.type === "bool" ? null : BOX}
        font={null}
        problem={values.problems[cellKey(found.table.name, 0, found.column.name)] ?? null}
        disabled={off(found.table.name, found.column.name)}
      />
    )
  }
  const lineProps = { table: amounts, refunds, stale, box }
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
            {tick(fieldOf(amounts, ENTRY_DETAILS.cancelled_from_inception))}
            <div className="flex flex-wrap gap-x-3 gap-y-2">
              {field(fieldOf(amounts, ENTRY_DETAILS.effective_date, true), "w-36")}
              {field(fieldOf(amounts, ENTRY_DETAILS.cancellation_reason, true), "w-56")}
            </div>
            {tick(fieldOf(amounts, REFUND_FEES))}
          </>
        ) : (
          <div className="flex flex-wrap gap-x-6 gap-y-2">
            {field(fieldOf(amounts, ENTRY_DETAILS.effective_date, true), "w-36")}
            <Rates
              label={fieldLabel(fieldOf(amounts, ENTRY_DETAILS.rates_basis))}
              chosen={typed[ENTRY_DETAILS.rates_basis]}
              onChoose={(rates) => values.setCell(amounts.name, 0, ENTRY_DETAILS.rates_basis, rates)}
              disabled={off(amounts.name, ENTRY_DETAILS.rates_basis)}
              charge={charge}
              total={fieldOf(amounts, TOTAL_CHARGED)}
              stale={stale}
            />
          </div>
        )}
        {isTypedOver && field(fieldOf(amounts, OVERRIDE_REASON, true), "w-full")}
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
        <table className="w-full max-w-[680px] border-collapse" aria-label={refunds ? "Refund" : "Charge"}>
          <thead style={MUTED}>
            <tr>
              <th aria-label="Amount" />
              {(refunds ? ["Charged so far", "Refund"] : ["Full term before", "Full term after", "Charged"]).map((head) => (
                <th key={head} className={HEAD}>
                  {head}
                </th>
              ))}
              <th className={`${HEAD} w-36`}>Override</th>
            </tr>
          </thead>
          <tbody>
            {counted.map((row) => (
              <Line key={rowKey(row)} row={row} {...lineProps} />
            ))}
            <Total charge={charge} table={amounts} refunds={refunds} stale={stale} />
            {outside.map((row) => (
              <Line key={rowKey(row)} row={row} {...lineProps} />
            ))}
          </tbody>
        </table>
        {adds.length > 0 && (
          <select
            aria-label="Add a fee or refund"
            value=""
            onChange={(event) => setAdded(new Set([...added, event.target.value]))}
            className="focus-ring h-6 rounded-md px-1.5"
            style={{ background: "var(--bg-input)", color: "var(--text-secondary)", ...BOX }}
          >
            <option value="">Add a fee or refund</option>
            {adds.map((column) => (
              <option key={column.name} value={column.name}>
                {fieldLabel({ table: amounts, column })}
              </option>
            ))}
          </select>
        )}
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

/** A line's name among the others: its field's, and which of the field's two it is. */
const rowKey = ({ field, refund }: ChargeRow): string => (refund ? `${field.name}-refunded` : field.name)

/** A field's line: what it was, what it is, what it comes to, and its box; and why it could not be worked out while nothing is typed over it. */
function Line({ row, table, refunds, stale, box }: { row: ChargeRow; table: SchemaTable; refunds: boolean; stale: boolean; box: (found: Fillable, options?: { label?: string; refund?: boolean }) => ReactNode }) {
  const { field, line, own, over } = row
  const found = { table, column: field }
  // What a cancellation gives back of the premium is no full-term one.
  const label = refunds && field.name === PREMIUM ? "Return premium" : fieldLabel(found)
  const term = field.charge?.charged === "term"
  // A cancellation's own fee has a line apart from what it gives back.
  const comes = line === null ? null : own ? (line.after ?? 0) : (line.override ?? line.worked_out)
  const dim = { opacity: stale ? 0.5 : 1 }
  return (
    <tr data-testid={`charge-${rowKey(row)}`} style={{ borderTop: "1px solid var(--border)" }}>
      <th scope="row" className="py-1 pr-2 text-left font-normal">
        {row.refund ? `${label} refunded` : label}
        {!own && line !== null && line.why !== null && line.override === null && (
          <span className="block text-[11px]" style={{ ...WARNING, ...dim }}>
            Could not be worked out: {line.why}
          </span>
        )}
      </th>
      {(refunds ? [own ? undefined : (line?.before ?? null)] : term ? [line?.before ?? null, line?.after ?? null] : [undefined, undefined]).map((amount, at) => (
        <td key={at} className={AMOUNT} style={{ color: "var(--text-secondary)", ...dim }}>
          {amount === undefined ? "" : shown(amount, found)}
        </td>
      ))}
      <td className={AMOUNT} style={dim} data-testid={`charged-${rowKey(row)}`}>
        {shown(refunds ? turned(comes) : comes, found)}
      </td>
      <td className="py-0.5 pl-2">
        {own && box(fieldOf(table, field.name))}
        {over && box(fieldOf(table, madeFor(field.name)[0]), { label: `${label} override`, refund: refunds })}
      </td>
    </tr>
  )
}

/** What the change charges in all, or a cancellation gives back. */
function Total({ charge, table, refunds, stale }: { charge: EntryCharge | null; table: SchemaTable; refunds: boolean; stale: boolean }) {
  const total = charge?.total ?? null
  const pays = !refunds || (total !== null && total > 0)
  return (
    <tr className="font-semibold" style={{ borderTop: "1px solid var(--border-bright)" }}>
      <th scope="row" className="py-1 pr-2 text-left font-semibold">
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
