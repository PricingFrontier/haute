/**
 * The New quote window (specs/workbench), over the page it was asked for from: the
 * reference, its source's and taking no typing for an alternative, left out for an MTA or a
 * cancellation, and for a renewal which reference it goes under, asked first, then
 * the columns the underwriter types on what is made, drawn as a Collection draws them, with Create and
 * Cancel; while its creation is unanswered it takes no typing, and with no answer it offers
 * Try again, sending what was sent, and Close, keeping it.
 */
import { useEffect, useMemo, useRef, useState } from "react"
import type { FormSpec } from "../api/types"
import ModalShell from "../components/ModalShell"
import { commitOpenDrafts } from "../components/form/useCommittedDraft"
import { ModalFormHeader } from "../components/ModalForm"
import { NOTHING_LOCKED } from "../stores/useWorkbenchPreviewStore"
import { cellKey } from "../utils/sheetValues"
import { columnKey } from "../utils/sheetVisibility"
import { ENTRY_DETAILS, TRANSACTION_NAME } from "../utils/quoteIdentity"
import { COLLECTION_OPTIONS, QUOTE_DETAILS_NAME, referenceName, type SampleValue } from "../utils/workbenchForm"
import { FieldBoxes } from "../workbench/sheet/FieldBoxes"
import { NO_MARKS, fieldLabel } from "../workbench/sheet/fieldCells"
import { sheetColours } from "../workbench/sheet/sheetColours"
import { NO_VISIBILITY, SheetValuesContext, type SheetValues } from "../workbench/useSheetValues"
import { underSource } from "./quoteActions"
import { referenceLabel } from "./quoteValues"
import { navigate, quotePath, useAppRoute } from "./route"
import useAppStore from "./useAppStore"
import useNewQuoteStore, { asksReference, windowBlock, windowFields, windowInception, windowProblems, type NewQuoteWindow as Shown } from "./useNewQuoteStore"

const BUTTON = "px-3 py-1.5 text-[12px] font-medium rounded-md transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
const QUIET_STYLE = { color: "var(--text-secondary)" }
const OTHER_STYLE = { color: "var(--text-primary)", border: "1px solid var(--border)" }
const YES_STYLE = { background: "var(--structure-action)", color: "var(--text-on-accent)" }

/** The window's one row is set cell by cell: there are no rows to add or delete. */
const KEEP_ROWS = () => {}

export default function NewQuoteWindow() {
  const shown = useNewQuoteStore((s) => s.shown)
  const form = useAppStore((s) => s.form)
  // Back and Forward, or any move of the page, close a window that has sent nothing.
  const where = JSON.stringify(useAppRoute())
  useEffect(() => {
    const open = useNewQuoteStore.getState().shown
    if (open !== null && open.address !== `${window.location.pathname}${window.location.search}`) useNewQuoteStore.getState().leave()
  }, [where])
  if (shown === null || form === null) return null
  return <WindowBody shown={shown} form={form} />
}

function WindowBody({ shown, form }: { shown: Shown; form: FormSpec }) {
  const setReference = useNewQuoteStore((s) => s.setReference)
  const setContinues = useNewQuoteStore((s) => s.setContinues)
  const setField = useNewQuoteStore((s) => s.setField)
  const create = useNewQuoteStore((s) => s.create)
  const tryAgain = useNewQuoteStore((s) => s.tryAgain)
  const close = useNewQuoteStore((s) => s.close)
  const leave = useNewQuoteStore((s) => s.leave)
  const discard = useNewQuoteStore((s) => s.discard)
  const fields = useMemo(() => windowFields(form, shown.kind, shown.renews), [form, shown.kind, shown.renews])
  // The quote_details column of the reference, as the release's form names it.
  const referenceColumn = referenceName(form)
  const problems = windowProblems(form, fields, shown)
  const fits = Object.keys(problems).length === 0
  const editing = shown.status === "editing"
  // A renewal's reference is keyed once it is to be a new one.
  const unpicked = asksReference(shown)
  const rule = shown.kind === "quote" && !unpicked && !underSource(shown.source) ? form.schema.reference_format : undefined
  const hint = rule?.type === "int"
    ? `${rule.digits === null ? "Digits only" : `Exactly ${rule.digits} digit${rule.digits === 1 ? "" : "s"}`}, no leading zeros`
    : rule?.alphanumeric ? "Letters A-Z, a-z and digits 0-9 only" : null
  // The reference takes typing here, as it does nowhere else, unless it is its source's; and a
  // cancellation from inception takes effect on that day.
  const locked = new Set([
    ...(underSource(shown.source) || unpicked ? [columnKey(QUOTE_DETAILS_NAME, referenceColumn)] : []),
    ...(windowInception(shown) ? [columnKey(TRANSACTION_NAME, ENTRY_DETAILS.effective_date)] : []),
  ])
  // A field being typed in holds what it has not committed yet: Create stays on while it is,
  // the press committing it first and then checking every field.
  const [typingIn, setTypingIn] = useState(false)
  const holder = useRef<HTMLDivElement>(null)

  // The reference left empty is marked once Create was pressed, its star saying so before;
  // anything else that does not fit, at once.
  const marked = Object.fromEntries(Object.entries(problems).filter(([, problem]) => shown.checked || problem !== "Required"))
  const values: SheetValues = {
    rows: { [QUOTE_DETAILS_NAME]: [{ ...shown.details, [referenceColumn]: shown.reference }], [TRANSACTION_NAME]: [shown.transaction] },
    setCell: (tableId: string, _row: number, columnId: string, value: SampleValue) =>
      tableId === QUOTE_DETAILS_NAME && columnId === referenceColumn ? setReference(typeof value === "string" ? value : "") : setField(tableId, columnId, value),
    setRows: KEEP_ROWS,
    price: null,
    basis: "",
    problems: marked,
    visibility: NO_VISIBILITY,
    quoted: form.schema,
    readOnly: !editing,
    locked,
    appSet: NOTHING_LOCKED,
    // A quote not made yet is exported nowhere.
    exportCells: null,
    importRows: null,
  }
  const ruledOut = windowBlock(shown)
  // What stops Create while nothing is being typed: the first field that does not fit.
  const blocked = ruledOut ?? (unpicked ? "Pick Continue or New reference" : null) ?? fields.flatMap(({ found }) => {
    const problem = found === null ? undefined : problems[cellKey(found.table.name, 0, found.column.name)]
    return found === null || problem === undefined ? [] : [`${fieldLabel(found)}: ${problem}`]
  })[0]

  // After the shell has taken the focus, the first field taking typing takes it, as the window
  // takes typing: the reference, or the field after one that is its source's.
  useEffect(() => {
    if (editing) holder.current?.querySelector<HTMLElement>("input:not([disabled]), select:not([disabled])")?.focus()
  }, [editing])

  const openTaken = () => {
    if (shown.taken === null) return
    const path = quotePath(shown.taken.reference, shown.taken.option)
    leave()
    void navigate(path)
  }

  return (
    <ModalShell ariaLabel={shown.title} onClose={close} width="w-[560px]" testId="new-quote-window">
      <form
        onSubmit={(event) => {
          event.preventDefault()
          // The field being typed in is left and what it holds committed, before every field is checked.
          const typed = document.activeElement
          if (typed instanceof HTMLElement && holder.current?.contains(typed)) typed.blur()
          commitOpenDrafts()
          void create()
        }}
      >
        <ModalFormHeader title={shown.title} />
        {shown.status === "loading" ? (
          <div role="status" className="px-4 py-6 text-[12px]" style={QUIET_STYLE}>
            Reading the quote…
          </div>
        ) : shown.status === "failed" ? (
          <div role="alert" className="whitespace-pre-wrap px-4 py-4 text-[12px]" style={{ color: "var(--danger-text)" }}>
            The quote could not be read: {shown.error}
          </div>
        ) : (
          <SheetValuesContext value={values}>
            <div
              ref={holder}
              className="flex max-h-[60vh] min-h-0 flex-col px-4 pt-3"
              data-testid="new-quote-fields"
              onFocus={(event) => setTypingIn(event.target instanceof HTMLInputElement && event.target.type !== "checkbox" && event.target.type !== "radio")}
              onBlur={() => setTypingIn(false)}
            >
              {shown.source?.relation === "renewal" && (
                <div role="radiogroup" aria-label="Reference" className="flex flex-wrap gap-x-5 gap-y-1 pb-2 text-[12px]" style={{ color: "var(--text-primary)" }}>
                  {[
                    { continues: true, label: `Continue ${shown.source.reference}`, why: shown.continueBlock },
                    { continues: false, label: "New reference", why: null },
                  ].map(({ continues, label, why }) => (
                    <label key={label} className="flex items-center gap-1.5" style={why === null ? undefined : { opacity: 0.5 }} title={why ?? undefined}>
                      <input type="radio" name="renewal-reference" checked={shown.continues === continues} disabled={!editing || why !== null} onChange={() => setContinues(continues)} />
                      {label}
                    </label>
                  ))}
                </div>
              )}
              {hint && <p className="pb-2 text-[12px]" style={{ color: "var(--text-secondary)" }}>{referenceLabel(form)} · {hint}</p>}
              <FieldBoxes fields={fields} spacers={[]} marks={NO_MARKS} columns={2} options={COLLECTION_OPTIONS} colours={sheetColours(form.theme)} />
            </div>
          </SheetValuesContext>
        )}
        {shown.dropped.length > 0 && (
          <p className="px-4 pt-3 text-[12px]" style={{ color: "var(--warning)" }} data-testid="new-quote-dropped">
            No place on the current sheets for: {shown.dropped.join(", ")}.
            {shown.kind === "cancellation" && " The cancellation keeps these rows."}
          </p>
        )}
        <WindowMessage shown={shown} onOpenTaken={openTaken} />
        <div className="flex justify-end gap-2 p-4">
          {shown.status === "unknown" || shown.status === "offered" ? (
            <>
              {shown.status === "unknown" ? (
                <button type="button" className={BUTTON} style={QUIET_STYLE} onClick={close}>
                  Close
                </button>
              ) : (
                <button type="button" className={BUTTON} style={QUIET_STYLE} onClick={discard}>
                  Discard
                </button>
              )}
              <button type="button" className={BUTTON} style={YES_STYLE} onClick={() => void tryAgain()} data-testid="new-quote-try-again">
                Try again
              </button>
            </>
          ) : (
            <>
              <button type="button" className={BUTTON} style={QUIET_STYLE} onClick={close} disabled={shown.status === "sending"}>
                Cancel
              </button>
              <button
                type="submit"
                className={BUTTON}
                style={YES_STYLE}
                disabled={!editing || ruledOut !== null || unpicked || (!fits && !typingIn)}
                title={!editing || ((fits || typingIn) && ruledOut === null && !unpicked) ? undefined : blocked}
                // Pressed, it keeps the focus where it is: the field's blur would turn Create off
                // before the press lands. The submit commits that field.
                onMouseDown={(event) => event.preventDefault()}
                data-testid="new-quote-create"
              >
                {shown.status === "sending" ? "Creating…" : "Create"}
              </button>
            </>
          )}
        </div>
      </form>
    </ModalShell>
  )
}

/** Why the last Create did not make the quote, and what can be done about it. */
function WindowMessage({ shown, onOpenTaken }: { shown: Shown; onOpenTaken: () => void }) {
  if (shown.status === "unknown" || shown.status === "offered") {
    return (
      <p role="alert" className="px-4 pt-3 text-[12px]" style={{ color: "var(--warning)" }} data-testid="new-quote-unknown">
        No answer came, so {shown.kept?.reference ?? "the quote"} may have been made.{shown.status === "unknown" && shown.error !== null && ` ${shown.error}`}
      </p>
    )
  }
  if (shown.status !== "editing" || shown.error === null) return null
  return (
    <div role="alert" className="flex items-center gap-2 px-4 pt-3 text-[12px]" style={{ color: "var(--danger-text)" }} data-testid="new-quote-refused">
      <span className="min-w-0 flex-1 whitespace-pre-wrap">{shown.error}</span>
      {shown.taken !== null && (
        <button type="button" className={BUTTON} style={OTHER_STYLE} onClick={onOpenTaken}>
          Open it
        </button>
      )}
      {shown.releaseMoved && (
        <button type="button" className={BUTTON} style={OTHER_STYLE} onClick={() => window.location.reload()}>
          Reload
        </button>
      )}
    </div>
  )
}
