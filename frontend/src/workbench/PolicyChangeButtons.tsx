/**
 * MTA over Cancel policy in the toolbar (specs/workbench): each makes the sample, as it is
 * priced, a change to the policy it holds (`withPolicyChange`), one undo step, once the
 * window it opens is given the date the change takes effect on. While the sample is one, that
 * one's button closes it (`withoutPolicyChange`), one undo step, whether or not it is priced:
 * a change that cannot be, as while Previous version is off, is closed all the same.
 */
import { CalendarX2, FilePenLine } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { ModalFormActions, ModalFormHeader, ModalTextInput } from "../components/ModalForm"
import ModalShell from "../components/ModalShell"
import { ToolbarButton, ToolbarColumn } from "../haute-ui"
import useGraphStore from "../stores/useGraphStore"
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import useWorkbenchPricingStore, { previewBasis, usePricingContext } from "../stores/useWorkbenchPricingStore"
import { changeDates, withoutPolicyChange, withPolicyChange, type ChangeDates } from "../utils/policyChange"
import { transactionType } from "../utils/quoteIdentity"
import { pipelineNodes } from "./priceSample"
import { readsPreviousVersion } from "../utils/workbenchTables"

const CHANGES = [
  { change: "mta", icon: FilePenLine, title: "MTA", close: "Close MTA", makes: "Make the sample a mid-term adjustment of the policy it holds" },
  { change: "cancellation", icon: CalendarX2, title: "Cancel policy", close: "Close cancellation", makes: "Make the sample a cancellation of the policy it holds" },
] as const

export default function PolicyChangeButtons({ disabled }: { disabled: boolean }) {
  const form = useWorkbenchFormStore((s) => s.form)
  const change = useWorkbenchFormStore((s) => s.change)
  const price = useWorkbenchPricingStore((s) => s.price)
  const context = usePricingContext()
  const reads = useGraphStore((s) => pipelineNodes({ nodes: s.focus?.rootNodes ?? s.nodes, submodels: s.submodels }).some((node) => readsPreviousVersion(node.data)))
  // The sample's own price, while it is priced as it stands: what the change is made from.
  const current = !disabled && reads && form !== null && price !== null && price.basis === previewBasis(form, context) ? price : null
  const dates = current === null ? null : changeDates(current)
  const made = form === null ? "new" : transactionType(form.sample)
  const [asking, setAsking] = useState<(typeof CHANGES)[number] | null>(null)
  // The sample moved on under the window: there is nothing priced to change from.
  if (asking !== null && dates === null) setAsking(null)

  return (
    <ToolbarColumn>
      {CHANGES.map((entry) =>
        entry.change === made ? (
          <ToolbarButton key={entry.change} icon={entry.icon} onClick={() => change(withoutPolicyChange)} disabled={disabled} title="Make the sample a new quote again, as it is on the sheets">
            {entry.close}
          </ToolbarButton>
        ) : (
          <ToolbarButton key={entry.change} icon={entry.icon} onClick={() => setAsking(entry)} disabled={dates === null} title={entry.makes}>
            {entry.title}
          </ToolbarButton>
        ),
      )}
      {asking !== null && current !== null && dates !== null && (
        <EffectiveDate
          title={asking.title}
          dates={dates}
          onCancel={() => setAsking(null)}
          onGiven={(effective) => {
            change((spec) => withPolicyChange(spec, current, asking.change, effective))
            setAsking(null)
          }}
        />
      )}
    </ToolbarColumn>
  )
}

/** The window asking when a change takes effect: a date the policy is in force on. */
function EffectiveDate({ title, dates, onGiven, onCancel }: { title: string; dates: ChangeDates; onGiven: (effective: string) => void; onCancel: () => void }) {
  const [effective, setEffective] = useState("")
  // ISO dates of four-digit years, which a date input gives, compare as text.
  const fits = effective !== "" && effective >= dates.min && effective <= dates.max
  const input = useRef<HTMLInputElement>(null)
  // After the dialog's own focus, which goes to its frame.
  useEffect(() => {
    input.current?.focus()
  }, [])
  return (
    <ModalShell ariaLabel={title} onClose={onCancel} width="w-[280px]" testId="policy-change">
      <ModalFormHeader title={title} />
      <form
        className="flex flex-col gap-3 p-4"
        onSubmit={(event) => {
          event.preventDefault()
          if (fits) onGiven(effective)
        }}
      >
        <label className="flex flex-col gap-1 text-[11px] font-medium" style={{ color: "var(--text-muted)" }}>
          Effective date
          <ModalTextInput ref={input} type="date" min={dates.min} max={dates.max} value={effective} onChange={(event) => setEffective(event.target.value)} />
        </label>
        <ModalFormActions cancelLabel="Back" onCancel={onCancel} submitLabel="Apply" busyLabel="Apply" busy={false} disabled={!fits} submitTestId="policy-change-apply" />
      </form>
    </ModalShell>
  )
}
