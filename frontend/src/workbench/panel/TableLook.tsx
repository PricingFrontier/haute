/** A Table's look in its Display pane: its text and rows, its header, its lines, its frame and each column's own look, each a fold (specs/workbench). */
import type { FormSpec, TableInputWidget } from "../../api/types"
import { ConfigCheckbox, LabelledRow, SelectRow } from "../../components/form"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import { TABLE_OPTIONS, updateWidget, type TableOptions } from "../../utils/workbenchForm"
import { ColourRow } from "./ColourRow"
import { changed, choice, colour, frameSummary, headerSummary, looksSummary, pixels, ticked, type SummaryRule } from "./foldSummary"
import { DENSITIES, DIRECTIONS, GRIDLINES, STYLES, TEXT_SIZES, WEIGHTS } from "./lookChoices"
import { ColumnLooks, FrameRows, HeaderRows } from "./lookParts"
import { Section } from "./Section"

/** What a Table's columns' looks call their label and their values. */
const COLUMN_HEADINGS = { label: "Header", values: "Cells" }

const TEXT_AND_ROWS: readonly SummaryRule<TableOptions>[] = [
  { key: "density", word: choice(DENSITIES) },
  { key: "font_size", word: pixels },
  { key: "row_numbers", word: ticked("Row numbers", "No row numbers") },
  { key: "groups", word: ticked("Groups", "No groups") },
  { key: "striped", word: ticked("Striped rows", "No stripes") },
]

const DIRECTION: readonly SummaryRule<TableOptions>[] = [{ key: "header_orientation", word: choice(DIRECTIONS) }]

const LINES: readonly SummaryRule<TableOptions>[] = [
  { key: "gridlines", word: (gridlines) => (gridlines === "none" ? "No gridlines" : choice(GRIDLINES)(gridlines)) },
  { key: "grid_style", word: choice(STYLES) },
  { key: "grid_weight", word: choice(WEIGHTS) },
  { key: "grid_color", word: colour("Colour") },
]

/**
 * A Table's Text and rows, Header, Lines, Frame and Columns, each a fold: its density, its
 * text's size, row numbers, groups and stripes; its header's case, size, direction, place,
 * fill, font, weight and wrapping; its lines' gridlines, style, weight and colour; whether
 * it is framed, and the frame's weight and colour; and its columns, each opened to its own
 * look, with no width while transposed.
 */
export function TableLook({ form, widget }: { form: FormSpec; widget: TableInputWidget }) {
  const change = useWorkbenchFormStore((s) => s.change)
  const set = (patch: Partial<TableOptions>) => change((spec) => updateWidget(spec, widget.id, patch))
  return (
    <>
      <Section title="Text and rows" folds="tableInput" summary={changed(widget, TABLE_OPTIONS, TEXT_AND_ROWS)}>
        <SelectRow label="Density" value={widget.density} choices={DENSITIES} onChange={(density) => set({ density })} />
        <SelectRow label="Text size" value={String(widget.font_size)} choices={TEXT_SIZES} onChange={(size) => set({ font_size: Number(size) as TableOptions["font_size"] })} />
        <LabelledRow>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <ConfigCheckbox label="Row numbers" checked={widget.row_numbers} onChange={(row_numbers) => set({ row_numbers })} />
            <ConfigCheckbox label="Groups" checked={widget.groups} onChange={(groups) => set({ groups })} />
            <ConfigCheckbox label="Striped rows" checked={widget.striped} onChange={(striped) => set({ striped })} />
          </div>
        </LabelledRow>
      </Section>
      <Section title="Header" folds="tableInput" summary={headerSummary(widget, TABLE_OPTIONS, changed(widget, TABLE_OPTIONS, DIRECTION))}>
        <HeaderRows widget={widget} name="the header's">
          <SelectRow label="Direction" value={widget.header_orientation} choices={DIRECTIONS} onChange={(header_orientation) => set({ header_orientation })} />
        </HeaderRows>
      </Section>
      <Section title="Lines" folds="tableInput" summary={changed(widget, TABLE_OPTIONS, LINES)}>
        <SelectRow label="Gridlines" value={widget.gridlines} choices={GRIDLINES} onChange={(gridlines) => set({ gridlines })} />
        <SelectRow label="Style" value={widget.grid_style} choices={STYLES} onChange={(grid_style) => set({ grid_style })} />
        <SelectRow label="Weight" value={widget.grid_weight} choices={WEIGHTS} onChange={(grid_weight) => set({ grid_weight })} />
        <ColourRow
          beside
          label="Colour"
          name="the lines"
          value={widget.grid_color}
          update={(spec, grid_color) => updateWidget(spec, widget.id, { grid_color })}
        />
      </Section>
      <Section title="Frame" folds="tableInput" summary={frameSummary(widget, TABLE_OPTIONS)}>
        <FrameRows widget={widget} />
      </Section>
      <Section title="Columns" folds="tableInput" summary={looksSummary(widget)}>
        <ColumnLooks form={form} widget={widget} headings={COLUMN_HEADINGS} sized={!widget.transposed} />
      </Section>
    </>
  )
}
