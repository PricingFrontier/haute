/** A section's own panel (specs/workbench). */
import { Trash2 } from "lucide-react"
import type { FormSpec, Page, Section as SheetSection } from "../../api/types"
import { CommittedTextField, FIELD_CLASS, INPUT_STYLE, LabelledRow, NumberField, QuietAction } from "../../components/form"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import { takesNothingTyped } from "../../utils/sheetVisibility"
import useWorkbenchViewStore from "../../stores/useWorkbenchViewStore"
import { COLLAPSE_CHOICES } from "../../utils/sectionCollapse"
import { leastSectionHeight } from "../../utils/sheetGeometry"
import { addSection, createSection, fitSection, formPartIds, renameSection, setSectionCollapse, setSectionDescription, setSectionHeight, setSectionShowWhen } from "../../utils/workbenchForm"
import { deleteSection } from "../sheetInteractions"
import { ShowWhenEditor } from "../ShowWhenEditor"
import { pixels } from "./foldSummary"
import { Folds, Section } from "./Section"

/**
 * A section's panel: its title (a blank one kept out), when it shows, whether the
 * underwriter can close it and how it starts, with the description on its bar while they
 * can, in its Layout fold its height in whole
 * pixels, never under what its components reach, with Fit, and adding a section under it
 * or deleting it, asking first when components are in it, while it is not the sheet's only
 * section.
 */
export function SectionSettings({ form, page, section, index }: { form: FormSpec; page: Page; section: SheetSection; index: number }) {
  const change = useWorkbenchFormStore((s) => s.change)
  const selectSection = useWorkbenchViewStore((s) => s.selectSection)
  const least = leastSectionHeight(section.widgets)
  const addBelow = () => {
    const form = useWorkbenchFormStore.getState().form
    const added = createSection(page, undefined, form === null ? [] : formPartIds(form))
    change((spec) => addSection(spec, page.id, added, index + 1))
    selectSection(added.id)
  }
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto px-3 py-3 text-xs">
      <Section title="Title">
        <CommittedTextField
          aria-label="Section title"
          value={section.title}
          onCommit={(title) => {
            const trimmed = title.trim()
            if (trimmed) change((spec) => renameSection(spec, section.id, trimmed))
          }}
          className={`${FIELD_CLASS} w-full`}
          style={INPUT_STYLE}
        />
      </Section>
      <Section title="Show when">
        <ShowWhenEditor
          form={form}
          showWhen={section.show_when}
          priced={takesNothingTyped(form, section)}
          onChange={(next) => change((spec) => setSectionShowWhen(spec, section.id, next))}
        />
      </Section>
      <Section title="Collapse">
        <select
          aria-label="Collapse"
          value={section.collapse}
          onChange={(event) => change((spec) => setSectionCollapse(spec, section.id, event.target.value as SheetSection["collapse"]))}
          className={`${FIELD_CLASS} w-full`}
          style={INPUT_STYLE}
        >
          {COLLAPSE_CHOICES.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </Section>
      {section.collapse !== "never" && (
        <Section title="Description">
          <CommittedTextField
            aria-label="Section description"
            value={section.description}
            placeholder="None"
            onCommit={(description) => change((spec) => setSectionDescription(spec, section.id, description))}
            className={`${FIELD_CLASS} w-full`}
            style={INPUT_STYLE}
          />
        </Section>
      )}
      <Folds>
        <Section title="Layout" folds="section" summary={[pixels(section.height)]}>
          <div className="flex items-start gap-2">
            <LabelledRow label="Height">
              <NumberField
                data-testid="section-height"
                integer required min={least} unit="pixels"
                value={section.height}
                onCommit={(height) => { if (height !== null) change((spec) => setSectionHeight(spec, section.id, height)) }}
                containerClassName="w-20"
                className={`${FIELD_CLASS} w-full tabular-nums`}
                style={INPUT_STYLE}
                problemTestId="section-height-error"
                problemClassName="mt-0.5 block text-[10px] leading-snug"
              />
            </LabelledRow>
            <button
              type="button"
              onClick={() => change((spec) => fitSection(spec, section.id))}
              title="Fit the section to its components"
              className="quiet-action focus-ring rounded px-1.5 py-1 text-[11px] font-medium"
            >
              Fit
            </button>
          </div>
        </Section>
      </Folds>
      <div className="flex flex-col items-start gap-1">
        <QuietAction onClick={addBelow}>Add section below</QuietAction>
        <button
          type="button"
          disabled={page.sections.length === 1}
          title={page.sections.length === 1 ? "A sheet keeps at least one section" : undefined}
          onClick={() => void deleteSection(page, section)}
          className="focus-ring inline-flex items-center gap-1 rounded px-1 py-0.5 -ml-1 text-[11px] font-medium hover-bg disabled:opacity-50"
          style={{ color: "var(--danger)" }}
        >
          <Trash2 size={11} aria-hidden="true" />
          Delete section
        </button>
      </div>
    </div>
  )
}
