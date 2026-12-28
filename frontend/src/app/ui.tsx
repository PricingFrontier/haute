/**
 * The underwriter app's small pieces (specs/workbench), at Haute's density: a quote's stage
 * and a policy's status as a chip, what change it is, when a thing was done and by whom, a one-line notice with its actions, the notice of a page drawn for an earlier
 * release, a titled part that folds, and a menu behind an icon button.
 */
import { AlertTriangle, Archive, ArchiveRestore, ChevronDown, ChevronRight, Info, X, type LucideIcon } from "lucide-react"
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import type { WorkbenchAppPolicyRow, WorkbenchAppQuote } from "../api/types"
import { useMenuKeyboard } from "../hooks/useMenuKeyboard"
import { dayText } from "../utils/isoDate"
import { relativeTime } from "../utils/relativeTime"
import { CHANGE_LABEL, quoteKind } from "./quoteActions"
import { fullTime, STAGE_LABEL, STATUS_LABEL } from "./quoteValues"
import useAppStore from "./useAppStore"

export const BUTTON = "toolbar-btn inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium disabled:opacity-50"
/** A row of the quotes' list or of a policy's entries, the two of one height. */
export const ROW = "h-11 transition-colors hover:bg-[var(--bg-hover)]"
/** A text button in a list's row, and the filled one beside it, of one size. */
export const ROW_BUTTON = "toolbar-btn inline-flex items-center rounded-md px-3 py-1.5 text-xs font-medium"
export const ROW_ICON_BUTTON = "toolbar-btn inline-flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-md disabled:opacity-40"
export const ROW_FILL_BUTTON = "toolbar-fill toolbar-fill-save toolbar-fill-row inline-flex items-center"
export const ICON_BUTTON = "toolbar-btn inline-flex items-center rounded-md p-1 disabled:opacity-50"
export const FILL_BUTTON = "toolbar-fill toolbar-fill-save inline-flex items-center gap-1 px-2.5"
/** The toolbar's fill shares its row equally; a fill button outside the toolbar is as wide as its label. */
export const FILL_STYLE = { flex: "none" } as const

const STAGE_STYLE: Record<WorkbenchAppQuote["stage"] | "cancelled" | "archived", { color: string; background: string; border: string }> = {
  draft: { color: "var(--text-secondary)", background: "transparent", border: "var(--border-bright)" },
  final: { color: "var(--quote-final-text)", background: "var(--quote-final-bg)", border: "var(--quote-final-border)" },
  bound: { color: "var(--quote-bound-text)", background: "var(--quote-bound-bg)", border: "var(--quote-bound-border)" },
  quote: { color: "var(--text-secondary)", background: "transparent", border: "var(--border-bright)" },
  actioned: { color: "var(--quote-bound-text)", background: "var(--quote-bound-bg)", border: "var(--quote-bound-border)" },
  declined: { color: "var(--text-secondary)", background: "var(--bg-hover)", border: "var(--border)" },
  not_taken_up: { color: "var(--text-secondary)", background: "var(--bg-hover)", border: "var(--border)" },
  cancelled: { color: "var(--danger-text)", background: "transparent", border: "var(--danger-border-strong)" },
  archived: { color: "var(--warning)", background: "var(--warning-soft)", border: "var(--warning-border-strong)" },
}

function Chip({ look, testId, children }: { look: keyof typeof STAGE_STYLE; testId: string; children: ReactNode }) {
  const style = STAGE_STYLE[look]
  return (
    <span
      data-testid={testId}
      className="inline-flex h-5 shrink-0 items-center rounded px-1.5 text-[11px] font-semibold tracking-wide whitespace-nowrap uppercase"
      style={{ color: style.color, background: style.background, border: `1px solid ${style.border}` }}
    >
      {children}
    </span>
  )
}

/**
 * Archive at the end of a list's row, or Restore, of what the row is `of`. It takes the row off
 * the list, so the second click of a double click is left out: it lands on the row that moved up
 * into its place.
 */
export function ArchiveRowButton({ of, restores = false, title, disabled, onPress }: { of: string; restores?: boolean; title: string; disabled: boolean; onPress: () => void }) {
  const Icon = restores ? ArchiveRestore : Archive
  return (
    <button
      type="button"
      className={ROW_ICON_BUTTON}
      onClick={(event) => {
        if (event.detail <= 1) onPress()
      }}
      disabled={disabled}
      title={title}
      aria-label={`${restores ? "Restore" : "Archive"} ${of}`}
    >
      <Icon size={14} aria-hidden="true" />
    </button>
  )
}

/** A quote's stage, or Archived, as a small chip. */
export const StageChip = ({ stage }: { stage: WorkbenchAppQuote["stage"] | "archived" }) => (
  <Chip look={stage} testId={`stage-${stage}`}>
    {stage === "archived" ? "Archived" : STAGE_LABEL[stage]}
  </Chip>
)

/** That a term was cancelled from inception, as its policy's status and the term itself say it. */
export const FROM_INCEPTION = "Cancelled from inception"

/** Where a policy stands: Archived where all of it is, else its status, that it was cancelled from inception, the day any other cancellation takes effect on until it has, and the day its next term, bound, begins. */
export function PolicyStatusChip({ policy }: { policy: Pick<WorkbenchAppPolicyRow, "status" | "cancelled_from" | "cancelled_from_inception" | "renews_on" | "archived"> }) {
  const { status, cancelled_from: cancels, renews_on: renews } = policy
  return (
    <span className="inline-flex items-center gap-1.5">
      {policy.archived ? (
        <StageChip stage="archived" />
      ) : (
        <Chip look={cancels === null ? status : "cancelled"} testId={`status-${status}`}>
          {policy.cancelled_from_inception ? FROM_INCEPTION : status !== "cancelled" && cancels !== null ? `Cancelled from ${dayText(cancels)}` : STATUS_LABEL[status]}
        </Chip>
      )}
      {renews !== null && (
        <span className="text-[11px] whitespace-nowrap" style={{ color: "var(--text-secondary)" }}>
          Renewed from {dayText(renews)}
        </span>
      )}
    </span>
  )
}

/** A row's cell of when something was done `at`, its date and time, and who it was done `by`. */
export function WhenCell({ at, by }: { at: string; by: string }) {
  const principal = useAppStore((s) => s.release?.principal ?? "")
  return (
    <td className="px-2" style={{ color: "var(--text-secondary)" }} title={`${relativeTime(new Date(at))} by ${by}`}>
      <div className="text-balance">{fullTime(at)}</div>
      {/* As wide as the date leaves it, a long name widening no column. */}
      <div className="w-0 min-w-full truncate text-[11px]">{by === principal ? "You" : by}</div>
    </td>
  )
}

/** That `quote` is an MTA or a cancellation, as a small label beside its stage; nothing for any other. */
export function ChangeLabel({ quote }: { quote: WorkbenchAppQuote }) {
  const kind = quoteKind(quote)
  if (kind === "quote") return null
  return (
    <span data-testid={`change-${kind}`} className="shrink-0 text-[10px] font-semibold tracking-wide uppercase" style={{ color: "var(--text-secondary)" }}>
      {CHANGE_LABEL[kind]}
    </span>
  )
}

/** A notice across the sheets: what happened, and what can be done about it. */
export function Notice({
  tone,
  children,
  actions,
  onDismiss,
  testId,
}: {
  tone: "info" | "warning" | "danger"
  children: ReactNode
  actions?: ReactNode
  onDismiss?: () => void
  testId?: string
}) {
  const Icon: LucideIcon = tone === "info" ? Info : AlertTriangle
  const color = tone === "info" ? "var(--text-accent)" : tone === "warning" ? "var(--warning)" : "var(--danger-text)"
  const border = tone === "info" ? "var(--accent-ring)" : tone === "warning" ? "var(--warning-border-strong)" : "var(--danger-border-strong)"
  return (
    <div
      role={tone === "info" ? "status" : "alert"}
      data-testid={testId}
      className="mx-4 mt-2 flex items-center gap-2 rounded-md px-2.5 py-1.5 text-xs"
      style={{ border: `1px solid ${border}`, background: "var(--bg-panel)", color: "var(--text-primary)" }}
    >
      <Icon size={13} className="shrink-0" style={{ color }} aria-hidden="true" />
      <span className="min-w-0 flex-1">{children}</span>
      {actions}
      {onDismiss !== undefined && (
        <button type="button" className={ICON_BUTTON} onClick={onDismiss} aria-label="Dismiss" title="Dismiss">
          <X size={12} />
        </button>
      )}
    </div>
  )
}

/** The page was drawn for an earlier release: Reload, saying whether what is typed stays in the browser. */
export function ReleaseNotice({ kept }: { kept: boolean }) {
  return (
    <Notice
      tone="danger"
      testId="notice-release"
      actions={
        <button type="button" className={BUTTON} onClick={() => window.location.reload()}>
          Reload
        </button>
      }
    >
      This page was drawn for an earlier release of the app.{" "}
      {kept ? "Reload it to carry on: your changes stay in this browser." : "Reload it to carry on. What is typed here is not kept."}
    </Notice>
  )
}

/** A titled part, open until its title is pressed, its count beside the title when given. */
export function Collapsible({ title, count, children }: { title: string; count?: number; children: ReactNode }) {
  const [open, setOpen] = useState(true)
  return (
    <section className="flex flex-col gap-1" aria-label={title}>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex h-6 items-center gap-1 px-1 text-[10px] font-semibold tracking-wider uppercase"
        style={{ color: "var(--text-muted)" }}
      >
        {open ? <ChevronDown size={11} /> : <ChevronRight size={11} />}
        {title}
        {count !== undefined && <span className="ml-1 tabular-nums">{count}</span>}
      </button>
      {open && children}
    </section>
  )
}

export interface MenuItem {
  label: string
  icon: LucideIcon
  run: () => void
  disabled?: boolean
  title?: string
}

/** How far a menu keeps from its button and from the window's edges. */
const MENU_GAP = 4

/** How tall `hidden`, an element not shown, is when it is. */
function shownHeight(hidden: HTMLElement): number {
  hidden.style.display = "block"
  const { height } = hidden.getBoundingClientRect()
  hidden.style.display = ""
  return height
}

/**
 * A button showing `icon` alone, or the word `text` where one is given, named `label`,
 * opening a menu of `items`: drawn on the
 * document's body below the button, flush with its right edge, above it where the window
 * has no room below, or to its left where it has none above either, so a list's scrolling
 * never clips it and it never covers its button. A press or the focus elsewhere, a
 * scroll or the window's resize closes it, so one menu is open at a time, and Escape, which
 * gives the focus back to the button. An item that is off says why in its title, and beneath it
 * while the keyboard is on it.
 */
export function Menu({ label, icon: Icon, text, items, testId }: { label: string; icon: LucideIcon; text?: string; items: MenuItem[]; testId?: string }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const close = useCallback(() => setOpen(false), [])
  const escape = useCallback(() => {
    setOpen(false)
    button.current?.focus()
  }, [])

  // Placed before it is painted, and before the keyboard's effect gives its first item the focus,
  // where there is room for it with the tallest of its reasons shown, one of which shows at a time.
  useLayoutEffect(() => {
    if (!open || button.current === null || panel.current === null) return
    const at = button.current.getBoundingClientRect()
    const box = panel.current.getBoundingClientRect()
    const height = box.height + Math.max(0, ...Array.from(panel.current.querySelectorAll<HTMLElement>("[data-why]"), shownHeight))
    const [below, above, lowest] = [at.bottom + MENU_GAP, at.top - MENU_GAP - height, window.innerHeight - MENU_GAP - height]
    const beside = below > lowest && above < MENU_GAP
    const right = beside ? at.left - MENU_GAP : at.right
    const left = Math.max(MENU_GAP, Math.min(right - box.width, window.innerWidth - MENU_GAP - box.width))
    const { style } = panel.current
    style.left = `${left}px`
    if (below <= lowest) style.top = `${below}px`
    else if (beside) style.top = `${Math.max(MENU_GAP, Math.min(at.top, lowest))}px`
    else {
      // Held by its foot, so a reason shown takes it up from the button and not over it.
      style.top = "auto"
      style.bottom = `${window.innerHeight - at.top + MENU_GAP}px`
    }
  }, [open])

  useMenuKeyboard(panel, escape, open)

  useEffect(() => {
    if (!open) return
    const inside = (target: EventTarget | null) => target instanceof Node && (button.current?.contains(target) === true || panel.current?.contains(target) === true)
    const away = (event: Event) => {
      if (!inside(event.target)) close()
    }
    window.addEventListener("pointerdown", away)
    window.addEventListener("focusin", away)
    window.addEventListener("scroll", away, true)
    window.addEventListener("resize", close)
    return () => {
      window.removeEventListener("pointerdown", away)
      window.removeEventListener("focusin", away)
      window.removeEventListener("scroll", away, true)
      window.removeEventListener("resize", close)
    }
  }, [open, close])

  return (
    <>
      <button
        ref={button}
        type="button"
        className={text === undefined ? ICON_BUTTON : `${ROW_BUTTON} gap-0.5`}
        aria-label={label}
        title={label}
        aria-haspopup="menu"
        aria-expanded={open}
        data-testid={testId}
        onClick={() => setOpen((was) => !was)}
      >
        {text}
        <Icon size={12} aria-hidden="true" />
      </button>
      {open &&
        createPortal(
          <div
            ref={panel}
            role="menu"
            aria-label={label}
            className="fixed z-50 flex max-h-[calc(100vh-8px)] min-w-[190px] flex-col overflow-y-auto rounded-md py-1 shadow-xl"
            style={{ top: 0, left: 0, background: "var(--bg-elevated)", border: "1px solid var(--border-bright)" }}
          >
            {items.map((item, place) => {
              const why = item.disabled === true ? item.title : undefined
              return (
                <div key={item.label} role="none" className="shrink-0">
                  <button
                    type="button"
                    role="menuitem"
                    // Off, it still takes the focus, for a keyboard to reach why.
                    aria-disabled={item.disabled === true || undefined}
                    aria-describedby={why === undefined ? undefined : `${id}-${place}`}
                    title={item.title}
                    onClick={() => {
                      if (item.disabled === true) return
                      // The button has the focus again, for a window the item opens to give back.
                      escape()
                      item.run()
                    }}
                    className="peer flex h-7 w-full items-center gap-2 px-2.5 text-left text-xs hover:bg-[var(--bg-hover)] focus-visible:bg-[var(--bg-hover)] focus-visible:outline-none aria-disabled:opacity-40"
                    style={{ color: "var(--text-primary)" }}
                  >
                    <item.icon size={13} aria-hidden="true" style={{ color: "var(--text-secondary)" }} />
                    {item.label}
                  </button>
                  {why !== undefined && (
                    <span id={`${id}-${place}`} data-why="" className="hidden w-0 min-w-full px-2.5 pb-1.5 text-[11px] peer-focus-visible:block" style={{ color: "var(--text-secondary)" }}>
                      {why}
                    </span>
                  )}
                </div>
              )
            })}
          </div>,
          document.body,
        )}
    </>
  )
}

