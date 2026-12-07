import { ChevronDown } from "lucide-react"
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type FocusEvent, type KeyboardEvent } from "react"
import ColourSwatches from "./ColourSwatches"
import { FIELD_CLASS, INPUT_STYLE } from "./fieldStyle"

/** How far the box keeps from the window's edges, and from its button. */
const EDGE = 4
const GAP = 4

/** Where the box sits: under its button, or over it with its foot held there. */
type Place = { left: number; top: number } | { left: number; bottom: number }

/**
 * The shared colour control (specs/frontend-shared): one button showing the colour, a
 * swatch of it or "Auto" while it is Automatic, that opens `ColourSwatches` under it in a
 * box, so a panel holding many colours keeps each to a line. The box is drawn fixed over
 * the page, so a scrolling panel never clips it, kept inside the window as
 * `ColumnSelector`'s compact menu is, and stays inside its button's element, so a box or
 * a dialog the button is in counts a press on it as its own. It takes the focus as it
 * opens, on the colour chosen; a swatch or Automatic closes it, the focus back on the
 * button. A press outside it and its button, the focus leaving both for another control,
 * Escape on either, a scroll that moves the button, or the window's resize closes it, the
 * focused control left first so a colour of its own being picked commits before its picker
 * goes; Escape goes no further than the box.
 */
export default function ColourButton({
  name,
  value,
  onCommit,
  onPreview,
  swatches,
}: {
  name: string
  value: string | null
  onCommit: (value: string | null) => void
  onPreview?: (value: string) => void
  swatches?: readonly string[]
}) {
  const [open, setOpen] = useState(false)
  const [place, setPlace] = useState<Place | null>(null)
  const button = useRef<HTMLButtonElement>(null)
  const box = useRef<HTMLDivElement>(null)
  // Where the button was as the box was placed: a scroll that moved it closes the box.
  const placedBy = useRef<{ top: number; left: number } | null>(null)
  const described = useId()

  const close = useCallback((refocus: boolean) => {
    const focused = document.activeElement
    if (focused instanceof HTMLElement && box.current?.contains(focused)) focused.blur()
    setOpen(false)
    setPlace(null)
    if (refocus) button.current?.focus()
  }, [])

  // Measured while hidden, then placed under the button, or over it when it does not fit
  // below and there is more room above.
  useLayoutEffect(() => {
    if (!open || button.current === null || box.current === null) return
    const trigger = button.current.getBoundingClientRect()
    placedBy.current = { top: trigger.top, left: trigger.left }
    const { offsetWidth: width, offsetHeight: height } = box.current
    const left = Math.max(EDGE, Math.min(trigger.left, window.innerWidth - EDGE - width))
    const below = window.innerHeight - EDGE - (trigger.bottom + GAP)
    const above = trigger.top - GAP - EDGE
    setPlace(height > below && above > below ? { left, bottom: window.innerHeight - trigger.top + GAP } : { left, top: trigger.bottom + GAP })
  }, [open])

  // Once placed, the focus goes to the colour chosen: its swatch, Automatic, or the picker.
  const placed = place !== null
  useEffect(() => {
    if (!placed || box.current === null) return
    const chosen = box.current.querySelector<HTMLElement>("button[aria-pressed='true']") ?? box.current.querySelector<HTMLElement>("input[type='color']")
    chosen?.focus({ preventScroll: true })
  }, [placed])

  useEffect(() => {
    if (!open) return
    const inside = (target: EventTarget | null) => target instanceof Node && (box.current?.contains(target) === true || button.current?.contains(target) === true)
    const outside = (event: Event) => {
      if (!inside(event.target)) close(false)
    }
    const scrolled = (event: Event) => {
      if (event.target instanceof Node && box.current?.contains(event.target)) return
      const trigger = button.current?.getBoundingClientRect()
      const at = placedBy.current
      if (trigger === undefined || at === null || trigger.top !== at.top || trigger.left !== at.left) close(false)
    }
    const away = () => close(false)
    document.addEventListener("pointerdown", outside, true)
    window.addEventListener("scroll", scrolled, true)
    window.addEventListener("resize", away)
    return () => {
      document.removeEventListener("pointerdown", outside, true)
      window.removeEventListener("scroll", scrolled, true)
      window.removeEventListener("resize", away)
    }
  }, [open, close])

  // On the button and the box alike, so the focus taken back to the button (Shift+Tab) is
  // still in it: Escape there closes the box alone too.
  const onKeyDown = (event: KeyboardEvent) => {
    if (!open || event.key !== "Escape") return
    // Not the box or the panel it is in, nor the sheet's own Escape.
    event.preventDefault()
    event.stopPropagation()
    close(true)
  }
  // The focus leaving the button and the box for another control closes it; leaving the
  // window, as a native picker's own window takes it, does not.
  const onBlur = (event: FocusEvent) => {
    if (open && event.relatedTarget instanceof Node && !box.current?.contains(event.relatedTarget) && !button.current?.contains(event.relatedTarget)) close(false)
  }

  return (
    <span className="relative inline-flex" onKeyDown={onKeyDown} onBlur={onBlur}>
      <button
        ref={button}
        type="button"
        aria-label={`Colour for ${name}`}
        aria-describedby={described}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => (open ? close(true) : setOpen(true))}
        className={`${FIELD_CLASS} inline-flex w-16 items-center justify-between gap-1`}
        style={INPUT_STYLE}
      >
        {value === null ? (
          <span style={{ color: "var(--text-muted)" }}>Auto</span>
        ) : (
          <span className="h-3.5 w-7 rounded-sm" style={{ background: value, border: "1px solid var(--border)" }} />
        )}
        <ChevronDown size={12} aria-hidden="true" style={{ color: "var(--text-muted)" }} />
        <span id={described} className="sr-only">
          {value === null ? "Automatic" : value}
        </span>
      </button>
      {open && (
        <div
          ref={box}
          role="dialog"
          aria-modal="true"
          aria-label={`Colours for ${name}`}
          className="fixed z-50 rounded-lg p-2 shadow-2xl"
          style={{
            background: "var(--bg-elevated)",
            border: "1px solid var(--border)",
            ...(place === null ? { left: 0, top: 0, visibility: "hidden" as const } : place),
          }}
        >
          {/* A swatch or Automatic is the whole choice and closes it; a colour of its own
              commits as its picker is left, maybe for a swatch, so the box stays for it. */}
          <ColourSwatches name={name} value={value} onCommit={onCommit} onPreview={onPreview} onChosen={() => close(true)} swatches={swatches} />
        </div>
      )}
    </span>
  )
}
