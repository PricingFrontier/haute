# JSON Shredding — High-Level Specification

## Purpose

This component turns nested, tree- or graph-shaped inputs into the flat, minimal
representations the rest of the pipeline actually consumes. Two related problems
are grouped here:

1. **Structured API-input shredding** — a JSON/JSONL document (arbitrarily nested
   objects and arrays) or a supported XML document is normalised and "shredded"
   into one or more flat, typed tables (Polars frames). Each table is a shared
   input snapshot that canvas execution reads; generated standalone code parses
   the source directly.
2. **JSON output assembly** — flat frames plus output-path mappings can be
   structurally validated and are re-nested into one deterministic array-outer
   response document without cross-multiplying independent sibling arrays.

Two smaller shared utilities back these: a single path-grammar core used to address
locations inside a JSON document from both the input and output sides, and a
JSON-safe value encoder used whenever pipeline data crosses an HTTP boundary.

The Quote Input alone reads a request through this shredding. The Workbench Input, whose
tables the project's workbench supplies ([workbench](../workbench/high-level.md)), reads a
quote's tables as dataframes with no path, and takes from here only the column types, held
equal to this specification's by a test, and the one rule a table's label follows.

## Scope

In scope:

- Shredding a JSON/JSONL/XML API input into per-table Parquet, schema inference
  from sample data, and each emitting table's identity, freshness and build as a
  shared input snapshot (the store itself is owned by the
  [IO layer](../io-layer/high-level.md)).
- The v2 apiInput schema codec: shape recognition, shared table/column path
  parsing, canonical path writing, structural validation, and filesystem-safe
  table labels.
- The v2 OUTPUT mapping contract and document assembler: one source frame per
  array level, array-prefix nesting by relation keys, and the final
  response-document shape.
- Validating and executing `edgeJoin` node configuration (Polars join construction).
- The shared array-outer JSON path grammar (acceptance, canonical form, parsing).
- Converting arbitrary Python/pipeline values into JSON-safe payloads for API
  responses and preview rows.

Out of scope (owned elsewhere):

- Graph-wide column projection planning (`src/haute/projection.py`) and the executor's
  backward column-demand analysis belong to
  [execution-engine](../execution-engine/high-level.md). This component supplies
  the shared edge-join demand-narrowing rule that planner consumes.
- Submodel definition, boundary rewiring, and expansion into an executable graph —
  see [submodels](../submodels/high-level.md).
- The HTTP routes that build, report and clear input snapshots
  (`src/haute/routes/input_cache.py`) and the schema-inference route
  (`src/haute/routes/json_cache.py`) — see [caching](../caching/high-level.md).

## Behaviour

**Structured-input shredding.** Given a v2 schema config describing zero or more output
"tables" (each a JSON path plus a set of selected columns with declared types), the
shred walks every top-level record of a JSON, JSONL, or XML data file once and produces
one row buffer per table whose `emit` flag is on and which has at least one selected
column. Relational depth is defined purely by array (`[:]`) nesting — a 1-1 nested
object never starts a new table, its scalar leaves fold into the enclosing table as
dotted columns; only an array (of objects, or of scalars) starts a child table. A
scalar array produces a one-column child table (`value`) with one row per element.
Each emitting table is one input snapshot in the shared store, identified by the
resolved source file, that table's own specification (path, selected columns and
their types) and a shred-semantics version — not by its label or its sibling
tables, so editing one table leaves the others' generations current. A table
generation records the source file's content signature, so a changed source makes
every table of the node stale. A build shreds the source once and publishes every
table it was asked for; tables already fresh are skipped, but the source is still
parsed in full. Automatic preparation builds the missing and stale tables before an
admitted execution reads them, and canvas execution reads only the published
generations, projected to the columns it demands, never the raw source. A deployed
Quote Input shreds each served request the same way, in memory
(`_shred.py::shred_request`), and refuses the request where a build would count a
skip: a quote that is not an object, an array element whose shape does not fit its
table or that is not an object where tables below it read objects, a value that is
not an object where the schema steps into an object on the way to an array, or an
object or scalar where the schema declares an array raises `ApiInputSchemaError` at
the first such value, naming the quote, the place and the table, since a deployed
answer must not lose a quote's rows silently ([deploy](../deploy/high-level.md)).
A null or an empty string inside a quote holds nothing and is never refused (see
below): analysts cannot choose how a feed writes "none". Generated
standalone code runs without a project store and shreds its source in-process
through the same parsed table specs, type checks, skip accounting and conservation
guards, into private spill-backed lazy frames.
Schema inference can sniff a v2 config from a data file
directly, sampling optionally, widening column types across every record seen and
naming collision-free bare leaf keys as their own column names. An integer is inferred
`int` within 64 bits (from −2⁶³ to 2⁶⁴−1) and `float` beyond them, as Haute has always
typed JSON integers; an `int` column (a signed 64-bit integer) refuses one past 2⁶³−1 when
it builds, naming the column. A `float` column takes an integer as the nearest float and
refuses one past a float's range as a value that does not match the column's type; a `str`
column keeps every digit. Complete inference
learns a structural filter from an initial 10,000 records and checks the remaining
records in native code; differences still extend the schema or produce the same
errors as the full inference walk. This optimization never omits the rest of the
file or treats a sampled schema as complete. Parallel JSONL inference learns
this initial prefix once and shares its structure across workers. Discovery on
parallel JSONL ranges combines parsing and structural checking for
known records; records outside the fast path retain the original parser and
inference rules, including their errors. Results from complete scans are reused
within the running process only when
the source's strong file identity/change token and record-size limit still
match. Concurrent requests share one inference, and callers receive independent
schema values. Changed or unverifiable files require a new scan. Inferred table
labels are readable identifiers derived from the source key names — the root
table is `quote_info`, `$[:].proposer.claims[:]` becomes `claims`, and two levels
sharing a key name qualify symmetrically (`a_items`/`b_items`) — never raw path
strings, so an inferred schema is immediately valid under the label rule below
and its labels read as the argument names they will become. A table added by
hand in the editor is labelled the same way: the first is the root table
`quote_info`, a later one takes its placeholder array key (`table_1` for
`$[:].table_1[:]`), and a label already in use gets a numeric suffix (`_2`).

The standalone shred and table builds use the same aggregate byte/row-bounded
Parquet row-group writer. JSON arrays are tokenised one top-level value at a time,
JSONL is decoded one non-empty line at a time, and repeated XML record containers
are parsed and released one direct child at a time. Standalone LazyFrames scan
leased runtime files; a build publishes a table only after its whole shred has
completed and the source is proven unchanged.

A request file is read by the rules every input's file is read by
([IO layer](../io-layer/high-level.md), "Reading an input's bytes"), so no file a feed
writes is refused for its form alone. A leading UTF-8 byte-order mark, which Windows
PowerShell 5.1 and some exports write, is read through: the file gives the tables the file
without it gives. A JSON object that repeats a key keeps its last value, as Python and
JavaScript read it, in the editor and when served alike; nothing is refused for it. A `.json` file that holds nothing, or only whitespace, is not JSON and
is refused naming the file, as a truncated one is: `[]` is how a JSON file holds no
quotes, so a failed export never looks like a day with none. An empty JSON Lines file,
which has no `[]`, holds no quotes. A file that is not JSON, or whose bytes are not UTF-8,
is refused as `InputFileError`, naming the file from the project root and the line and
column of the fault, in every build, preview and run. A request file's JSON is read
strictly, as RFC 8259 writes it, by msgspec (`haute._input_files.parse_json`): `NaN`,
`Infinity`, a number past a float's range, an integer longer than 4,300 digits and a `\u`
escape holding half of a UTF-16 surrogate pair are faults like a missing comma. msgspec
alone decides what is accepted. The earliest fault is the one named: a byte that is not
UTF-8 first, wherever it is; otherwise a fault Python's JSON reader finds is placed and
worded as Python's reader places and words it, as Load File's are, and one it accepts is
placed at its own token, whichever comes first. Python's reader reads only the text before
that token, so placing a fault builds no more than msgspec built before refusing. An
integer is read exactly, whatever its size.

The configured structured-input record limit is a hard bound, not merely a flush
hint. A JSON root object, JSONL line, JSON array element, repeated XML child, or XML
document whose semantics make the complete root one logical record must fit within
`HAUTE_STRUCTURED_INPUT_MAX_RECORD_BYTES` (64 MiB by default). An oversized logical
record fails with `ApiInputSchemaError` before it can make memory grow with the input
file. Parser read-ahead is limited to one fixed-size chunk. Subject to that explicit
single-record bound, peak Python memory is independent of source-file length and
emitted-table row count for standalone loads and table builds alike.

Table generations are published, leased and retired by the shared input-snapshot
store, which validates every part (digest, footer, schema) before a reader sees it
and keeps a leased generation until its reader finishes. Standalone spills share a
project-wide disk budget, process-owner metadata, orderly cleanup, and stale-owner
recovery; exhaustion fails loudly before serving a partial spill.

XML is converted to the same object/list/scalar record shape before inference or
shredding. Element namespaces are removed from field names; attributes become
fields; leaf text is the scalar value (or a `value` field when attributes are also
present); repeated same-name children become lists, while a single child remains a
single value. XML has no other way to say a value is a list, so where a schema declares
an array a single element is a one-element list: a quote with one `<driver>` keeps its
driver row beside a quote with two. Inference decides this by the element's structural
path, never its tag name alone: a path that repeats in any record is an array, its
single occurrences join that child table rather than also folding into the parent as
columns, and the schema records the array, so a later file holding only single
elements still shreds them as rows. A document whose root contains repeated same-name object children
uses those children as its top-level records. Haute validates that classification
with a bounded first pass, then streams and releases each child during the emitting
pass. Otherwise the complete root is one logical record and is admitted only when
the document fits the hard record limit. DTD/entity declarations, mixed child/text
content, and field-name collisions between namespace-stripped attributes, children,
or the synthetic `value` field are rejected rather than interpreted ambiguously. Two
children in different namespaces that share a name once the namespaces are removed
(`<a:code>` and `<b:code>`) are refused naming the element, the name and both full
names, as two such attributes are: they are two fields a feed mixing vocabularies keeps
apart, never one repeated element. One element repeated in one namespace is a list.

Every array element the shred sees is accounted for: it either becomes a row in some
table, or is counted as a skip against that table (its shape didn't match — an
object where a scalar was expected, or vice versa), or — for a non-object top-level
record — is counted as a skipped record. A JSON object or scalar where the schema
declares an array is counted as a skip against every table at or below that array,
since all their rows from it are lost; a missing key, a null, an empty string and an
empty array hold no elements and count nothing. A null or an empty string where an
object is expected holds nothing either: as an element of an object table's array, or
as the object on the way to an array (`cover` in `$[:].cover.vehicles[:]`), it is no
row and no skip, for that table and every table below. That is how XML's empty
element (`<drivers/>`, which arrives as an empty string) and JSON's null are read, and
a scalar child table keeps such an element as its null or empty value. Any other array
element that is not an object (a scalar or a nested list) holds none of the arrays
below its own, so it counts one skip against every emitting table below it — whether
or not a table emits at its array, which is how a malformed driver is accounted for
when only the claims under drivers emit — beside its own table's count where one
emits there; and any other value that is not an object where the schema steps through
an object to reach an array counts one skip against every table at or below that
array. Where a JSON key holds a list in some records and one
object or scalar in others, inference keeps the child table, logs the key as mixed
(`json_schema_mixed_shape`), and the shred counts the single values. No element
silently disappears.

**V2 schema and output document.** A v2 apiInput is recognised only by a
`tables` list. Each table has a non-empty label — unique case-insensitively,
because labels become parquet filename stems and Windows/macOS filesystems
fold case — that must be an ASCII Python identifier and not a hard keyword — the label is the frame's identity
end-to-end (canvas handle, downstream input name, and the generated
function's parameter), so it is constrained to what an argument name can be,
with zero transformation anywhere. ASCII is deliberate, not incidental:
Python NFKC-normalises source identifiers, so a non-NFKC Unicode label would
silently become a *different* parameter name when the generated file is
parsed — the exact hidden mapping this rule forbids — and ASCII lets the
frontend mirror the rule exactly instead of approximating Unicode
`str.isidentifier()`. Each table also carries a non-empty path,
unique column names, known column types, and an optional row-ID column that
must name one of its own columns. A `date` column may set `format`, the strftime
pattern its source writes dates in (`%d/%m/%Y` for a day-first feed); without one
it reads ISO-8601 dates (`%Y-%m-%d`). A format on any other type, or one that is not
a strftime pattern, is rejected. When present, `emit` and `selected` are
actual booleans (integer/string lookalikes are rejected), and column `status`
is exactly `Confirmed` or `Inferred`. The node's sidecar writes each column on one line,
its keys in the order name, path, type, "status", "selected", "levels", "format", "origin",
"key", and leaves out a setting at the value inference gives it: "status" `Inferred`,
"selected" true, "levels" null, "origin" `inferred` and "key" false (READ-42). Loading the
sidecar gives each back before anything reads the config, since the shred takes a column
without "selected" as not selected; a sidecar that still writes them loads the same. These declared scalar types are checked
at this boundary before the shred can coerce them by truthiness. Table paths
end at an array boundary; columns may live at that boundary
or at an ancestor boundary so an ancestor value can be distributed into child
rows. The OUTPUT side consumes only active, complete mapping rows and requires
the same single array-outer path grammar: `$[:]` at the root, dotted ASCII
identifier keys, and `[:]` for array traversal; an output path ends at a field,
never at `[:]`. Its explicit structural validator rejects two columns of one
frame mapped to one path; a place in the document that the active rows of any
frames use as two kinds — a field and an object, a field and an array, or an
object and an array, such as `$[:].items` beside `$[:].items[:].value` — naming
both paths; a single source frame mapped to divergent emit prefixes; and two
source frames that emit at the same array level. One field mapped by several
frames is one kind, so a shared relation key stays valid. The runtime assembler invokes
that validator before frame collection, so dry-run, direct runtime, generated, and
deployed execution share one acceptance boundary. Validation scales with the
mapping set rather than repeatedly reparsing every pair of paths. Incomplete
editor rows are inactive and ignored consistently.
Assembly returns a top-level list of objects built by the algorithm below:
sibling array branches are nested independently (never cross-multiplied), and
the assembler joins nothing. Null-valued/empty-collection object fields are pruned
from the rendered document (null or empty-list elements already inside arrays
remain array elements). A relation key is checked only in frames that actually
carry that key: a missing column in another mapping frame is absence, not a null.
An actual null relation-key component raises `OutputNestingKeyError`; nullable
non-key payloads remain valid. In shredding, an ancestor `$value` column does not
turn a descendant object table into a scalar table — scalar classification requires
the sentinel at the table's own array depth.

The complete bounded output document uses full-document schema inference,
preserving a nested field whose first non-null value occurs beyond a sampling
window. Input inference and shredding use one
JSON-scalar compatibility rule: genuine scalars can render deterministically into a
declared string, while objects and arrays remain shape values and fail or count as
shape mismatches. Inference rejects source keys outside the canonical ASCII
identifier grammar (and the reserved `$value` sentinel) before returning a schema.

**OUTPUT assembly.** This is the whole assembly algorithm; nothing outside this
specification defines it.

1. *Frames and fields.* Each active mapping row renames one column of one source
   frame (its `source_port`) to one output path; a column mapped to several paths
   appears once per path. A frame's *fields* are its output paths.
2. *Levels.* A path's *array prefix* is its segments through its last `[:]`,
   object hops included: `$[:].cover.vehicles[:].id` sits at
   `$[:].cover.vehicles[:]`, and `$[:].left.items[:]` and `$[:].right.items[:]`
   are two levels. The root `$[:]` is the empty prefix. A frame *emits* at its
   deepest array prefix — the structural validator has already required its
   prefixes to form one chain — and carries its shallower paths as keys for
   nesting. The *levels* of the document are every emitting prefix and all of its
   ancestors, the array prefixes it extends.
3. *One frame per level.* At most one frame emits at a level (decided
   24 September 2026). Two frames at one level are rejected by the structural
   validator before any frame is collected, naming both frames; the assembler
   never joins frames. Frames that describe the same objects are combined
   upstream, where the join is an explicit, reviewable pipeline node.
4. *Level objects.* An emitting level's objects are its frame's rows, grouped by
   the level's *own* fields (the paths whose array prefix is that level) in
   first-occurrence order; an object's identity is the tuple of its own leaf
   values, container values canonicalised to hashable tuples. A level no frame
   emits at is synthesised from the rows of the frames below it, grouped the same
   way by the ancestor values those rows carry. A deployed batch answered as one frame
   keeps one top-level object per row instead, since each row answers its own quote
   ([deploy](../deploy/high-level.md)): two quotes whose answers coincide are two
   objects.
5. *Nesting.* Assembly descends the level tree carrying a *scope* of relation
   keys. Under each parent object, the parent level's own fields that the child's
   subtree carries (the *relation keys* of that parent and child) join the scope
   with that object's values, and the child level takes the rows whose values
   equal the scope on every key in it. A level whose scope is empty takes every
   row of its level. The child's objects are placed in the parent object at the
   child's path below the parent, its object hops and then its array key, so
   `$[:].cover.vehicles[:]` is the `vehicles` list inside each root object's
   `cover`. Sibling levels are assembled independently, so the
   document costs the sum of the branch sizes, never their product.
   Every frame taking part in a nesting carries all of its relation keys: the
   frame emitting at the parent level, and every frame emitting at or below the
   child. A frame without one could never be placed (its rows would match no
   parent object, or its objects would take no child), so the structural
   validator rejects it before any frame is collected, naming the frame, its
   level and the missing key. No row is ever dropped for a missing key.
6. *Nulls.* A present null in a relation key raises `OutputNestingKeyError`
   naming the frame, path and key. Null object fields and empty arrays and
   objects are then pruned from the document.
7. *Limits.* A row-limited assembly reads the first rows of an emitting root
   level and, for each deeper emitting level, only the rows whose relation keys
   match its nearest collected ancestor level, so every returned top-level object
   equals the unlimited assembly's object for the same root rows. A synthesised
   root has no rows of its own to limit and is assembled in full.

**Edge Join semantics.** The built-in `edgeJoin` accepts exactly the Polars
strategies `inner`, `left`, `right`, `full`, `semi`, `anti`, and `cross`.
`cross` rejects every key field. Every other strategy requires either a
non-empty `on` key (one name or a list shared by both frames) or both
non-empty `left_on` and `right_on` keys with equal lengths; `on` cannot coexist
with the paired form. A `coalesce` option, when set, is `true` or `false`. The base and join frames are explicit roles, not inferred
from edge order. Every persisted
incoming edge carries its role as `targetHandle="base"` or `targetHandle="join"`;
exactly one of each is required. Those handles are the sole role authority, so two different
frame edges from one API Input are valid. Roles come solely from `targetHandle`; no
`baseInput`/`joinInput` config key exists. A handle-less or partially handled join is invalid.

Every path in an input or output mapping is read against the array-outer JSON formalism and
must start `$[:]`. The grammar has one spelling per feature — `[:]` selects every row of a
list, a dotted ASCII identifier steps into an object — and any piece of data has exactly one
path. Nothing else is accepted: bracket-quoted names and the constructs that do not
statically locate data (wildcards, indices, ranges, filters, descendants) are rejected, so a
source key that is not an ASCII identifier (one holding a hyphen, a space or a dot, or
starting with a digit) cannot be addressed, and inference refuses such a key rather than
inventing a path for it. A rejection names the path it refuses as a table path, a column
path or an output path. The full grammar, the validity gate, and the transport-agnostic
JSON invariants are stated in the low-level specification's path-grammar section.

## Design rationale

**Object nesting is relationally transparent; only arrays create tables.** This is a
deliberate 2026-06-17 ruling: two fields nested inside different 1-1 objects at the
same array depth are siblings in the same table, because addressing through an
object never changes cardinality. Treating every nesting level as a new table would
produce a table explosion with mostly 1-row joins; folding 1-1 objects into dotted
columns keeps the shredded schema close to what a user actually wants to query.

**One frame per array level; joins belong in the pipeline.** Earlier releases
joined frames that emitted at the same array level on the output paths they
shared, which needed GYO α-acyclicity reduction, cyclic-core detection, recursive
cut planning, full-outer bag joins and leftover partial objects, and hid a join the
author never configured inside the OUTPUT node. With one frame per level every
document is a tree walk, cycles cannot be expressed, and any join is an explicit
Join node with its own keys and strategy.

**Every dropped element is counted, never silently discarded.** Every array element resolves
cleanly, fails loud (a genuine structural mismatch, e.g. a dotted leaf crossing a
non-empty array), or is counted as a skip so a build can log exactly how many
records/rows were dropped and why. Every shred additionally runs a
conservation assertion at the root level — emitted-plus-skipped
must equal records-read — and raises `RuntimeError` if it doesn't, treating an
unaccounted discrepancy as a shred bug, not something to serve silently.

**Table freshness is proven by content hashes.** A table records the source's
shared content signature, the same proof a Data Input's snapshot records, so status
checks, preparation, builds, runtime identity and later previews share one hash per
unchanged file. Its reuse follows the one freshness guarantee the
[caching](../caching/high-level.md) specification states: the file's native revision
(identity, length, last-write value and change token; a POSIX change time in whole
seconds, which a same-size rewrite within that second keeps, only once the file has
settled), or where the platform has none a stat trusted only once the file has settled. A
proof made under a settled native revision is
recorded on disk, so a new server process reuses it while that revision holds rather than
hashing a multi-gigabyte source again; without a native revision nothing is persisted and a
new process hashes each source once. A changed token, an atomic replacement, or a file that keeps
changing during hashing cannot reuse the proof. A build that observes a different
signature after its shred publishes nothing.

**Table builds are staged, bounded, and never expose a partial table.** A build
feeds emitted rows through the same aggregate-bounded row-group writer used by
standalone spills into a private scratch directory; parallel JSONL workers use that
writer for bounded parts, and each table is published straight from its parts in
file order, because publication rewrites the table as the store's own part files
anyway. Every table is published through the store's staged generation
publication, so a reader sees a complete generation or none.

**Each row is read by a reader built once per table.** Rows are read by one
function per table, built from its column specs when the shred starts, that
fetches each shared object on the columns' paths once per row. Its results and
errors are those of resolving each column on its own, in declared order; the
reader only avoids repeating that work, which dominates the cost of a large build.

**Silent numeric/date coercion is rejected even though the underlying columnar
library would allow it.** Polars will silently coerce a Python `bool` into a numeric
column (`True → 1`) and will silently reinterpret a raw JSON integer or boolean
loaded into a `Date` column as a days-since-epoch offset. Its `Date` build also
guesses a string's format, reading `15/01/2024` as 15 January and `01/02/2024` as
1 February. Each would produce a column that "succeeds" but is wrong. The shred
detects the first two shapes ahead of the strict build, and parses a date
column's strings in the one format the column declares — ISO-8601 (`YYYY-MM-DD`)
unless it sets another, such as `%d/%m/%Y` for a feed the analyst cannot change —
refusing any other string; each raises a specific, column-named error instead.
Declaring the format keeps the analyst in control of a source they do not write,
without Haute guessing which of day and month comes first.

## Interactions

- Owns the v2 apiInput type/path boundary; the shred, table snapshots, executor,
  and editor consume that one validation contract.
- The eager executor and generated code consume the same runtime loader:
  canvas execution reads the published table snapshots, generated standalone code
  shreds in-process — see [execution-engine](../execution-engine/high-level.md)
  and [codegen](../codegen/high-level.md). Deployed scoring shreds each served request
  through the same table specs in memory, strictly (`shred_request`), so each port
  receives its own table ([deploy](../deploy/high-level.md)).

- Demand-scoped execution is an optional argument to that shared loader, not a
  second executor-only codec. Generated code that does not pass a demand
  continues to validate and return every emitting frame.
- The execution engine's projection planner consumes the same edge-join
  demand-narrowing rule as runtime join construction —
  see [execution-engine](../execution-engine/high-level.md).
- Automatic input preparation and the input-cache routes owned by
  [caching](../caching/high-level.md) and the [IO layer](../io-layer/high-level.md)
  drive this component's table builds.
- The shared path grammar is used by both the INPUT codec and
  this component's OUTPUT-mapping assembler, so both addressing directions stay
  single-sourced.
- JSON-safe encoding is used wherever preview rows or route payloads carry pipeline
  values (dates, non-finite floats, oversized integers) out over HTTP — see
  [server-api](../server-api/high-level.md).

## Failure model

- A malformed v2 schema config (bad table/column shape; wrong-typed
  `tables[i].emit` / `tables[i].columns[j].selected`; or a column status other
  than `Confirmed|Inferred`) is rejected up front with the exact field path by
  schema validation before any shredding happens, not coerced or discovered
  mid-walk.
- Every OUTPUT assembly entry point calls the structural validator before frame
  collection. Malformed syntax, a path ending at `[:]`, two columns of one frame
  on one path, a place used as two kinds, divergent per-frame
  emit prefixes, two frames emitting at one array level, a frame taking part in a
  nesting without one of its relation keys, and missing source ports/columns
  therefore fail loudly rather than becoming ambiguous, partial or empty output.
- Any active parent or child row whose *present* simple/composite relation key has a
  null component raises `OutputNestingKeyError(OutputMappingSchemaError)` with
  `frame`, `output_path`, and `key`; the HTTP adapter maps it to 422. Null scalar
  payloads outside relation keys remain valid.
- A source JSON key that would collide with the reserved scalar-array sentinel, or
  that contains the object-nesting separator character, is rejected loudly at
  inference time — there is no way to address it unambiguously as a column, so
  inference refuses to manufacture a column path that would silently read the wrong
  value.
- A hand-edited config that mixes the scalar-array sentinel column with a real
  sibling column on the same table is rejected at shred time, not allowed to build a
  table whose rows would all silently vanish as shape mismatches.
- A request file that is not JSON (truncated, malformed), a `.json` file holding
  nothing, and bytes that are not UTF-8 fail the build with `InputFileError` naming the
  file and, for a fault in it, its line and column; automatic preparation carries the
  same words (`source_invalid`, [IO layer](../io-layer/high-level.md)).
- A value that doesn't fit its declared column type — including the silent-coercion
  shapes Polars would otherwise accept — fails the build with an error naming the
  offending column and declared type; a date column's string that is not a date in
  its format (ISO-8601 unless it declares one) also names the value and the format.
- A root-level conservation violation (rows lost or duplicated without accounting)
  aborts the build with `RuntimeError` rather than publishing a table with
  unaccounted data loss.
- If the underlying structured data file changes while its tables are being built,
  the build aborts with `SourceChangedDuringCacheBuildError` (`RuntimeError`) and
  publishes nothing.
- Before Studio previews a ready pipeline using a structured Quote Input
  (JSON/JSONL/NDJSON/XML), it checks the node's tables against the current
  in-memory schema. Missing or stale tables are built before the preview executes,
  with visible building progress; ready, fresh tables are reused. Build failures
  stop the preview and surface their error; cancelling or superseding the preview
  cannot launch a late preview or display stale progress.
- At runtime, a v2 apiInput with no emit-true tables, or emit-true tables with no
  selected columns, raises `RuntimeError` with a message telling the user to tick
  `emit` or select a column. Canvas execution of a table with no published
  generation raises `input_snapshot_missing` (automatic preparation normally
  builds it first); it never falls back to shredding the source. The assistant's
  plan verification is the one exception: it resolves such a table at the IO
  layer's declared schema tier, from the table's declared column types, without
  reading the source. In generated
  standalone code, raw-file decode, missing-file, and declared-type failures stay
  loud and specific.
- A source that disappears after its tables were published keeps serving them,
  reported as `source_unavailable`; a table without a generation then cannot run.
- A demand naming a non-emitting/unknown port, an empty column set, or a column
  outside that port's declared selected schema is rejected before any read.
  Planner uncertainty is represented by a full-width demand, never by dropping an
  unproven column.
- `edgeJoin` node misconfiguration (ambiguous/missing base or join role, unsupported
  join strategy, keys on `cross`, missing/conflicting key forms, mismatched key
  counts, or a `coalesce` that is not a boolean) raises `ConfigError` before any join
  runs.
