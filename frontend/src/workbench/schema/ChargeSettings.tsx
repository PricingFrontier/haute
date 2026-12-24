/** How a field of `transaction_details` is charged, among its details: over the term or once, on what, and whether the total counts it, with the columns Haute makes for it (specs/workbench). */
import type { SchemaColumn } from "../../api/types"
import { COMPACT_FIELD_CLASS, ConfigCheckbox, INPUT_STYLE } from "../../components/form"
import type { Block } from "../../utils/quoteIdentity"
import { type Charge, madeFor, onceOn } from "../../utils/transactionAmounts"
import { chargedOn } from "./schemaText"

export function ChargeSettings({ column, charge, block, fixed, set }: {
  column: SchemaColumn
  charge: Charge
  block: Block
  /** One of Haute's own fields, whose settings show and take no change. */
  fixed: boolean
  set: (patch: Partial<SchemaColumn>) => void
}) {
  const change = (patch: Partial<Charge>) => set({ charge: { ...charge, ...patch } })
  const choices = onceOn(block)
  return (
    <>
      <span style={{ color: "var(--text-muted)" }}>Charged</span>
      <div className="flex items-center gap-1.5">
        <select
          aria-label={`How ${column.name} is charged`}
          disabled={fixed}
          value={charge.charged}
          onChange={(e) => change(e.target.value === "term" ? { charged: "term", on: [] } : { charged: "once", on: [...choices[0]] })}
          className={COMPACT_FIELD_CLASS}
          style={INPUT_STYLE}
        >
          {/* An amount typed is charged once; only one the pipeline prices is changed for the days left. */}
          {block === "outputs" && <option value="term">Over the term</option>}
          <option value="once">Once</option>
        </select>
        {charge.charged === "once" && (
          <select
            aria-label={`What ${column.name} is charged on`}
            disabled={fixed}
            value={charge.on.join()}
            onChange={(e) => change({ on: [...(choices.find((on) => on.join() === e.target.value) ?? charge.on)] })}
            className={COMPACT_FIELD_CLASS}
            style={INPUT_STYLE}
          >
            {(fixed ? [charge.on] : choices).map((on) => (
              <option key={on.join()} value={on.join()}>
                {chargedOn(on)}
              </option>
            ))}
          </select>
        )}
      </div>
      <span style={{ color: "var(--text-muted)" }}>In the total</span>
      <ConfigCheckbox label={`${column.name} counts in the total`} labelHidden disabled={fixed} checked={charge.in_total} onChange={(in_total) => change({ in_total })} />
      <span style={{ color: "var(--text-muted)" }}>Columns</span>
      <span className="font-mono break-all">{madeFor(column.name).join(", ")}</span>
    </>
  )
}
