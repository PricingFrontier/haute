"""Tests for code-node recompute facts and builder cost declarations (Step 2)."""

from __future__ import annotations

import ast

import pytest

from haute._polars_operations import (
    OperationPolicy,
    OperationReceiver,
    materialising_expression_methods,
    materialising_frame_methods,
)
from haute._types import GraphNode, NodeData, NodeType
from haute.projection import (
    ReportedCall,
    _build_preamble_facts,
    _materialising_calls_in_source_order,
    _node_selector_roots,
    _shadowed_builtins,
    code_recompute_facts,
    recompute_facts_by_node,
)


def test_preamble_facts_refuse_syntax_and_record_import_roots() -> None:
    invalid = _build_preamble_facts("from broken import (")
    assert invalid.imports == frozenset()
    assert invalid.shadowed_builtins == frozenset()
    assert invalid.selector_aliases == frozenset()
    preamble = "import alpha.beta as ab\nfrom gamma import delta as d\nfrom omega import *"
    assert _build_preamble_facts(preamble).imports == frozenset({"ab", "d"})
    assert "*" not in _build_preamble_facts(preamble).imports


def test_shadowed_builtins_covers_binding_forms_and_preamble() -> None:
    tree = ast.parse(
        "def list(len, custom): pass\nasync def str(): pass\nclass dict: pass\n"
        "import sum as max\nimport map\nfrom x import min as zip\nfrom y import *\n"
        "def custom_function(): pass\nclass custom_class: pass\n"
        "try: pass\nexcept Exception as int: pass\nexcept ValueError as custom_error: pass\n"
        "set = 1\ndel set\ncustom = 2"
    )
    preamble = ast.parse("sum = 1\nother = 2")
    assert _shadowed_builtins(tree, preamble) == frozenset(
        {"list", "len", "str", "dict", "max", "map", "zip", "int", "set", "sum"}
    )


def test_node_selector_roots_cover_import_forms_without_star_or_unrelated_names() -> None:
    tree = ast.parse(
        "import polars.selectors\nimport polars.selectors as cs\n"
        "from polars.selectors import numeric as nums\nfrom polars.selectors import *\n"
        "from polars import selectors as sel, col\nimport unrelated as nope"
    )
    assert _node_selector_roots(tree) == frozenset({"polars.selectors", "cs", "nums", "sel"})


def test_dynamic_callback_and_selector_receivers_are_not_trusted_roots() -> None:
    from haute.projection import _is_rooted_at_pl, _is_selector_construction

    callback = ast.parse("callbacks[0].convert", mode="eval").body
    assert not _is_rooted_at_pl(callback)
    assert not _is_selector_construction(ast.parse("selectors[0]", mode="eval").body, frozenset())


def test_materialisation_classifier_works_without_a_diagnostic_report() -> None:
    calls = _materialising_calls_in_source_order(
        ast.parse("df = df.sort('x')"), frozenset({"df"}), frozenset({"sort"})
    )
    assert calls == [(0, 1, 5, "sort")]


@pytest.mark.parametrize(
    ("code", "expected_cost", "expected_transparent", "expected_reason"),
    [
        ("df = df.explode('l')", "cheap", False, "opaque:explode"),
        ("df = df.shift(1)", "cheap", False, "opaque:shift"),
        ("df = df.with_columns(pl.col('x').shift(1))", "cheap", False, "opaque:shift"),
        ("df = df.with_columns(pl.col('x').sum())", "cheap", False, "opaque:sum"),
        ("df = df.group_by('k').agg(pl.len())", "costly", False, "costly:group_by"),
        ("df = df.with_columns(pl.col('x').sum().over('k'))", "costly", False, "costly:over"),
        ("df = df.pivot(on='k', index='i', values='v')", "costly", False, "costly:pivot"),
        ("df = df.with_columns(pl.col('x').sort())", "costly", False, "costly:sort"),
        (
            "df = df.with_columns(pl.col('x').map_elements(f))",
            "costly",
            False,
            "costly:map_elements",
        ),
        ("df = df.describe()", "costly", False, "unregistered_frame_method:describe"),
        ("df = (", "costly", False, "syntax_error"),
    ],
)
def test_code_node_cost_is_decided_by_registered_calls(
    code: str,
    expected_cost: str,
    expected_transparent: bool,
    expected_reason: str,
) -> None:
    facts = code_recompute_facts(code, frozenset({"quotes", "claims"}))
    assert facts.cost == expected_cost
    assert facts.slice_transparent is expected_transparent
    assert facts.reason == expected_reason


@pytest.mark.parametrize(
    ("code", "preamble", "expected_cost", "expected_reason"),
    [
        ("df = expensive_helper(df)", "", "costly", "unresolved_call:expensive_helper"),
        ("df = utils.f(df)", "import utils", "costly", "unresolved_call:f"),
        ("df = build(cfg)\ndf = df.select('x')", "", "costly", "unresolved_call:build"),
        ("n = helper(cfg['n'])", "", "costly", "unresolved_call:helper"),
        ("df = df.pipe(helper)", "", "costly", "costly:pipe"),
        ("n = int(cfg['n'])", "", "cheap", "cheap"),
        ("k = len(names)", "", "cheap", "cheap"),
        ("int = f\nn = int(df)", "", "costly", "unresolved_call:int"),
        ("s = sum(df)", "def sum(x):\n    return x", "costly", "unresolved_call:sum"),
        ("s = sum([1, 2])", "", "cheap", "cheap"),
        ("df = pl.concat([df, df])", "", "costly", "unresolved_call:pl.concat"),
    ],
)
def test_unresolved_calls_make_a_node_costly(
    code: str,
    preamble: str,
    expected_cost: str,
    expected_reason: str,
) -> None:
    facts = code_recompute_facts(code, frozenset({"quotes", "claims"}), preamble=preamble)
    assert facts.cost == expected_cost
    assert facts.reason == expected_reason


@pytest.mark.parametrize(
    ("code", "expected_cost", "expected_transparent", "expected_reason"),
    [
        (
            "df = next(iter((quotes,)))\ndf = df.group_by('k').agg(pl.len())",
            "costly",
            False,
            "costly:group_by",
        ),
        (
            "df = max(quotes, claims)\ndf = df.select('x')",
            "cheap",
            True,
            "cheap",
        ),
        (
            "n = max(1, 2)",
            "cheap",
            True,
            "cheap",
        ),
    ],
)
def test_pass_through_builtins_keep_frame_facts(
    code: str,
    expected_cost: str,
    expected_transparent: bool,
    expected_reason: str,
) -> None:
    facts = code_recompute_facts(code, frozenset({"quotes", "claims"}))
    assert facts.cost == expected_cost
    assert facts.slice_transparent is expected_transparent
    assert facts.reason == expected_reason


@pytest.mark.parametrize(
    ("code", "expected_cost", "expected_reason"),
    [
        (
            "df = next(map(expensive_helper, (quotes,)))",
            "costly",
            "unresolved_callback:expensive_helper",
        ),
        (
            "ordered = sorted(frames, key=size_of)",
            "costly",
            "unresolved_callback:size_of",
        ),
        (
            "out = list(map(lambda f: f.group_by('k').agg(pl.len()), frames))",
            "costly",
            "costly:group_by",
        ),
        (
            "names2 = list(map(str, names))",
            "cheap",
            "cheap",
        ),
        (
            "s = sorted(names, key=len)",
            "cheap",
            "cheap",
        ),
    ],
)
def test_callbacks_to_pass_through_builtins_are_classified(
    code: str,
    expected_cost: str,
    expected_reason: str,
) -> None:
    facts = code_recompute_facts(code, frozenset({"quotes", "claims"}))
    assert facts.cost == expected_cost
    assert facts.reason == expected_reason


@pytest.mark.parametrize(
    ("code", "expected_cost", "expected_reason"),
    [
        ("out = list(map(pl.col, names))", "cheap", "cheap"),
        ("out = sorted(names, key=pl.some.nested.callback)", "cheap", "cheap"),
        ("out = list(map(utils.convert, names))", "costly", "unresolved_callback:utils.convert"),
        ("out = list(map(callbacks[0], names))", "costly", "unresolved_callback:callbacks[0]"),
        ("str = helper\nout = list(map(str, names))", "costly", "unresolved_callback:str"),
        ("n = int(x='2')", "cheap", "cheap"),
        ("df = helper(value=df)", "costly", "unresolved_call:helper"),
    ],
)
def test_callback_and_keyword_call_facts(
    code: str, expected_cost: str, expected_reason: str
) -> None:
    facts = code_recompute_facts(code, frozenset({"df"}))
    assert facts.cost == expected_cost
    assert facts.reason == expected_reason


@pytest.mark.parametrize(
    ("code", "expected_cost", "expected_transparent", "expected_reason"),
    [
        (
            "from polars.selectors import numeric as nums\ndf = df.select(nums())",
            "cheap",
            True,
            "cheap",
        ),
        (
            "from polars import selectors as cs\ndf = df.select(cs.numeric())",
            "cheap",
            True,
            "cheap",
        ),
        (
            "from polars.selectors import by_name as names\n"
            "df = df.select(names('x', require_all=False))",
            "cheap",
            True,
            "cheap",
        ),
        (
            "import polars.selectors as cs\ndf = df.select(cs.by_name('x', require_all=False))",
            "cheap",
            True,
            "cheap",
        ),
        (
            "from polars.selectors import numeric as nums\ndf = df.select(nums().rank())",
            "costly",
            False,
            "costly:rank",
        ),
    ],
)
def test_local_selector_imports_keep_constructors_cheap_but_rank_costly(
    code: str,
    expected_cost: str,
    expected_transparent: bool,
    expected_reason: str,
) -> None:
    facts = code_recompute_facts(code, frozenset({"df"}))
    assert facts.cost == expected_cost
    assert facts.slice_transparent is expected_transparent
    assert facts.reason == expected_reason


@pytest.mark.parametrize(
    ("code", "expected_reason"),
    [
        ("f = df.sort", "costly:sort"),
        ("f = pl.col('x').sort", "costly:sort"),
        ("f = (df if flag else pl.col('x')).sort", "costly:sort"),
    ],
)
def test_method_binding_reports_registered_costly_operations_without_invoking_them(
    code: str, expected_reason: str
) -> None:
    facts = code_recompute_facts(code, frozenset({"df"}))
    assert facts.cost == "costly"
    assert facts.reason == expected_reason


@pytest.mark.parametrize("code", ["f = df.harmless", "f = pl.col('x').unregistered"])
def test_harmless_attribute_binding_does_not_invent_registered_operations(code: str) -> None:
    facts = code_recompute_facts(code, frozenset({"df"}))
    assert facts.cost == "cheap"
    assert facts.reason == "cheap"


@pytest.mark.parametrize(
    ("code", "preamble", "expected_transparent", "expected_reason"),
    [
        ("df = df.select(pl.col('x'))", "", True, "cheap"),
        (
            "df = df.with_columns(pl.when(pl.col('x') > 0).then(1).otherwise(0).alias('y'))",
            "",
            True,
            "cheap",
        ),
        ("df = df.select(pl.all())", "", True, "cheap"),
        ("df = df.select(pl.exclude('x'))", "", True, "cheap"),
        ("df = df.rename({'a': 'b'}).cast({'b': pl.Int64})", "", True, "cheap"),
        ("df = df.filter(pl.col('x') > 0)", "", False, "opaque:filter"),
        ("df = df.drop_nulls()", "", False, "opaque:drop_nulls"),
        ("df = df.select(pl.first('x'))", "", False, "opaque:first"),
        ("df = df.with_columns(pl.all('flag'))", "", False, "opaque:all"),
        ("df = df.with_columns(pl.col('l').list.explode())", "", False, "opaque:explode"),
        ("df = df.select(cs.numeric())", "import polars.selectors as cs", True, "cheap"),
        ("df = df.select(pl.selectors.numeric())", "", True, "cheap"),
        ("df = df.unnest('s')", "", True, "cheap"),
    ],
)
def test_code_node_slice_transparency(
    code: str,
    preamble: str,
    expected_transparent: bool,
    expected_reason: str,
) -> None:
    facts = code_recompute_facts(code, frozenset({"quotes", "claims"}), preamble=preamble)
    assert facts.cost == "cheap"
    assert facts.slice_transparent is expected_transparent
    assert facts.reason == expected_reason


@pytest.mark.parametrize(
    ("code", "expected_full_input"),
    [
        ("df = df.sort('x')", True),
        ("df = df.unique()", True),
        ("df = df.with_columns(pl.col('x').rank())", True),
        ("df = df.explode('l')", False),
        ("df = df.with_columns(pl.col('x').map_elements(f))", False),
        ("df = expensive_helper(df)", False),
    ],
)
def test_full_input_work_is_reported(code: str, expected_full_input: bool) -> None:
    facts = code_recompute_facts(code, frozenset({"quotes", "claims"}))
    assert facts.full_input_work is expected_full_input


_BOUNDARY_WALK_SNIPPETS = (
    ("df = src.unique(subset=['k']).reverse()", frozenset({"src"})),
    ("df = src.reverse().unique(subset=['k'])", frozenset({"src"})),
    ("df = src.sort('a').unique(subset=['k']).reverse()", frozenset({"src"})),
    ("df = src.with_columns(pl.col('p').shift(1).alias('lag'))", frozenset({"src"})),
    (
        "df = src.with_columns(\n"
        "    pl.col('p').diff().alias('d'),\n"
        "    pl.col('p').pct_change().alias('pc'),\n"
        ")",
        frozenset({"src"}),
    ),
    ("f = pl.col('p').diff\ndf = src.with_columns(f())", frozenset({"src"})),
    (
        "def delta(expr):\n    return expr.diff()\ndf = src.with_columns(delta(pl.col('p')))",
        frozenset({"src"}),
    ),
    (
        "change = lambda expr: expr.pct_change()\ndf = src.with_columns(change(pl.col('p')))",
        frozenset({"src"}),
    ),
    (
        "def window(expr):\n"
        "    return expr.over('k')\n"
        "df = src.with_columns(window(pl.col('p').sum()))",
        frozenset({"src"}),
    ),
    (
        "value = src if flag else pl.col('p')\ndf = src.with_columns(value.diff())",
        frozenset({"src"}),
    ),
    (
        "value = pl.col('l').list if flag else pl.col('p')\n"
        "df = src.with_columns(value.sort(), value.diff())",
        frozenset({"src"}),
    ),
    (
        "df = src.with_columns(pl.col('l').list.shift(1), pl.col('l').list.diff())",
        frozenset({"src"}),
    ),
    ("df = src.with_columns(pl.col('a').arr.shift(1))", frozenset({"src"})),
    ("f = pl.col('l').list.diff\ndf = src.with_columns(f())", frozenset({"src"})),
    ("items = pl.col('l').list\ndf = src.with_columns(items.diff())", frozenset({"src"})),
    (
        "items = pl.col('l').list\nlag = items.shift\ndf = src.with_columns(lag(1))",
        frozenset({"src"}),
    ),
    ("df = src.with_columns((pl.col('a') * 2).sort())", frozenset({"src"})),
    ("df = (src * 2).sort('a')", frozenset({"src"})),
    ("df = left.join(right.sort('a'), on='k')", frozenset({"left", "right"})),
    ("df = left.join(right.unique(subset=['k']), on='k')", frozenset({"left", "right"})),
    ("df = left.sort('a').join(right.unique(subset=['k']), on='k')", frozenset({"left", "right"})),
    ("df = src.with_columns(pl.selectors.numeric().over('k'))", frozenset({"src"})),
)


@pytest.mark.parametrize(("code", "input_names"), _BOUNDARY_WALK_SNIPPETS)
def test_walk_report_all_matches_boundary_walk(code: str, input_names: frozenset[str]) -> None:
    tree = ast.parse(code)
    boundary_calls = _materialising_calls_in_source_order(
        tree,
        input_names,
        materialising_frame_methods(),
        materialising_expression_methods(),
    )
    boundary_names = [call[3] for call in boundary_calls]

    report: list[ReportedCall] = []
    _materialising_calls_in_source_order(
        tree,
        input_names,
        materialising_frame_methods(),
        materialising_expression_methods(),
        report=report,
    )
    reported_boundary_names = [
        call.name
        for call in report
        if call.category == "registered"
        and any(
            e.policy is OperationPolicy.MATERIALISATION_BOUNDARY
            and e.receiver is not OperationReceiver.NAMESPACE
            for e in call.entries
        )
    ]
    assert boundary_names == reported_boundary_names


def test_code_bearing_nodes_combine_declaration_with_code_facts() -> None:
    nodes = {
        "se": GraphNode(
            id="se",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(label="se", nodeType=NodeType.SCENARIO_EXPANDER, config={}),
        ),
        "exp": GraphNode(
            id="exp",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(
                label="exp",
                nodeType=NodeType.EXPLORE,
                config={"code": "df = df.group_by('k').agg(pl.len())"},
            ),
        ),
        "ef_no_code": GraphNode(
            id="ef_no_code",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(label="ef_no_code", nodeType=NodeType.EXTERNAL_FILE, config={}),
        ),
        "ef_with_code": GraphNode(
            id="ef_with_code",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(
                label="ef_with_code",
                nodeType=NodeType.EXTERNAL_FILE,
                config={"code": "df = helper(df)"},
            ),
        ),
        "rs": GraphNode(
            id="rs",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(label="rs", nodeType=NodeType.RATING_STEP, config={}),
        ),
        "di_no_code": GraphNode(
            id="di_no_code",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(label="di_no_code", nodeType=NodeType.DATA_INPUT, config={}),
        ),
        "di_with_code": GraphNode(
            id="di_with_code",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(
                label="di_with_code",
                nodeType=NodeType.DATA_INPUT,
                config={"code": "df = df.unique()"},
            ),
        ),
    }
    order = ["se", "exp", "ef_no_code", "ef_with_code", "rs", "di_no_code", "di_with_code"]

    facts = recompute_facts_by_node(order, nodes, relevant_edges=())

    # Scenario Expander -> cheap, not transparent
    assert facts["se"].cost == "cheap"
    assert facts["se"].slice_transparent is False

    # Explore with group_by -> costly
    assert facts["exp"].cost == "costly"
    assert facts["exp"].reason == "costly:group_by"

    # External File without code -> cheap and transparent
    assert facts["ef_no_code"].cost == "cheap"
    assert facts["ef_no_code"].slice_transparent is True
    assert facts["ef_no_code"].reason == "blank_code"

    # External File with helper(df) -> costly
    assert facts["ef_with_code"].cost == "costly"
    assert facts["ef_with_code"].reason == "unresolved_call:helper"

    # Rating Step -> costly builder:ratingStep
    assert facts["rs"].cost == "costly"
    assert facts["rs"].slice_transparent is False
    assert facts["rs"].reason == "builder:ratingStep"

    # Data Input without code is absent from the mapping
    assert "di_no_code" not in facts

    # Data Input with post-load code df = df.unique() -> costly
    assert facts["di_with_code"].cost == "costly"
    assert facts["di_with_code"].reason == "costly:unique"


@pytest.mark.parametrize(
    (
        "code",
        "preamble",
        "expected_cost",
        "expected_transparent",
        "expected_full_input",
        "expected_reason",
    ),
    [
        (
            "df = df.select(cs.numeric().rank())",
            "import polars.selectors as cs",
            "costly",
            False,
            True,
            "costly:rank",
        ),
        (
            "df = df.with_columns(cs.numeric().sum().over('k'))",
            "import polars.selectors as cs",
            "costly",
            False,
            True,
            "costly:over",
        ),
        (
            "df = df.select(cs.numeric())",
            "import polars.selectors as cs",
            "cheap",
            True,
            False,
            "cheap",
        ),
        (
            "df = df.select(pl.selectors.numeric().rank())",
            "",
            "costly",
            False,
            True,
            "costly:rank",
        ),
        (
            "df = df.with_columns(pl.selectors.numeric().sum().over('k'))",
            "",
            "costly",
            False,
            True,
            "costly:over",
        ),
        (
            "df = df.select(pl.selectors.numeric())",
            "",
            "cheap",
            True,
            False,
            "cheap",
        ),
    ],
)
def test_selector_expression_recompute_facts(
    code: str,
    preamble: str,
    expected_cost: str,
    expected_transparent: bool,
    expected_full_input: bool,
    expected_reason: str,
) -> None:
    facts = code_recompute_facts(code, frozenset({"quotes", "claims"}), preamble=preamble)
    assert facts.cost == expected_cost
    assert facts.slice_transparent is expected_transparent
    assert facts.full_input_work is expected_full_input
    assert facts.reason == expected_reason


@pytest.mark.parametrize(
    ("code", "blocker"),
    [
        ("df = df.group_by('k').agg(pl.col('x').sum())", "group_by"),
        ("df = df.unique()", "unique"),
        ("df = df.with_columns(pl.col('x').sum().over('k'))", "over"),
        ("df = df.map_batches(score)", "map_batches"),
        ("df = df.with_columns(pl.col('x').map_elements(score))", "map_elements"),
        # An elementwise function passes the slice (measured: 5 of 5M rows seen).
        ("df = df.with_columns(pl.col('x').map_batches(score, is_elementwise=True))", None),
        # A join in the same code: the analyser cannot tell which side the
        # aggregation feeds, and the limit reaches the probe side.
        ("df = df.join(claims.group_by('k').agg(pl.len()), on='k', how='left')", None),
        # A limit turns a sort into a top-k and streams a join's probe side.
        ("df = df.sort('x')", None),
        ("df = df.join(claims, on='k', how='left')", None),
        ("df = df.with_columns(y=pl.col('x') * 2).filter(pl.col('y') > 0)", None),
        # What the analyser cannot classify is never a reason to share a frame.
        ("df = helper(df)", None),
        ("df = df.custom_method()", None),
        ("df = (", None),
        ("", None),
    ],
)
def test_the_limit_blocker_is_a_registered_operation_a_row_limit_cannot_reach(
    code: str, blocker: str | None
) -> None:
    facts = code_recompute_facts(code, frozenset({"df", "claims"}))
    assert facts.limit_blocker == blocker


def test_a_costly_builder_blocks_a_row_limit_only_through_its_code() -> None:
    def model_score(node_id: str, code: str | None) -> GraphNode:
        return GraphNode(
            id=node_id,
            data=NodeData(
                label=node_id,
                nodeType=NodeType.MODEL_SCORE,
                config={} if code is None else {"code": code},
            ),
        )

    nodes = {
        "plain": model_score("plain", None),
        "grouped": model_score("grouped", "df = df.group_by('k').agg(pl.len())"),
    }
    facts = recompute_facts_by_node(["plain", "grouped"], nodes, relevant_edges=())

    # Scoring takes a row limit through its scan, so the model alone blocks nothing.
    assert facts["plain"].limit_blocker is None
    assert facts["grouped"].limit_blocker == "group_by"


def test_costly_builder_keeps_code_full_input_work() -> None:
    nodes = {
        "ms_with_code": GraphNode(
            id="ms_with_code",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(
                label="ms_with_code",
                nodeType=NodeType.MODEL_SCORE,
                config={"code": 'df = df.sort("prediction")'},
            ),
        ),
        "ms_no_code": GraphNode(
            id="ms_no_code",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(
                label="ms_no_code",
                nodeType=NodeType.MODEL_SCORE,
                config={},
            ),
        ),
    }
    facts = recompute_facts_by_node(
        ["ms_with_code", "ms_no_code"],
        nodes,
        relevant_edges=(),
    )
    assert facts["ms_with_code"].cost == "costly"
    assert facts["ms_with_code"].slice_transparent is False
    assert facts["ms_with_code"].full_input_work is True
    assert facts["ms_with_code"].reason == "builder:modelScore"

    assert facts["ms_no_code"].cost == "costly"
    assert facts["ms_no_code"].slice_transparent is False
    assert facts["ms_no_code"].full_input_work is False
    assert facts["ms_no_code"].reason == "builder:modelScore"


def test_recompute_facts_skips_unknown_nodes_and_combines_cheap_registry_and_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dataclasses

    import haute.projection as projection
    from haute._node_specs import node_spec

    # A Transform declared cheap, so its code's facts combine with a cheap builder's.
    def declare(*, slice_transparent: bool) -> None:
        spec = dataclasses.replace(
            node_spec(NodeType.POLARS),
            recompute_cost="cheap",
            slice_transparent=slice_transparent,
        )
        monkeypatch.setattr(
            projection,
            "node_spec",
            lambda node_type: spec if node_type == NodeType.POLARS else node_spec(node_type),
        )

    nodes = {
        "barrier": GraphNode(
            id="barrier",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(
                label="barrier",
                nodeType=NodeType.POLARS,
                config={"code": "df = df.select('x')"},
            ),
        ),
        "filter": GraphNode(
            id="filter",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(
                label="filter",
                nodeType=NodeType.POLARS,
                config={"code": "df = df.filter(pl.col('x') > 0)"},
            ),
        ),
        "select": GraphNode(
            id="select",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(
                label="select",
                nodeType=NodeType.POLARS,
                config={"code": "df = df.select('x')"},
            ),
        ),
        "sort": GraphNode(
            id="sort",
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(
                label="sort",
                nodeType=NodeType.POLARS,
                config={"code": "df = df.sort('x')"},
            ),
        ),
    }

    declare(slice_transparent=False)
    barrier = recompute_facts_by_node(["unknown", "barrier"], nodes, relevant_edges=())
    assert set(barrier) == {"barrier"}
    assert barrier["barrier"].cost == "cheap"
    assert barrier["barrier"].slice_transparent is False

    declare(slice_transparent=True)
    facts = recompute_facts_by_node(["filter", "select", "sort"], nodes, relevant_edges=())
    assert facts["filter"].reason == "opaque:filter"
    assert facts["filter"].slice_transparent is False
    assert facts["select"].reason == "cheap"
    assert facts["select"].slice_transparent is True
    assert facts["sort"].reason == "costly:sort"
    assert facts["sort"].cost == "costly"


def test_code_facts_are_worked_out_once_per_code_text_and_inputs() -> None:
    """A pipeline priced again with only its data changed analyses no code again: the
    facts come from a memo keyed on every argument, and any argument changed misses."""
    code = "df = df.group_by('a').agg(pl.len())"
    names = frozenset({"df"})
    code_recompute_facts.cache_clear()

    first = code_recompute_facts(code, names, preamble="")
    again = code_recompute_facts(code, names, preamble="")

    assert again is first
    assert code_recompute_facts.cache_info().hits == 1
    for changed in (
        (code.replace("'a'", "'b'"), names, ""),
        (code, frozenset({"other"}), ""),
        (code, names, "import polars.selectors as cs"),
    ):
        got = code_recompute_facts(changed[0], changed[1], preamble=changed[2])
        assert got == code_recompute_facts.__wrapped__(changed[0], changed[1], preamble=changed[2])
    assert code_recompute_facts.cache_info().misses == 4
    assert first.cost == "costly"


def test_preamble_facts_and_selector_aliases_are_worked_out_once_per_preamble() -> None:
    from haute._polars_selectors import preamble_selector_aliases

    preamble = "import polars.selectors as cs\nimport math"
    _build_preamble_facts.cache_clear()
    preamble_selector_aliases.cache_clear()

    assert _build_preamble_facts(preamble) is _build_preamble_facts(preamble)
    assert preamble_selector_aliases(preamble) is preamble_selector_aliases(preamble)
    assert _build_preamble_facts(preamble).selector_aliases == frozenset({"cs"})
    assert preamble_selector_aliases("import polars.selectors as sel") == frozenset({"sel"})


def test_each_transform_s_materialising_operators_are_worked_out_once_per_code_text() -> None:
    from haute.projection import (
        _materialising_operators_of,
        materialising_operator_sequences_by_input_names,
    )

    def transform(node_id: str, code: str) -> GraphNode:
        return GraphNode(
            id=node_id,
            type="custom",
            position={"x": 0, "y": 0},
            data=NodeData(label=node_id, nodeType=NodeType.POLARS, config={"code": code}),
        )

    nodes = {
        "grouped": transform("grouped", "df = df.group_by('a').agg(pl.len())"),
        "plain": transform("plain", "df = df.select('a')"),
    }
    inputs = {"grouped": ["df"], "plain": ["df"]}
    _materialising_operators_of.cache_clear()

    first = materialising_operator_sequences_by_input_names(["grouped", "plain"], nodes, inputs)
    again = materialising_operator_sequences_by_input_names(["grouped", "plain"], nodes, inputs)

    assert dict(first) == dict(again) == {"grouped": ("group_by",)}
    assert _materialising_operators_of.cache_info().hits == 2
    edited = {**nodes, "plain": transform("plain", "df = df.unique()")}
    assert dict(materialising_operator_sequences_by_input_names(["plain"], edited, inputs)) == {
        "plain": ("unique",)
    }
