/** A Collection's look in its Display pane: its text and spacing, its labels, its boxes, its frame and each field's own look, each a fold (specs/workbench). */
import type { CollectionWidget, FormSpec } from "../../api/types"
import { SelectRow } from "../../components/form"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import { COLLECTION_OPTIONS, updateWidget, type CollectionOptions } from "../../utils/workbenchForm"
import { ColourRow } from "./ColourRow"
import { changed, choice, colour, frameSummary, headerSummary, looksSummary, pixels, type SummaryRule } from "./foldSummary"
import { ALIGNS, DENSITIES, POSITIONS, STYLES, TEXT_SIZES, WEIGHTS } from "./lookChoices"
import { ColumnLooks, FrameRows, HeaderRows, WidthRow } from "./lookParts"
import { Section } from "./Section"

/** What a Collection's fields' looks call their label and their values. */
const FIELD_HEADINGS = { label: "Label", values: "Box" }

const TEXT_AND_SPACING: readonly SummaryRule<CollectionOptions>[] = [
  { key: "density", word: choice(DENSITIES) },
  { key: "font_size", word: pixels },
]

const POSITION: readonly SummaryRule<CollectionOptions>[] = [{ key: "labels", word: choice(POSITIONS) }]
const LABEL_WIDTH: readonly SummaryRule<CollectionOptions>[] = [{ key: "label_width", word: (width) => (width === null ? "Auto width" : `${width} % wide`) }]

const BOXES: readonly SummaryRule<CollectionOptions>[] = [
  { key: "box_style", word: choice(STYLES) },
  { key: "box_weight", word: choice(WEIGHTS) },
  { key: "box_color", word: colour("Colour") },
  { key: "box_align", word: choice(ALIGNS) },
  { key: "box_width", word: (width) => (width === null ? "Auto width" : `${pixels(width)} wide`) },
]

/**
 * A Collection's Text and spacing, Labels, Boxes, Frame and Fields, each a fold, as a
 * Table's are set: its density and its text's size; its labels' position, their width while
 * beside their boxes, their case, size, place, fill, font, weight and wrapping; its boxes'
 * borders' style, weight and colour, where their values sit and their width; whether it is
 * framed, and the frame's weight and colour; and its fields, each opened to its own look.
 */
export function CollectionLook({ form, widget }: { form: FormSpec; widget: CollectionWidget }) {
  const change = useWorkbenchFormStore((s) => s.change)
  const set = (patch: Partial<CollectionOptions>) => change((spec) => updateWidget(spec, widget.id, patch))
  const beside = widget.labels === "beside"
  const labels = [...changed(widget, COLLECTION_OPTIONS, POSITION), ...(beside ? changed(widget, COLLECTION_OPTIONS, LABEL_WIDTH) : []), ...headerSummary(widget, COLLECTION_OPTIONS)]
  return (
    <>
      <Section title="Text and spacing" folds="collection" summary={changed(widget, COLLECTION_OPTIONS, TEXT_AND_SPACING)}>
        <SelectRow label="Density" value={widget.density} choices={DENSITIES} onChange={(density) => set({ density })} />
        <SelectRow label="Text size" value={String(widget.font_size)} choices={TEXT_SIZES} onChange={(size) => set({ font_size: Number(size) as CollectionOptions["font_size"] })} />
      </Section>
      <Section title="Labels" folds="collection" summary={labels}>
        <SelectRow label="Position" value={widget.labels} choices={POSITIONS} onChange={(labels) => set({ labels })} />
        {beside && <WidthRow share testId="label-width" value={widget.label_width} onCommit={(label_width) => set({ label_width })} />}
        <HeaderRows widget={widget} name="the labels'" />
      </Section>
      <Section title="Boxes" folds="collection" summary={changed(widget, COLLECTION_OPTIONS, BOXES)}>
        <SelectRow label="Style" value={widget.box_style} choices={STYLES} onChange={(box_style) => set({ box_style })} />
        <SelectRow label="Weight" value={widget.box_weight} choices={WEIGHTS} onChange={(box_weight) => set({ box_weight })} />
        <ColourRow beside label="Colour" name="the boxes" value={widget.box_color} update={(spec, box_color) => updateWidget(spec, widget.id, { box_color })} />
        <SelectRow label="Align" value={widget.box_align} choices={ALIGNS} onChange={(box_align) => set({ box_align })} />
        <WidthRow testId="box-width" value={widget.box_width} onCommit={(box_width) => set({ box_width })} />
      </Section>
      <Section title="Frame" folds="collection" summary={frameSummary(widget, COLLECTION_OPTIONS)}>
        <FrameRows widget={widget} />
      </Section>
      <Section title="Fields" folds="collection" summary={looksSummary(widget)}>
        <ColumnLooks form={form} widget={widget} headings={FIELD_HEADINGS} sized />
      </Section>
    </>
  )
}
