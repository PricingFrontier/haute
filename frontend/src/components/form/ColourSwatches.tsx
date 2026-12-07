import { COLOUR_WHEEL_GRADIENT, PIVOT_CHART_COLORS } from "../../theme/colors"
import { useCommittedDraft } from "./useCommittedDraft"

/**
 * A colour chosen as Explore's charts choose one, the box `ColourButton` opens: Automatic
 * (null) across its top, then the swatches (Haute's chart hues unless the caller gives its
 * own), eight to a row, and a colour of its own from the picker behind a colour wheel's
 * rainbow square, outlined while the colour is one no swatch holds. `name` says what the
 * colour is for, in each control's label. Given `onPreview`, each step of a colour being
 * picked is handed up as it is made, so what it colours can show it, and the pick is
 * committed as the picker is left. `onChosen` hears a swatch or Automatic once committed,
 * the whole of that choice.
 */
export default function ColourSwatches({
  name,
  value,
  onCommit,
  onPreview,
  onChosen,
  swatches = PIVOT_CHART_COLORS.defaultSeries,
}: {
  name: string
  value: string | null
  onCommit: (value: string | null) => void
  onPreview?: (value: string) => void
  onChosen?: () => void
  swatches?: readonly string[]
}) {
  const swatch = "h-5 w-5 rounded border"
  const choose = (colour: string | null) => {
    onCommit(colour)
    onChosen?.()
  }
  return (
    // Eight swatches of 20px and their 4px gaps across.
    <div className="flex w-[188px] flex-col gap-1.5">
      <button
        type="button"
        aria-label={`Automatic colour for ${name}`}
        aria-pressed={value === null}
        onClick={() => choose(null)}
        className="focus-ring w-full rounded px-1.5 py-0.5 text-[10px] font-semibold"
        style={{
          border: `1px solid ${value === null ? "var(--text-secondary)" : "var(--border)"}`,
          color: "var(--text-secondary)",
        }}
      >
        Automatic
      </button>
      <div className="flex flex-wrap items-center gap-1">
        {swatches.map((hex) => (
          <button
            key={hex}
            type="button"
            aria-label={`Colour ${hex} for ${name}`}
            aria-pressed={value === hex}
            onClick={() => choose(hex)}
            className={`focus-ring ${swatch}`}
            style={{
              background: hex,
              borderColor: value === hex ? "var(--text-primary)" : "var(--border)",
            }}
          />
        ))}
        <CustomColourInput
          name={name}
          value={value}
          own={value !== null && !swatches.includes(value)}
          onCommit={onCommit}
          onPreview={onPreview}
        />
      </div>
    </div>
  )
}

function CustomColourInput({
  name,
  value,
  own,
  onCommit,
  onPreview,
}: {
  name: string
  value: string | null
  /** The colour is one no swatch holds: the square is outlined as a chosen swatch is. */
  own: boolean
  onCommit: (value: string) => void
  onPreview?: (value: string) => void
}) {
  // The native picker fires an input event per drag tick; committing each tick would
  // persist one edit (and one undo step) per tick. The shared draft holds the pick, each tick
  // handed up to be previewed when asked to, and commits it once on blur; a change from
  // outside the pick (an Undo, a sync frame) lets it go.
  const draft = useCommittedDraft<string | null>(value, (picked) => {
    if (picked !== null) onCommit(picked)
  })
  // The picker itself, unseen over a colour wheel's rainbow: a press on the square opens it.
  return (
    <span
      className="relative inline-flex h-5 w-7 rounded border focus-within:ring-1 focus-within:ring-[var(--accent)]"
      style={{ background: COLOUR_WHEEL_GRADIENT, borderColor: own ? "var(--text-primary)" : "var(--border)" }}
    >
      <input
        type="color"
        aria-label={`Custom colour for ${name}`}
        className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
        value={draft.shown ?? PIVOT_CHART_COLORS.defaultSeries[0]}
        onChange={(event) => {
          const picked = event.target.value.toUpperCase()
          if (onPreview === undefined) {
            draft.edit(picked)
            return
          }
          draft.preview(picked)
          onPreview(picked)
        }}
        onBlur={() => draft.commit()}
      />
    </span>
  )
}
