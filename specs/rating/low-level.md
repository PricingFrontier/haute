# Rating — Low-Level Specification

## Module map

| File | Responsibility |
|---|---|
| `src/haute/_binning.py` | Equal-width bins over a numeric column (`equal_width_bins`), the one definition of "the histogram of this column" every surface that shows one uses. |
| `src/haute/routes/_banding_stats.py` | Whole-dataset statistics for the factor being edited, over the shared data point its node reads, as a `PointAnalysisService`; owned by [server-api](../server-api/low-level.md#banding-statistics). |
| `src/haute/_rating.py` | Pure-logic frame transforms: banding rule evaluation (`_apply_banding`, `_banding_condition`, `_breakpoints_to_rules`), the shared rule preparation both the output expression and the per-rule claim expression are built from (`banding_comparison_expr`, `banding_temporal_ordinal_expr`, `parse_breakpoint_boundary`, `breakpoints_kind`, `banding_categorical_claims`, `banding_interval_claims`, `require_banding_type`, `banding_rule_claim_expr`) and the banding-factor loop (`apply_banding_factors`), rating-table lookup (`_apply_rating_table`, composed of `rating_table_lookup`, which builds a table's canonical lookup and its authored keyed entries, and `apply_rating_table_lookup`, which joins it with or without the miss guard; the assistant's data check measures lookups through the same two), combining (`_combine_rating_columns`, `_combine_rating_output`), exact dtype descriptor round-tripping plus the canonical factor-key form (`rating_dtype_descriptor`, `rating_dtype_from_descriptor`; `rating_key_of`, the key of a column of a dtype, with `_rating_key_expr` for a named column; `typed_level_keys`, the one reading of configured levels (a rating entry's key, a categorical banding rule's value, a traced value through `normalise_rating_key`) as values of the column's dtype and their keys, refusing a level the dtype cannot hold; a descriptor is the shared dtype codec's spec with rating's key names, restricted to the dtypes a rating factor supports), the rating-step loop (`_apply_rating_step_outputs`) and the two generated-code entry points (`apply_banding_from_config`, `apply_rating_step_from_config`). |
| `src/haute/_rating_step_config.py` | Rating-table config normalisation: canonical ordered row-array validation and optional `"factor_dtypes"` descriptor validation/preservation. |
| `src/haute/_banding_config.py` | Banding config normalisation: compact key/value-map ⟷ canonical row-array conversion for `categorical`/`breakpoints` rules (`expand_banding_config_from_sidecar`, `compact_banding_config_for_sidecar`, `normalise_banding_rules`, `normalise_banding_factors`). |

## Key types and data structures

- **Banding factor** (`dict`): `{"banding": "breakpoints"|"categorical", "column": str, "output_column": str, "rules": [...] | {...}, "default": str|null, "right_closed"?: bool}`. `rules` is a list of row dicts in the canonical in-memory shape; sidecars persist it as a `{key: value}` map instead.
  - `categorical` rule row: `{"value": scalar, "assignment": str}` (sidecar map: `{value: assignment}`); the value is read as a value of the banded column's dtype (`typed_level_keys`).
  - `breakpoints` rule row: `{"boundary": str, "label": str}` — empty `boundary` marks the open-ended tail (sidecar map: `{boundary: label}`). `parse_breakpoint_boundary` reads a boundary as a finite number, a `date` (`YYYY-MM-DD`) or a naive `datetime` (`YYYY-MM-DD[T ]HH:MM[:SS[.ffffff]]`, its hours 00 to 23, read by `_temporal_text.read_datetime` so every Python reads it alike), rejecting anything else, including a UTC offset; `breakpoints_kind` names the one kind (`"number"`, `"date"`, `"datetime"`) a factor's bounded breakpoints share and rejects a mix.
  Every factor, draft or configured, names one of those two types; there is no
  default type, and any other value (the removed `continuous`, a pseudo-type such
  as `"age"`, or none) is rejected by `validate_banding_config`, by runtime
  (`apply_banding_factors` checks every factor, a draft included, before it skips
  drafts, and `_apply_banding` checks again) and by the whole-data rule counts
  (`banding_rule_claim_expr`), each through `require_banding_type`. A configured factor also needs a non-empty
  `column`, `output_column`, and `rules`, and at least one rule usable for its type.
  Mixed rule vocabularies such as `{key, value}` are rejected by the shared config
  validator before save/codegen. Runtime rejects blank assignments and invalid
  breakpoint sets. A factor with its type and otherwise-empty fields (the editor's
  new factor is `breakpoints`) is the documented draft no-op.
  Execution (`apply_banding_factors`) and the node's column contract
  (`_builders._banding_columns`) share one test, `banding_factor_is_active`: a
  factor with an empty `column`, `output_column`, or `rules` is skipped, and the
  contract neither reads its column nor declares its output, so the two cannot
  disagree about a factor that is still being written.
  Active factors have distinct `output_column` values, compared exactly as
  execution aliases them: `require_distinct_banding_outputs`
  (`_banding_config.py`) refuses the first repeated one with a
  `ConfigSettingError` (setting `factors`) naming the column and both factors
  by 1-based position and input column. `validate_banding_config` (save, the
  assistant, recovery inspection) and `apply_banding_factors` (executor and
  standalone) both call it; draft factors are left out.
- **Rating table** (`dict`): `{"factors": list[str] (1-3 cols), "factor_dtypes"?: dict[str, dtype-descriptor], "output_column": str, "entries": list[dict], "default_value"?: str|number}`; a non-blank `default_value` is the value every miss takes and must be a finite number, and without one a miss leaves the output empty (there is no `on_missing` key). `entries` is an ordered row array with one JSON scalar per factor plus numeric `"value"`. Invariants: `len(factors) <= _MAX_RATING_FACTORS` (3), and no factor is `RATE_KEY` (`"value"`), the rate's own key, which would leave a row one of the two; both enforced in `_rating_step_config._validate_factors`, whose refusal names the factor's position and carries a fix asking for the column to be renamed upstream. The editor's `ratingFactorProblem` (`ratingTableUtils.ts`, over the same `RATING_RATE_KEY`) refuses to add such a factor before any entry is built.
- **Combined output** (`dict`): `{"output_column": str, "operation": "multiply"|"add"|"min"|"max", "base_value": float}`.
- **`ConfigSettingError(HauteValidationError)`** (`haute._validation_error`, re-exported by `haute.errors`; a `ValueError` subclass) — every config refusal of the banding, rating-table and combined-output parsers (`_banding_config`, `_rating`, `_rating_step_config`) raises it with the message they always raised, so `str(error)` and every `except ValueError` are unchanged and a node that raises it still fails on its own in a preview. It adds `setting` (`factors`, `tables` or `combined_outputs`), an optional `fix` (a breakpoint-kind mismatch names the boundaries its column takes, such as "A Date column's boundaries are dates like 2024-12-31."; a rating row without its factor names the row shape) and `values`, the configured values the message quotes, so a caller that must not disclose configuration (the assistant) knows what it would. The rating miss-guard's internal key-alignment invariant stays a plain `ValueError`.
- **Rating dtype descriptor** (`dict`): `{"kind": <name>}` where `<name>` is
  exactly one of `Int8`, `Int16`, `Int32`, `Int64`, `Int128`, `UInt8`,
  `UInt16`, `UInt32`, `UInt64`, `Float32`, `Float64`, `Boolean`, `String`,
  `Categorical`, `Enum`, `Decimal`, `Date`, `Datetime`, `Time`, `Duration`,
  or `Null`. Datetime also stores `time_unit` and nullable `time_zone`;
  Duration stores `time_unit`; Decimal stores nullable `precision` and integer
  `scale`; Enum stores its ordered string `categories`. A factor is looked up
  by its text, so a categorical of any category pool is `{"kind": "Categorical"}`;
  a `Map` or `Extension` dtype is an unsupported factor dtype.
  Optimiser artifacts store `factor_dtypes[table]` as an ordered list of
  `{"column": name, "dtype": descriptor}` records.
- Rating sidecar invariant: canonical row arrays survive JSON encode/decode and
  expand/compact without changing table/factor/entry order or scalar identity.
  Legacy object-key maps cannot meet that invariant and are therefore never
  emitted.

## Control flow

**Banding** — `apply_banding_from_config(lf, config, base_dir=None)`:
1. Resolve `config` (dict, or load a JSON sidecar via `_config_io.load_node_config`).
2. `_normalise_banding_factors(config)` delegates to `_banding_config.normalise_banding_factors`
   (sidecar expansion plus shape rejection). The strict `validate_banding_config` validator is
   called at the save/codegen boundary (`src/haute/_config_validation.py`), while runtime enforces
   usable-rule checks inside `_apply_banding`.
3. `apply_banding_factors(lf, factors)` loops factors in order, calling `_apply_banding` per factor; each factor's output column is added via `lf.with_columns(...)`, so later factors can already see earlier factors' output columns. The frame schema is collected **once**, into a local `dict`, when the first active `breakpoints` factor needs its column's dtype, and threaded through every later call (`schema=`); `_apply_banding` records each band it writes there as `String`, the dtype both band expressions produce, so a later factor reading an earlier output sees it as a fresh resolution would. This keeps schema resolution `O(n)` rather than `O(n²)` in the number of factors, as for rating tables (step 4b of **Rating** below); a node of only `categorical` factors, which read no dtype, resolves none. `_apply_banding` called without `schema` resolves the frame's own for its breakpoints.
4. Inside `_apply_banding`: `breakpoints` rules are converted to interval rules first (`_breakpoints_to_rules`, each `{"op1", "val1", "op2"?, "val2"?, "assignment"}`, whose thresholds are the parsed boundaries: `float`, `date` or naive `datetime`); the column is read through `banding_comparison_expr(col, dtype, kind, output_column)`, which for numbers requires a numeric dtype and nulls NaN/Infinity, for dates takes a Date column as it is and a Datetime column's `.dt.date()`, and for dates and times takes a Datetime column's wall-clock time (`.dt.replace_time_zone(None)` when it has a zone), raising `ValueError` for any other pairing; float input columns of every width (the `float` column kind, `_polars_dtypes.column_kind`) are NaN/Infinity-sanitised to null (`banding_comparison_expr` — a *local* expression, never aliased back onto the source column, so it cannot corrupt other nodes' view of that column); then a `pl.when/then` chain is built rule-by-rule (`_banding_condition` consumes the shared interval-rule parser and turns each usable `op1/val1[,op2/val2]` pair into a boolean expression, ANDed together) and finished with `.otherwise(default)`. The categorical remap is `banding_categorical_claims` with its indices dropped.

### Which rule claimed a row — `banding_rule_claim_expr` (`_rating.py`)

`banding_rule_claim_expr(column_expr, dtype, mode, rules, right_closed, *, output_column="")`
returns, per row, the index in *rules* of the rule that claims it, or null. It exists because a
count per rule cannot be recovered from the output column: several rules may share an assignment,
and the default may equal one of them.

It is not a second implementation of banding. Both expressions are built from the same
preparation, so a claim is exactly the rule whose assignment `_apply_banding` writes for that row,
and a null claim is exactly a defaulted row:

- `normalise_banding_rules` runs first, so the index is the rule's position in the list the caller
  passed (the user's order), and a rule map is indexed in its iteration order.
- `banding_interval_claims` converts breakpoints through the same `_breakpoints_to_rules`, which
  now carries each interval's source breakpoint. Execution evaluates the intervals sorted by
  boundary with the open-ended one last, so a claim names the breakpoint the user wrote rather than
  its position in the chain.
- `banding_categorical_claims(rules, dtype, *, output_column, column)` builds the one remap: each
  usable rule's value keyed by `typed_level_keys` through the column's dtype, the column matched on
  `rating_key_of`, so a Float64 `1.0` is claimed by a `"1"`, `"1.0"` or `1` rule alike. A value the
  dtype cannot hold is refused (`ConfigSettingError`, setting `factors`, naming the output column,
  the column and the value); two rules with one key, or written alike where the key is null, are
  refused naming both rules; a rule missing either its value or its assignment claims nothing, and
  rules none of which has both are refused as "no usable categorical rule". On a Null column every
  key is null, so there are no claims and every row takes the default. A column absent from the
  frame is a `SchemaMismatchError` naming the output and the column.
- Breakpoints read the column through `banding_comparison_expr`, so NaN and infinity are
  unclaimed exactly as they are defaulted.
- A rule with no assignment is skipped by both, so the row it would have covered is unclaimed
  rather than claimed by a rule whose output never appears.
- A factor with no rules is execution's documented no-op, so every row is unclaimed — one null per
  row, not a single null.
- Rules execution rejects raise the same `ValueError`; `output_column`, when given, reproduces
  execution's message verbatim for the "no usable rule" cases.
   Operators are resolved through the exported immutable
   `SUPPORTED_BANDING_OPERATORS` contract. An unknown operator raises before a
   `when` branch or output frame is published; trace enrichment imports the
   shared parser and therefore cannot interpret a broader rule set. A non-empty
   authored rule list that produces no usable categorical mapping or breakpoint
   interval raises `ValueError` rather than returning the input frame unchanged.
6. `categorical` bypasses the when/then chain entirely and uses `rating_key_of(col, dtype).replace_strict(remap, default=...)` over `banding_categorical_claims`, so `_apply_banding` resolves (or reads from *schema*) the column's dtype for both banding types; `apply_banding_factors` therefore resolves the schema once for the first active factor of either type.
7. Band names go through `_banding_config.band_name` wherever rules are normalised (`normalise_banding_rules(..., output_column=...)`, which every load, save, lint, claim and run path calls) and a factor's default through `banding_default`: a name is text, `None` or `""` is no name, and a number, a Boolean, or text with a space at either end is refused (`ConfigSettingError`, setting `factors`) naming the band (`band 2 of banding output 'x'`, `rule 1 of ...`, `the default band of ...`) with a fix. A breakpoint's boundary is read by `_boundary_text`: only `None` or `""` is open-ended, so a boundary of `0` is a boundary.

**Rating** — `apply_rating_step_from_config(lf, config, base_dir=None)`:
1. Resolve `config` (dict or sidecar path), same pattern as banding.
2. `normalise_rating_tables(config)` (from `_rating_step_config.py`) validates
   canonical row arrays and rejects duplicate non-empty table output columns,
   naming the later table index and duplicated column.
3. `normalise_combined_outputs(config)` validates `combined_outputs`.
4. `_apply_rating_step_outputs(lf, tables, combined_outputs)`:
   a. Coerce `pl.DataFrame` input to `.lazy()`.
   b. Collect the frame schema **once** up front into a local `dict`, then thread it through every table call (`input_schema=schema`) instead of re-collecting after each table — this keeps schema resolution `O(n)` instead of `O(n²)` in the number of tables, since each `_apply_rating_table` call would otherwise re-run `collect_schema()` on a lazy plan that has grown by one join.
   c. For each table: call `_apply_rating_table`, which produces the table's output column or raises; register every non-empty output column name and its `Float64` dtype in the local schema dict for subsequent tables/combines to see. A table with no output column passes through and is not registered.
   d. For each combined output: call `_combine_rating_output(lf, out_cols, operation, output_col, base_value)`.
5. `_apply_rating_table(lf, table, input_schema=...)` (per table):
   a. Validate the collection shapes before any passthrough guard: missing or
      `None` `factors`/`entries` become empty draft collections; non-list values
      raise `ValueError`; and a populated entry list with no factors raises
      `ValueError`. Return `lf` unchanged for an empty `output_column`. Otherwise
      validate every declared factor against the once-resolved input schema
      before any other guard, so an entry-less table still names a mistyped
      factor.
   b. Parse `default_value` (`rating_default_value`: blank is none, anything else
      must be a finite number, or `ConfigSettingError` naming the table). Then
      `_rating_table_gap` decides whether the table can price: it needs factors,
      and an entry or a Default. A table with an output column that lacks either
      is refused (`ConfigSettingError`, setting `tables`: `Rating table 'x' has
      no factors` or `... has no entries and no Default`, each with a fix); the
      lookup builder returns `None` for it and `_apply_rating_table` raises.
   c. A populated entry list where no entry has `"value"`, or no entry has some
      factor's key, is refused naming the table (and the factor).
   d. Resolve and validate each originating input dtype (`_validate_supported_factor_dtypes`).
   e. Build `pl.DataFrame(entries, infer_schema_length=None)`, which reads every
      entry rather than the first hundred Polars infers from by default, so every
      key step c found is a column wherever its first entry sits. An entry without
      `value` therefore holds a null value. Reject (raise `ConfigSettingError`,
      setting `tables`) any NaN/Infinity or null `value` entries, naming the count.
      A table with a Default and no entries has an empty frame of the factors'
      dtypes and a `Float64` value: every row misses, and the Default fills it.
   f. Select only `[*factors, "value"]` from entries (drops extra keys).
   g. Key each factor's levels with `typed_level_keys(levels, dtype, subject=...)`
      into a collision-free temporary key column (the frame side takes
      `rating_key_of` into the same name). `typed_level_keys` reads the levels
      through `_coerce_levels` (a Duration factor's String keys through
      `_duration_key_series`, in Python, before any expression runs) and refuses
      a level the dtype cannot hold, naming the table, the factor, up to three
      such levels (with how many more) and the dtype, with a fix.
   h. Refuse the table when two entries share the temporary canonical keys, all
      of them non-null, or are identical as written (`RatingDuplicateEntriesError`,
      naming the table and the entries' levels as written), and rename `value` to
      a collision-free internal value name. An entry with a null key (every entry
      of a Null factor) matches no row, so its key collides with nothing.
   i. Left join on the temporary keys (`how="left", maintain_order="left"`).
      Source factor columns are untouched throughout.
   j. Report misses only where the caller asks (`report_misses`, passed on to
      `apply_rating_table_lookup`'s required `guard_misses`). A Rating Step does
      not: its On Miss is the table's policy, Leave empty leaving the output null
      and Use default taking the Default, so a miss is often by design and is not
      logged. The optimiser's ratebook does (`_apply_ratebook`): its tables have
      no On Miss, and an unseen level must not price silently. Where reported and
      there is no usable default, wire in `_apply_rating_miss_guard` over the
      temporary keys and internal value, passing the joined schema (input schema,
      `String` temporary keys, and the lookup value dtype) so no plan is
      re-resolved. Validation cannot be pruned when a caller selects a different
      output column or filters rows; diagnostics still show the exact keys used
      by the join. A lookup that does not report is a plain left join, with no
      Python scan in its plan.
   k. Materialise/fill `output_column`, then drop every temporary key/value column.
6. For a lookup that reports its misses, `_apply_rating_miss_guard` exposes the joined lazy frame as a
   `row_local_python_scan` (execution engine) with no generated columns, the
   temporary keys and internal value as required input columns, input predicates
   refused, and transform elision refused, in every execution profile. A
   downstream projection therefore narrows the upstream read to the requested
   columns plus the guard columns, a downstream filter never hides a miss from
   validation, and a limit pushed by Polars bounds validation to the rows the
   limited result reads. The transform returns each batch unchanged after
   validating misses and relabels temporary keys with the public factor names in
   diagnostics. The eager `pl.DataFrame` path is unchanged.
7. `_combine_rating_output` (per combined output): if `base_value` is `None`, delegates straight to `_combine_rating_columns`; otherwise adds a uniquely-named literal column (`__haute_rating_base_{output}__`, prefixed with more `_` until it doesn't collide with an existing column or the table-output list) holding `base_value`, prepends it to the columns list, combines, then drops the scratch column.
8. `_combine_rating_columns`: first reject duplicate participant column names
   and an output name that would overwrite one of its participants.
   Single-column input is a plain alias/rename (no arithmetic). Multi-column:
   `add` folds nulls to `0.0` per column before summing; `multiply` folds nulls
   to `1.0` before multiplying; NaN is never neutralised. `min`/`max` use
   `pl.min_horizontal`/`pl.max_horizontal` (which skip nulls natively) and wrap
   the output expression in a materialisation-time all-null guard.

## Edge cases and invariants

- **Typed-key dedup ordering (F084):** lookup entry scalars are first coerced
  through the originating factor dtype, then canonical keys are generated, and
  only then are duplicate keys looked for. Representational aliases in that
  dtype (for example Float64 entry strings `"25.0"` and `"25.00"`) are
  therefore one level, and the table is refused (READ-06). On save,
  `_rating_step_config` refuses levels identical as written wherever a config is
  read, and `refuse_levels_equal_under_factor_dtypes` (the sidecar write
  boundary) runs the same lookup against a table's `factor_dtypes`.
- **Float width is part of the key contract:** `rating_key_of` formats a
  Float32 in Float32 and a Float64 in Float64. The configured side
  (`typed_level_keys`, and `normalise_rating_key` through it) reads the value
  through the required originating dtype and then keys it step for step as the
  expression does (`_typed_keys`: a text cast where `_key_is_text` says the key
  is one; for a float, the non-strict cast to Int64, the cast back and the
  comparison that make `rating_key_of`'s whole-number test; a Time or Duration's
  string format), so JSON/Python widening cannot change the trace key. `normalise_rating_key` has no dtype-inference default; trace,
  persistence, and optimiser helpers must resolve and pass a concrete dtype
  before calling it.
- **Scalar mirror cost is bounded:** `normalise_rating_key` uses eager
  Polars Series coercion, detects a level that does not fit by comparing native
  null counts, and keys it with native Series casts and comparisons (one string
  format for a Time or Duration); it must not construct a one-row DataFrame and
  evaluate multiple expressions per scalar. A representative performance regression compares it with that
  historical DataFrame-expression reference while the shared dtype matrix
  remains the semantic oracle.
- **Int-like float collapse is range-bounded:** `normalise_rating_key`/`_rating_key_expr` only collapse a finite int-like float to its integer digit string when it is inside `[-(2**63), 2**63)` (the `Int64` range), because the cast to `Int64` on the engine side (`strict=False`) is only exact/lossless there. Outside that range (e.g. `1e300`), both sides fall through to Polars' `Utf8` cast instead, deliberately consistently.
- **A configured level is a value of its column's dtype or is refused**
  (`_coerce_levels`): `typed_level_keys` first groups the levels by their
  Python type, so a list holding `"true"` and `0`, or `True` and `2`, is not
  made one Polars supertype before each is read, and duplicates as written
  compare `(type, value)`, so `1` and `"1"` are two levels. Boolean takes
  `true`/`false`, `1`/`0`, and text that is `"true"`/`"false"` or spells
  `1` or `0` (`_text_as_number`: the type's own spelling first, else the text
  read as the whole number it spells exactly by `read_typed_whole`, never
  through a float, and held to the type's range) only;
  an integer dtype reads text the same way, so `"25.0"` is 25 and a
  sidecar's map key for `1.0` reads back as the value it was; an integer dtype refuses a fraction (Polars would truncate
  `1.5` to `1`); a temporal dtype refuses a number or Boolean (its physical
  count) and parses text non-strictly, a level it cannot parse refused by
  name (`_parsed_text` parses each Time or Datetime level alone, as the scalar
  path does, since Polars infers one format from a list's first value); a Duration level's own
  refusal is raised again with the subject and setting in front; a numeric dtype refuses a Boolean; the rest take Polars' non-strict
  cast, a level it nulls refused by name. A Null dtype reads every level as
  null and refuses none.
- **A categorical rule's value survives the sidecar:** the compact writer turns a
  non-text value into its JSON spelling (`_rule_key_text`: `true`, `1`, `1.5`),
  which reads back as the same value of the column's dtype.
- **`Decimal` factor columns** are strictly cast through the column's declared
  precision/scale before key generation. Equivalent authored forms such as
  `"25.5"` and `"25.50"` therefore become the same scale-2 value and key;
  values outside the declared decimal contract fail during lookup construction.
- **String factor levels never collapse:** a String value that happens to spell
  an int-like float (for example `"25.0"`) remains that exact label. A numeric
  `25.0` is distinct in the canonical row-array sidecar and is coerced through
  the runtime factor dtype before key generation.
- **Temporal keys are supported:** Date, Datetime (including unit/timezone),
  Time, and Duration use Polars' declared-dtype string form. Lookup entries are
  cast through that dtype first, so an ISO sidecar scalar and an input temporal
  scalar agree or fail loudly during the cast. A Date entry string has its
  surrounding whitespace stripped and is then parsed strictly by Polars'
  `str.to_date("%Y-%m-%d")` (the String-to-Date cast is deprecated from Polars
  1.44). That format's numeric fields accept unpadded or space-padded digits
  (`2024-1-31`, `2024-01- 31`); any spelling it rejects — another separator or
  field order, a time part, whitespace before a separator, or an impossible date
  — fails loudly on both the engine lookup and the trace scalar path.
- **Duration keys are exact ISO-8601 durations, parsed in Python:** a Duration
  entry string is the ISO-8601 form Polars displays (`PT1.5S`, `PT30M`,
  `-P1DT2H`; days, hours, minutes and decimal seconds). `_duration_key_to_physical`
  reads it with exact rational arithmetic into the factor's time unit, and
  `_duration_key_series` turns a String column of them into the factor's Duration
  dtype. The engine lookup (`rating_table_lookup`) and the trace scalar path
  (`normalise_rating_key`) both call it before any Polars expression runs, never
  from inside a Polars callback: Polars rebuilds a callback's exception from its
  message alone, which a `ConfigSettingError` (keyword-only `setting`) cannot
  survive. A key that is not that form or names no component, is finer than the
  time unit (however many digits it spells; nothing is rounded), or lies outside
  the Int64 range of the time unit raises the same `ConfigSettingError` on both
  paths: setting `tables`, the key as its quoted value, and a fix.
- **No Polars callback raises a `ConfigSettingError`:** of the callbacks in
  `_rating.py` that raise, the `_rating_extrema_expr` guard's
  `RatingExtremaUndefinedError` subclass keeps its fields through Polars'
  positional rebuild; the miss guard's callback only logs.
  `_banding_config.py` and `_rating_step_config.py` run no callbacks.
- **Ratebook dtype metadata is mandatory:** `factor_dtypes` is part of every
  newly saved ratebook artifact. `_apply_ratebook` validates ordered factor
  names and exact descriptors before calling `_apply_rating_table`; it neither
  guesses for legacy artifacts nor coerces an apply column to the saved dtype.
- **Duplicate breakpoint boundaries / multiple open-ended breakpoints / a sole open-ended breakpoint with no bounded anchor** all raise `ValueError` in `_breakpoints_to_rules` rather than silently producing an empty interval or dropping data (see high-level Failure model).
- **Unknown interval operators fail loudly:** `_banding_condition`
  raises for any operator absent from `SUPPORTED_BANDING_OPERATORS` (`<`, `<=`,
  `>`, `>=`, the only ones breakpoints produce); neither
  eager/lazy execution nor trace enrichment may silently skip or reinterpret it.
- **Authored banding rules must materialise a branch:** an empty rule list is a
  representable draft/no-op, but a non-empty list whose breakpoints yield no
  usable labelled interval or whose categorical rules have no usable
  value/assignment pair raises `ValueError` naming the output column.
- **Rating output columns are globally unique within one step.**
  `_rating_step_config` rejects duplicate `tables[].output_column` values before
  execution, `normalise_combined_outputs` rejects collisions with table or
  combined outputs, and `_combine_rating_columns` rejects duplicate
  participants or an output name that would overwrite a participant.
- **B15 entry-column pollution guard:** `_apply_rating_table` selects only `[*factors, "value"]` from the entries `DataFrame` before joining, so stray extra keys left in an entry dict (e.g. leftover UI state) never leak into the main frame as spurious columns.
- **B14 fan-out guard:** a lookup whose final typed temporary keys repeat is refused before the join (READ-06), so aliases in the originating factor dtype can never fan out (multiply) rows in the output, and no entry silently wins over another.
- **Bug #1/#2 (naming collision):** lookup keys and values use internal names reserved against every input, entry, and output column (starting from `__haute_rating_key_{n}__` and `__haute_lookup_val__`, then prefixing `_` until free), so user columns named `"value"` or like an internal stem remain untouched.
- **Empty-config no-ops are load-bearing, not incidental:** a banding factor with no `column`/`output_column`/`rules`, or a rating table with no `output_column`, is a *documented* passthrough, and a rating table with an output column produces it (from its Default alone when it has no entries) or is refused naming what it lacks (see Failure model) — both the executor's GUI node builder and the generated-code entry point route through the exact same `apply_banding_factors`/`_apply_rating_step_outputs` functions, so an empty/incomplete config behaves identically in preview and in a saved standalone script.
- **Malformed collection shapes never become empty configs.**
  `normalise_banding_factors` raises `ValueError("banding factors must be a list")`
  for any non-`None`, non-list value, matching sidecar expansion. Rating-table
  config and lower execution boundaries likewise reject non-list
  `factors`/`entries` and populated entries without declared factors.

## Error handling

| Condition | Exception | Where raised | Where it surfaces |
|---|---|---|---|
| Rating-table miss, no default | Nothing raised: the output stays null. A Rating Step logs nothing (its On Miss says what a miss means); the optimiser's ratebook logs `rating_table_lookup_misses` at WARNING | `_apply_rating_miss_guard._check`, inside the row-local Python scan, for a lookup that reports misses | At materialisation of the lazy plan, once per batch with misses |
| Unusable `default_value` (not blank, not a finite number) | `ConfigSettingError` (`setting="tables"`, the value in `values`, a fix) | `_rating_step_config.rating_default_value`, called by `normalise_rating_step_config` per table and by `rating_table_lookup` | Eagerly: when a config is validated (saved, read, deployed or built), and when a raw table's lookup is built |
| Non-numeric/non-finite banding rule value or breakpoint boundary | `ValueError` | `_banding_condition`, `_breakpoints_to_rules` | Eagerly, during `_apply_banding` — before any frame materialisation |
| >1 open-ended breakpoint, or a sole open-ended breakpoint with no bounded anchor, or a duplicate breakpoint boundary | `ValueError` | `_breakpoints_to_rules` | Eagerly |
| Rating table entries contain NaN/Infinity `value` | `ValueError` | `_apply_rating_table` | Eagerly, before the join |
| Rating table entries contain a null `value`, including an entry with no `value` key when another entry has one, wherever it sits | `ConfigSettingError` (`ValueError`) naming the count | `rating_table_lookup`, from `_apply_rating_table` | Eagerly, before the join |
| A Duration factor's entry key is not an ISO-8601 duration, is finer than the factor's time unit, or lies outside its range | `ConfigSettingError` (`ValueError`), setting `tables`, the key quoted, with a fix | `_duration_key_to_physical`, from `rating_table_lookup` and `normalise_rating_key` | Eagerly, before the join and on the trace path alike |
| Rating factor has an unsupported nested/binary/object/unknown dtype | `ValueError` naming the table/factor/dtype, supported scalar families, and upstream-cast remediation | rating dtype validation in `_apply_rating_table` | Eagerly, before the join |
| Saved ratebook lacks factor dtype metadata or apply dtype differs | `RatingFactorDtypeContractError` (`SchemaMismatchError`) | `_apply_ratebook` | Eagerly, before lookup construction; public contract adapters map it to HTTP 422/background `contract_error` |
| Unsupported combine `operation` | `ValueError` | `_normalise_combine_operation` | Eagerly, from both `_combine_rating_columns` and `normalise_combined_outputs` |
| Duplicate non-empty `tables[].output_column` | `ValueError` naming the later table index and column | `_rating_step_config` output validation | Eagerly, at config normalisation |
| Duplicate participant column, or a combined output that would overwrite one of its participant columns | `ValueError` | `_combine_rating_columns` | Eagerly, before constructing arithmetic expressions |
| `combined_outputs` item missing/non-finite `base_value`, missing/duplicate `output_column`, or non-list `combined_outputs` | `ValueError` | `normalise_combined_outputs` | Eagerly, at config normalisation |
| `ratingStep.factors` not a list, too many factors (>3), a factor not a non-empty string, or a duplicate factor | `ValueError` | `_rating_step_config._validate_factors` | Eagerly, at config expand/compact |
| Rating entry row missing a required factor, has a non-JSON factor scalar, or lacks literal `value` | `ValueError` | `_rating_step_config` normalisation helpers | Eagerly, at config validation |
| Banding `factors` (or a compact rule map) not structurally valid; duplicate categorical/breakpoint rule key; empty categorical rule key | `ValueError` | `_banding_config.py` various | Eagerly, at config expand/compact |
| Two active banding factors with one `output_column` | `ConfigSettingError` (`ValueError`), setting `factors`, naming the column and both factors | `require_distinct_banding_outputs`, from `validate_banding_config` and `apply_banding_factors` | Eagerly, at config validation and before the frame is touched |
| Lower rating-table `factors`/`entries` is not a list, or populated entries have no factors | `ValueError` | `_apply_rating_table` | Eagerly, before inspecting the frame |
| A rating table with an output column has no factors, or no entries and no Default; or its entries hold no rate, or no level for some factor | `ConfigSettingError` (`ValueError`), setting `tables`, naming the table and what it lacks, with a fix | `_apply_rating_table` (through `_rating_table_gap`), `rating_table_lookup` | Eagerly, before the join |
| A rating entry's level, a categorical banding rule's value, or a traced value is not a value of its column's dtype | `ConfigSettingError` (`ValueError`), setting `tables` or `factors`, naming the table and factor (or the banding output and column), up to three levels and the dtype, with a fix | `typed_level_keys`, from `rating_table_lookup`, `banding_categorical_claims` and `normalise_rating_key` | Eagerly, before the join or remap, and on the trace path alike |
| Two categorical banding rules for one value of the column's dtype | `ConfigSettingError` naming the output, the column, both rules and their values | `banding_categorical_claims` | Eagerly, before the remap |
| A band name (label, assignment, default) that is a number or Boolean, or begins or ends with a space | `ConfigSettingError` (`ValueError`), setting `factors`, naming the band and the output column, with a fix | `_banding_config.band_name`, through `normalise_banding_rules` and `banding_default` | When the settings are loaded, validated (save, lint) and run |
| A banding factor's column is absent from its input | `SchemaMismatchError` naming the output and the column | `_apply_banding`, `banding_categorical_claims` | Eagerly, before the frame is touched |
| Non-empty banding rule list has no usable mapping/condition and assignment | `ValueError` | `_apply_banding` | Eagerly, before publishing an output expression |
| Every participating `min`/`max` value is null for any row | `RatingExtremaUndefinedError` (`ExecutionError`) with output/operation fields | `_rating_extrema_expr`, at materialisation | Public adapters map to HTTP 422 or background `contract_error`; the batch publishes no partial output |
| Declared rating factor absent from the input schema, including an entry-less table | `RatingFactorMissingError` (`SchemaMismatchError`) with table/factor fields | `_apply_rating_table`, before lookup construction | Public adapters map to HTTP 422 or background `contract_error` |

No exception raised by these helpers is caught and swallowed internally: every
raise propagates to the caller. A reported rating miss (the optimiser's ratebook) uses the
`rating_table_lookup_misses` WARNING-level log; a Rating Step's miss is not logged.

## Testing

Backend tests live under `tests/` (no dedicated subdirectory for this component):

- **`tests/test_rating_hand_calculated.py`** — the end-to-end witness that a banding
  node feeding a rating step, previewed through the real executor and traced through the real
  trace path, reproduces premiums calculated by hand in the test body: a boundary age on the
  first threshold, a null falling to the default band, a table miss resolved as neutral, and a
  multiplicative combine over a base value, with the trace's rating detail naming the matched
  entries and agreeing with the preview premium row by row; and, through the same executor, a
  table with a Default and no entries pricing every row at it, and a factor column of Null type
  (a Transform's `pl.lit(None)`) pricing every row at the default.
- **`tests/test_rating.py`** (largest suite) — direct unit coverage of `_rating.py`: banding condition building, `_apply_rating_table` (incl. non-numeric defaults, duplicate entries, extra entry columns, schema-call-count/perf regression, large tables, all-null tables, an entry without `value` counted past the first hundred entries, boundary/negative/extreme float values, special-character factor names), `_combine_rating_columns` (incl. non-numeric columns, edge cases, multiply-with-zero, min/max mixed values), `_apply_banding` edge cases, sequential rating tables, dtype-preservation regressions (B1/B2), empty-string/int-typed factor values, null factor columns, and canonical row-array rating-step application end to end.
- **`tests/test_banding.py`** — breakpoints/categorical `_apply_banding`, date and date-and-time breakpoints on Date and time-zoned Datetime columns (calendar-day inclusion, wall-clock time, both closures), unreadable and mixed boundaries, and every mismatched kind/column pairing, the rejection of any other or missing type (including the removed `continuous`), `_build_node_fn` integration, banding decorator parsing and codegen, standalone-execution parity with the executor path, multi-factor banding, two active factors with one output column refused at validation, in the executor and in a standalone run (a draft sharing it accepted), hardening/adversarial inputs, the full `breakpoints` mode (ordering, closures, open-ended boundary, a boundary of `0`), and band names: a label, group or default that is a number, a Boolean or has an edge space refused by name when loaded, validated and run, and a label of the text `"0"` banding rows.
- **`tests/test_banding_stats.py`** — `POST /api/banding/stats` through a cached point: the bin
  edges with the last closed, a constant column, values no bin can hold, a column with no finite
  value, the text each dtype casts to, categorical ordering, cap, `distinct_count` and
  `other_count`, the RAT-B01 breakpoint vector as `rule_counts`, a rebuilt point measured again
  rather than answered from the memo, and each failure: not-current, a missing column, a numeric
  mode on text, rules execution refuses, and invalid wiring.
- **`tests/test_banding_claims.py`** — `banding_rule_claim_expr` against hand-calculated vectors:
  breakpoint claims following the user's rule order under both closures, a repeated label and a
  default equal to it keeping their own counts, the typed categorical remap (two rules for one value
  refused) on the key each
  dtype casts to, a rule with no assignment claiming nothing, an unconfigured factor claiming
  nothing rather than raising, and the rejections execution shares. A property test over 120
  generated frames and rule sets asserts the invariant the counts rest on: every claimed row gets
  that rule's assignment from `_apply_banding`, and every unclaimed row gets the default.
- **`tests/test_rating_step.py`** — `RATING_STEP` executor node building, decorator parsing, codegen, and canonical-sidecar round-trip integration.
- **`tests/test_rating_step.py`** — targeted and property coverage
  of `_rating_step_config.py`: every zero/one/two/three-factor accepted canonical
  shape, scalar identity and metadata/order preservation, JSON round trips, and
  malformed-shape rejection.
- **`tests/test_banding.py`** — targeted coverage of `_banding_config.py`: map-value validation, compact rule map/row conversion, and malformed shape rejections.
- **`tests/test_rating_dtype_contract.py`** and
  **`tests/fixtures/rating_key_cases.py`** — the shared real-Polars matrix for
  `normalise_rating_key(value, dtype)` and `rating_key_of` across every
  supported primitive/categorical/decimal/temporal dtype, runtime lookup,
  trace enrichment, ratebook persistence/apply, null/non-finite values,
  malformed metadata, and exact dtype mismatch. Date and Duration entry
  strings are checked on both the engine lookup and the scalar path: a
  Duration key that is not ISO-8601, is finer than the time unit (including
  past 28 significant digits) or is out of range raises the same
  `ConfigSettingError` on both.
- **`tests/test_rating_key_agreement.py`** — focused historical and
  adversarial key regressions, including typed alias deduplication and source
  factor-column preservation; one table of column types and level spellings
  run through a categorical Banding and a Rating Step expecting the same rows
  matched, and levels each refuses alike (`"maybe"`, `"True"` or `2` on a
  Boolean, `"abc"` or `25.5` on an integer, a number on a Date); a Null factor
  column priced at the default by both nodes; and a real duplicate refused
  whatever the factor column's type.
- **`tests/test_optimiser_ratebook_apply_agreement.py`** — engine/explainer and
  real-solver save/apply agreement, including composite factors and
  price-contour-emitted level canonicalisation.
- **`tests/performance/test_rating_miss_guard_perf.py`** — representative
  miss-guard workload/evidence matrix and semantic oracle, on a lookup that reports
  its misses as the optimiser's ratebook does. It records timings but imposes no
  hardware-specific pass/fail latency threshold.
- **`tests/performance/test_rating_key_normalisation_perf.py`** — representative
  scalar-key benchmark comparing the production Series path with the historical
  one-row DataFrame-expression reference, with the shared dtype matrix checked
  for semantic equivalence before timings are accepted.
- **`tests/test_rating_misses.py`** — the miss-policy contract: a miss never raises, through the config path, the executor builder and the streaming engine; without a default the output stays null and combined outputs take the operation's neutral element; a Rating Step logs no miss and its plan holds no Python scan; a lookup that reports its misses (the ratebook's) warns for each batch with misses, naming the table, its count and its keys (capped); a usable default fills silently; an unusable default and an `on_missing` key are refused; and `_apply_rating_table`'s miss-guard wiring specifically. `tests/test_rating.py` pins the scan semantics: `test_miss_guard_survives_a_filter_that_excludes_the_missing_row`, `test_miss_guard_validates_only_the_rows_a_limit_reads`, and `test_miss_guard_declares_the_joined_schema`.
- **`tests/test_trace_banding_lineage.py`** — integration tests asserting a banding-created output continues the same lineage chain as other trace-calculated fields (through prior banding, through a computed upstream input, and for breakpoint-matched boundaries).

Strategy is predominantly unit/property-style direct calls into the module functions (not full pipeline runs), with a smaller number of executor-integration and trace-integration tests confirming the shared primitives behave identically across entry points. `test_rating_key_agreement.py` in particular is written as a pinning/regression suite specifically to prevent the Python-mirror and Polars-expression forms of the canonical key from drifting apart, since that would be silently wrong in exactly the misleading way this codebase's error-handling conventions are designed to avoid (a trace agreeing with a join that actually disagreed).

The UI-adjacent config contract is owned by
`frontend/src/__tests__/editors/BandingEditor.test.tsx`, the suites under
`frontend/src/panels/editors/banding/__tests__/`,
`frontend/src/__tests__/editors/RatingStepEditor.test.tsx`, and the suites
under `frontend/src/panels/editors/rating/__tests__/`. They pin the same canonical
factor/table shapes, breakpoint closure controls, factor-level ordering, one-/two-/
three-way table editing, combined outputs, and invalid/incomplete status display;
the corresponding production modules remain owned by the frontend editor spec.

Malformed collection rejection is pinned directly in `tests/test_rating.py`
and generated-code/executor agreement in `tests/test_rating_step.py`. Unknown
operators and invalid thresholds are fail-loud and share runtime/trace contract
coverage in `tests/test_trace_fidelity_contract.py`. F084 ordering is observable
and pinned:
the lookup first coerces `"25.0"` and `"25.00"` through a Float64 factor dtype,
then refuses their identical final key.
