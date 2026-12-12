# Frontend Node Editors — Low-Level Specification

## Module map

| File | Responsibility |
| --- | --- |
| `frontend/src/panels/NodePanel.tsx` | Composes the selected-node panel and memoised per-edge `InputSource` list. Its tab strip names a Rating Step's config tab Tables and adds a Combined tab after it, each showing that part of the one mounted Rating Step editor. Its recovery inspector, generic tab strip, schema-warning banner, notes (the previewed node's `_notes`, one line each), and editor body are pure local view components; scoped UI transitions are delegated to `useNodePanelSession`, and editor routing to `NodeConfigEditor`. |
| `frontend/src/panels/useRecordedNodeColumns.ts` | The node's own columns for the Polars panes' code columns: `_availableColumns` while `_columnsSource` is the active source, kept (with one identity for equal content) through a cleared stash while the node's config differs only in `code` or `steps` (other values compared by identity); any other config change or a source switch drops the kept columns, and going back to that source or those settings does not restore them. |
| `frontend/src/panels/useNodePanelSession.ts` | The single module authority for scoped panel UI: a node-keyed reducer owns the active generic tab and dismissed schema-warning identity, while its label-keyed rename session owns pending/error/request-generation state. Keyed scope replacement exposes defaults in the replacement render; asynchronous rename completions apply only while the initiating label session remains mounted and current. A label failing the shared name-shape check (`nodeNameIssue`) is refused inline without a request; a valid one is sent trimmed. |
| `frontend/src/panels/NodeConfigEditor.tsx` | The one per-type editor dispatch: a pure router over node type and supplied graph/config callbacks that owns no node-switch lifecycle state. It passes the document's input-binding violations (`inputBindingViolations`, empty in the comparison view) to the API Input editor, as each frame label's messages for this node (`frameViolationMessages`, `frontend/src/utils/inputBindingViolations.ts`; a request input is a document-wide singleton, so its node id finds it), and to the submodel port editor. Its `readOnly` mode serves the comparison view: node types without a read-only editor (Explore, Edge Join, submodel port, unknown) render a plain config dump, and the Polars editor gets no replace-config callback, so its step/code switch stays disabled. |
| `frontend/src/utils/inputBindingViolations.ts` | `frameViolationMessages` and `portViolationMessages`: of the document's input-binding violations, the messages each frame label of one request input, or each public input port of one definition, names (every consumer's together), for the API Input editor and the drilled Input inspector. |
| `frontend/src/components/PipelineRepairDialog.tsx` | [frontend-graph-canvas](../frontend-graph-canvas/low-level.md)-owned confirmation UI for the remove, update, reset and recover actions, invoked from the unavailable-node inspector. |
| `frontend/src/panels/PreviewPanelTabs.tsx` | Generic ARIA tab strip owned by [frontend-preview-explore](../frontend-preview-explore/low-level.md) and used by the node panel for algorithm-specific modelling panes and the active-training indicator. |
| `frontend/src/panels/NodePalette.tsx` | Renders draggable node templates in `haute-ui`'s palette shell (`PaletteColumn`, and `PaletteHeader` titled "Nodes" with the minimiser), each a `PaletteItem` in its node group's colour. A singleton type already in the graph is disabled: faded, `aria-disabled` and not draggable; the two request inputs share one slot and the two response nodes another, so either of a pair disables both. While the project's workbench is enabled the palette shows the Workbench Input in the Quote Input's place and the Workbench Output in the Quote Response's, each dragged with its plain default config, since its ports are the tables the workbench store fetched. |
| `frontend/src/panels/LazyNodeEditors.tsx` | Central dynamic-import registry and loading boundaries for editor bodies. |
| `frontend/src/panels/PanelShell.tsx` | Right-panel shell used by node, global-constants and utility authoring views: haute-ui's `SidePanel` and its header, the width kept in the UI store and shared by every panel. A shell with no stored width chooses 50% of the available space when it mounts and keeps that established width across unrelated rerenders and viewport changes; an explicit drag updates the shared stored width. |
| `frontend/src/components/ReadOnlyNodeConfig.tsx`, `frontend/src/components/FramesTable.tsx`, `frontend/src/components/KeyPickerModal.tsx` | Inert configuration (`NodeConfigEditor` in read-only mode with no-op callbacks, empty graph context and default panes, a Rating Step showing its tables and combined outputs together), API-frame rows and reusable API-input key picker. |
| `frontend/src/panels/editors/_shared.tsx` | Shared editor types (imported from here: the editors have no barrel, and the node panel reaches each editor through its lazy import), styles (`INPUT_STYLE` the form kit's), file browser (nullable directory size, numeric file-size rendering; one listing answer per open folder, its items and error together, so a folder returned to from the listing cache shows its files and never the error of a folder left; an icon-only Up button named "Up one folder"), schema preview and the input-source bar (chips keyed by edge id, showing each edge's input name — the code argument — with the source node named in the tooltip). |
| `frontend/src/components/ColumnTable.tsx` | Reusable column-selection table. |
| `frontend/src/utils/dataInputMode.ts` | Shared `dataInputIsDirect` derivation mirroring the backend's `data_input_is_direct`; drives the Data Input editor's cache surface and [frontend-graph-canvas](../frontend-graph-canvas/low-level.md)'s `ensureInputSnapshots` orchestration. |
| `frontend/src/panels/editors/CodeEditor.tsx`, `frontend/src/panels/editors/CodeMirrorEditor.tsx`, `frontend/src/panels/editors/shared/PolarsCodePanel.tsx`, `frontend/src/panels/editors/shared/SteppedCodePane.tsx`, `frontend/src/panels/editors/shared/PathPickerField.tsx` | Code-editor wrappers (`CodeMirrorEditor` reports a local edit once typing pauses, 150 ms, and at once on blur and unmount; an edit clears the error-line mark, and the mark is set again with each run's result, `errorRevision` (the result itself, from App's preview data), so a repeat error on the same line is marked again; with `reportEachChange` it reports every change at once, for an owner that saves only when asked; a changed `defaultValue` other than the text it last reported replaces the open text in place, keeping the editor's undo history, and drops an edit not yet reported, as the stored value wins for every field; an edit not yet reported is an open draft of the shared draft's (`openEdit`), committed by a save), Polars-specific panel, the shared stepped-code pane (step builder while `config.steps` is a list, otherwise the code box with the discard notice; takes the start mode and the eligible step input names), and the shared selected-path picker. |
| `frontend/src/panels/editors/ConstantEditor.tsx`, `frontend/src/panels/editors/constantNames.ts`, `frontend/src/panels/editors/TransformEditor.tsx`, `frontend/src/panels/editors/EdgeJoinEditor.tsx`, `frontend/src/panels/editors/LiveSwitchEditor.tsx`, `frontend/src/panels/editors/ScenarioExpanderEditor.tsx` | Editors for scalar, transform, join, conditional-switch and scenario nodes. `ConstantEditor` edits each name through `ValidatedTextField`, refusing an empty name ("Enter a name") and a name another row uses (`duplicateConstantNames`, in `constantNames.ts`, marks every row of a repeated name) and adding `nextConstantName`, the first free `constant_<n>`. `TransformEditor` is the `SteppedCodePane` in `input` mode with the transform's code hint and starter code. `EdgeJoinEditor` exposes fixed canvas-derived base/join roles, atomic swap, the seven supported join modes, mutually exclusive same-name/asymmetric key forms, and advanced Polars options. `ScenarioExpanderEditor`'s Steps is a `ValidatedTextField` holding the backend's `scenario_step_count` rule: anything but a whole number of at least 1 (`0`, `abc`, `2.7`, blank) keeps its draft and says "Steps must be a whole number of at least 1.", writing nothing, and a saved count the backend refuses shows the same message. |
| `frontend/src/panels/editors/polarsSteps/types.ts`, `frontend/src/panels/editors/polarsSteps/catalogue.ts`, `frontend/src/panels/editors/polarsSteps/summary.ts`, `frontend/src/panels/editors/polarsSteps/derivedColumns.ts` | Browser mirror of the low-code step schema (`readSteps`); the step catalogue (kinds, closed vocabularies mirrored from `haute._polars_steps` and held equal by `tests/test_polars_steps_catalogue.py`, default steps, the persisted-step shape check, `stepDisplayLabel`, variables in scope); `summaryParts`/`summarizeStep`, the card summaries as parts (column chips, coloured values, muted operator words, placeholders and prompts) and as plain text, printing values and formulas through `formula.ts`; and `columnsAtEachStep`/`columnsBeforeStep`, the start input's columns carried through every earlier step with each column's type where known and whether the list is complete (every column that can exist) and exact (nothing else); after a `free_code` step the list is the columns the free-code columns endpoint resolved for that step (`ColumnSource.freeCode`, keyed by step id): complete and exact in `input` mode, suggestions only in `frame` mode, and empty and incomplete while unresolved; `joinColumns` (Polars' join output names, pinned by the shared `__tests__/fixtures/joinOutputs.json` that `tests/test_polars_steps_catalogue.py` checks against Polars), `columnsReadBy`/`unknownColumnsOf` for a collapsed card's unknown names, and `columnChange` for its column-change note. |
| `frontend/src/panels/editors/polarsSteps/calculations.ts` | The calculations an Add column step is computed as, General and in the function sections Number, Text and Dates (`stepSection` names the section a function step keeps, and so its Function list): each with its name (a card's title), an optional qualifier shown in the list, and the new expression it starts; the type conversions and `fill_null` are left out, staying formula functions. `calculationOf` names the calculation an expression is (a typed formula, or a hidden function a formula can express, is the Formula), `calculationExpr` the expression a calculation starts from the previous one (carrying its computed value and same-kind arguments), and `stepTitle`/`stepIcon` a card's title and icon. |
| `frontend/src/panels/editors/polarsSteps/stepSchema.ts`, `frontend/src/panels/editors/polarsSteps/stepIcons.ts`, `frontend/src/panels/editors/polarsSteps/codeHighlight.ts` | `StepSchemaContext`: what a step's column fields know about the data there (each name's type or `new`, whether a name exists when the columns are complete, the closest known name), provided once per form and overridden by fields that list something else; the icon of each step kind and of each Add column calculation, shared by the `Add step` chooser and the card header; and `highlightPython`, the generated-code panel's static highlighting with code mode's parser and colour tokens. |
| `frontend/src/panels/editors/polarsSteps/completion.ts`, `frontend/src/panels/editors/polarsSteps/useCompletionList.ts`, `frontend/src/panels/editors/shared/useRowKeys.ts`, `frontend/src/utils/rowKeys.ts`, `frontend/src/panels/editors/shared/GridCell.tsx` | `completionMatches`: the case-insensitive prefix matcher behind every column-name completion list in the step editor (given order kept, exact match and chips already present left out, every match listed, so the list scrolls when they outgrow it; every name for an empty prefix); and `useCompletionList`, the one keyboard and ARIA state machine shared by the column boxes and the formula box over `Completion` entries (value, label, note, mark): focus opens the list with nothing active, typing makes the first entry active unless the text is already an exact name, Up/Down move, Tab and Enter accept only an active entry (otherwise they are left to the box), Escape closes; and `useRowKeys`, stable keys for a list's rows (`utils/rowKeys.ts`, the pure rule the Banding stash and the Output editor's Inferred pills use too): the list writes through it, saying what its write does (an edit, an addition, a removal, a move, or any reshaping as the row each row was), and a row keeps its key only when the rows that come back are the ones that write produced; any other change (an undo, a redo, a sync frame), of the same length or not, gives every row a new key, so its drafts and remembered values start afresh rather than pass to another row. `GridCell` is a grid's text cell on the shared draft, owned by its row's key, whose Enter a grid can take over to commit the cell and add a row in one update; both Banding grids key their rows with `useRowKeys` and use it, so no row key is written into the config. |
| `frontend/src/panels/editors/constantCompletion.ts` | Completion of global-constant names after `global_constants.` in code editors: `constantCompletions` (each valid constant with its type and its value for the active source, or `missing`) and `constantCompletionSource`; the CodeMirror editor adds it beside the column completion. |
| `frontend/src/panels/editors/polarsSteps/useFittingConstants.ts` | `useFittingConstants(types)`, the valid constant names whose type a slot takes, from the graph store, and `ALL_CONSTANT_TYPES`. |
| `frontend/src/panels/editors/polarsSteps/formula.ts` | Formula text for the step builder: `parseFormula` (tokens, Python precedence with right-associative `**`, brackets, unary minus, columns and backticked names, earlier variables, quoted text, `true`/`false`/`null`, `date('...')`, catalogue functions in any case with typed arguments (a plain value or a constant, or any formula for clip's bounds, fill_null's value and divide's divisor), `sum_horizontal` and `coalesce` over two or more formulas, a global constant by its bare name or as `global_constants.<name>`, as an operand or argument (the form passes only the constants that share no column's name at the step, so a bare name is an earlier variable, then a column, then a constant, and a constant is printed bare where that reads back as it), the kept text spelling them as the catalogue does) into the nested expression schema with plain-English `FormulaError` messages carrying the position where reading stopped, `formulaText` back to text with brackets only where re-parsing needs them, or null for expressions text cannot express, and `callAtCaret`, the catalogue call and argument the caret is in. |
| `frontend/src/panels/editors/polarsSteps/useRenderedSteps.ts` | Debounced, revision-tagged call to the step render endpoint with the surface's start mode, eligible input names and the global constants the steps read (so the render checks their Constant operands): stale responses are ignored, the last good code survives a pending render, and a successful render for the current revision reports its code to the caller at once. Only then, and only when the list has a free-code step, it asks the free-code columns endpoint (`resolveFreeCodeColumns`) for the same steps with the node id and the columns the editor knows (each input's, and the frame's in `frame` mode), under the same revision tag and abort signal, so the code never waits on a snippet; a list without free code clears the resolved columns without a request, and a failed columns request gives each free-code step the failure as its reason. The columns resolved after each free-code step (`freeCode`, by the id of the step the request carried at that index, columns or the reason they are unknown) stay in use, through pending and failed renders alike, for as long as the steps up to that free-code step, the known columns, the active source and the values of the constants the steps read are the ones that request carried (the columns request carries those constants, their load error and the source); the editor passes the resolved ones into the column model and shows a reason as a muted note on the collapsed free-code card. The node id comes from the node panel through a required node-id prop on the Transform and Explore code editors, the stepped-code pane and the step builder. |
| `frontend/src/panels/editors/polarsSteps/PolarsStepsEditor.tsx`, `frontend/src/panels/editors/polarsSteps/StepCard.tsx`, `frontend/src/panels/editors/polarsSteps/AddStepMenu.tsx`, `frontend/src/panels/editors/polarsSteps/GeneratedCodePanel.tsx` | The step builder: start card (the input selector in `input` mode; none in `frame` mode), numbered accordion step cards (header with chevron, muted number, the step's icon and title from `stepTitle`/`stepIcon`, the summary parts and column-change note under the title, three fixed action slots, Alt+arrow moves, notes for unknown columns and what a step needs, validation or execution badges), the key boundary that keeps the canvas's graph shortcuts out of the editor, focus moving into a new card's first field, the `Add step` chooser (sectioned entries, each a step kind with an optional preset that `addStep` applies to the new step, and while a query is typed one ranked list of at most ten hits over the entries, the other calculations, the window aggregates and the Change types presets, each naming the step it adds where that is not its own name; join and concat withheld while no input name is eligible), empty and zero-input states, the locked, highlighted, line-numbered generated-code panel (lines linked to cards both ways, fade after 400 ms of pending, stale code dimmed with a neutral note of what is unfinished, "Go to error" for a render or run failure on a step), and no switch to code: a Free code step holds hand-written code. The editor passes each input's columns (carried on `InputSource.columns` from the node panel) into the column model. |
| `frontend/src/panels/editors/polarsSteps/numberSpelling.ts` | A step's number as it was written (codegen structured syntax boundary, "A number's `text`"): `numberSpelling` (a number literal's text as the server writes it), `typedSpelling` (a typed number's text as a literal), `slotSpelling` (that text in a slot of whole numbers or of any number, a spelling that is not whole dropped in the first), `arrivedRendering` (how the server writes a number this browser sends, given no spelling, held to the server's by `__tests__/fixtures/numberRenderings.json`), `spelledNumber` (a number literal carrying its `text` exactly when the server would write it otherwise), `asMember` (a literal as a member of a list of whole numbers, floats or decimals) and `numberShown`; the number field, the membership list and the formula reader make their number literals through it, so a typed `1.0` is written `1.0`. |
| `frontend/src/panels/editors/polarsSteps/fields.tsx`, `frontend/src/panels/editors/polarsSteps/forms.tsx` | Shared step-form controls (column combobox and chip list, whose drafts follow outside changes without remounting so focus survives a commit, marking a name the step does not have with the closest one offered; the completion list with visible active row (an active row outside the list's scrolled view scrolls the list alone to it, never the panel), typed prefix and type notes; the per-field constrained operand control as one input with a kind marker, offering Constant when the slot takes constants and a fitting one exists (or the value already reads one) and listing only the fitting constants; `ArgumentField`, a typed function argument's plain editor or a constant of its type (an operand argument uses the operand control instead); membership literal list (`LiteralListField`: its type the column's by `listTypeOf`, a list of another kind refused at the field, a paste split by `parsePastedGrid`, a date cell checked against the calendar); the Rename form's new name checked by `renameRefusal` (`catalogue.ts`) against the step's other new names and the step schema's `exists` (`stepSchema.ts`, set only where the columns there are `exact`); condition rows whose fresh value follows the column's type, under a "Keep rows where" or "When" lead; `Field`/`FieldLabel` with sentence-case labels and notes, `Sentence`/`Words`, `MoreOptions`/`DisclosureButton`; `RowList`, `RowGroup`, the kit's `QuietAction` to add a row, `RowRemove`, `DirectionSelect` and `QuantileField`, the one layout for every repeated row) and one form per step kind dispatched by `StepForm`, which provides the step's `StepSchemaContext`: `ExpressionFields`, an expression's select and the form it names sharing (a step's "Function" select listing its own section's functions, shown only for a function step, or an operand expression's four-section "Computed as" select) each calculation's draft and a formula's unfinished text while the form is open (the select carrying the computed value and same-kind function arguments into a calculation not used yet, and keeping every calculation it left selectable, unlisted or not taking the current value's type), rows of `RowList`, condition lists and if-then branches keyed by `useRowKeys` and wrapped boxed or not in the same `RowGroup` element so a row's state never passes to another row or is dropped when the list shrinks to one, sentence forms, the aggregation row and its self-naming, the row filter it shares with the window editor, the if-then's branch list, the join form's key pairs and per-input suggestions, and the formula box with function completion, argument tip, error position and unknown-name offers. |
| `frontend/e2e/polars-steps.spec.ts` | Transform step builder browser journey: a new Transform asks for an input, connecting one seeds the start step, a Limit step added from the chooser re-renders the generated code, the preview runs it, Save writes the rendered body, with no `config=` and no step file, and reopening rebuilds the step cards from it. |
| `frontend/e2e/node-editors.spec.ts`, `frontend/e2e/pipelineSeed.ts` | What node editors' fields accept, save and show, against the real backend: an "is one of" list on a whole-number column adds 24 as a number and the preview filters on it, and cells pasted from a spreadsheet row and column become one value each; a Rename to a column the data has is refused at its box and not saved; a Group by with a row count, saved and opened again, is a Group and aggregate card that opens; a Constant whose name is cleared keeps its last name in the settings file through a save; a Banding factor whose input column is gone is marked "(not in input)" as the editor opens, without a Refresh, and listed alone under Issues. `pipelineSeed.ts` holds `openApp` and `seedGraph` (the pipeline saved through the real route with nodes added), shared with `polars-steps.spec.ts`. |
| `frontend/src/panels/editors/ExternalFileEditor.tsx`, `frontend/src/panels/editors/DataInputEditor.tsx`, `frontend/src/panels/editors/DataOutputEditor.tsx` | External-object, grouped tabular input, and grouped tabular output configuration. Load File's **FILE TYPE** offers the loaders `src/haute/_io.py` has (Pickle, JSON, Joblib), and its path picker lists exactly their extensions (`.pkl`, `.pickle`, `.json`, `.joblib`); model files are scored through Model Scoring. |
| `frontend/src/panels/editors/ExploreCodeEditor.tsx` | Explore's "Transform" pane: the shared stepped-code pane in `frame` mode with no eligible input names (codegen binds its single input as `df`). |
| `frontend/src/stores/useOutputWriteStore.ts` | Per-node output-write request identity, pending/terminal lifecycle, and overwrite-confirmation state retained across editor remounts. |
| `frontend/src/panels/editors/_ioProvider.ts`, `frontend/src/panels/editors/_IoProviderPicker.tsx` | What the Data Input and Data Output editors share: the provider block (capability-load error, unknown stored provider, provider picker), the branch config a provider or format change starts from (common keys kept, required provider fields added, records starting empty on the input side), and provider-field readiness (a database needs exactly one of a connection or URI, plus its query or table). |
| `frontend/src/panels/editors/_IoFormatEditor.tsx`, `frontend/src/panels/editors/_ioFormats.ts`, `frontend/src/panels/editors/_DatabricksSelector.tsx` | Registry-driven IO arguments (a named argument without a value says it is not saved; invalid JSON says the saved value is kept only where the name has one), mount-refetched capabilities with concurrent-request coalescing, and dedicated Databricks browsing: the warehouse picker, and the read and write table pickers, which share one pair of catalog and schema selects (`CatalogSchemaSelects`, each list loaded on focus, the schemas also when a catalog is chosen, and only the answer to the newest ask of each list shown: a catalog's schemas, or their failure, answered once another catalog is shown, by a choice, a clear, an Undo or another editor's change, change nothing) and one schema-tables listing that shows only the answer to the latest ask for the schema on show. A picker tells its own choice coming back as `table` from a change made elsewhere: clearing the table when a new catalog or schema is chosen keeps that catalog and schema and loads their children, while an undo, redo or another editor's change re-syncs the selects. Switching catalog A to B and back to A lists A's tables again. |
| `frontend/src/panels/editors/ApiInputEditor.tsx`, `frontend/src/panels/editors/apiInputSchema.ts`, `frontend/src/panels/editors/apiInputInherit.ts`, `frontend/src/panels/editors/FrameTableActions.tsx` | API-input frame/schema editing, JSON/JSONL/NDJSON/XML preview selection and the shared input-snapshot control for its tables, persisted/inferred schema conversion, reconciliation and row actions. `frontend/src/panels/editors/WorkbenchInputEditor.tsx` is the Workbench Input's panel: the workbench's tables read-only ([workbench](../workbench/low-level.md)); `frontend/src/panels/editors/WorkbenchOutputEditor.tsx` is the Workbench Output's, the response's tables read-only with each one's connection. |
| `frontend/src/panels/editors/OutputEditor.tsx`, `frontend/src/panels/editors/outputMappingSchema.ts`, `frontend/src/panels/editors/outputPathTools.ts`, `frontend/src/panels/editors/jsonpath.ts`, `frontend/src/panels/editors/JsonPreview.tsx` | Output mappings, JSON-path validation/rewrites and preview. The assembled-output preview is of one mapping over the document upstream (the panel's derived-request key, `useDerivedRequestKey`: every other node, the edges, the preamble, the constants and the project-inputs epoch) read from one data source at one node-data epoch: after an edit, an Undo upstream, a source switch or a raised epoch (new data, such as a workbench sample changed) it shows none ("Refresh to assemble the response from the current mapping."), and opening it with none runs it. |
| `frontend/src/panels/editors/ColumnsTab.tsx` | Generic column selection and rename configuration. A selection of exactly the available columns is stored as none (every column); a stale name beside them is kept, so it stays visible to be unticked; unticking the last real column waits for a choice, while unticking the last, stale name commits no selection. |
| `frontend/src/panels/editors/ExploreCodeEditor.tsx`, `frontend/src/panels/editors/ExploreOverviewConfig.tsx`, `frontend/src/panels/editors/ExplorePivotsConfig.tsx`, `frontend/src/panels/editors/ExploreChartsConfig.tsx` | Explore-code, overview-card, pivot-card, and chart-card configuration. The Pivots and Charts editors own their list/configure navigation; chart parsing and identity allocation are also shared with the visualisation pane. |
| `frontend/src/panels/editors/useConfirmedConfigUpdate.ts` | `useConfirmedConfigUpdate(config, onUpdate)`: asks a question and answers the editor's config and update handler as they stand once it is answered (null when declined), so a change written after a confirmation dialog is built from the current config, never from the render that opened it. A question open when another document loads is declined by the question store, so nothing is written into that document. |
| `frontend/src/panels/editors/explorePivots/placements.ts` | Pure pivot placement domain helpers shared by the pivot editor and its subviews: zone types and labels, placement add/remove/append transforms (a moved placement carries only the fields its new zone declares: no unknown field is passed through), sort-ordering normalisation, duplicate-field checks, and typed member identity. |
| `frontend/src/panels/editors/explorePivots/FilterMemberPicker.tsx` | Filter-member picker subview: immediate initial load, debounced non-empty search, request aborting, and data-identity gating of displayed members. |
| `frontend/src/panels/editors/explorePivots/ZoneSection.tsx` | One drag-and-drop area-grid zone, a drop on the zone itself appending: a `PlacementCard` per placement, a formula's showing its Formula tag and reference and removing the formula from `formulas` and `value_order`, a field's showing its no-longer-available marker and aggregation selection, with the nested filter-member picker under a filter's. |
| `frontend/src/panels/editors/explorePivots/PlacementCard.tsx` | `PlacementCard`, the one placement card of a zone, a formula's and a field's alike: the grip, the name and Remove (`Remove <name> from <zone>`), a `role="group"` named `<name> in <zone>` (`aria-invalid` for a field no longer upstream, `aria-grabbed` while it is dragged) described by the field or the formula keyboard instructions, dragged by itself with the `PIVOT_PLACEMENT_MIME` payload, a drop on it placing the dragged one before it, and moved by Up and Down within its zone or, a field's, by Left and Right to the end of the zone beside it; the zone gives what its row shows after the name and what it shows under the row. `PlacementDrag` is the drag state and moves a zone and its cards share. |
| `frontend/src/panels/editors/explorePivots/PivotFieldWell.tsx`, `frontend/src/panels/editors/explorePivots/PivotFormulaSection.tsx`, `frontend/src/panels/editors/explorePivots/PivotFormattingSection.tsx` | Pivot field-authoring surface composed by the Pivots editor: field search, dtype-labelled available-fields list with per-zone Add actions, the four-zone `ZoneSection` grid, pointer/keyboard placement state, formula authoring (the field well adds a field to the formula only while a formula editor is open: closing it, an undo or redo removing the formula being edited, or leaving the page returns it to the pivot zones), and the presentation-only decimal-place controls for displayed placements. Props include the pivot, `persistPivot`, upstream columns, filter-member loading, and the current config hash. |
| `frontend/src/panels/editors/ExploreToggleCard.tsx` | Shared full-body Explore checkbox card used by Overview, Pivot, and Chart configuration, including enabled/disabled presentation and accessible label/description wiring. |
| `frontend/src/panels/editors/ExploreConfigCardList.tsx` | Shared Pivot/Chart list header, empty state, and action-card row, composing `ExploreToggleCard` with separate Delete and Configure actions. |
| `frontend/src/panels/explore/chartConfig.ts` | [frontend-preview-explore](../frontend-preview-explore/low-level.md)-owned chart version-1 validation and identity helpers consumed by the chart editor. |
| `frontend/src/panels/explore/pivotConfig.ts` | [frontend-preview-explore](../frontend-preview-explore/low-level.md)-owned pivot validation and identity helpers consumed by the pivot editor, including allocation of the first unused pivot id. |
| `frontend/src/panels/editors/MlflowModelPicker.tsx`, `frontend/src/panels/editors/ModelScoreEditor.tsx`, `frontend/src/panels/editors/OptimiserApplyEditor.tsx`, `frontend/src/panels/editors/SubmodelEditor.tsx` | MLflow/model-score, optimiser-apply and submodel editors; the submodel editor's owner panel moves the definition's outputs (specs/submodels, Output order). Optimiser Apply's artifact read is cancelled when the path changes, so a slower answer for an earlier artifact never replaces the current one's metadata. |
| `frontend/src/panels/editors/BandingEditor.tsx` | Composes banding mode, rules, histogram and generation controls; a factor's input column is chosen in its row of the factor list (`renderInputColumn`, given to the list as its `rowLead`: the compact `ColumnSelector` (`frontend/src/panels/modelling/ColumnSelector.tsx`), a searchable dropdown over the input's columns whose menu opens in a portal over the page, then an arrow); the input's columns are the panel's `upstreamColumns` or, while those are empty, `useDataInputColumns` over the one input's source node at the output its edge reads (`InputSource.sourceHandle`, so a collapsed submodel's `out__<port>` is read as that port and cached apart; none in a workbench project, without exactly one input, or for an unresolved frame), and a factor whose column they lack is listed as an issue ("<column> is not in the input"), which selects the row before `setColumnWithAutoDetect` runs and is in the tab order only on the selected row; its output column is renamed only in the factor list, whose rename refuses a name `bandingOutputCollisions` (`bandingUtils.ts`, the backend's active-factor rule) reports for the edited factor, the list lists that collision as an issue on both factors, and the selected factor's name issues (no output column, a collision) show above its settings; and shows numbers only from the whole dataset its node's shared data point caches; until they are there its label says why ("Counting…", or `wholeDataStatusText`: caching, not cached or out of date with Refresh, the server's reason when it finds no data for the node to read, or "Couldn't read the data: …") and no preview-derived count, total or histogram appears. In a workbench project (`useWorkbenchStore.enabled`), which bands the quote being priced rather than a dataset, it gives `useBandingStats` no node: it asks for no point and no statistics, and shows no label, match counts, unmatched total or histogram. Switching a factor's type sets its rules aside in the UI store (`bandingRuleStash`, by node id and the factor's row identity, editor state beside the config), so switching back restores them across selection changes; the identities follow the editor's own edits, additions, removals and moves, and a factor list replaced from outside (an Undo, a Redo, a sync frame) gives every factor a new identity, so a remembered set of rules never passes to another factor; loading a pipeline document forgets every stash. |
| `frontend/src/panels/editors/shared/useWholeDataAnswer.ts` | The one whole-dataset request hook for editors that otherwise work from preview rows: it sends the request the request gateway prepares for the node (`prepareNodeRequest`: the whole pipeline and the node's address, also inside an open submodel); it asks only while the node's shared data point is current, 250 ms after the last change to the question, aborts the request it supersedes, publishes an answer only for the identity and document it was asked under, and reports the shared cache, whether the answer describes all rows, a sample, or a stale point, and `cacheRequired` when the server answers that the data is not cached for the question although the local point looks current. That answer also raises the node-data epoch, so every consumer reads its point again and this one's availability, and what its node's Refresh does, follow the server's. An editor may name the question's `subject`, the part its question-independent facts depend on: while a newer question with the same subject about the same current point is outstanding, the last answer stays published with `answerIsCurrent` false instead of the editor dropping back to the sample. It derives one `status` (`wholeDataStatus`) from the cache's availability and problem and its own answer, in this order: `refused` (the server's reason), `building`, `stale` (with a failed refresh's reason), `failed` (a failed inspection or build, or, with a current point, a failed question), `cacheRequired`, `ready` (the answer describes all rows), `counting` (no answer yet for a current point, or no point yet), and `missing` (not cached, partial or corrupt). `wholeDataStatusText` gives every whole-data editor the same words for the states that describe the data — "Caching the data…", "Not cached · Refresh this node to read all rows", "Cached data is out of date · Refresh this node to read all rows" or "… · Refreshing it failed: <reason>", the server's reason, and "Couldn't read the data: <reason>" — and returns nothing for `ready` and `counting`, which each editor words itself. |
| `frontend/src/panels/editors/banding/useBandingStats.ts` | Asks `/api/banding/stats`, through `useWholeDataAnswer`, about the factor being edited; renaming the output column does not ask again. Its subject is the column, banding type and histogram size, so a rule edit keeps the last answer's total, values, histogram and range on screen while the new counts are asked; the editor then takes each categorical rule's count from the whole dataset's value counts (last rule naming a value wins, as execution remaps; a value missing from a truncated list is pending) and shows every other count it cannot settle yet as pending (`…`), never the sample's. It passes `cacheRequired` through, which the editor shows as needing a Refresh rather than as counting. |
| `frontend/src/stores/useNodeResultsStore.ts`, `frontend/src/stores/useUIStore.ts` | [frontend-shared](../frontend-shared/low-level.md)-owned active-job state and per-node pane memory consumed by node-panel modelling chrome. |
| `frontend/src/utils/trainingObjective.ts` | Training issue aggregation, and the pane each issue belongs to for the modelling tab indicators, owned and consumed by [frontend-modelling-optimiser-ui](../frontend-modelling-optimiser-ui/low-level.md). |
| `frontend/src/panels/editors/banding/bandingUtils.ts` | Banding rule/level utility functions, including the date helpers that read a boundary's kind (number, date, date and time) as the backend's boundary parser does and turn dates and preview values into wall-clock day numbers (days since 1970-01-01, the unit of the banding statistics) for ordering and drawing (and preview values, for Generate's starting range), and the calendar-step generator and its read-back for Generate on a date column. |
| `frontend/src/panels/editors/banding/BreakpointGrid.tsx`, `frontend/src/panels/editors/banding/BandingRulesGrid.tsx`, `frontend/src/panels/editors/banding/CategoricalValuePicker.tsx` | Numeric breakpoints, editable rules and categorical selection. Each grid marks inline, as an error on the cell (`aria-invalid`, a danger border and a `CellIssueMark` naming the reason, from `frontend/src/panels/editors/shared/CellIssueMark.tsx`), every row the sidecar writer refuses and so save validation refuses: a breakpoint without a band name (`breakpointLabelIssues`), and a categorical rule without a value or a mapping or repeating an earlier rule's value (`categoricalRuleIssues`, the later repeat marked with the rule it repeats). An out-of-order boundary, a non-date one on a date factor, or a non-number on a numeric one is a warning in the same mark. The categorical grid writes each rule as its value and mapping only. Every write of a band name (a breakpoint's label, a categorical rule's mapping, a cell's commit, Enter, a paste, and Banding's Default) passes it through `bandName` (`bandingUtils.ts`), which trims spaces at either end, so the name saved is the one the Rating Step lists and the engine accepts (specs/rating high-level, "Band names"); a name that then equals another band's merges with it. TwoWayGrid copies through `writeClipboardText`, so a missing clipboard is a toast. |
| `frontend/src/panels/editors/banding/ImportParamValues.tsx` | Categorical's Import from params: lists the params folder's CSVs and reads the chosen file's header through `useParamsFiles` (frontend-shared), the listing's failure shown with Retry, then reads the chosen column's distinct values through `fetchParamFile` (`GET /api/workbench/params`), and hands the values to the editor, which appends a `{ value, assignment: value }` rule for each value no rule has; a refusal (409) shows its message under the choices, and a read the user has moved on from (another file or column, the panel closed, or its factor removed) answers nothing. The editor keys it by the factor's identity (`rowKeys`), never its position, so a removed factor's import is unmounted with it and its answer adds nothing to the factor that takes its place. It holds no factor state of its own. |
| `frontend/src/panels/editors/banding/BandingHistogram.tsx`, `frontend/src/panels/editors/banding/GenerateBandsDialog.tsx` | Histogram context and generated-band dialog. The histogram draws in pixels on the shared `ResponsiveChart`/`ChartSvg` (frontend-modelling-optimiser-ui), edge to edge over exactly the binned data (no padding, so band boundaries read against the data's own ends), with compact end labels from `formatChartNumber`; a constant column is one centred bar. |
| `frontend/src/panels/editors/RatingStepEditor.tsx` | Rating-table and combined-output orchestration, showing the part its `section` prop names: the tables (with the input chip, levels basis and banding warning) for the panel's Tables tab, the combined outputs for its Combined tab, or both for the inert comparison view; the panel keeps it mounted across the two tabs, so the selected table, search and slice survive a switch. A table has no Output Column field (its name in the list is its output column) and its every issue shows above its factors; under its table sit Rebuild from factor levels, then On miss, Leave empty or Use default as `tableUsesDefault` (`ratingTableUtils.ts`, the engine's rule: a non-blank `default_value`) reads it, and Default, editable only on Use default: Use default writes `default_value` "1.0", and Leave empty, or clearing Default, removes it. A table's factors sit in order in a three-column grid, a third of the width each however many there are, each the compact `ColumnSelector` drawn as a field (`trigger="field"`) over the columns with levels less the table's other factors, each option's level count where a column's type would be (its name and level count the tooltip), with its ×, then Add factor in the next third: the same dropdown drawn like Add table (`trigger="add"`, offering the columns not yet factors) once there is a factor, the first factor's empty slot ("Select factor...") while there is none, and absent at three. It also decides whose levels its tables offer: the whole dataset when the node's shared data point is cached, the preview sample otherwise. Dataset levels are appended to what is already shown, the three-factor slice is held by level, and a table past `MAX_EDITABLE_TABLE_CELLS` is neither drawn nor rebuilt. |
| `frontend/src/panels/editors/rating/useRatingLevels.ts` | Asks `/api/rating/levels`, through `useWholeDataAnswer`, about the raw factor columns the tables rate on (each once, in a stable order) and returns their levels by column with the answer's `status`. The editor's levels line reads "Levels from all rows · N" when `ready`, "Levels from a sample · N rows" while `counting` or `missing` (it works from the preview), and `wholeDataStatusText` otherwise. |
| `frontend/src/panels/editors/rating/ratingTableUtils.ts`, `frontend/src/panels/editors/rating/cellStyles.ts` | Rating normalisation/levels/statistics/colours and cell styles. |
| `frontend/src/panels/editors/rating/OneWayEditor.tsx`, `frontend/src/panels/editors/rating/TwoWayGrid.tsx`, `frontend/src/panels/editors/shared/NumberCell.tsx`, `frontend/src/panels/editors/rating/StatsFooter.tsx` | One-/two-way editing, the relativity cell and table statistics. The one-way table is a level and its rate per row, with no formatting that follows the value. `StatsFooter` is the grid's last line (count, min, average, max), and takes the grid's actions on its right, the two-way grid's Copy visible table as TSV, so they share it; the Rating Step editor adds no summary line of its own. `NumberCell`, the relativity cell, is the shared number field's draft (`useNumberDraft`) drawn as a grid cell: it keeps its text until blur and takes an outside change of the value (undo, a paste) in its place; a blur commits the number the one grammar for a typed number reads (specs/frontend-shared high-level, "Typed numbers"; the paste path's `parseRelativity` in `ratingTableUtils.ts` reads by it too, so `1,5` and `abc` are refused, and `1,000` is a thousand), or `null` for a cleared cell, which the grid writes as the table's default. A refused text stays in the cell, marked as an error with its reason ("Use a point for decimals." for a decimal comma, else "Enter a number."), and nothing is written. A table's Default is held and written as a number (`storedNumber` reads a stored one, a number or its text). |
| `frontend/src/panels/editors/rating/useGridCellSelection.ts` | The one cell selection of the one-way rating grid (its one-column case) and the two-way grid: pressing a cell starts a range and focuses the grid's region, dragging extends it, releasing on the cell pressed focuses its input, and Escape clears it; a copy in the region writes the selected values as TSV, row by row, unless text inside an input is selected. |
| `frontend/src/panels/editors/shared/SearchableItemList.tsx`, `frontend/src/panels/editors/shared/useSearchableList.ts`, `frontend/src/panels/editors/shared/moveListItem.ts`, `frontend/src/panels/editors/shared/sharedNames.ts` | The searchable item list shared by Rating Step's tables and Banding's factors, and the one finder of rows that hold the same name. `useSearchableList` owns the search text and the All/Issues filter, matches each item's name and extra search terms case-insensitively, and moves the selection to the first visible item when the selected one is filtered out, while an item that had issues when it was selected stays listed under the Issues filter after an edit fixes them, until another item is selected or a filter is chosen (even the current one); `SearchableItemList` renders the search box and filter, a scrollable group of rows (health dot, the editor's `rowLead` when given, a sibling of the row's button sharing the row with the name and badges 5 to 8, then name, badges, and a bin remove control shown only when the editor passes `onRemove`, its place kept empty otherwise) and, under the rows and as wide as them, an Add button drawn like the Transform tab's Add step and labelled by the editor ("Add banding", "Add table"), with Up/Down moving the selection and, when the editor passes `onMove`, a grip, drag-and-drop and Alt+Up/Down reordering, which both editors pass. With `rename` (an `ItemRename`: the stored output column the box starts from, never a row's stand-in name; the editor's rule; the commit), the name sits in a box styled as the rename box (the selected row's always, another row's while hovered, with a text cursor), and a click in the selected row's box, a double-click on a row or F2 opens the rename box in exactly that place, the dot and badges staying put, its text selected and the row not draggable meanwhile; Enter or leaving keeps a new name the rule allows, Escape (stopped there, so the pipeline's Escape does not close the panel), a blank or the same name keeps the old one, and a refused name shows the rule's reason under the box, Enter keeping it open. The rule is required, so no list takes a name without one: Banding's is its collision check among active factors, Rating's refuses a name another table or a combined output writes. Both read `sharedNames.ts` (`rowsSharingName`: for each row, the other rows of its name, a blank name being none; `sharedNameMessage`: "Table 2 also writes age_factor", one clause per other row; `sharedNameRefusal`: that message for a candidate name, or null), which also gives the rows' marks, Rating's Combined Output Column its refusal, and a Constant its repeated names. The grip and the bin's place stay with a single row, so a list of one looks like a list of several. `moveListItem` makes the move, `indexAfterMove` keeps the same item selected, and `isListMove` refuses a move that changes nothing. Each editor supplies its own labels, so Rating keeps "Rating tables" / "Search rating tables" and Banding uses "Banding columns" / "Search banding columns". |
| `frontend/src/panels/editors/shared/CellIssueMark.tsx`, `frontend/src/panels/editors/shared/cellIssueStyle.ts` | An editable grid cell's issue: `CellIssueMark`, the icon at the cell's right edge whose accessible name is the reason (the cell points at it with `aria-describedby`), and `cellIssueStyle`, the cell's danger style for what the save refuses or warning style for what it allows. The banding grids and the rating relativity cell use them. |
| `frontend/src/panels/editors/shared/tableClipboard.ts` | Clipboard parsing/writing and TSV/CSV download helpers shared by editable grids. `writeClipboardText` accepts immediate text or a promise. Immediate text uses writeText; promised text reserves a ClipboardItem with clipboard.write synchronously inside the user gesture and rejects without copying if the promise fails. Unsupported deferred clipboard writes fail explicitly. Tests exercise delayed successful text and failed validation, preserving the prior clipboard contents. |
| `frontend/src/panels/editors/shared/useTwoColumnGridClipboard.ts` | The one clipboard of the two banding grids, given each grid's two fields and copy headers: a paste of more than one cell fills the range from the cell pasted into, adding rows, and drops a copied header row (`isGridHeaderRow`, which the categorical grid's whole-rule paste also skips) when pasted into the first column; Copy writes the whole grid as TSV under its headers, and a refused copy is a toast. |
| `frontend/src/utils/buildGraph.ts` | Cross-component dependency owned by [frontend-graph-canvas](../frontend-graph-canvas/low-level.md); Data Output consumes the request-identity projection; its requests come from the request gateway (`frontend/src/utils/requestGateway.ts`). |
| `frontend/src/utils/configField.ts`, `frontend/src/utils/banding.ts` | Typed config readers and Banding classification owned by [frontend-modelling-optimiser-ui](../frontend-modelling-optimiser-ui/low-level.md) and consumed by node editors. |
| `frontend/src/components/form/index.ts`, `frontend/src/components/form/CommittedTextField.tsx`, `frontend/src/components/form/ConfigCheckbox.tsx`, `frontend/src/components/form/EditorLabel.tsx`, `frontend/src/components/form/ConfigSection.tsx` | Form barrel, committed text/area drafts, config checkboxes, accessible editor labels, and the open heading-and-fields section layout shared by configuration panes, owned by [frontend-shared](../frontend-shared/low-level.md). |

## Key types and data structures

- `OnUpdateConfig`, `OnReplaceConfig`, `SimpleNode`, `SimpleEdge`, `SchemaInfo` and `InputSource` in
  `frontend/src/panels/editors/_shared.tsx` define the editor-to-panel contract.
  `OnUpdateConfig` returns a commit result — `{ ok: true } | { ok: false; error: string }` —
  from `App.onUpdateNode`'s preflight: editors whose edits can trigger a frame rename (the
  ApiInputEditor label commit) surface `error` inline beside the offending field and clear it
  on the next successful commit; edits that cannot fail preflight may ignore the return value
  unchanged. For a request input, `{ ok: true }` means the edit was accepted into the node's
  pending draft; the commit lands once its identities resolve, and a failure then is reported
  by toast. Every production supplier of the callback migrates with the type — including the
  read-only inspector (`frontend/src/components/ReadOnlyNodeConfig.tsx`), whose inert no-op
  callback returns `{ ok: true }` — so the contract change is compile-time loud, not
  runtime-discovered. `InputSource`
  carries one identity: `name` is the input's single name — chip text, code argument, and the
  key persisted contracts use (the live-switch `input_scenario_map`, the instance
  `input_mapping`) — derived per edge by `edgeInputName` (an API-input edge's frame label
  verbatim; a submodel `out__` edge's input name is the output's name (the sanitised public output port name from an owner and, from an instance, the instance's name or, with several outputs, `<instance>_<port>`), resolved by the backend identity endpoint; else the sanitised source-node
  label). `sourceLabel` is provenance metadata used only to explain an unresolved source;
  resolved tooltips, removal titles, and selectors identify the edge by `name`, never by the
  source-node label or id;
  `edgeId` is the stable chip key and removal target; `frameUnresolved` marks an API-input edge
  whose frame could not be resolved, rendering the chip in its warning state. `name` is
  required on every `InputSource`.
  `OnReplaceConfig` accepts a complete next config and returns the same commit result; provider
  switches use it to remove inactive branch keys in one undoable mutation.
- API schemas have separate persisted read/write and inferred/reconciled representations in
  `frontend/src/panels/editors/apiInputSchema.ts` and `frontend/src/panels/editors/apiInputInherit.ts`.
  Output mappings use the equivalent conversion boundary in
  `frontend/src/panels/editors/outputMappingSchema.ts`.
- `RatingTable` and factor/entry structures are normalised by
  `frontend/src/panels/editors/rating/ratingTableUtils.ts`. `RatingTable.factor_dtypes` is an
  optional factor-name → backend dtype-descriptor map that is preserved for selected factors.
  The editor does not invent a descriptor when the backend has not supplied one.
  Banding grids consume and update the node's banding-rule records through
  `frontend/src/panels/editors/banding/bandingUtils.ts`.

## Control flow

1. `frontend/src/panels/NodePanel.tsx` receives selection and graph context,
   derives the selected node id as the panel-session key and delegates
   lifecycle state to `useNodePanelSession`. Its reducer is the only authority
   for the generic tab and dismissed schema-warning identity. The label editor
   is separately keyed by the authored label and uses the same module's rename
   session for pending/error/request-generation state. A node replacement is
   rendered with the Config tab and clear warning/rename defaults immediately;
   a successful label replacement clears rename state without resetting the
   node's active tab. Neither transition depends on an effect that
   synchronously resets local state. Rename completion is accepted only while
   its initiating label session and monotonic request generation remain
   current. `NodeConfigEditor` then chooses the editor and receives only config
   callbacks plus available preview/connection data.
   For each upstream edge it builds an `InputSource`: `name` via
   `edgeInputName(edge, sourceNode, submodels)` (from frontend-graph-canvas's
   `frontend/src/utils/apiInputPorts.ts`, consuming authoritative backend identity metadata). An
   API-input edge whose `sourceHandle` is null/undefined uses the explicit `<unresolved>` marker.
   A non-null handle absent from the server-supplied handle map also uses `<unresolved>`;
   valid API frame handles map to their raw server-validated label.
   Both cases set `frameUnresolved: true`, so the chip shows the unresolved identity with its warning state
   instead of impersonating a resolved input or renaming it to the parent. The memo's
   staleness signature covers edge id, source id, source label, `sourceHandle`, the derived
   name, and the resolution state — so a frame rename (which rebinds the edge's
   `sourceHandle`) refreshes downstream chips, and a frame becoming resolvable under an
   unchanged name string clears the warning.
2. `frontend/src/panels/LazyNodeEditors.tsx` loads the editor module selected by
   `NodeConfigEditor`. React suspense
   displays its loading boundary while that import is unresolved; already-loaded modules are
   reused by the module loader.
3. Every typed text or number control in an editor keeps its draft locally and commits via
   blur/Enter through `frontend/src/components/form/CommittedTextField.tsx`, or its
   `ValidatedTextField` where a value can be refused: Rating Step's output column, default,
   combined output column and base value; the pivot name (blank or another pivot's name refused);
   a chart's axis titles, stack-group names and axis bounds; Scenario Expander's steps and range
   bounds. Every other typed control holds its draft in the same shared draft
   (`frontend/src/components/form/useCommittedDraft.ts`): the number fields (the modelling
   panes' `NumberField`, a rating table's relativity cell, a Polars step's numbers), the
   JSON editors (the Params pane's Parameters and search space JSON, which a draft held by
   `ModellingConfig` keeps across a pane switch, the GLM terms JSON, a term's knots and
   levels, an I/O format's records), the Banding grids' breakpoint and rule cells, the Global
   Constants table's value cells, a Polars step's column and formula boxes, and the factor
   and table list's rename box. A cell in a list is keyed by its row's identity from
   `useRowKeys`, never by its position: the API Input's tables and columns, the Edge Join's
   key boxes, a Polars group-by's aggregations and join's key pairs, and the selected Banding
   factor's, Rating Step table's and combined output's fields among them, each list's own
   writes saying what they do so its rows keep their keys. So a value changed by undo, redo or a document
   broadcast is what the field shows, a blur with no typing commits nothing, and one typed
   value is one undo entry. `frontend/src/components/form/__tests__/draftsByHand.test.ts`
   fails for a panel or node component that holds its own copy of a stored value: a typed
   field it controls that writes on every keystroke, state seeded or set from its props, or
   state adjusted while rendering, or a list's row or the selected item's field kept by a
   position (a `key` holding a component or a field, or a draft's `owner` or a cell's `row`,
   read from a `.map` index or a name ending in `Idx` or `Index`), each except the named
   page-own state, a position named with the attribute that keeps it so that naming one
   element of an editor names no other. A list's expectation of its own write is the rows as
   the stored config is read back and normalised (the API Input's `readV2(writeV2(next))`,
   the Rating Step's `normaliseRatingTables`), and the selected Rating Step table's grids are
   keyed by its identity (and the slice shown). Every failure an editor
   shows is `apiErrorMessage`'s text (`frontend/src/api/errors.ts`), so a refused request shows
   the server's detail rather than `HTTP <status>`. Node-label commits are async and
   disabled while the prospective server identity resolves; failure remains inline and
   leaves the graph untouched. API-input frame changes likewise resolve the candidate
   identity before App atomically commits config, rebound edges, and dependent mappings.
   Until then the panel renders the commit controller's pending draft config for the
   node ([frontend-graph-canvas](../frontend-graph-canvas/low-level.md)), so
   `ApiInputEditor` builds each later edit on the draft rather than on the committed
   config; a refused update leaves the draft as it was, and when the draft is
   retired (committed, failed or superseded) the editor shows the committed config.
4. Schema, mapping, banding and rating editors derive visible rows from persisted config, accept
   user changes, normalise only at their documented conversion/update boundary, then invoke the
   panel callback. Rating factor changes filter `factor_dtypes` atomically with `factors` and
   `entries`; removing a factor removes its descriptor, while new descriptors are never invented.
   Clipboard/drag/dialog operations remain local until that callback. `BandingRulesGrid` renders
   categorical rules (value and label cells; numeric breakpoints are `BreakpointGrid`'s), each
   grid keying its rows with `useRowKeys` and its cells with the shared draft, so a cell's edit
   reaches the factor once, on leaving the cell or Enter, as one undo step; Enter in the last
   rule's label cell commits it and adds a rule in that one update. No row key is written into
   the config. A rating table's status (`ratingTableStatus`, given the tables and the combined
   outputs) asks for an entry only when the table has none and no default: one with a default
   prices every row with it; and it names each other row, a table or a combined output, that
   writes its column, so a loaded clash marks every row it touches.
5. Format, file, catalog and MLflow controls issue their own API calls. I/O capabilities are
   fetched for each later editor mount, while consumers mounting during one pending fetch share
   that request. Request state is local to the editor; the editor never assumes an out-of-order response still describes a
   changed node unless its own effect/request guards accept it.
   `ModelScoreEditor` and `OptimiserApplyEditor` (for their MLflow source
   types) mount the shared `MlflowDestinationSelector`
   ([frontend-shared](../frontend-shared/low-level.md)), `OptimiserApplyEditor`
   above its source picker and `ModelScoreEditor` directly below its **MODEL
   SOURCE** toggle, bound to the node's `mlflow_destination` (absent = the local
   folder; Local folder is stored by removing the key); there is
   no status badge. Choosing a different destination clears the picked run
   or model (`run_id`, `run_name`, `experiment_id`, `experiment_name`,
   `artifact_path`, `registered_model`, `version` reset to `"latest"`, `alias`
   removed, and for optimiser apply `optimiser_mode`) in the same config update and shows
   an inline note that identifiers are not portable across backends until
   the next pick. `ModelScoreEditor` shows no description under its source
   toggle; the button labels name the sources. The shared pickers render honest
   empty states instead of bare dropdowns: no registered models → "haute logs
   training runs; your promotion process registers them"; an experiment with
   no matching finished runs → "no finished runs with a model artifact in
   this experiment yet". Discovery-error details arrive pre-categorised
   from the server and are shown verbatim. `ModelScoreEditor` reads the task a
   training run recorded (`recordedModelTask` in `utils/mlflowModelMetadata.ts`:
   the `task` param when it is `regression` or `classification`) from the
   selected run, or from the loaded version the stored version choice resolves
   to (`resolveLoadedVersion`: an alias is the version whose `aliases` include it,
   `latest` is the newest version). `OptimiserApplyEditor` resolves a registered
   source's version the same way, so the `optimiser_mode` it mirrors into the
   config (and the Ratebook Input it shows or clears) follows the version an alias
   targets. `RegisteredModelPicker`'s Version select
   lists `latest`, then each loaded alias as `@<alias> → v<version>`, then the
   versions (a stored alias not among the loaded ones still shows as
   `@<alias>`); choosing an alias writes `{alias, version: undefined}` and
   choosing a version or `latest` writes `{version, alias: undefined}`
   (`registeredSelectionUpdate`), and choosing another model resets
   `version` to `latest` and removes `alias`. Picking a run,
   or a version through `RegisteredModelPicker`'s `onVersionSelected`, writes
   that task in the same config update. While the selection has a recorded
   task, Task renders read-only ("Task recorded by the training run.") and a
   stored task that differs shows an alert naming both with a "Use <task>"
   button that writes the recorded one; a model without a recorded task (or
   whose run or versions are not loaded) keeps the explicit Task select.
   **MODEL SOURCE** offers **Experiment Run**, **Registered Model** and **Model
   file**. **Model file** hides the destination selector (a file source never
   reads MLflow) and shows a `PathPickerField` whose browser lists only the
   registered model-file suffixes (`modelFileSuffixes` from the generated
   `modelFamilies.json`); choosing a file commits `{source_type: "file",
   model_path}`. While a path is set, the editor calls `GET /api/model-file`
   (`inspectModelFile`) and shows the family, features, offset (column and
   link, or "none") and the contract the file scores under, or the server's
   refusal verbatim. A response for a path the node no longer holds is
   discarded. A recorded task from that inspection renders Task read-only
   ("Task recorded with the model.") with the same mismatch alert as a run.
   MLflow discovery state is scoped to the node's effective destination:
   `useMlflowBrowser({destination})` passes the node's value (`""` = the local folder) to
   every experiments/runs/models/versions request, so the pickers list only
   that backend's content. A change of the effective destination — the node's
   value or the resolved destination string of
   the effective entry — clears all experiment/run/model/version arrays,
   errors, loading state and fetch guards in an already mounted editor.
   Responses from the previous destination are discarded, including an
   A-to-B-to-A switch. The next focus fetches the new destination. Train-pane
   experiment suggestions reuse this same lifecycle rather than keeping a
   second destination cache.
6. `EdgeJoinEditor` derives its two role displays exclusively from canonical `base`/`join`
   incoming handles. Role text and its truncation tooltip are
   resolved with the shared `edgeInputName` helper, including API-input frame handles and submodel
   output identities, so internal source-node ids never replace the edge's executable name. The
   swap callback is owned by the graph canvas so both handles move in one graph transaction.
   Selecting `cross` clears
   `on`/`left_on`/`right_on`; selecting another mode exposes either same-name rows (`on`) or paired
   rows (`left_on`/`right_on`) and each key-mode switch clears the inactive representation. The
   join type list is exactly `inner`, `left`, `right`, `full`, `semi`, `anti`, `cross`.
   **Maintain Order** is required and offers no unset value; a new Edge Join takes the
   palette's `left_right` (`node_defaults.json`), and changing the join type moves a default
   order to the new type's (`joinOrderAfterHowChange`) in the same update as `how`, keeping an
   order the analyst chose. `edgeJoinValidation` reports a missing or unknown order.
   Once both role edges are connected, a non-cross join with no configured
   keys seeds the first known common column exactly once per mounted node;
   existing keys, unknown common columns, and a deliberate user clear never
   trigger another seed.

**Data I/O editors.** `DataInputEditor` is the provider/group orchestrator;
`DataOutputEditor` receives node/graph context and owns explicit writes. The
guarded `/api/io-capabilities` client returns ordered groups, fields,
directional formats/modes/arguments/engines, snapshot build class and schema
requirements, writer class, and publication modes; each mount refreshes it and
only concurrent pending requests coalesce. Test seam:
`resetIoCapabilitiesRequestForTests()` clears the in-flight coalescing promise —
the module's only state. `_IoFormatEditor` renders one
selected group/direction, while dedicated provider sections cover file,
database, lakehouse, Databricks, and inline fields. `OnReplaceConfig` constructs
and commits one fresh active branch for a provider change. Data Input and Data
Output share the same provider layout: an accent-coloured `radiogroup` of toggle
buttons above the format and provider fields, in backend capability order and
filtered to the supported direction. An unknown or not-yet-selected provider
leaves every toggle inactive while retaining the explicit configuration error
for unknown values. A Databricks Data Output's `TargetTablePicker` commits a table
name only when it is valid; an invalid one commits an empty `table`, which leaves
the output incomplete and Write disabled, so a previous table is never the one
Write replaces while the field shows another name. The picker keeps the invalid
draft and its error on screen: it skips re-syncing only for the `table` change
that echoes its own choice, and re-syncs on any later change, so undo and redo
always show the saved table.
The input editor renders no cache control. The shared `dataInputIsDirect`
predicate (`frontend/src/utils/dataInputMode.ts`) mirrors the backend's
`data_input_is_direct` for snapshot preparation: a file-backed Parquet scan
needs no snapshot. The capability payload still reports each format's
derived `cache_mode` for contract completeness. No cache-mode field is
authored or stored, and a leftover `cacheMode` key is never migrated by the
editor — the backend rejects it as an inactive field. A mode selector is rendered only when the capability advertises more
than one mode; an explicitly stored `scan` does not make a one-option selector
visible.

`DataInputEditor` keeps provider controls in Config while NodePanel hosts
its Polars code in the shared Transform tab. It uses `useSchemaFetch` only when the
selected capability requires a bounded schema, merging detected dtypes into
`arguments.schema` without discarding other arguments; `useSchemaFetch` keys its read by the
path and reader settings, so the button applies only the schema read for the current ones.
`ApiInputEditor.inferTables` captures the config object it was asked from and a generation
(bumped by each inference and on unmount), reads the latest config and update from a ref when
the reply arrives, drops the reply unless the generation still holds, and drops it with a note
unless the latest config is the very object it was asked from; it then applies when that draft
has no tables, and otherwise stages the tables with that draft, the confirmation being cleared
during render as soon as `config` is another object. `DataOutputEditor` has
no code panel. Its per-node Zustand entry carries request id, semantic request
identity, phase, and structured result/error; request-id checks reject late
results. Test seam: `resetOutputWriteStoreForTests()` clears every per-node
write entry and the request-id counter. Destination preview comes from `/api/pipeline/output-destination`.
The destination request and Write send the request the gateway prepares when they are sent
(`prepareNodeRequest`): the whole pipeline, which holds the node's committed config, and the node's
address, also inside an open submodel. In the comparison view, which has no document to run,
the editor is never ready and sends nothing.
The File provider labels its destination **Filename or path**, with help explaining
that bare filenames go under the project root's `files/outputs/` folder and explicit paths
are project-relative. The resolved destination remains visible before writing.
Write identity is projected from the semantic flattened graph, output
node, execution source, and streaming settings. A 409 becomes
`confirm_overwrite`; only that action retries with `overwrite=true`.

Neither the Data Input nor the API Input editor has a cache control of its own.
Execution prepares a snapshot-backed input's snapshot before it runs
(`prepare_input_snapshots`), and the store's contents are listed and cleared in
Pipeline settings.

**Shared path picker.** `PathPickerField` supplies Preview Data, external
model-file, and registry-defined path fields with one interaction contract:
an empty value immediately shows `FileBrowser`; a selected value renders a
green confirmed-path pill and hides the browser until its `change` action is
pressed (then `close` restores the collapsed state). Browser selection calls
`onSelect` and collapses the picker. Its preserved `file-change-btn` test id
is the API preview contract. While expanded, the picker remains the sole
selected-path summary; its embedded `FileBrowser` does not repeat the path.
Registry-defined input paths are browser-only, matching Preview Data. Output
destinations may additionally enable committed manual entry because their
target file need not exist yet. A format whose input capability reports
`source_is_folder` (Delta Lake, whose table is a folder) adds a **Use this
folder** action to the browser's header once it has opened a folder below the
project root; it selects that folder as the path.

**Shared Transform tab.** Known Data Input, External File, Scenario
Expander, Rating Step, and Model Score nodes expose `Config`, `Transform`, then
(when applicable) `Columns` tabs. Their supplementary code is rendered only in
the shared `PolarsCodePanel`; Config retains only the node-specific settings,
and switching nodes returns to Config. The panel retains the node's code, error
line, input sources, upstream columns and recorded node columns, while its hint is
node-specific React content so code-formatted variable names remain semantic.

**Code columns.** `NodePanel` passes `useRecordedNodeColumns` (the node's own
recorded columns) as `nodeColumns` to the Transform tab's `SteppedCodePane` and, through
`NodeConfigEditor`, to `TransformEditor` and `ExploreCodeEditor`, which forward it to
the same pane. `SteppedCodePane` merges `upstreamColumns` and then `nodeColumns` by
name, the first occurrence (and so the input's type) winning, and hands the one list
to `PolarsCodePanel` as `codeColumns`, the names `CodeMirrorEditor` completes inside a
string literal, and to `PolarsStepsEditor` as `frameColumns`, a frame-mode list's
start suggestions (still incomplete, so frame mode flags no unknown names). The pane
memoises the list on its two inputs, and the node panel keeps each input's identity
while its content is unchanged, so a refreshed preview that records the same columns
does not reconfigure the code box's completion.

An ordinary Polars transform whose `code` field is absent derives one advisory,
editor-local starter line from the canonical `InputSource` order:
`# df = <first input name>`. This is real selectable editor text, not a
CodeMirror placeholder, but it is not persisted until the user edits it. Leaving
it untouched therefore preserves the fail-loud empty-transform contract;
deleting `# ` commits a minimal executable pass-through for preview. Once a
`code` value has been committed, including the explicit empty string, that value
wins so clearing the editor does not reinsert the starter. No starter is shown
when there are no inputs, any input is unresolved, or any input is named the
reserved output `df`, because those states cannot produce a valid runnable
suggestion. API inputs follow this same rule rather than receiving a hard-coded
example.

**Column-selection draft semantics.** `selected_columns: []` remains the
committed sentinel for all columns. The Columns tab's None action instead
holds the selection's shared draft as no column, unticks every row, shows a
`Select at least one column to apply.` status, and does not write config: its commit is
refused, so a save leaves it on screen, and a change of the selection from outside lets it go.
Re-ticking a column resumes commits; selecting every available column
normalises back to the empty all-columns sentinel. Value-equal selections do
not commit, and an external config change invalidates an obsolete local draft.
A config update that changes only `selected_columns` invalidates the
post-filter `_columns` result but retains `_availableColumns`: selection cannot
change the pre-filter schema, and retaining it keeps the selector stable while
the refreshed preview is pending. Other config edits continue to clear both
column caches. The pane communicates selection through checkbox state and the
selected-count summary; it does not expose the internal `.select()` operation.

**Banding/Rating classification and canonical formats.** `utils/banding.ts`
classifies only plain objects with recognised categorical or breakpoint
modes. Recognised non-blank outputs contribute ordered valid levels
or a named zero-level issue; invalid containers and unknown modes invent
nothing. `RatingStepEditor` uses the complete configured-output set so a broken
configured factor cannot be repopulated from stale raw/saved levels. Rating
reads/writes only `combined_outputs` and canonical entry rows; Output builds
only complete `output_mapping` rows; API Input builds only `tables`.
`NODE_TYPE_META` supplies those canonical defaults, and Optimiser Apply derives
mode only from persisted `params.mode`.

**Explore toggle-card presentation.** `ExploreToggleCard` owns the common Overview, Pivot, and
Chart enabled/disabled presentation. Its card body is a button with `role="checkbox"` and
`aria-checked`; clicking anywhere in that body toggles only the card's visibility. Enabled cards
use `--accent-soft`, the Explore border, and the Explore label colour, while disabled cards use
`--bg-input`, the neutral border, and primary label colour. Overview cards use the body as the
whole card. Pivot and Chart cards place Delete and Configure in an adjacent action region outside
the checkbox button, so either action leaves `enabled` unchanged.

**Explore chart-card workflow.** `parseExploreCharts` mirrors the backend chart trust boundary:
every card must be complete version 1 (versionless cards are rejected, never migrated), all
known nested fields are
validated, and an unknown field is rejected (the generated validator forbids additional
properties). `Add Chart` writes the first unused
`chart_N`, first unused `Chart N` name, `enabled: true`, `pivot_id: null`, `kind: "combo"`, empty
encodings/overrides, Rows category defaults, automatic primary/secondary axes, and bottom legend.
The card label is its persisted name. Its labelled toggle-card body updates only enabled;
Configure and Back change only navigation view state, never card config: the configured chart
id lives per node in `useUIStore`, entering Configure stores it, Back clears that node's
configured id, neither touches the preview pane, and pane
switches on either side preserve a stored id so returning to the editor reopens the same
subview. Delete asks for confirmation, removes only
the selected card, allowing a no-longer-needed PivotChart dependency to be released
deliberately, and clears the card's stored configured id. Every confirmed change (deleting a
pivot, a shared formula or a chart, and changing a populated chart source) goes through
`useConfirmedConfigUpdate`: it is applied to the config as it stands once the dialog is
answered, so an edit that landed while the dialog was open is kept.
The Chart and Pivot list views render their card rows, list headers, Add actions, and empty states
through `ExploreConfigCardList`; that component composes the same `ExploreToggleCard` used by
Overview so enabled-state visuals, click targets, and accessibility cannot drift across panes.

Configure parses the same node's ordered pivots and lists every pivot, irrespective of pivot
visibility. Each option shows the pivot name plus a hidden suffix where applicable and never a
status suffix; source state (unconfigured/loading/error/stale/not calculated/ready) is
communicated by the status messaging in the Configure body, not the picker. The ready state applies the same client identity gate as the
Explore preview: a retained pivot result counts as ready only when the retained Explore result's
`configHash` matches the current graph/source identity, its `dataframe_cache_key` matches the
pivot result's, and the pivot's calculation identity matches; a retained result from a superseded
identity reports stale, never ready. Chart Configure edits chart formatting only — it renders
no pivot field well, field summary, or disclosure box; pivot structure is edited exclusively in
the Pivots editor. The configured chart/pivot subview ids are per-node view state in
`useUIStore`; deleting a card clears its stored id. While chart Configure is open it mounts the
shared
per-pivot auto-update scheduler for its resolved source, claim-serialised with any mounted
result pane. Selecting an initial source atomically seeds one explicit encoding per Pivot
Value in the Combo default arrangement — columns with the last Value as an ungrouped primary
line, a single Value as one plain column — so a newly sourced multi-Value chart opens on the
gallery's leftmost, default Combo option (a single-Value chart's plain-column seed reads as
Clustered columns). Navigation alignment is preview-driven: selecting Pivots or Charts in the
lower preview aligns this editor to the matching pane, while editor-side pane selections,
Configure entry, and Back never modify the preview pane. Pivot Values added after selection
are reconciled on render
(`reconcileValueEncodings`): their controls appear immediately with seeded defaults and a
defaults-applied note, and the seeded encodings persist as part of the next committed chart edit
— one undoable step, no effect-driven write. Changing a populated source uses a confirmation
dialog; cancel changes nothing,
confirm replaces `pivot_id`, encodings, and overrides in one `onUpdate` call, seeding the
encodings from the source Pivot and applying them to the chart as both stand once the dialog is
answered (a chart or Pivot deleted meanwhile writes nothing). With no pivots, an
explicit action selects the Pivots editor pane without modifying config.

The chart-type gallery renders one labelled icon button per option — Combo leftmost (the
general category and default, as in Excel), then clustered columns,
stacked columns, and 100% stacked columns — with
`aria-pressed` on the type
`detectChartPreset` reports; detection is total, so exactly one button is always pressed and
there is no separate Custom indicator. Any arrangement outside the three column layouts —
lines, mixed marks, secondary-axis series — reads as Combo, and clicking Combo seeds the
classic columns-plus-last-Value-line starting arrangement for the per-Value chart-type and
axis selects to refine. Activating a preset applies it
atomically
(`applyChartPreset`), which rewrites Value styles, clears exact overrides, and never changes
chart orientation. The 100% preset always sets the primary axis number format to `percent`;
every other preset resets a primary format of `percent` back to `inherit` and leaves any other
primary format (for example a currency) untouched — deterministic in both directions, so
restored raw values are never displayed as percentages and non-percent user formats survive
preset changes. A
separate orientation toggle commits `orientation` between vertical columns and horizontal bars.

Per-series controls edit chart type (column/line/area), axis, stacking, colour, markers, and
labels per Value. Exact-series overrides nest beneath their owning Value box as a collapsed
"Series overrides (N)" disclosure rendered only when a result exists and either the source
pivot has Columns (one Value fans out into several series) or that Value already has
overrides; a single-series Value renders no override surface, because its Value box is the
series configuration. Expanding the disclosure lists that Value's concrete series to create or
edit an exact override or reset it
to the Value default.
New exact overrides allocate the first unused `override_N` id across both Value encodings and
existing overrides, preserving the card-wide nested-id uniqueness invariant.

The stacking control is a per-series select — None, Stacked, 100% stacked — whose every
transition commits once and lands on a card the validators accept: None clears that series'
`stack_group` and `stack_normalize` only; Stacked or 100% on an ungrouped series joins the
chart's sole existing group on the same axis (rewriting the whole group's `stack_normalize`
when the chosen mode differs) or otherwise allocates the first unused `stack_N`; switching
Stacked ⇄ 100% on a grouped series rewrites `stack_normalize` on every member of the group;
and committing a different axis on a grouped series clears its group membership in the same
commit — a group never spans axes. A group-name input appears only when the chart already has
more than one stack group: renaming atomically rewrites every member of the current group, a
rename onto another group commits only when that group's axis and normalisation agree
(a compatible merge), and an incompatible rename shows an inline validation error and persists
nothing. Axis titles commit at blur or Enter; an axis bound that is not a finite number, or
that would not leave the minimum below the maximum, is refused inline with its draft kept.

The colour control is a button showing the colour, or "Auto", that opens a swatch row under it
(the shared `ColourButton`) — an Automatic reset, the theme series palette, and a native
colour input for custom values — persisting `#RRGGBB` or null with no free-text entry. Swatch
and Automatic clicks commit immediately and close the row; the custom input is a committed control that tracks the
picker's streamed change events as a local draft and persists once on blur, so a drag through
the native picker never commits per tick.

The Configure body is ordered: chart-type gallery, orientation toggle, axis formatting, the
Legend box, then
the per-Value boxes. Axis formatting is two bordered boxes — Primary axis and Secondary axis.
Each contains that axis's title, minimum, maximum, and number-format controls; axis inputs
commit valid finite
bounds with minimum less than maximum, closed number formats (the `inherit` option is labelled
`General (automatic)`), and titles. The Secondary box is headed by a "Use secondary axis"
checkbox bound to `axes.secondary.enabled`: its fields render only while ticked; unticking
commits one edit that disables the axis and moves every secondary-assigned style back to
primary (clearing stack membership per the axis-change rule); while unticked the per-series
Axis selects offer no Secondary option, so a disabled-but-used state is unreachable and
assigning a series to the secondary axis first requires re-ticking it. The
Legend box follows the Secondary axis box and is headed by a "Show legend" checkbox bound to
`legend.visible`; the position select renders inside it only while ticked. Category rotation
and the grand-total opt-in remain committed controls after the per-Value boxes. Dormant encodings and overrides
are explicit and described by name — a dormant override by its decoded series label
(`exploreChartSeriesLabel`), a dormant encoding by its Value display name or as a removed
Value — never by an internal id. A pivot Value without a persisted encoding renders seeded
default controls with a
defaults-applied note rather than a dead-end diagnostic, and no editor action silently selects a
source or invents a replacement mapping.

**Explore pivot-card workflow.** `parseExplorePivots` is the frontend trust boundary matching
`validate_explore_pivots`: every card must be complete version 1 (versionless entries are
rejected, never migrated); it validates
known nested fields, preserves unknown simple-literal fields, and rejects duplicate ids,
case-insensitive names, or placement ids. `Add Pivot` writes the first unused `pivot_N`, first
unused `Pivot N` name, `enabled: true`, four empty zones, and both grand totals enabled. A card's
label is its configured name. Its labelled toggle-card body updates only `enabled`; `Configure`
and `Back to pivots` change only navigation view state, never card config, with the same
per-node `useUIStore` lifecycle as chart cards: entering Configure stores the configured pivot
id, Back clears the stored id, neither touches the preview
pane, pane switches preserve it, and deleting the card clears it.

The Configure subview receives `upstreamColumns: {name, dtype}[]` from `NodePanel`. For an Explore
node with a cached result whose `configHash` matches the current graph/source identity, `NodePanel`
derives that array from the report's `columns`; this is the authoritative schema after the Explore
node's own Polars code and it remains available without waiting for an ordinary preview request.
An identity-mismatched retained report is never exposed. Until a current report exists, the
existing connected-node preview columns remain the authoring fallback. A current report with an
empty `columns` array is authoritative rather than falling back to fields absent from the cached
frame. The subview has a committed name input (blur/Enter), a case-insensitive search input, a
fixed-height scrolling field box, and four ordered zones. Every compact field row renders its name
and dtype followed by
`Add to:` and native Filters/Columns/Rows/Values buttons. A row action commits that one field
directly to its target in one graph edit; there is no checkbox selection state or shared action
block beneath the field box. Filters/Columns/Rows disable the matching row action when that field
already exists in the target; Values always adds another stable placement. The four assigned-field
areas render beneath `Drag fields between areas below:` as a two-column CSS grid in canonical
Filters, Columns, Rows, Values order. Each placement card is native-HTML draggable and writes the
namespaced `application/haute-pivot-placement` transfer payload. While a valid target handles
`dragover`, it sets the move drop effect and exposes its active drop state. Dropping on a placement
inserts before that placement; dropping on the remaining area appends. The positional move removes
the current source placement, converts it with the same target-zone rules when crossing areas,
normalises the insertion index after source removal, and commits exactly once. Same-area drops
reorder when they change the position. Duplicate Filters/Columns/Rows targets do not accept a
cross-area drop; Values accepts repeated fields. Visible Move-to and Move-up/down controls are not
rendered. Placement cards are focusable: Up/Down reorder and Left/Right move to the previous/next
canonical area when valid, while nested aggregation/filter controls retain their native keys.
Remove remains a separately named button. A field may occur in different zones. Every Value
addition gets a new
first-unused placement id and repeated Values are allowed. Numeric dtypes default to `sum`;
all other dtypes default to `count`. Value aggregation changes are committed selects and expose
only compatible operations. Numeric detection reuses the shared Polars dtype helper and recognises
full names, short aliases, and Decimal. Numeric Values expose all seven operations; scalar
non-numeric Values (including Binary and Duration) expose count, distinct count, min, and max;
nested List/Array/Struct and Object Values expose count only. The filter-member picker loads its
initial list immediately, debounces non-empty searches by 250 ms, and aborts obsolete requests.
A displayed member list is keyed to the node's current data-identity hash
(`buildNodeDataCacheIdentity` over the node's upstream lineage and data-affecting config, plus
the active source) as well as the field/search pair, so when the graph or source changes the
previous dataset's members stop being rendered (and selectable) immediately rather than lingering
until the replacement response lands. Display-only pivot and
chart edits do not change that identity, so selecting a member neither hides the remaining
choices nor triggers a redundant member reload.
Column and Row placements persist `number_format: "general" | "number" | "percent" |
"currency_gbp" | "currency_usd" | "currency_eur"`, `decimal_places: null | 0..10`, and
`use_grouping: bool`; Row placements additionally persist `sort: "ascending" | "descending"`.
Value placements persist the same presentation trio plus
`sort_rows: "none" | "ascending" | "descending"` and
`color_scale: "none" | "low_red_high_green" | "low_green_high_red"` and
`color_scale_split_by: string | null`. A non-null split references a stable placement id currently
in Rows or Columns and is valid only while the Value has an active colour scale. The numeric-format
trio and nullable scale split are required on every version-1 placement that owns them; incomplete
cards are rejected rather than defaulted or migrated. Row sort defaults to ascending and Value
sort/scale default to none.
`options.sort_by` persists the selected Row/Value placement id or null for default ascending Row
labels; an absent `sort_by` resolves to the sole active Value sort, else null. Placement cards
render none of these controls. The Configure subview omits the redundant `Configure <pivot name>`
page heading and begins with its committed Pivot name control. The standalone Sorting, Formatting, and Conditional Formatting
titles preserve heading semantics while their text uses the shared `EditorLabel` contract:
11px, bold, uppercase, `0.08em` tracking, and muted text. Each is followed after the standard
`mt-1.5` spacing by a full-width `rounded-lg` bordered settings box. Sorting selects the target and
direction. Its width-constrained
`Sort by` and `Order` controls share one
two-column row; changing them atomically resets dormant Row directions to ascending and every
non-target Value's `sort_rows` to none. A full-width
Formatting section follows Sorting with the same standalone-title-then-bordered-settings pattern and
lists placements in Columns, Rows, then combined-`value_order` output order without an explanatory
introduction. Each row is identified by its kind position and field/display label without exposing
its internal id; Values and selected formulas keep their mixed display order but number
independently per kind, so a leading formula never shifts a `Value N` label. Numeric Columns/Rows and numeric-producing
Values expose native Format and Decimal places selects plus a Thousands separator checkbox.
Format choices are General, Number, Percentage, Currency (£ GBP), Currency (US$ USD), and Currency
(€ EUR); precision is Automatic followed by 0 through 10. Non-numeric placements remain visible
with a Not numeric explanation. Filters are omitted because they do not appear in the result
matrix. General/Automatic leaves grouping visibly inactive; checking its separator control
switches that placement to Number so the requested commas take effect. Empty displayed zones
explain that a displayed field must be added. Each control change
commits exactly once, affects neither `pivotCalculationIdentity` nor automatic calculation
scheduling, and rerenders retained members/cells immediately. Moving a formatted placement among
Columns, Rows, and Values preserves its complete formatting trio; moving it to Filters removes
those display-only settings, and moving a Filter into a displayed zone starts at General,
Automatic precision, with grouping enabled.
A full-width Conditional Formatting section follows Formatting with the same standalone title and
  a bordered rules box beneath it. `Add rule` is inside that settings box, after the rule list and
  any empty-state text at the bottom, rather than beside the title. Its ordered list is derived from Value placements whose `color_scale` is not
none, so all persisted rules are simultaneously visible in Value-placement order. Each rule row
contains a Value selector, a scale selector, a `Split scale by` selector, its Low/High preview, and an explicitly named Remove
button. Selector options contain the row's current Value plus compatible numeric Values without an
existing rule; changing it atomically moves the scale and split to the new Value and resets the former
Value to none/null. Split options are None (the entire Value domain), followed by the currently
placed Rows and Columns grouped and labelled by zone; Filters and Values are never eligible. A split
references the placement id, not its field name, so moving it between Rows and Columns preserves the
rule. Removing it or moving it into Filters/Values atomically clears every dependent split.
`Add rule` selects the first compatible unformatted Value in placement order and assigns
`low_red_high_green` with a null split; it is disabled when none remains. Removing sets that Value's
scale to none and split to null.
Both rule previews use the same prominent Excel-style three-colour stops as the table cells:
red `#F8696B`, yellow `#FFEB84`, and green `#63BE7B`; the reverse scale swaps only the endpoints.
Changing an aggregation to a non-numeric result atomically resets its colour scale to none and split
to null. Empty
and ineligible states explain why no rule can be added; once every compatible Value has a visible
rule, the disabled Add rule action is sufficient and no completion message is rendered. Removing or moving the active sort
target outside Rows/Values clears `options.sort_by`; crossing between Rows and Values preserves the
target with a valid direction for its new zone. Effective sort changes affect
`pivotCalculationIdentity`; `sort_by` choices with identical effective ordering, colour-scale and
scale-split changes, and numeric-format changes do not.
Missing upstream fields remain in place with `aria-invalid` and an
explicit unavailable-field message. The Configure subview has no preview/refresh callback:
committed calculation changes are observed by a mounted lower Pivots or Charts pane, which
automatically schedules the affected Pivot calculation. Presentation-only names and Chart
appearance remain outside the Pivot calculation identity and rerender from retained results.

**Explore pane ordering.** `NodePanel` declares exactly five Explore panes in this order:
`code`, `overview`, `pivots`, `charts`, `export`; `relationships` is not a valid `ExplorePane`.
The Pivots tab sits between Overview and Charts and renders `ExplorePivotsConfig` in its labelled
tabpanel. The active `ExplorePane`, including `pivots`, is stored by node id in
`useUIStore.explorePanes` so switching to another node and back restores the same selection.

## Edge cases and invariants

- Column selectors accept unavailable/empty preview schema through their editor-specific text or
  persisted-value route; a known value is not silently erased just because upstream preview data
  changed.
- Explore chart ids are stable persistence identities, while the visible `Chart N` label follows
  array order. Adding or toggling a chart is display-only and must not invalidate the Explore
  dataframe/report cache or increment the graph's execution-structural version.
- Explore pivot ids are stable persistence identities and names are persisted display identities.
  Adding, naming, toggling, or configuring a pivot is display-only and must not invalidate the
  Explore dataframe/report cache or increment the graph's execution-structural version.
- Schema/output rows that are persisted but incomplete stay editable. Fresh inferred rows can be
  filtered/merged before persistence without making existing user rows disappear.
- Rating table normalisation supports missing/malformed entries by producing the editable table
  contract; two-way grids keep their cartesian factor coordinates aligned with their entry values.
  It preserves canonical row order and valid `factor_dtypes` metadata instead of
  dropping either during a view-only open/save cycle, and leaves an absent or null
  `default_value` as it is rather than filling one in.
- `frontend/src/panels/editors/shared/tableClipboard.ts` parses tab/newline data before applying
  it, while the rating/banding grids validate their target coordinates and numeric values.
- Path tools preserve/rewrite only recognised path prefixes. JSON path validation and
  canonicalisation hints are advisory client checks, not an alternative backend execution grammar.
- Input chips and live-switch mapping rows are keyed by `edgeId`, so a removal can never route
  to the wrong edge. Live-switch rows display `name` (with the same `frameUnresolved` warning
  state as chips) and read/write `input_scenario_map` by that same `name` — two frames from one
  API input are two distinct map keys, individually routable for the first time. A frame
  rename's atomic commit updates every name-referencing config in the same pass that rebinds
  the edges: `input_scenario_map` keys on downstream live-switches, `input_mapping` values
  on downstream Transform and Load File nodes, and `output_mapping[].source_port` on a
  downstream Quote Response, whose enabled entries must stay distinct. Disabled entries
  follow the rename but do not participate in collision checks, matching save and flattening.
  An instance's input mapping is its edges'
  `in__<name>` handles, which a frame rename does not change. The commit is **preflighted**: before anything mutates, every affected target's
  post-rename input-name set is checked for duplicates (the new name colliding with another
  input already on that target), and a collision rejects the entire rename with an inline
  error naming the target and the colliding name — no config, edge, or mapping mutation
  occurs. Name-referencing config can never half-apply or overwrite an existing key.
- An ordinary source-label rename derives the old and new `edgeInputName` for every outgoing
  edge and uses the same duplicate preflight and atomic mapping migration as an API-frame rename.
  Sanitisation-only no-ops do not rewrite mappings. Either rename leaves a coded ordinary polars
  transform's `config.code` and parameter names untouched: the transaction records the
  logical-name binding `input_mapping[<old input name>] = <new input name>` on every such
  consumer (unless an existing entry already follows that edge), drops identity entries and an
  emptied mapping, and rejects — before any mutation — a rename whose logical input names would
  collide on a target, with the same inline error the edge-name preflight uses. Codegen then
  emits the parameters under their logical names with `input_mapping=` on the decorator, and the
  executor binds them, so preview rows before and after the rename, and after save and reload,
  are identical. Uncoded transforms and other node kinds keep their edge-derived names. The same transaction rewrites scalar
  exact-input selectors on downstream Optimiser (`data_input`, `banding_source`) and Optimiser
  Apply (`ratebook_input`) nodes when their selected edge is renamed.
- A paste is such a rename of every pasted input a pasted node reads: each pasted edge is
  read under its input's new name (`raw_rows copy`'s `raw_rows_copy`), so the pasted nodes
  go through the same transaction (`reconcileGraphInputBindings`, the copied nodes under
  their new ids before and the resolved paste after) and a pasted coded Transform reads the
  pasted input through `input_mapping`, a stepped one through its rewritten step
  references (FEG-06). A paste brings only the edges between the nodes copied together, so a
  node pasted without its input arrives unconnected, its code still naming the original
  input; connecting that input to it makes it read the original again, with no change to
  its code.
- `edgeInputName` resolves an editor-only edge sourced by a drilled submodel's composite Input by
  matching the edge's opaque `sourceHandle` to the existing `SubmodelBoundaryPort.id` (which
  equals the public port name), then sanitising that port's `id`. A missing handle, non-Input
  boundary, or unknown row is an invariant violation and throws rather than falling back to the
  composite node's literal `INPUT` label.
- `edgeInputName` treats only API-input sources' handles as frame names; a submodel
  `out__` edge's input name is the output's name, resolved by the backend identity endpoint; and every other
  node type derives the sanitised source label. Renaming an occurrence renames its alias (the node id follows at Save, when the reparse re-keys it to the name, so `node.id == data.label == config.alias` holds in every parsed document), validates identifier syntax (refusing with `Occurrence names must be identifiers; use "<functionName>".`) and uniqueness among parent nodes (refusing with `"<name>" is already used by another node.`), and leaves downstream public port names unchanged; an instance's outputs are named after it, so an instance's rename renames those frames and reconciles their consumers as an ordinary node rename does.
- The API-input editor rejects a frame label that fails backend invariant B4 (not an ASCII
  identifier, or a Python hard keyword) at commit time with the same inline validation used
  for blank/duplicate labels (`apiInputLabelIssue` — the exact ASCII mirror) — the label is
  the downstream argument name, so an invalid label never reaches the config.
- A committed frame label the server's naming rule refuses for another reason (a consumer
  would receive a name the generated module or support code binds — a preamble or utility
  helper) shows that `reserved_input`/`support_input` violation's message under the label
  field, in the field's error slot, while the label is the one the violation names; a
  pending commit refusal takes precedence. Renaming the label clears it at once, and the
  revalidation answer confirms it.
- WebSocket graph updates retain rejected edges for repair, so a null-handle API-input edge can
  reach the panel even though the canvas cannot author one. Its chip and output block use the
  `<unresolved>` marker with `frameUnresolved`; a named stale handle is retained verbatim. Neither
  state aliases the source's sole emitted table.
- `frontend/src/panels/editors/OutputEditor.tsx`'s per-frame block label is the edge's input
  name via the same shared helper, and the persisted `source_port` key (`framePortId`)
  *equals* that name by construction — the frame label for API-input edges, the sanitised
  source label otherwise — so display and persisted identity cannot diverge. An unresolvable
  API-input edge renders the block header in the explicit unresolved state (parent label
  retained as identifying text plus a visible warning marker), never a normal-looking fallback.
- The Output editor mirrors the backend's one-frame-per-array-level rule
  ([JSON shredding](../json-shredding/high-level.md)): over the active rows (enabled, with a
  column and a grammatical path) a frame emits at the deepest array prefix of its paths (a
  path's segments through its last `[:]`, object hops included, so `$[:].left.items[:]` and
  `$[:].right.items[:]` are two levels), and when two frames emit at the same level a danger
  banner names the frames and the level and says to join them upstream (for example with a
  Join node) or map one of them to a different level. A frame whose array prefixes do not form
  one chain is left to its own error. The path-conflict warning marks, over the active rows of
  every frame, two columns of one frame on one path and every row that uses a place in the
  document as a different kind from another row (a field, an object or an array, such as
  `$[:].cover` beside `$[:].cover.drivers[:].driver_id`); one field mapped by several frames is
  not a conflict. A path ending at `[:]` is refused as it is typed. The banner and the warning
  never block an edit; the backend validator is the authority.
- The API Input label, table-path and column name/path fields and the Output mapping path
  field are the shared `ValidatedTextField`
  ([frontend shared](../frontend-shared/low-level.md)): the API Input fields pass the
  `OnUpdateConfig` result so a refused commit keeps its draft and shows `commitError`, and the
  Output path passes its per-frame conflict warning.
- A `date` column's row in the API Input editor adds a format field (`ValidatedTextField`,
  labelled "Date format", placeholder `ISO_DATE_FORMAT`): empty means ISO `%Y-%m-%d`, and
  anything else must hold a `%` directive (`validateDateFormat`, the backend's rule). A
  committed format is written as the column's `format` and, like a name, path or type edit,
  confirms the column. `writeV2` writes `format` only for a `date` column, so changing the
  type away from `date` drops it, and a switch back reads ISO until a format is set again.
  Inherit, cascade and add-keys carry a date column's format with its type and levels
  (`buildPathInventory`, `buildInsertedColumns`), and a table's mapping JSON includes it.
- Edge Join roles are never config values: they come exclusively from the incoming edges'
  `targetHandle="base"` / `targetHandle="join"` values and can only be exchanged by the atomic
  swap action. Creating, connecting, swapping, splitting, or deleting role edges does not write
  a second role representation into node config. Two distinct frame edges from one API Input are
  valid when their exact input names differ. Cross joins persist no keys. Non-cross joins use either
  a non-empty normalised `on` list or equal-length non-empty `left_on`/`right_on` lists; both forms
  cannot coexist. The UI lists all and only the backend-supported modes: `inner`, `left`,
  `right`, `full`, `semi`, `anti`, and `cross`. Its diagnostic panel uses danger tokens because
  every listed issue blocks a valid save. Each visible blank or known-missing join-key selection is
  marked with `aria-invalid` and a danger border, including the active mode's required empty
  control or controls when a non-cross join has no keys.

## Error handling

Editor-local API failures are rendered as their respective lookup/action error state. Invalid
input is marked by the control or rejected at its parse/normalisation point. Unknown node types,
broken instance configuration and unrecognised IO options are surfaced visibly by panel/editor
diagnostics; no generic editor fabricates a replacement config. The unknown-node-type banner
links to the published node reference, which opens in a new tab; the editor's server does not
serve the documentation.

## Testing

- `frontend/src/__tests__/hooks/useAnalysisRequestIdentity.test.tsx` — `wholeDataStatus`
  orders the cache's facts and the editor's answer into one status and `wholeDataStatusText`
  words each (no point yet, an answer awaited, building, not cached, partial, a server asking
  for caching again, out of date, out of date with a failed refresh, refused, a failed read, a
  failed question), and data that could not be read is never counting;
  `frontend/src/__tests__/editors/BandingEditorStats.test.tsx`,
  `frontend/src/__tests__/editors/RatingStepEditorLevels.test.tsx` and
  `frontend/src/panels/explore/__tests__/ExploreRelationshipsPane.test.tsx` — each editor shows
  the server's reason for a refused data point and "Couldn't read the data: …" for one that
  failed, asks no whole-data question then, and Banding never shows "Counting…" for it.
- `frontend/src/__tests__/editors/SubmodelEditor.test.tsx` covers per-input missing
  columns, unavailable error text, owner panels without instance warnings and
  clearing the section after a new preview; `frontend/src/api/__tests__/client.contract.test.ts`
  covers parsing these warnings and refusing a columnless `missing` or an
  `unavailable` without its error.
- `frontend/src/panels/editors/polarsSteps/__tests__/PolarsStepsEditor.test.tsx` — quick-add seeds the start input, a chosen start input is written when there are several, the grouped menu adds a step and the rendered code is written into the config, one card opens at a time through the disclosure with Escape collapsing, move, delete and drag rewrite the list (the open card following its step, and through an undo that puts an earlier step back: the open card and the pointed step are held by step id), a render error badges its card without moving the user and "Go to error" opens it, source errors read "Start from", execution lines map to steps, the switch waits for a successful render and confirms (in the zero-input state too), a malformed persisted step renders as an invalid card that can be deleted, and a zero-input node switches to empty code. Its frame-mode cases: no start card and no selector, the render request carries `start: "frame"` and the eligible names, an added step is Step 1 and is written without a source step, the first card can be moved and opened by "Go to error", a persisted `source` step is an invalid card, `Add step` withholds join and concat while keeping group by, pivot and unpivot, and the switch on an empty list writes empty code. Its experience cases: with the real canvas shortcut handler mounted and a step card's select focused, Delete, Backspace, Ctrl+A, Ctrl+C (the clipboard unchanged, no toast), Ctrl+V (a populated clipboard, no paste) and Ctrl+G (two nodes selected, no dialog or toast) leave the graph alone while Ctrl+S and Ctrl+Z still act; focus moves into a new card's first field (Add column's name, with the formula box showing its example), a preset entry adds a step computed as it, from its own copy of the preset, and the card is titled by its calculation ("Round" from Number function, then "Clip" once its Function changes), read as its form reads it with the earlier variables and Alt+arrows move a card keeping its focus; stale code dimmed with a neutral note naming the unfinished step and the card's "Needs" line, a failed render request marking no card, and a successful render clearing both; a run failure on a step's lines badging that card with the message's first line and "Go to error"; collapsed cards naming unknown columns, also after a reorder; summary parts with column-change notes, none where the columns are not exactly known; the free-code columns request carrying the node id and the inputs' known columns, a free-code card noting the column its resolved columns add, a later card flagging a name outside them and offering the new column, and an unresolved free-code card saying why; three action slots on every card, the summary in the label's column and the number as muted text; card and code lines linked both ways, multi-line ranges tinted whole, and the code highlighted; the card's text tokens reaching 4.5:1 on its surface; and the code fading only after 400 ms of pending.
- `frontend/src/panels/editors/polarsSteps/__tests__/AddStepMenu.test.tsx` — the five sections in order with the Add column entries first, the search box takes focus, arrow keys move between it and the entries and wrap, Escape closes and returns focus to the button, Close closes without adding, a chosen entry is handed back with its preset, search reaching the other calculations, the window aggregates and the Change types presets with each hit naming the step it adds (`sum` telling Window: sum from Group and aggregate, `join` finding Join text while Join another input is withheld), matching name, description and Polars call (not SAS or Excel names), ranking an exact name or Polars call first and capping the list at ten, Enter adding the first hit and leaving focus to the new step, the foot showing the focused entry's description and Polars call, withheld kinds staying withheld while filtering, and a disabled button staying closed.
- `frontend/src/panels/editors/polarsSteps/__tests__/calculations.test.ts` — every "Computed as" entry starting an expression the step check accepts and naming itself back through `calculationOf`, a typed formula and a saved hidden function read as the Formula, the type conversions and `fill_null` left out of the list, `calculationExpr` carrying a function's Of, a window's value and a sum across's or a coalesce's first part and keeping same-kind arguments, and `stepTitle`/`stepIcon` for an Add column card and any other kind.
- `frontend/src/panels/editors/polarsSteps/__tests__/fields.test.tsx` — column completion matching, with every match listed (more than eight), and the list scrolling itself, not the panel, to an active row arrowed out of its view; keyboard and mouse completion in the column box and chip list, and focus staying in the box through a completion and a commit; Tab on an empty box taking nothing, Enter taking the active match, an exact name kept, type notes and the tinted active row; unknown names marked on chips and pickers with the closest name offered, and not judged while the columns are incomplete; a fresh condition's value following its column's type and an edited value left alone; and the single value control with its kind marker.
- `frontend/src/panels/editors/polarsSteps/__tests__/forms.test.tsx` — every step form only produces schema-valid payloads: variable, membership (including switching an empty list of a column whose type is unknown to numbers and adding one, and keeping the kind of number through a value's removal and a switch to "is not one of"), string-operator, function-argument, cast, rename, sort, unique, concat, fill-null, group-by, join, pivot and unpivot forms; formula text editing, completion, focus retention and the error note clearing on revert; the structured fallback for a formula holding a window; and the if-then, window, text-join, sum-across and coalesce expression editors: an if-then's branches added, boxed, removed and led by "Otherwise, when", a window's value switched to an expression and dropped for a row count, its row filter under More options (withheld and dropped for a positional aggregate), and clip, fill_null and divide arguments taking a column or an expression. Its experience cases: function completion arriving as a call with the caret inside, the argument tip, function names in any case, a column sharing a function's name, a fully typed name kept, and an unknown column offered and rewritten; the aggregation row's reading order, self-naming, count descriptions, a new row's column and its disclosure opening for a saved filter; the join's right-key suggestions, key pairing, kind descriptions, More options, an unknown right key, and the one-input hint; sentence order for limit, rename and sort, the When/Keep leads with all or any, sentence-case labels; and the Add column default. Its "Computed as" cases: a function step's Function select listing its own section only and no select on a Formula, If-then or Window step, an operand expression's select with its four sections, a saved conversion shown as its formula, the functions a typed column cannot take left out, a switch keeping the computed value and same-kind arguments and returning to an earlier calculation restoring its draft (unfinished formula text included, typed or completed, and a left calculation staying selectable whether unlisted or not taking the current value's type), a part's drafts staying with it when an earlier part is removed (also when the two read the same), an undo that brings a removed part back starting every part afresh, a branch's drafts surviving the list shrinking to one, and a function offered by a word of what it does (`trim` inserting `strip()`). Change types' "Values that don't convert become missing" writes `strict: false` and clearing it `strict: true`. Its column-type cases: Change types parsing a text column into a date with a format that starts at the ISO one and leaves with a non-date type, a category offered only text with the reason a saved number cast fails, every type and no format while the type is unknown; a membership list holding its column's kind of value and number with no type to choose, refusing a saved list of another kind at the field until its type is changed, refusing a value a Decimal column's scale can never match and asking for the type while it is unknown, and taking cells pasted from a spreadsheet row or column as one value each (a cell that is not a whole number for a whole-number column refusing the paste); a formula refused for a cast Polars 2 does not make (naming the parse to use) or log of text, and committed with a parse function; std and var withheld for a duration; and `castFamily`/`decimalScale` over the type names Polars prints.
- `frontend/src/panels/editors/polarsSteps/__tests__/useRenderedSteps.test.ts` — empty, debounced, failed, transport-failed (a list-level error keeping the last code), out-of-order and pending render states; the render request carrying no columns, and the code reported before a free-code columns request that has not answered; no columns request for a list without free code; a failed columns request as each free-code step's reason; the node id and the eligible inputs' known columns sent to the columns endpoint (the frame's only in `frame` mode); and a free-code step's resolved columns keyed by its id, kept while a later step is pending or unfinished and retired once the free code changes.
- `frontend/e2e/polars-steps.spec.ts` — the browser journey: a new Transform asks for an input, connecting one seeds the start step, Limit and multiline Free code steps added from the chooser re-render the generated code, a following Limit step consumes the custom frame, the preview includes its new column, Save writes the rendered body, with no `config=` and no step file, and reopening rebuilds the step cards and editable snippet from it. Its further journeys seed a Data Input, a Rating Step, a Scenario Expander and an External File in step mode, each adding a Limit step, previewing its rows, saving and reopening. Its code-columns journey gives the fixture Rating Step a table entry, opens its Transform tab's code box once the node's preview has recorded `browser_relativity`, types `pl.col("browser_r` pausing past the commit debounce on every key (each pause clears the node's recorded columns), and sees `browser_relativity` offered. The Data Input one: its Transform tab shows the step builder without a start card or input selector, the chooser withholds join while keeping group by, a Limit step renders `df = df.head(2)` and the preview shows exactly the first two sample rows, Save writes `steps` into `config/data_input/<name>.json` (no `code`) and the rendering after the load scaffold in the module, and reopening restores the card.
- `frontend/e2e/node-editors.spec.ts` — the editors' fields in the browser: the membership list's column type and pasted cells, the Rename refusal, the saved row-count Group by reopening as a step, the Constant's cleared name, and the Banding factor's missing column marked on open.
- `frontend/src/panels/editors/polarsSteps/__tests__/derivedColumns.test.ts` — column derivation through each step kind; suggestions from the start input only; column types following the start input, casts, renames and replacements; completeness and exactness; join output columns equal to the shared Polars fixture; column-change notes; unknown names, a join's right keys included, and the columns read by a window's expression and row filter, every if-then branch, operand arguments, a sum across and a coalesce; and the columns after a free-code step: none until resolved, the resolved ones (new columns marked as made, complete and exact in a Transform, so a following card is offered them and a name outside them is unknown) and, on a frame surface, suggestions only.
- `frontend/src/panels/editors/polarsSteps/__tests__/formula.test.ts` — formula parsing and printing round trips, plain-English errors with the position where reading stopped, function names read in any case and spelled as the catalogue does, operand arguments (`clip(irpm, -cap, cap)`, `divide(premium, limit)`) and `sum_horizontal` and `coalesce` parsed, printed and renamed, plain-value arguments still refusing a column, and `callAtCaret`.
- `frontend/src/panels/editors/polarsSteps/__tests__/stepProblem.test.ts` — every malformed persisted step shape (top-level and nested) is reported as a problem, and summaries, column and variable suggestions never throw around it.
- `frontend/src/panels/editors/polarsSteps/__tests__/stepShapes.test.ts` — every step in the backend-generated step shapes fixture (each the backend's reading of a step list's rendered code; `tests/test_polars_steps_catalogue.py` keeps it current and complete) passes the persisted-step shape check before and after `canonicalStep`, summarises without a missing setting, gives its read columns and the columns after each step, and opens its form.
- `frontend/src/__tests__/editors/TransformEditor.test.tsx` — step mode is selected when `config.steps` is a list, code mode shows the discard notice, and the code box completes the inputs' columns and then the columns the node's code creates.
- `frontend/src/__tests__/editors/ExploreCodeEditor.test.tsx` — the Transform pane completes the input's columns and then the columns the node's code creates.
- `frontend/src/panels/__tests__/useRecordedNodeColumns.test.ts` — the columns a node's last preview recorded under the active source are returned, another source's (or an untagged stash) are not, and nothing is returned before a preview; they are kept through code and steps edits that clear the stash, dropped by any other setting change and by a source switch (before and after the stale stash is invalidated) and not restored by changing the setting back or switching back, replaced when a refreshed preview records different columns, and keep one identity for equal content.
- `frontend/src/panels/editors/shared/__tests__/SteppedCodePane.test.tsx` — the pane renders the step builder for a `steps` list in either start mode (passing the start mode, the node id and the eligible names through), the code box otherwise, and the discard notice above the code box; the code box completes the input columns and then the node's own (only the node's own when it has no inputs), a frame-mode list starts from the same columns with each duplicate keeping its input type, and the list keeps its identity while an edit leaves both column lists alone.
- `frontend/src/panels/__tests__/NodePanel.test.tsx` — every Transform tab mounts the stepped pane in `frame` mode with the replace-config and run-error props and the surface's hint: the eligible input names are the connected edge names for an External File and empty for a Data Input, Scenario Expander, Rating Step and Model Score, while the input chips show the connected inputs regardless. A Model Score's Transform tab receives the node's recorded columns, kept through a code edit that clears the stash and dropped by a change to another setting, and the Transform and Explore code editors receive a node's recorded columns.
- `frontend/src/panels/editors/__tests__/DataInputEditor.test.tsx` — changing the provider or the format keeps a `steps` list (empty and populated, including the Databricks provider) exactly as it keeps `code`; `steps` is not reported as an unexpected configuration key by the shared IO format editor or the Databricks branch (both allowlists know it), and a step list that cannot be rendered is not either, while a genuinely unknown key still is.
- `frontend/src/utils/__tests__/polarsStepInputs.test.ts` and `frontend/src/utils/__tests__/graphSnapshot.test.ts` — the surface table and `stepInputNames` (edge names for a transform, none for a Data Input, an error for a type outside the table), and a stepped Data Input's materialised `code`, and the node data's `editor` state, excluded from the dirty fingerprint like a transform's.
- `frontend/src/panels/editors/shared/__tests__/PolarsCodePanel.test.tsx` — the Polars
  code editor retains its code hint and `return df` footer without displaying a
  trust statement. The execution trust boundary remains documented in
  [sandbox-security](../sandbox-security/high-level.md).

React/Vitest tests cover editor interaction under `frontend/src/__tests__/editors/`,
`frontend/src/panels/editors/__tests__/`, `frontend/src/panels/editors/banding/__tests__/`,
`frontend/src/panels/editors/rating/__tests__/`, `frontend/src/__tests__/components/form/`, and
`frontend/src/components/form/__tests__/`. They exercise committed text/code/grid edits, IO/API
schema paths, output paths, banding and rating editing, clipboard-related grid behaviour,
Databricks/MLflow selection, panel dispatch/lazy loading and accessibility. There is no dedicated
test file for every small barrel/style/helper module; those are covered through their consumers.
`frontend/src/__tests__/editors/ExploreChartsConfig.test.tsx` pins add/configure/back/toggle,
independent multi-card state, stable id allocation, and malformed-state
diagnostics; `frontend/src/panels/__tests__/NodePanel.test.tsx` pins the lazy Charts-pane dispatch.
`frontend/src/__tests__/editors/ExplorePivotsConfig.test.tsx` pins add/configure/back, multiple
cards, stable id allocation, malformed-state diagnostics, and the
absence of a speculative toggle. The same NodePanel suite pins the five-pane ordering, absence of
Relationships, Pivots-pane dispatch, and per-node Pivots selection memory.
The Pivot field-schema handoff is covered at two levels: `frontend/src/panels/__tests__/NodePanel.test.tsx` proves that a
current identity-matched Explore report replaces the connected-node preview schema, including
the authoritative empty-report-schema case and the stale-report fallback; an App integration
case mounts the real `ExplorePivotsConfig` consumer and proves that a cold cache-status hydration
renders the report's post-code fields as field-palette actions without waiting for preview rows.
`frontend/src/__tests__/editors/EdgeJoinEditor.test.tsx` pins fixed role displays and swap
availability, all seven join options, same-name/asymmetric mode transitions, automatic key
clearing for `cross`, advanced Polars options, the required row order moving with the join type
unless chosen, and visible diagnostics for invalid role-edge/key state, including danger styling
and field-level invalid-key borders.

The input-identity work is pinned by `frontend/src/panels/__tests__/NodePanel.test.tsx`
(`name` derivation for API-frame edges — sole frame included — ordinary sources, and submodel
`out__` edges whose input name is the output's name, resolved by the backend identity endpoint; the `frameUnresolved` warning chip for a
zero-eligible-frame API source; the unresolved→resolved transition under an unchanged name
string clearing the warning; signature-driven refresh on a frame rename; two frames from one
API input rendering two distinct, independently removable chips whose names equal the
generated argument names; exact chip text, tooltip and removal-control names remain
public frame names after occurrence alias/display-label changes with one or two outputs),
and by `frontend/src/panels/editors/polarsSteps/__tests__/PolarsStepsEditor.test.tsx` (start-input options, persisted selections, and render
request input names stay frame-named after source identity changes), by LiveSwitch cases (two frames from one API input render two rows
with two distinct names and two independent `input_scenario_map` keys; a frame rename migrates
its map key atomically with the edge rebind; a zero-eligible-frame API `InputSource` renders
the row's unresolved warning marker/tooltip), by the ApiInputEditor identifier-validation
cases (non-identifier and keyword labels rejected inline before commit, and a rename
collision preflight rejection surfaced inline via the `OnUpdateConfig` result with the graph
asserted unchanged), by the editor suites
that render `InputSourcesBar` (`ModelScoreEditor`, `OptimiserApplyEditor`,
`ScenarioExpanderEditor`, `BandingEditor`, and the hover suite), by the OutputEditor suite's
name-equals-`framePortId`, unresolved-block-header and same-array-level banner cases, and by
`frontend/src/utils/__tests__/apiInputPorts.test.ts` for the shared `edgeInputName`
derivation. Every suite constructing `InputSource` fixtures (Transform, RatingStep, LiveSwitch,
ScenarioExpander, ModelScore, OptimiserApply, Banding, ExternalFile, ExploreCode, and the
hover suite) supplies the required `InputSource.name` property.

Optimiser and Optimiser Apply selector tests additionally pin that option text and persisted
values are the exact per-edge names, including two frames from one API Input; source node ids and
labels never appear as selector identities. A selected input rename is migrated atomically, while
an unmatched stale value is visibly invalid and is never translated through the old node-id
representation.

Browser coverage for authoring flows is in `frontend/e2e/data-io-nodes.spec.ts`,
`frontend/e2e/persistence/api-input-render-gate.spec.ts`,
`frontend/e2e/persistence/api-input-v2-native.spec.ts`, and
`frontend/e2e/persistence/api-input-frame-alignment.spec.ts` (downstream frame-naming chips
alongside its canvas geometry assertions).

`frontend/src/__tests__/editors/ApiInputEditor.test.tsx` pins the structured-file extension
filter and XML cache action, and a server name violation shown under the frame label it
names until that label changes. `frontend/src/panels/editors/__tests__/_shared.test.tsx` pins
navigation/rendering for a directory whose `size` is null and ensures no numeric/`NaN` size is
shown, and that the code editor shows a stored value that moves under typing not yet flushed and commits nothing of it, keeps typing made after its own commit when that commit's echo arrives, and holds its typing as an open draft that `commitOpenDrafts` commits once. `frontend/src/components/form/__tests__/panelDraftsUndo.test.tsx` drives a code editor's text, the colour picker (with and without each step previewed), an Edge Join key box at the place of a row a change from outside removed, and the Columns tab's empty selection: each, moved under from outside, shows the store's value and writes nothing, and committed, writes once and is put back by one Undo. `frontend/src/panels/editors/__tests__/FileBrowserCachedDirectory.test.tsx`, over the
real listing cache with only the list transport substituted, goes into a folder that is refused,
back up to the cached parent, and picks its file with no error left on screen.

The Data I/O component matrix covers guarded capabilities, ordered provider
groups and fields, dependency/build/snapshot states, atomic provider changes
and undo, schema merge/preservation, output direction and code-panel
exclusion, destination mismatch, pending-write remounts, structured outcomes,
and overwrite confirmation. `frontend/e2e/data-io-nodes.spec.ts` exercises the
canonical nodes through save/reload, snapshot/offline execution, and write.
`frontend/e2e/persistence/api-input-v2-native.spec.ts` remains a canonical API-frame schema-continuity
suite; it does not test or preserve v1 migration behavior.

The initial Banding-to-Rating configuration-shape matrix is:

| Variant | Owning component | Representative fixture/contract | Smallest proving tier | Browser escalation |
|---|---|---|---|---|
| Categorical Banding | `frontend-node-editors` | `frontend/src/panels/editors/banding/__tests__/BandingRulesGrid.test.tsx::makeFactor` with categorical rules and value/match-count cases | Component | Included only as one factor in the mixed journey. |
| Breakpoint Banding | `frontend-node-editors` | `frontend/src/panels/editors/banding/__tests__/BreakpointGrid.test.tsx` boundary/label/order fixtures and `frontend/src/__tests__/editors/BandingEditor.test.tsx` mode cases | Component | Included only as one factor in the mixed journey. |
| Mixed three-factor Banding→Rating | `frontend-node-editors` | Generated `browser_mixed_banding.json` and `browser_rating.json` from `scripts/run_frontend_e2e_server.py` | Browser | Authoritative cross-editor Cartesian rebuild, edit, save, and reload journey. |
| Zero-level configured factor | `frontend-modelling-optimiser-ui` | `frontend/src/__tests__/utils/banding.test.ts` zero-level classifier plus `frontend/src/__tests__/editors/RatingStepEditor.test.tsx` warning/no-stale-level case | Unit + component | None; a deterministic warning contract needs no browser duplication. |
| Malformed or partial draft | `frontend-modelling-optimiser-ui` | `frontend/src/__tests__/utils/banding.test.ts` malformed-default, blank-output, and partial-rule cases | Unit | None; invalid drafts are classification inputs, not a persistence journey. |
| Mixed Rating outputs | `frontend-node-editors` | `frontend/src/__tests__/editors/RatingStepEditor.test.tsx` multi-table `combined_outputs` selection/duplicate/output cases | Component | None until a cross-node persisted failure is found. |
| Persisted Rating table | `frontend-node-editors` | Generated three-factor fixture and eight edited Cartesian entries | Browser | Save/reload assertion is the owning evidence. |

`frontend/e2e/canvas-assurance.spec.ts` rebuilds eight Cartesian entries from
three two-level factors, edits a relativity, saves and reloads it, and captures
element-scoped 1440×900 and 1024×768 snapshots. Its optimiser selection
journey captures the same two supported viewport sizes. The protected Rating
rebuild is explicitly focused and activated with Enter, editing leaves with
Tab, and the save uses the platform keyboard shortcut.

The accessibility-automation boundary is a recorded no-new-dependency
decision: native semantic queries and explicit ARIA/focus assertions remain
blocking in Vitest, and the one stable cross-editor keyboard journey remains
blocking in Playwright. Screenshots protect visual state but are not treated as
an accessibility audit. A blanket axe-style scan is not added because the
repository has not defined a whole-application conformance claim or an owned
exception policy; reconsidering one requires a small named route set, rule
scope, browser, exception owner, and expiry rather than silently accepting
scanner noise. Canonical Rating/Output/API Input interaction tests continue to
cover new/edit/save/reload shapes; there are no migration-specific fixtures.

## Modelling config panes

The behaviour and non-goals are defined by
[the modelling/optimiser UI contract](../frontend-modelling-optimiser-ui/high-level.md#modelling-config-panes).

`frontend/src/panels/NodePanel.tsx` renders a modelling strip with Target, Features,
Parameters, Split, Train and Export for every known family, from `modellingPanesFor`. It uses the
shared preview tab control and per-node UI-store selection memory, and opens Target when none is
remembered, for both the tab and the editor body, without changing model config. The strip is
shown only when the modelling node's algorithm is one the capability table lists; an unset
algorithm leaves the gateway as the only editor content, and a non-empty unsupported value also
suppresses the strip and is handed to the modelling editor's explicit diagnostic rather than
treated as CatBoost.

`NodePanel` reads the remembered pane and selects only the Boolean presence of
`trainJobs[node.id]`. Its tab descriptors add the active indicator on Train while that job
exists, and otherwise a compact warning indicator ("<Pane> needs attention") on each pane
`ModellingConfig` reports through `onPaneIssuesChange` as holding a Train-guard issue. The report
carries its node id and a report from another node's editor never marks this one, so a node
change cannot show a previous node's state, and progress-only updates do not rerender the panel
chrome. The active tab panel keeps the shared `id`/`aria-labelledby` relationship.

`frontend/src/panels/__tests__/NodePanel.test.tsx` proves unset/supported/unsupported-algorithm
strip gating, the six panes for CatBoost and the GLM with a remembered Parameters pane restored,
same-node memory, independent memory for two nodes, the issue indicators for the reporting node
only, active-indicator routing, and no stale active state after a node change. The generic
indicator and keyboard
contract is owned by
[frontend-preview-explore](../frontend-preview-explore/low-level.md#modelling-config-panes).

## Optimiser config panes

The behaviour is defined by
[the modelling/optimiser UI contract](../frontend-modelling-optimiser-ui/high-level.md#optimiser-config-panes).

`frontend/src/panels/NodePanel.tsx` renders an optimiser strip for every optimiser
node from `OPTIMISER_PANES`: Data, Factors, Constraints, Solve and Export, in both modes.
It uses the same shared tab control, remembers the pane per node in the UI store, and opens Data
when none is remembered, for both the tab and the editor body. Its descriptors add
the active indicator on Solve, from the Boolean presence of `solveJobs[node.id]`, and a compact
warning indicator on each pane `OptimiserConfig` reports through `onPaneIssuesChange` as holding a
blocking Solve issue; a report from another node's editor never badges this one. It also passes
`onUpdateNodeConfig`, which writes config keys onto another node under the panel's read-only
guards, for the Export pane's Use in Apply node. `NodePanel.test.tsx` proves strip gating,
mode-dependent Factors, per-node memory, the issue indicators and the active-solve indicator.

## Recovery-only node surfaces

`frontend/src/nodes/PipelineNode.tsx` reads `_loadAvailability` independently of `_status` and
renders accessible unavailable/blocked labels and distinct card styling. The metadata comes only
from the validated recovery adapter. `frontend/src/nodes/UnavailablePipelineNode.tsx` is registered
under the reserved `unavailablePipelineNode` React Flow type; `NODE_TYPES` and the palette do not
include that value.

`frontend/src/panels/NodePanel.tsx` subscribes to the central document diagnostics and, after all
hooks have executed, branches to a recovery inspector whenever the selected node's load
availability is `unavailable`. A `blocked` node whose server-derived `scoped_editable` flag is
true mounts its normal editor with its blocking path and diagnostics reported in a banner above
it; a blocked node without that flag keeps the recovery inspector. For a document-wide recovery
read-only state, a ready `scoped_editable` node also mounts its normal editor together with the
node-scoped save affordance and the document's completeness entries for that node; a ready node
without the flag renders the static JSON configuration inspector instead of the normal editor
tree, which prevents editor effects as well as user events from starting
preview/train/cache/schema/publication actions behind the App-level capability fence.
Created read-only submodel instances retain the normal inert editor presentation, and all read-only
update handlers reject calls.

**Occurrence panels.** Every submodel occurrence's panel lists its definition's public
inputs under INPUTS, each with a selector of the occurrence's incoming connections (shown by
their frame names) or "not connected"; choosing a connection re-targets that edge to the
input, as one undoable edit, and an input left without one shows "not connected". The
selector is live on an instance, whose definition is otherwise read-only. An instance's
panel also lists MISSING COLUMNS by input: the `missing` schema warnings reported under its
occurrence id, one per column, or an input's `unavailable` warning with its error. A panel
is the same whatever the definition holds.
No MISSING COLUMNS section is rendered when the instance has no such warnings.

## Minimal unavailable-node removal implementation

`NodePanel` renders the repair affordance only for an `unavailable` recovery
node when `useDocumentStatusStore.capabilities.can_repair` is true. It passes
the node's `_recoveryId` and server-supplied `_sourceFile` to the document-level
repair flow; it never derives or submits source spans.
A known unavailable ordinary node may offer `Recover settings` as the primary action
and `Reset node` as the destructive alternative; submodels, their ports, unknown types
and blocked nodes have no settings to rebuild, so they show neither, and every
unavailable node keeps its removal. Which of the two a node is offered is the server's
answer alone: `useRepairOptions` asks `/api/pipeline/repair/options` once for every
node the inspector shows (the node and its submodel's listed unavailable nodes), and
asks again when the document's revision changes. The editor keeps no list of diagnostic
codes or node types it refuses. Until the server answers, both buttons show disabled; a
repair it refuses is withheld and its reason shown instead (one line names both when they
share it). So an Edge Join offers no Reset (a new join has no keys, and a join without
keys cannot be written), and a node whose connections are wrong (`node_topology_invalid`),
a removed node-level instance form (`@pipeline.instance`, `of=`, `instanceOf`, the
parser's message naming the one-node submodel form) or a request input or response node
under another name than its type's (`node_name_invalid`, READ-46, with the rename it
needs) offers removal only. A failed question admits nothing: both buttons stay
disabled, the failure's message shows, and `Check again` asks once more. A Recover the
server still refuses leads with the node's own diagnostics. Both places render their
repairs through one `RepairActions` component. The editor does not open an
unavailable submodel's definition, so that submodel's inspector lists the
definition's unavailable nodes (`submodels[config.definition_id]`) under
"Unavailable nodes in this submodel", each with its diagnostics, `Recover settings`
and `Reset node` for a known ordinary node as the server admits them, and `Remove node`
for any of them (an unknown decorator has nothing to rebuild), all submitted with that
node's own `_recoveryId` and `_sourceFile` (the submodel's file). `PipelineRepairTarget.action` chooses the dialog
transport and confirmation labels. Reset explicitly warns that settings/custom
code are replaced and configuration may be needed; recover explains that valid
settings and code are retained, that a function body the node never runs is replaced
and listed in the summary, and that remaining gaps surface as completeness. The
palette and reset service share `src/haute/node_defaults.json`. Healthy-node
panel headers carry no recovery affordance.

The confirmation dialog states the action and, for a removal, offers the
explicit choice to delete the config file the node references, if any (kept by
default). It shows no client-derived path: the server resolves the authored
reference.
Apply submits the document revision and target identity and disables duplicate
confirmation while in flight. Expected
409/422 detail is rendered in the dialog with focus retained; success closes
the panel only after App has atomically adopted the returned editor document.

Component tests pin unavailable-only visibility, capability gating, one apply
per confirmation, default config retention and the explicit deletion choice,
stale-revision errors, duplicate-submit suppression, and successful document
adoption. There is no migration UI.
# Analysis request identity (PR #227 corrective contract)

Banding statistics and Rating Step levels belong to the complete analysis request:
node id, active source, current input data version, and canonical factor/rules/bins
or requested columns. A changed question immediately stops presenting its previous
answer, error or loading state as current, even during the debounce interval and
when the input data version is unchanged. Superseded requests are aborted when
their effect is cleaned up, not when the next debounce expires. Success, failure
and completion callbacks may update only their own request's state, and continue
to respect the document execution fence. Equivalent canonical column sets or
changes to a factor's output name alone do not require a new statistics request.
