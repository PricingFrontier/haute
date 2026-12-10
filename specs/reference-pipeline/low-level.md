# Reference Pipeline — Low-Level Specification

## Module map

| File | Responsibility |
|---|---|
| `examples/reference/main.py` | Generated `pipeline` graph object named `reference`: the `quote_input` Quote Input, the `features` Polars transform and the `quote_response` output, wired in a line by two `pipeline.connect` calls, the first naming the Quote Input's `quotes` table. |
| `examples/reference/config/quote_input/quote_input.json` | Quote Input sidecar: the sample at the project-root-relative path `examples/reference/data/quotes.json` and one root table, `quotes`, with its five columns and their types. |
| `examples/reference/config/quote_response/quote_response.json` | Output sidecar mapping `quote_id`, `vehicle_age`, `driver_band` and `sum_insured` from the `features` port to `$[:].<column>`. |
| `examples/reference/data/quotes.json` | Six synthetic quotes, a JSON array of objects: `quote_id`, `driver_age`, `vehicle_year`, `region`, `sum_insured`. |
| `examples/reference/utility/__init__.py` | The project's utility package, empty apart from the docstring the editor's utility routes write when they create it; the pipeline imports nothing from it. |

The repository-root `haute.toml` points `[project].pipeline` at
`examples/reference/main.py`; the canonical project resolver therefore treats this
graph as the repository's default pipeline.

## Key types and data structures

- **Quote Input sidecar**: a project-root-relative `path` to the JSON sample and
  `tables`, one root table (`$[:]`, labelled `quotes`, its row id `quote_id`) whose
  columns are typed `str` or `int`.
- **Output sidecar**: `output_mapping` entries (`source_port`, `source_column`,
  `output_path`, `enabled`); the response document is JSON.
- **Generated pipeline**: the decorators carry their sidecar paths (and a contract
  only where it adds information); the Quote Input and Output nodes are declarations
  and the transform is plain Polars. When the file runs on its own, each decorator
  resolves its sidecar against the script directory and the project root.

## Control flow

1. `haute run` (or the editor) resolves `examples/reference/main.py` from the root
   `haute.toml` and parses it into the three-node graph.
2. Execution reads the sample's quotes into the Quote Input's `quotes` table, runs
   `features`, and assembles `quote_response` from its mapping.
3. `haute run` prints each node's row and column counts and the last node's rows.

## Edge cases and invariants

- `driver_band` is text (`(-inf, 25]`, `(25, 40]`, `(40, 65]`, `(65, inf]`), so
  the output mapping carries it as a JSON string.
- The six quotes produce six output rows; the example neither filters nor joins.
- `main.py` is the code generator's output for its graph; editing the graph in
  the editor rewrites it the same way it would any project pipeline.

## Error handling

- Input preparation, transform and output-assembly errors propagate through the
  generic execution contract; `haute run` reports the failing node and exits 1.
- The example supplies no fallback data and no error translation of its own.

## Testing

- `tests/test_reference_pipeline.py` copies the tracked root `haute.toml` and
  `examples/` into an empty directory and runs `haute run` there: every node
  succeeds and `quote_response` returns six rows of four columns.
- `tests/test_run_parity.py` deploys it: the dry run and the served app answer its
  sample's quotes as the preview, the trace, `haute run` and plain Python do.
- `tests/test_docs_accuracy.py` requires every tracked `examples/` Python, JSON and
  CSV file to appear in this module map.
- `tests/test_repository_hygiene.py` requires pipeline sidecars to live under
  `examples/reference/config/`, never at the repository root.
