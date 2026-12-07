/**
 * How a component looks on a sheet (specs/workbench): a Collection's fields as labelled
 * boxes and a Table's as the columns of a grid, drawn as its options say, a Chart's
 * plotted (`ChartBody`), a Heading as its text, a Text Box as its column's label over a box
 * taking lines of text (`TextBoxBody`), and an Import or an Export as a button
 * (`ButtonBody`). An input column takes the values the
 * sheet holds, none while building, as a new quote holds none, and the sample or the
 * underwriter app's quote in Preview, through the control its type calls for, marked when
 * the value breaks the column's rules; an output column is shaded and shows what pricing
 * those values gave its row, dimmed until the next answer. Pressing a cell types there.
 * It draws the fields `drawn` gives: in Preview those that show, while building every one.
 * A Table or a Collection the underwriter can close always has its title row, marked so
 * while building; in Preview the row opens and closes it (`fold`), and closed it is drawn
 * as that row alone, saying what has changed in it.
 */
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import { ChevronDown, ChevronRight, ChevronsDownUp } from "lucide-react"
import useWorkbenchViewStore from "../stores/useWorkbenchViewStore"
import { COLLAPSE_STARTS } from "../utils/sectionCollapse"
import { BLANK_THEME, isButton, widgetName, type Widget } from "../utils/workbenchForm"
import ChartBody from "./ChartBody"
import { FillNote } from "./SectionHeaders"
import { leaveField } from "./sheetInteractions"
import { ButtonBody } from "./sheet/ButtonBody"
import { FieldBoxes } from "./sheet/FieldBoxes"
import { LINE_WIDTH, type DrawnFields } from "./sheet/fieldCells"
import { FieldGrid } from "./sheet/FieldGrid"
import { HeadingBody } from "./sheet/HeadingBody"
import { TextBoxBody } from "./sheet/TextBoxBody"
import { sheetColours } from "./sheet/sheetColours"

/** A Table or a Collection the underwriter can close, in Preview: whether it is open, what its title row says while closed, and what its row does. */
export interface WidgetFold {
  open: boolean
  changed: number
  broken: number
  onToggle: () => void
}

export default function WidgetBody({ widget, drawn, problem = null, fold = null }: { widget: Widget; drawn: DrawnFields; problem?: string | null; fold?: WidgetFold | null }) {
  const previewing = useWorkbenchViewStore((s) => s.mode === "preview")
  const colours = sheetColours(useWorkbenchFormStore((s) => s.form?.theme ?? BLANK_THEME))
  if (widget.type === "heading") return <HeadingBody widget={widget} colours={colours} />
  if (widget.type === "textBox") return <TextBoxBody fields={drawn.fields} colours={colours} previewing={previewing} />
  if (isButton(widget)) return <ButtonBody widget={widget} colours={colours} previewing={previewing} problem={problem} />
  // A Table or a Collection without its frame sits on the sheet as its title and fields alone.
  const framed = widget.type === "chart" || widget.frame
  // A Table's or a Collection's frame, and the rule under its title, in its own colour and weight while it sets them.
  const frame = widget.type === "chart" ? colours.frame : (widget.frame_color ?? colours.frame)
  const frameWidth = widget.type === "chart" ? 1 : LINE_WIDTH[widget.frame_weight]
  const { fields } = drawn
  // A Table or a Collection the underwriter can close, or null.
  const folding = (widget.type === "tableInput" || widget.type === "collection") && widget.collapse !== "never" ? widget : null
  const closed = fold !== null && !fold.open
  const titleColour = colours.font ?? "var(--text-primary)"
  const muted = colours.font ?? "var(--text-secondary)"
  return (
    <div
      className={`flex h-full flex-col overflow-hidden ${framed ? "rounded-lg" : ""}`}
      style={framed ? { border: `${frameWidth}px solid ${frame}`, background: colours.background } : undefined}
    >
      {fold !== null && folding !== null ? (
        <button
          type="button"
          data-testid={`collapse-${widget.id}`}
          aria-expanded={fold.open}
          aria-label={widget.title || widgetName(widget)}
          aria-describedby={closed && (fold.changed > 0 || fold.broken > 0) ? `${widget.id}-fill` : undefined}
          onClick={(event) => {
            // What was typed into one of its cells commits before it closes.
            leaveField(event.currentTarget)
            fold.onToggle()
          }}
          className="focus-ring flex w-full shrink-0 cursor-pointer items-center gap-1.5 px-3 py-2 text-left text-xs font-semibold"
          style={{ borderBottom: closed ? undefined : `1px solid ${frame}`, color: titleColour }}
        >
          {fold.open ? <ChevronDown size={12} aria-hidden="true" className="shrink-0" style={{ color: muted }} /> : <ChevronRight size={12} aria-hidden="true" className="shrink-0" style={{ color: muted }} />}
          <span className="min-w-0 truncate">{widget.title}</span>
          {closed && (fold.changed > 0 || fold.broken > 0) && <FillNote id={`${widget.id}-fill`} fill={fold} colour={muted} />}
        </button>
      ) : folding !== null ? (
        // While building, the row it opens and closes by, marked with how it starts.
        <div className="flex items-center gap-1.5 px-3 py-2 text-xs font-semibold" style={{ borderBottom: `1px solid ${frame}`, color: titleColour }}>
          <span data-testid={`folds-${widget.id}`} title={COLLAPSE_STARTS[folding.collapse === "open" ? "open" : "closed"]} className="flex shrink-0" style={{ color: muted }}>
            <ChevronsDownUp size={12} aria-hidden="true" />
            <span className="sr-only">{COLLAPSE_STARTS[folding.collapse === "open" ? "open" : "closed"]}</span>
          </span>
          <span className="min-w-0 truncate">{folding.title}</span>
        </div>
      ) : (
        widget.title && (
          <div className="px-3 py-2 text-xs font-semibold" style={{ borderBottom: `1px solid ${frame}`, color: titleColour }}>
            {widget.title}
          </div>
        )
      )}
      {closed ? null : fields.length === 0 ? (
        // Fields are chosen while building: in Preview, which has no panel, it is its frame alone.
        previewing ? null : (
          <div
            className="m-3 grid flex-1 place-items-center rounded-md text-center text-[11px]"
            style={{ border: "1px dashed var(--border)", color: "var(--text-secondary)" }}
          >
            Choose its fields from the schema in the panel on the right
          </div>
        )
      ) : widget.type === "chart" ? (
        <ChartBody widget={widget} />
      ) : widget.type === "collection" ? (
        <FieldBoxes fields={fields} spacers={drawn.spacers} marks={drawn.marks} columns={widget.columns} options={widget} colours={colours} />
      ) : (
        <FieldGrid fields={fields} rowFields={drawn.rowFields} marks={drawn.marks} rows={widget.rows} options={widget} colours={colours} />
      )}
    </div>
  )
}
