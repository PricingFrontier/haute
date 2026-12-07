/** The showing sheet's own panel (specs/workbench). */
import { Trash2 } from "lucide-react"
import type { FormSpec, Page } from "../../api/types"
import { CommittedTextField, FIELD_CLASS, INPUT_STYLE, LabelledRow, NumberField } from "../../components/form"
import { confirmed } from "../../stores/useQuestionStore"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import { takesNothingTyped } from "../../utils/sheetVisibility"
import useWorkbenchViewStore from "../../stores/useWorkbenchViewStore"
import { leastSheetHeight, leastSheetWidth, sectionsHeight } from "../../utils/sheetGeometry"
import { pageWidgets, removePage, renamePage, setPageHeight, setPageShowWhen, setPageWidth } from "../../utils/workbenchForm"
import { ShowWhenEditor } from "../ShowWhenEditor"
import { Folds, Section } from "./Section"

/**
 * The showing sheet's panel: its title (a blank one kept out), when it shows, and in its
 * Layout fold, summarised as its width × its height, its width in
 * whole pixels, never under what its components reach, its height, its sections' heights
 * summed, set through its last section's, never under what that one's components reach,
 * and at its foot Delete sheet, asking first what goes with it and what stays
 * (`confirmed`), while it is not the only sheet.
 */
export function SheetSettings({ form, page }: { form: FormSpec; page: Page }) {
  const change = useWorkbenchFormStore((s) => s.change)
  const showPage = useWorkbenchViewStore((s) => s.showPage)
  const only = form.pages.length === 1
  const deleteSheet = async () => {
    const count = pageWidgets(page).length
    const going = count === 0 ? "Nothing is on it." : count === 1 ? "The component on it goes with it." : `The ${count} components on it go with it.`
    if (!(await confirmed({ title: `Delete "${page.title}"?`, text: `${going} The schema and the sample stay.`, confirm: "Delete", danger: true }))) return
    const remaining = form.pages.find((sheet) => sheet.id !== page.id)
    if (remaining === undefined) return
    change((spec) => removePage(spec, page.id))
    showPage(remaining.id)
  }
  const least = leastSheetWidth(pageWidgets(page))
  const leastHeight = leastSheetHeight(page.sections)
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto px-3 py-3 text-xs">
      <Section title="Title">
        <CommittedTextField
          aria-label="Sheet title"
          value={page.title}
          onCommit={(title) => {
            const trimmed = title.trim()
            if (trimmed) change((spec) => renamePage(spec, page.id, trimmed))
          }}
          className={`${FIELD_CLASS} w-full`}
          style={INPUT_STYLE}
        />
      </Section>
      <Section title="Show when">
        <ShowWhenEditor
          form={form}
          showWhen={page.show_when}
          priced={takesNothingTyped(form, page)}
          onChange={(next) => change((spec) => setPageShowWhen(spec, page.id, next))}
        />
      </Section>
      <Folds>
        <Section title="Layout" folds="sheet" summary={[`${page.width} × ${sectionsHeight(page.sections)} px`]}>
          <LabelledRow label="Width">
            <NumberField
              data-testid="sheet-width"
              integer required min={least} unit="pixels"
              value={page.width}
              onCommit={(width) => { if (width !== null) change((spec) => setPageWidth(spec, page.id, width)) }}
              containerClassName="w-20"
              className={`${FIELD_CLASS} w-full tabular-nums`}
              style={INPUT_STYLE}
              problemTestId="sheet-width-error"
              problemClassName="mt-0.5 block text-[10px] leading-snug"
            />
          </LabelledRow>
          <LabelledRow label="Height">
            <NumberField
              data-testid="sheet-height"
              integer required min={leastHeight} unit="pixels"
              value={sectionsHeight(page.sections)}
              onCommit={(height) => { if (height !== null) change((spec) => setPageHeight(spec, page.id, height)) }}
              containerClassName="w-20"
              className={`${FIELD_CLASS} w-full tabular-nums`}
              style={INPUT_STYLE}
              problemTestId="sheet-height-error"
              problemClassName="mt-0.5 block text-[10px] leading-snug"
            />
          </LabelledRow>
        </Section>
      </Folds>
      <div className="mt-auto pt-3" style={{ borderTop: "1px solid var(--border)" }}>
        <button
          type="button"
          disabled={only}
          title={only ? "The last sheet cannot be deleted" : undefined}
          onClick={() => void deleteSheet()}
          className="focus-ring inline-flex items-center gap-1 rounded px-1 py-0.5 -ml-1 text-[11px] font-medium hover-bg disabled:opacity-50"
          style={{ color: "var(--danger)" }}
        >
          <Trash2 size={11} aria-hidden="true" />
          Delete sheet
        </button>
      </div>
    </div>
  )
}
