/** A titled part of a side panel's settings, and the folds a panel's looks and sizes are in (specs/workbench). */
import { ChevronDown, ChevronRight } from "lucide-react"
import { Fragment, useId, type ReactNode } from "react"
import { EditorLabel } from "../../components/form"
import useWorkbenchViewStore, { foldKey, type PanelKind } from "../../stores/useWorkbenchViewStore"
import { leaveField } from "../sheetInteractions"
import type { FoldSummary } from "./foldSummary"

/**
 * A titled part of a panel, with `aside` after its title. Given `folds`, its panel's kind,
 * it is a fold: a header that opens and closes it, closed until it is opened and then as
 * it was last left for that kind of panel (the view store's `openFolds`), saying after its
 * title its `summary`, what in it differs from a new part's. Its header leaves the field
 * being typed into first (`leaveField`), so what was typed commits before the fold closes.
 */
export function Section({
  title,
  aside,
  folds,
  summary = [],
  children,
}: {
  title: string
  aside?: string
  folds?: PanelKind
  summary?: FoldSummary
  children: ReactNode
}) {
  if (folds !== undefined) {
    return (
      <Fold kind={folds} title={title} summary={summary}>
        {children}
      </Fold>
    )
  }
  return (
    <section className="flex flex-col gap-1.5" aria-label={title}>
      <div className="flex items-baseline justify-between">
        <EditorLabel as="div">{title}</EditorLabel>
        {aside && (
          <span className="text-[11px]" style={{ color: "var(--text-muted)" }}>
            {aside}
          </span>
        )}
      </div>
      {children}
    </section>
  )
}

/**
 * A panel's folds, one under another as a list of its parts, a rule between each and across
 * the panel's width.
 */
export function Folds({ children }: { children: ReactNode }) {
  return (
    <div className="-mx-3 flex flex-col" style={{ borderTop: "1px solid var(--border)" }}>
      {children}
    </div>
  )
}

function Fold({ kind, title, summary, children }: { kind: PanelKind; title: string; summary: FoldSummary; children: ReactNode }) {
  const key = foldKey(kind, title)
  const open = useWorkbenchViewStore((s) => s.openFolds.has(key))
  const toggleFold = useWorkbenchViewStore((s) => s.toggleFold)
  const id = useId()
  const Chevron = open ? ChevronDown : ChevronRight
  const words = summary.map((part) => (typeof part === "string" ? part : part.label)).join(" · ")
  return (
    <section aria-label={title} className="flex flex-col" style={{ borderBottom: "1px solid var(--border)" }}>
      <button
        type="button"
        aria-label={title}
        aria-expanded={open}
        aria-controls={open ? `${id}-body` : undefined}
        aria-describedby={summary.length > 0 ? `${id}-summary` : undefined}
        onClick={(event) => {
          leaveField(event.currentTarget)
          toggleFold(key)
        }}
        className="focus-ring flex h-8 w-full items-center gap-1.5 px-3 text-left hover-bg"
      >
        <Chevron size={12} className="shrink-0" style={{ color: "var(--text-muted)" }} aria-hidden="true" />
        <EditorLabel as="span" className="shrink-0">
          {title}
        </EditorLabel>
        {summary.length > 0 && (
          <span id={`${id}-summary`} title={words} className="min-w-0 flex-1 truncate text-right text-[11px]" style={{ color: "var(--text-muted)" }}>
            {/* Text, not a span a part, so the words read as one description, spaces and all. */}
            {summary.map((part, at) => (
              <Fragment key={at}>
                {at > 0 && " · "}
                {typeof part === "string" ? (
                  part
                ) : (
                  <>
                    {`${part.label} `}
                    <span aria-hidden="true" className="inline-block size-2.5 rounded-sm align-[-1px]" style={{ background: part.colour, border: "1px solid var(--border)" }} />
                    <span className="sr-only">{part.colour}</span>
                  </>
                )}
              </Fragment>
            ))}
          </span>
        )}
      </button>
      {open && (
        <div id={`${id}-body`} className="flex flex-col gap-1.5 px-3 pt-1 pb-3">
          {children}
        </div>
      )}
    </section>
  )
}
