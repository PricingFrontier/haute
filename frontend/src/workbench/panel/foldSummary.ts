/**
 * What a fold's header says of the settings in it (specs/workbench): each that differs from
 * a new part's, a word or two, a colour by its label with a swatch of it; and the summaries
 * a Table's and a Collection's folds share, and a Chart's.
 */
import type { ChartWidget, FormSpec } from "../../api/types"
import { CHART_OPTIONS, columnLook, fieldColumn, hasOwnLook, readableName, type ChartOptions, type SharedLook } from "../../utils/workbenchForm"
import { ALIGNS, CASES, CHART_TYPES, LEGENDS, WEIGHTS } from "./lookChoices"
import type { LookWidget } from "./lookParts"

/** One part of a fold's summary: words, or a colour's label with the colour. */
export type SummaryPart = string | { label: string; colour: string }

/** A fold's summary, its parts in its settings' order. */
export type FoldSummary = readonly SummaryPart[]

/** How one setting of `T` is worded while it differs from a new part's. */
export type SummaryRule<T> = { [K in keyof T]: { key: K; word: (value: T[K]) => SummaryPart } }[keyof T]

/** The words for each of `rules`' settings whose value in `current` is not its value in `start`, in `rules`' order. */
export function changed<T>(current: T, start: T, rules: readonly SummaryRule<T>[]): SummaryPart[] {
  return rules.filter((rule) => current[rule.key] !== start[rule.key]).map((rule) => rule.word(current[rule.key]))
}

/** A choice worded by its label among `choices`. */
export const choice =
  <V extends string>(choices: ReadonlyArray<{ value: V; label: string }>) =>
  (value: V): string => {
    const found = choices.find((offered) => offered.value === value)
    if (found === undefined) throw new Error(`No choice is ${value}`)
    return found.label
  }

/** A colour worded by `label`, with the colour; Automatic as "`label` Auto". */
export const colour =
  (label: string) =>
  (value: string | null): SummaryPart =>
    value === null ? `${label} Auto` : { label, colour: value }

/** A box worded by what it means ticked and what it means not. */
export const ticked =
  (on: string, off: string) =>
  (value: boolean): string =>
    value ? on : off

/** A count of `noun`s, its plural an `s` after it. */
export const count = (n: number, noun: string): string => `${n} ${noun}${n === 1 ? "" : "s"}`

/** A whole number of pixels. */
export const pixels = (value: number): string => `${value} px`

/** A header's or labels' settings in their order before and after a Table's Direction. */
const HEADER_FIRST: readonly SummaryRule<SharedLook>[] = [
  { key: "header", word: choice(CASES) },
  { key: "header_font_size", word: (size) => (size === null ? "Auto size" : pixels(size)) },
]
const HEADER_AFTER: readonly SummaryRule<SharedLook>[] = [
  { key: "header_align", word: choice(ALIGNS) },
  { key: "header_color", word: colour("Fill") },
  { key: "header_font_color", word: colour("Font") },
  { key: "header_bold", word: ticked("Bold", "Not bold") },
  { key: "header_wrap", word: ticked("Wrap", "No wrap") },
]

/** What a Table's header or a Collection's labels changed from `start`, a new one's, with `between` (a Table's Direction) in its place. */
export const headerSummary = (widget: LookWidget, start: SharedLook, between: FoldSummary = []): FoldSummary => [
  ...changed<SharedLook>(widget, start, HEADER_FIRST),
  ...between,
  ...changed<SharedLook>(widget, start, HEADER_AFTER),
]

const FRAMED: readonly SummaryRule<SharedLook>[] = [
  { key: "frame_weight", word: choice(WEIGHTS) },
  { key: "frame_color", word: colour("Colour") },
]

/** No frame, or what the frame changed from `start`'s. */
export const frameSummary = (widget: LookWidget, start: SharedLook): FoldSummary =>
  widget.frame ? changed<SharedLook>(widget, start, FRAMED) : ["No frame"]

/** How many of the fields it shows have a look of their own, and how many have conditions. */
export function looksSummary(widget: LookWidget): FoldSummary {
  const looks = widget.fields.map((field) => columnLook(widget, field))
  const own = looks.filter(hasOwnLook).length
  const shown = looks.filter((look) => look.show_when.conditions.length > 0).length
  return [...(own > 0 ? [`${own} with a look`] : []), ...(shown > 0 ? [`${shown} with Show when`] : [])]
}

/** What a Chart's settings changed from a new Chart's: its type, what labels its rows, its legend and its ticks. */
export function chartSummary(form: FormSpec, widget: ChartWidget): FoldSummary {
  const rules: readonly SummaryRule<ChartOptions>[] = [
    { key: "chart_type", word: choice(CHART_TYPES) },
    {
      key: "category",
      word: (category) => {
        if (category === null) return "Row numbers"
        const found = fieldColumn(form, category)
        return `Rows by ${found === null ? "Missing column" : found.column.label || readableName(found.column.name)}`
      },
    },
    { key: "legend", word: (legend) => (legend === "none" ? "No legend" : `Legend ${choice(LEGENDS)(legend).toLowerCase()}`) },
    { key: "stacked", word: ticked("Stacked", "Not stacked") },
    { key: "orientation", word: (orientation) => (orientation === "horizontal" ? "Horizontal" : "Vertical") },
    { key: "data_labels", word: ticked("Data labels", "No data labels") },
  ]
  return changed(widget, CHART_OPTIONS, rules)
}
