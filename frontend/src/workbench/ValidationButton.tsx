/**
 * Validation in a toolbar (specs/workbench): outlined green while the quote on the sheets
 * passes every check marking it final, or actioning it, makes, red while it fails any, saying how many fail,
 * and the box it opens under it, as Display opens one: the checks failing, each by its table
 * and its column's label with what it asks for, or that nothing is failing. The checks
 * are `quoteChecks`' on the `values` typed and the `price` they were last given (null for
 * none). Pressing outside the box, or Escape, closes it, Escape giving the focus back to the
 * button.
 */
import { ShieldAlert, ShieldCheck } from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react"
import type { FormSpec } from "../api/types"
import type { PricedQuote } from "../api/workbench"
import { EditorLabel } from "../components/form"
import { ToolbarButton } from "../haute-ui"
import useClickOutside from "../hooks/useClickOutside"
import { checkedPrice, checkLine, quoteChecks, type QuoteCheck } from "../utils/quoteChecks"
import { transactionType } from "../utils/quoteIdentity"
import type { RowsByTable } from "../utils/sheetValues"

interface ValidationButtonProps {
  /** The form whose checks are made; null until it is read. */
  form: FormSpec | null
  values: RowsByTable
  price: PricedQuote | null
  /** The earliest day the quote, an MTA or a cancellation, can take effect on; null for any other. */
  earliest: string | null
  disabled?: boolean
}

const NO_CHECKS: QuoteCheck[] = []

export default function ValidationButton({ form, values, price, earliest, disabled = false }: ValidationButtonProps) {
  const checks = useMemo(() => (form === null ? NO_CHECKS : quoteChecks(form, values, checkedPrice(price), earliest)), [form, values, price, earliest])
  const failing = checks.filter((check) => !check.passed)
  const [open, setOpen] = useState(false)
  if (disabled && open) setOpen(false)
  const box = useRef<HTMLDivElement>(null)
  const dialog = useRef<HTMLDivElement>(null)
  // The box takes the focus as it opens.
  useEffect(() => {
    if (open) dialog.current?.focus()
  }, [open])
  const close = useCallback(() => setOpen(false), [])
  useClickOutside(box, close, open)
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== "Escape" || !open) return
    // Not the sheet's own Escape, which would deselect.
    event.preventDefault()
    setOpen(false)
    box.current?.querySelector<HTMLButtonElement>(":scope > button")?.focus()
  }
  const passes = failing.length === 0
  // Disabled, it says nothing of the quote: the same button in Build as before the form is read.
  const off = disabled || form === null
  // What passing lets the quote be: an MTA or a cancellation is actioned, never marked final.
  const next = transactionType(values) === "quote" ? "marked final" : "actioned"
  const colour = passes ? "var(--success)" : "var(--danger)"

  return (
    <div ref={box} className="relative" onKeyDown={onKeyDown}>
      <ToolbarButton
        icon={passes ? ShieldCheck : ShieldAlert}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-pressed={open}
        onClick={() => setOpen(!open)}
        disabled={off}
        title={passes ? "The quote passes every check" : `${failing.length} ${failing.length === 1 ? "check fails" : "checks fail"}: the quote cannot be ${next} yet`}
        data-testid="validation-button"
        data-state={passes ? "passing" : "failing"}
        // Inside the button's edge, leaving its focus ring its own.
        style={off ? undefined : { boxShadow: `inset 0 0 0 1.5px ${colour}` }}
      >
        Validation{passes || off ? "" : ` (${failing.length})`}
      </ToolbarButton>
      {open && form !== null && (
        <div
          ref={dialog}
          role="dialog"
          aria-label="Validation"
          tabIndex={-1}
          data-testid="validation-box"
          className="absolute top-full left-0 z-50 mt-1 flex max-h-[28rem] w-[26rem] flex-col gap-1.5 overflow-y-auto rounded-lg p-3 text-xs shadow-2xl"
          style={{ background: "var(--bg-panel)", border: "1px solid var(--border)" }}
        >
          {passes ? (
            <span style={{ color: "var(--text-muted)" }}>Nothing is failing.</span>
          ) : (
            <>
              <EditorLabel as="div">Failing ({failing.length})</EditorLabel>
              <ul className="flex flex-col gap-1" data-testid="validation-failing">
                {failing.map((check) => {
                  const line = checkLine(form, check)
                  return (
                    <li key={`${check.table}:${check.column}:${check.kind}`} className="flex items-baseline gap-2">
                      <span aria-hidden="true" className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: "var(--danger-text)" }} />
                      <span className="min-w-0">
                        <span className="font-medium" style={{ color: "var(--text-primary)" }}>
                          {line.name}
                        </span>
                        {(line.rule !== "" || line.rows !== "") && <span style={{ color: "var(--text-secondary)" }}> {[line.rule, line.rows].filter((part) => part !== "").join(" · ")}</span>}
                      </span>
                    </li>
                  )
                })}
              </ul>
            </>
          )}
        </div>
      )}
    </div>
  )
}
