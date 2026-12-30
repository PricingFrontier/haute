/**
 * MTA over Cancel policy in the toolbar (specs/workbench): each makes the sample, as it is
 * priced, a change to the policy it holds (`withPolicyChange`), one undo step, once the
 * window it opens is given the date the change takes effect on, with an MTA's rates, or that a
 * cancellation is from inception; the charge panel takes the rest. While the sample is one, that
 * one's button closes it (`withoutPolicyChange`), one undo step, whether or not it is priced.
 */
import { CalendarX2, FilePenLine } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { isPricedSample } from "../api/workbench"
import { ModalFormActions, ModalFormHeader, ModalTextInput } from "../components/ModalForm"
import ModalShell from "../components/ModalShell"
import { ConfigCheckbox } from "../components/form"
import { ToolbarButton, ToolbarColumn } from "../haute-ui"
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import useWorkbenchPricingStore, { previewBasis, usePricingContext } from "../stores/useWorkbenchPricingStore"
import { changeDates, withoutPolicyChange, withPolicyChange, type AskedOfChange, type ChangeDates, type PolicyChange } from "../utils/policyChange"
import { RATES_BASES, STARTING_RATES, transactionType, type RatesBasis } from "../utils/quoteIdentity"

const CHANGES = [
  { change: "mta", icon: FilePenLine, title: "MTA", close: "Close MTA", makes: "Make the sample a mid-term adjustment of the policy it holds" },
  { change: "cancellation", icon: CalendarX2, title: "Cancel policy", close: "Close cancellation", makes: "Make the sample a cancellation of the policy it holds" },
] as const

export default function PolicyChangeButtons({ disabled }: { disabled: boolean }) {
  const form = useWorkbenchFormStore((s) => s.form)
  const change = useWorkbenchFormStore((s) => s.change)
  const price = useWorkbenchPricingStore((s) => s.price)
  const context = usePricingContext()
  // The sample's own price, while it is priced as it stands: what the change is made from.
  const current = !disabled && form !== null && price !== null && isPricedSample(price) && price.basis === previewBasis(form, context) ? price : null
  const dates = current === null || form === null ? null : changeDates(form, current)
  const made = form === null ? "quote" : transactionType(form.sample)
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
        <ChangeWindow
          title={asking.title}
          change={asking.change}
          dates={dates}
          onCancel={() => setAsking(null)}
          onGiven={(asked) => {
            change((spec) => withPolicyChange(spec, current, asking.change, asked))
            setAsking(null)
          }}
        />
      )}
    </ToolbarColumn>
  )
}

/** The window asking when a change takes effect, a date the policy is in force on or a cancellation's inception, and which day's rates an MTA is at. */
function ChangeWindow({ title, change, dates, onGiven, onCancel }: { title: string; change: PolicyChange; dates: ChangeDates; onGiven: (asked: AskedOfChange) => void; onCancel: () => void }) {
  const [typed, setTyped] = useState("")
  const [fromInception, setFromInception] = useState(false)
  const [rates, setRates] = useState<RatesBasis>(STARTING_RATES)
  const effective = fromInception ? dates.min : typed
  // ISO dates of four-digit years, which a date input gives, compare as text.
  const fits = fromInception || (effective !== "" && effective >= dates.min && effective <= dates.max)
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
          if (fits) onGiven({ effective, fromInception, rates })
        }}
      >
        {change === "cancellation" && <ConfigCheckbox checked={fromInception} onChange={setFromInception} label="Cancelled from inception" />}
        <label className="flex flex-col gap-1 text-[11px] font-medium" style={{ color: "var(--text-muted)" }}>
          Effective date
          <ModalTextInput ref={input} type="date" min={dates.min} max={dates.max} value={effective} disabled={fromInception} onChange={(event) => setTyped(event.target.value)} />
        </label>
        {change === "mta" && (
          <div role="radiogroup" aria-label="Rates basis" className="flex flex-col gap-1 text-xs" style={{ color: "var(--text-primary)" }}>
            <span className="text-[11px] font-medium" style={{ color: "var(--text-muted)" }}>Rates basis</span>
            {RATES_BASES.map((basis) => (
              <label key={basis} className="flex items-center gap-1.5">
                <input type="radio" name="change-rates" checked={rates === basis} onChange={() => setRates(basis)} style={{ accentColor: "var(--accent)" }} />
                {basis}
              </label>
            ))}
          </div>
        )}
        <ModalFormActions cancelLabel="Back" onCancel={onCancel} submitLabel="Apply" busyLabel="Apply" busy={false} disabled={!fits} submitTestId="policy-change-apply" />
      </form>
    </ModalShell>
  )
}
