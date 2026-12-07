/** A Table's, a Collection's or a Chart's panel, in its panes (specs/workbench). */
import { useState } from "react"
import type { CollectionWidget, FormSpec, SchemaColumn, SchemaTable, TableInputWidget } from "../../api/types"
import { CommittedTextField, ConfigCheckbox, FIELD_CLASS, INPUT_STYLE, LabelledRow, NumberField, SearchField } from "../../components/form"
import useCollapsedSet from "../../hooks/useCollapsedSet"
import PreviewPanelTabs, { type PreviewPanelTab } from "../../panels/PreviewPanelTabs"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import { COLLAPSE_CHOICES } from "../../utils/sectionCollapse"
import { takesNothingTyped } from "../../utils/sheetVisibility"
import useWorkbenchViewStore, { type WidgetPane } from "../../stores/useWorkbenchViewStore"
import { sheetColumns } from "../../utils/quoteIdentity"
import { chartGrain, COLLECTION_COLUMNS_MAX, fieldColumn, readableName, rowsShown, setTableRows, TABLE_OPTIONS, TABLE_ROWS_MAX, tableGrain, updateWidget, type FieldsWidget, type TableOptions } from "../../utils/workbenchForm"
import ChartSettings from "../ChartSettings"
import { columnMatches } from "../schema/schemaText"
import { ShowWhenEditor } from "../ShowWhenEditor"
import { WIDGET_KINDS } from "../widgetKinds"
import { CollectionLook } from "./CollectionLook"
import { ComponentNameField } from "./ComponentNameField"
import { FieldOrder } from "./FieldOrder"
import { changed, chartSummary, count, ticked, type FoldSummary, type SummaryRule } from "./foldSummary"
import { Folds, Section } from "./Section"
import { TableFields } from "./TableFields"
import { TableLook } from "./TableLook"

/** A Table's, a Collection's and a button's panes: the data it shows, or what it does, and how it shows. */
export const WIDGET_PANES = [
  { key: "config", label: "Config" },
  { key: "display", label: "Display" },
] as const satisfies readonly PreviewPanelTab<WidgetPane>[]

const TABLE_LAYOUT: readonly SummaryRule<TableOptions>[] = [
  { key: "fixed_rows", word: ticked("Fixed rows", "Rows not fixed") },
  { key: "transposed", word: ticked("Transposed", "Not transposed") },
]

/** A Table's or a Collection's Layout fold's summary: its rows, and whether fixed or transposed, or its columns. */
const layoutSummary = (widget: TableInputWidget | CollectionWidget): FoldSummary =>
  widget.type === "collection" ? [count(widget.columns, "column")] : [count(widget.rows, "row"), ...changed(widget, TABLE_OPTIONS, TABLE_LAYOUT)]

export function FieldsSettings({ form, widget }: { form: FormSpec; widget: FieldsWidget }) {
  const change = useWorkbenchFormStore((s) => s.change)
  const setSchemaOpen = useWorkbenchViewStore((s) => s.setSchemaOpen)
  const { collapsed, toggle: toggleCollapsed } = useCollapsedSet()
  // A Chart plots either kind of table; a Table and a Collection each show one.
  const rows = widget.type === "chart" ? null : rowsShown(widget)
  const tables = rows === null ? form.schema.tables : form.schema.tables.filter((table) => table.rows === rows)
  // The rows the fields already chosen fill: columns of tables that fill other rows cannot
  // share the grid. A key-less many-row table, for one, lines up with nothing else.
  const first = widget.fields.map((field) => fieldColumn(form, field)).find((shown) => shown?.table.rows === rows)
  const grain = widget.type === "chart" ? chartGrain(form.schema, widget) : first ? tableGrain(first.table) : null
  // The Fields' search, the panel's own: kept as its panes change, empty for the next component.
  const [search, setSearch] = useState("")
  const query = search.trim()
  const filtering = query !== ""
  // A column with no label is listed by its name made readable, which the search finds too.
  const matches = (column: SchemaColumn) => columnMatches(column, query) || readableName(column.name).toLowerCase().includes(query.toLowerCase())
  // While searched, the columns of a table the search matches, by name; null while it is not.
  const matched = (table: SchemaTable): ReadonlySet<string> | null =>
    filtering ? new Set(sheetColumns(table).filter(matches).map((column) => column.name)) : null
  const shownTables = tables.map((table) => ({ table, shown: matched(table) })).filter(({ shown }) => shown === null || shown.size > 0)

  const kind = WIDGET_KINDS[widget.type]
  // A Table's and a Collection's settings are in two panes, as Haute's node panel puts an
  // Explore node's in panes; a Chart's are one list.
  const paned = widget.type !== "chart"
  const pane = useWorkbenchViewStore((s) => s.widgetPanes[widget.id] ?? "config")
  const setWidgetPane = useWorkbenchViewStore((s) => s.setWidgetPane)
  const shows = (section: WidgetPane) => !paned || pane === section

  return (
    <>
      {paned && (
        <PreviewPanelTabs
          tabs={WIDGET_PANES}
          activeTab={pane}
          onChange={(next) => setWidgetPane(widget.id, next)}
          ariaLabel={`${kind.label} panes`}
          accentColor={kind.color}
          equalWidth
          idPrefix="component"
        />
      )}
      <div
        id={paned ? `component-${pane}-pane` : undefined}
        role={paned ? "tabpanel" : undefined}
        aria-labelledby={paned ? `component-${pane}-tab` : undefined}
        className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto px-3 py-3 text-xs"
      >
        {shows("config") && <ComponentNameField form={form} widget={widget} />}
        {shows("display") && (
          <Section title="Title">
            <CommittedTextField
              aria-label="Title"
              value={widget.title}
              placeholder="None"
              onCommit={(title) => change((spec) => updateWidget(spec, widget.id, { title }))}
              className={`${FIELD_CLASS} w-full`}
              style={INPUT_STYLE}
            />
          </Section>
        )}
        {shows("display") && (
          <Section title="Show when">
            <ShowWhenEditor
              form={form}
              showWhen={widget.show_when}
              priced={takesNothingTyped(form, widget)}
              onChange={(next) => change((spec) => updateWidget(spec, widget.id, { show_when: next }))}
            />
          </Section>
        )}
        {shows("display") && widget.type !== "chart" && (
          <Section title="Collapse">
            <select
              aria-label="Collapse"
              value={widget.collapse}
              onChange={(event) => {
                const collapse = event.target.value as typeof widget.collapse
                if (collapse !== widget.collapse) change((spec) => updateWidget(spec, widget.id, { collapse }))
              }}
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
        )}
        {shows("display") && widget.type !== "chart" && widget.fields.length > 0 && (
          <Folds>
            <Section title="Layout" folds={widget.type} summary={layoutSummary(widget)}>
              <LabelledRow label={widget.type === "collection" ? "Columns" : "Rows"}>
                {widget.type === "collection" ? (
                  <NumberField
                    data-testid="widget-columns"
                    integer required min={1} max={COLLECTION_COLUMNS_MAX}
                    value={widget.columns}
                    onCommit={(columns) => { if (columns !== null) change((spec) => updateWidget(spec, widget.id, { columns })) }}
                    containerClassName="w-16"
                    className={`${FIELD_CLASS} w-full tabular-nums`}
                    style={INPUT_STYLE}
                    problemTestId="widget-columns-error"
                    problemClassName="mt-0.5 block text-[10px] leading-snug"
                  />
                ) : (
                  <NumberField
                    data-testid="widget-rows"
                    integer required min={1} max={TABLE_ROWS_MAX}
                    value={widget.rows}
                    onCommit={(rows) => { if (rows !== null) change((spec) => setTableRows(spec, widget.id, rows)) }}
                    containerClassName="w-16"
                    className={`${FIELD_CLASS} w-full tabular-nums`}
                    style={INPUT_STYLE}
                    problemTestId="widget-rows-error"
                    problemClassName="mt-0.5 block text-[10px] leading-snug"
                  />
                )}
              </LabelledRow>
              {widget.type === "tableInput" && (
                <LabelledRow>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                    <ConfigCheckbox
                      label="Fixed rows"
                      checked={widget.fixed_rows}
                      onChange={(fixed_rows) => change((spec) => updateWidget(spec, widget.id, { fixed_rows }))}
                    />
                    <ConfigCheckbox
                      label="Transposed"
                      checked={widget.transposed}
                      onChange={(transposed) => change((spec) => updateWidget(spec, widget.id, { transposed }))}
                    />
                  </div>
                </LabelledRow>
              )}
            </Section>
            {widget.type === "tableInput" ? <TableLook form={form} widget={widget} /> : <CollectionLook form={form} widget={widget} />}
          </Folds>
        )}
        {widget.type === "chart" && widget.fields.length > 0 && (
          <Folds>
            <Section title="Chart" folds="chart" summary={chartSummary(form, widget)}>
              <ChartSettings form={form} widget={widget} />
            </Section>
          </Folds>
        )}
        {shows("config") && widget.fields.length > 0 && (
          <Section title="Order">
            <FieldOrder form={form} widget={widget} />
          </Section>
        )}
        {shows("config") && (
          <Section title="Fields" aside={`${widget.fields.length} shown`}>
            {tables.length === 0 ? (
              <p style={{ color: "var(--text-muted)" }}>
                The schema has no {rows === null ? "" : rows === "one" ? "one-row " : "many-row "}tables yet.{" "}
                <button type="button" onClick={() => setSchemaOpen(true)} className="quiet-action focus-ring rounded">
                  Open the schema
                </button>
              </p>
            ) : (
              <>
                <SearchField value={search} onChange={setSearch} label="Search fields" />
                {shownTables.length === 0 && <p style={{ color: "var(--text-muted)" }}>No fields match</p>}
                {shownTables.map(({ table, shown }) => (
                  <TableFields
                    key={table.name}
                    widget={widget}
                    table={table}
                    usable={grain === null || tableGrain(table) === grain}
                    plots={widget.type === "chart"}
                    matched={shown}
                    collapsed={!filtering && collapsed.has(table.name)}
                    onToggle={() => toggleCollapsed(table.name)}
                  />
                ))}
              </>
            )}
          </Section>
        )}
      </div>
    </>
  )
}
