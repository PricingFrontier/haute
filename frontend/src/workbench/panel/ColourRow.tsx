/** A colour of the sheets', or of a component's, chosen with the swatches and shown as it is picked (specs/workbench). */
import { useRef } from "react"
import type { FormSpec } from "../../api/types"
import { ColourButton } from "../../components/form"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import { NEUTRAL_SWATCHES, PIVOT_CHART_COLORS } from "../../theme/colors"

/** The swatches each colour offers: white, light grey, dark grey and black, then Haute's hues. */
const SHEET_SWATCHES: readonly string[] = [...NEUTRAL_SWATCHES, ...PIVOT_CHART_COLORS.defaultSeries]

/**
 * One colour on a line: its label, in the label column of the panel's rows while `beside`,
 * else as wide as the line leaves, then its `ColourButton`, opening Automatic, the swatches
 * and a colour of its own. The sheet shows a colour of its own at each step
 * of its pick, a gesture of the form store's made from the form as the pick found it, so
 * the whole pick is one undo step; a pick an undo, a redo or another edit finishes first is
 * not committed again as the picker is left (an undo or a redo moves the colour, which lets
 * the picker's draft go, and a colour the form already holds is not written twice); a swatch
 * or Automatic is one at once. `name` says what
 * it colours in each control's label, its label while not given.
 */
export function ColourRow({
  label,
  name = label,
  value,
  update,
  beside = false,
}: {
  label: string
  name?: string
  value: string | null
  update: (spec: FormSpec, colour: string | null) => FormSpec
  beside?: boolean
}) {
  const change = useWorkbenchFormStore((s) => s.change)
  // The form as the pick found it, while a colour of its own is being picked.
  const picking = useRef<FormSpec | null>(null)
  const preview = (colour: string) => {
    const store = useWorkbenchFormStore.getState()
    if (picking.current === null) {
      if (store.form === null) return
      picking.current = store.form
      store.beginGesture(store.form, () => {
        picking.current = null
      })
    }
    store.setFormRaw(update(picking.current, colour))
  }
  const commit = (colour: string | null) => {
    const store = useWorkbenchFormStore.getState()
    const before = picking.current
    if (before === null) {
      // A pick another edit finished first holds its colour already.
      if (colour !== value) change((spec) => update(spec, colour))
      return
    }
    // Ended here, not stopped by another edit.
    picking.current = null
    store.setFormRaw(update(before, colour))
    store.endGesture()
  }
  return (
    <div className="flex items-center gap-2">
      <span className={beside ? "w-14 shrink-0" : "min-w-0 flex-1"} style={{ color: "var(--text-muted)" }}>
        {label}
      </span>
      <ColourButton name={name} value={value} onCommit={commit} onPreview={preview} swatches={SHEET_SWATCHES} />
    </div>
  )
}
