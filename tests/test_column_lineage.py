"""Regression coverage for exact, AST-backed Polars column lineage."""

from __future__ import annotations

import inspect
import warnings
from datetime import date

import polars as pl
import polars.selectors as cs
import pytest
from polars.expr.datetime import ExprDateTimeNameSpace
from polars.expr.string import ExprStringNameSpace
from polars.testing import assert_frame_equal

from haute._column_lineage import (
    _LITERAL_ARGUMENT_EXPRESSION_METHODS,
    _LITERAL_STRING_ARGUMENT_METHODS,
    analyze_polars_cardinality,
    analyze_polars_lineage,
)
from haute._user_exec import _exec_user_code


def test_unseeded_select_has_an_exact_output_and_minimal_unknown_input_demand() -> None:
    result = analyze_polars_lineage("df = rows.select(['a'])", {"rows": None})

    assert result.supported
    assert result.exact_output_columns == frozenset({"a"})
    assert result.demands_by_input == {"rows": frozenset({"a"})}


def test_cardinality_analysis_bounds_many_to_many_join_output_and_peak() -> None:
    result = analyze_polars_cardinality(
        "df = left.join(right, on='id', validate='m:m')",
        {"left": 4, "right": 3},
    )

    assert result.supported
    assert result.reason == "cardinality_proven"
    assert result.output_upper_bound == 12
    assert result.peak_upper_bound == 12
    assert result.evidence


def test_cardinality_analysis_uses_join_validate_to_tighten_the_bound() -> None:
    result = analyze_polars_cardinality(
        "df = left.join(right, on='id', validate='m:1')",
        {"left": 4, "right": 3},
    )

    assert result.supported
    assert result.output_upper_bound == 4
    assert result.peak_upper_bound == 4


@pytest.mark.parametrize(
    ("code", "expected_output", "expected_peak"),
    [
        ("df = left.join(right, on='id', how='right')", 12, 12),
        ("df = left.join(right, on='id', how='full')", 12, 12),
        ("df = left.join(right, how='cross')", 12, 12),
        ("df = left.join(right, on='id', how='semi')", 4, 4),
        ("df = left.join(right, on='id', how='anti')", 4, 4),
    ],
)
def test_cardinality_analysis_supports_every_closed_join_strategy(
    code: str,
    expected_output: int,
    expected_peak: int,
) -> None:
    result = analyze_polars_cardinality(code, {"left": 4, "right": 3})

    assert result.supported
    assert result.output_upper_bound == expected_output
    assert result.peak_upper_bound == expected_peak


def test_cardinality_analysis_group_by_never_increases_the_input_bound() -> None:
    result = analyze_polars_cardinality(
        "df = rows.group_by('group').agg(pl.col('amount').sum())",
        {"rows": 9},
    )

    assert result.supported
    assert result.output_upper_bound == 9
    assert result.peak_upper_bound == 9


def test_cardinality_analysis_fails_closed_for_explode() -> None:
    result = analyze_polars_cardinality("df = rows.explode('items')", {"rows": 3})

    assert not result.supported
    assert result.reason == "row_expansion_unbounded"
    assert result.unsupported_operation == "explode"


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.select(pl.col('items').explode())",
        "df = rows.select(pl.int_range(0, 100).alias('generated'))",
        "df = rows.with_columns(pl.col('value').append(pl.col('value')).alias('twice'))",
    ],
)
def test_cardinality_analysis_fails_closed_for_row_expanding_expressions(code: str) -> None:
    result = analyze_polars_cardinality(code, {"rows": 3})

    assert not result.supported
    assert result.reason == "row_expansion_unbounded"


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.select(pl.lit(series))",
        "df = rows.select(pl.lit(pl.Series([1, 2, 3, 4, 5])).alias('x'))",
        "df = rows.select(pl.all().is_null(), pl.lit(series).alias('x'))",
        "df = rows.select(pl.col('a').sum(), pl.lit(series).alias('x'))",
        "df = rows.select(pl.col('a').mean().alias('m'), pl.lit(series).alias('x'))",
    ],
)
def test_cardinality_analysis_fails_closed_for_a_selected_lit_of_a_non_literal(code: str) -> None:
    """A select of ``pl.lit`` holding a Series takes the Series' length, which can be
    longer than the frame, unless a row-local expression of a named column holds it to
    the frame's height; an aggregate of a column is one row and broadcasts. A literal
    scalar or list is one row."""
    result = analyze_polars_cardinality(code, {"rows": 3})

    assert not result.supported
    assert result.reason == "row_expansion_unbounded"


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.select(pl.lit([1, 2]).alias('pair'), pl.lit(-1).alias('flag'))",
        "df = rows.select(pl.col('a'), pl.lit(series).alias('x'))",
        "df = rows.select('a', pl.lit(series).alias('x'))",
        "df = rows.select((pl.col('a') * 2).alias('b'), pl.lit(series).alias('x'))",
        "df = rows.with_columns(pl.lit(BASE_RATE).alias('base'))",
    ],
)
def test_cardinality_analysis_keeps_a_lit_that_cannot_outgrow_the_frame(code: str) -> None:
    """A Series beside a column of the frame, or added as a column, must match the frame's
    height (or be one row), so it cannot outgrow it."""
    assert analyze_polars_cardinality(code, {"rows": 3}).output_upper_bound == 3


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.select(pl.lit(1).alias('value'))",
        "df = rows.select(pl.len().alias('row_count'))",
        "df = rows.with_columns(pl.lit(1).alias('value'))",
    ],
)
def test_cardinality_analysis_accounts_for_scalar_expression_on_empty_frame(code: str) -> None:
    result = analyze_polars_cardinality(code, {"rows": 0})

    assert result.supported
    assert result.output_upper_bound == 1
    assert result.peak_upper_bound == 1


@pytest.mark.parametrize(
    "code",
    [
        "df = left.join(right, on='id', validate=contract)",
        "df = left.join(right, on='id', validate='not-a-contract')",
    ],
)
def test_cardinality_analysis_fails_closed_for_dynamic_or_invalid_validate(code: str) -> None:
    result = analyze_polars_cardinality(code, {"left": 3, "right": 3})

    assert not result.supported
    assert result.unsupported_operation == "join"


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.with_columns(pl.col('value').map_elements(lambda x: x))",
        "df = rows.with_columns(pl.col('value').rolling_map(callback))",
    ],
)
def test_cardinality_analysis_rejects_callbacks_that_can_escape_row_bounds(code: str) -> None:
    result = analyze_polars_cardinality(code, {"rows": 3})

    assert not result.supported
    assert result.reason == "row_expansion_unbounded"


def test_cardinality_analysis_keeps_ordinary_expression_methods_row_bounded() -> None:
    result = analyze_polars_cardinality(
        "df = rows.with_columns(pl.col('value').cast(pl.String).alias('text'))",
        {"rows": 3},
    )

    assert result.supported
    assert result.output_upper_bound == 3


def test_cardinality_analysis_keeps_named_arguments_to_bounded_methods_bounded() -> None:
    result = analyze_polars_cardinality(
        "df = rows.with_columns(pl.col('value').cast(dtype).alias('text'))",
        {"rows": 3},
    )

    assert result.supported
    assert result.output_upper_bound == 3


def test_cardinality_analysis_leaves_bare_expression_calls_to_syntax_validation() -> None:
    result = analyze_polars_cardinality("df = rows.select(helper())", {"rows": 3})

    assert not result.supported
    assert result.reason == "dynamic_select"
    assert result.unsupported_operation == "select"


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("df = left.join(right, how='cross', on='id')", "unsupported_join_semantics"),
        ("df = left.join(right, on='id', unknown=True)", "unsupported_join_option=unknown"),
        ("df = left.join(right, on='id', **options)", "unsupported_join_option=**"),
    ],
)
def test_cardinality_analysis_rejects_closed_model_join_forms(code: str, reason: str) -> None:
    result = analyze_polars_cardinality(code, {"left": 2, "right": 3})

    assert not result.supported
    assert result.reason == reason


@pytest.mark.parametrize(
    "option",
    [
        "coalesce=True",
        "coalesce=False",
        "nulls_equal=True",
        "build_side='prefer_right'",
        "allow_parallel=False",
        "force_parallel=True",
    ],
)
@pytest.mark.parametrize(("how", "bound"), [("left", 2), ("full", 5), ("inner", 2)])
def test_a_join_option_that_cannot_change_the_rows_keeps_the_join_bound(
    option: str, how: str, bound: int
) -> None:
    """EXE-04: the row bound of a join with a unique right key ignores the options that
    cannot change how many rows it returns."""
    code = f"df = left.join(right, on='id', how='{how}', validate='m:1', {option})"
    result = analyze_polars_cardinality(code, {"left": 2, "right": 3})

    assert result.supported, result.reason
    assert result.output_upper_bound == bound


@pytest.mark.parametrize("option", ["coalesce=True", "nulls_equal=True"])
def test_column_lineage_keeps_reading_a_join_strictly(option: str) -> None:
    """``coalesce`` changes a join's key columns, so column lineage does not ignore it."""
    result = analyze_polars_lineage(
        f"df = left.join(right, on='id', how='left', {option})",
        {"left": frozenset({"id", "a"}), "right": frozenset({"id", "b"})},
    )

    assert not result.supported
    assert result.reason == f"unsupported_join_option={option.split('=')[0]}"


@pytest.mark.parametrize(
    ("code", "inputs"),
    [("", {"rows": 1}), ("df = rows", {}), ("df = rows", {"": 1}), ("df = rows", {"rows": True})],
)
def test_cardinality_analysis_rejects_invalid_proof_inputs(code: object, inputs: object) -> None:
    result = analyze_polars_cardinality(code, inputs)  # type: ignore[arg-type]

    assert not result.supported
    assert result.reason in {"empty_code", "invalid_inputs"}


def test_row_count_select_demands_one_carrier_column() -> None:
    """A row count needs no column values but every row: the demand keeps one
    carrier column (the first in sorted order) so a projected scan cannot
    collapse to a zero-column, zero-row frame."""
    result = analyze_polars_lineage(
        "df = rows.select(pl.len().alias('row_count'))",
        {"rows": frozenset({"a", "b"})},
    )

    assert result.supported
    assert result.exact_output_columns == frozenset({"row_count"})
    assert result.demands_by_input == {"rows": frozenset({"a"})}


def test_generated_column_only_demand_keeps_a_carrier_column() -> None:
    """Demanding only a generated row index still requires the input's rows."""
    result = analyze_polars_lineage(
        "df = rows.with_row_index('index_0')",
        {"rows": frozenset({"s", "t", "a"})},
        ("index_0",),
    )

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"a"})}


@pytest.mark.parametrize("code", ["df = rows", "df = df"])
def test_identity_program_propagates_a_seeded_demand(code: str) -> None:
    result = analyze_polars_lineage(code, {"rows": None}, {"a"})

    assert result.supported
    assert result.exact_output_columns is None
    assert result.demands_by_input == {"rows": frozenset({"a"})}


def test_unseeded_sort_then_select_retains_the_sort_key() -> None:
    result = analyze_polars_lineage("df = rows.sort('sort_key').select(['a'])", {"rows": None})

    assert result.supported
    assert result.exact_output_columns == frozenset({"a"})
    assert result.demands_by_input == {"rows": frozenset({"a", "sort_key"})}


def test_bare_string_with_columns_is_a_column_expression() -> None:
    result = analyze_polars_lineage(
        "df = rows.with_columns('a').select(['a'])",
        {"rows": frozenset({"a", "unused"})},
    )

    assert result.supported
    assert result.exact_output_columns == frozenset({"a"})
    assert result.demands_by_input == {"rows": frozenset({"a"})}


def test_named_bare_string_expression_demands_its_source_column() -> None:
    result = analyze_polars_lineage(
        "df = rows.with_columns(copy='a').select(['copy'])",
        {"rows": frozenset({"a", "unused"})},
    )

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"a"})}


def test_unregistered_expression_method_with_string_argument_fails_closed() -> None:
    result = analyze_polars_lineage(
        (
            "df = rows.with_columns("
            "pl.when(pl.col('a').is_null()).then('backup')"
            ".otherwise(pl.col('a')).alias('value'))"
        ),
        {"rows": frozenset({"a", "backup"})},
    )

    assert not result.supported
    assert result.reason == "dynamic_with_columns"


@pytest.mark.parametrize(
    "expression",
    [
        "custom(pl.col('a')).alias('value')",
        "(pl.col('a') > threshold()).alias('value')",
        "np.log(pl.col('a')).alias('value')",
    ],
)
def test_external_expression_calls_fail_closed(expression: str) -> None:
    result = analyze_polars_lineage(
        f"df = rows.with_columns({expression}).select(['value'])",
        {"rows": frozenset({"a", "unused"})},
    )

    assert not result.supported
    assert result.reason == "dynamic_with_columns"


def test_registered_string_date_format_is_scalar_configuration() -> None:
    code = (
        "df = rows.with_columns("
        "pl.col('date_of_birth').str.to_date('%Y-%m-%d').dt.year()"
        ".alias('birth_year')).select(['birth_year'])"
    )
    result = analyze_polars_lineage(
        code,
        {"rows": frozenset({"date_of_birth", "unused"})},
    )

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"date_of_birth"})}

    frame = pl.DataFrame({"date_of_birth": ["2000-01-02"], "unused": [1]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


def test_when_string_predicate_demands_its_column() -> None:
    code = "df = rows.select(pl.when('flag').then(pl.col('b')).otherwise(pl.col('c')).alias('x'))"
    result = analyze_polars_lineage(code, {"rows": frozenset({"flag", "b", "c", "unused"})})

    assert result.supported
    assert result.exact_output_columns == frozenset({"x"})
    assert result.demands_by_input == {"rows": frozenset({"flag", "b", "c"})}

    frame = pl.DataFrame({"flag": [True], "b": [1], "c": [2], "unused": [3]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


def test_when_constraint_keywords_demand_their_columns() -> None:
    code = "df = rows.select(pl.when(flag=1).then(pl.col('b')).otherwise(pl.col('c')).alias('x'))"
    result = analyze_polars_lineage(code, {"rows": frozenset({"flag", "b", "c", "unused"})})

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"flag", "b", "c"})}

    frame = pl.DataFrame({"flag": [1], "b": [1], "c": [2], "unused": [3]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


@pytest.mark.parametrize(
    "expression",
    [
        "pl.when(helper).then(pl.col('b')).otherwise(pl.col('c')).alias('x')",
        "pl.when([helper]).then(pl.col('b')).otherwise(pl.col('c')).alias('x')",
        "pl.when('').then(pl.col('b')).otherwise(pl.col('c')).alias('x')",
    ],
)
def test_when_with_unseeable_predicate_fails_closed(expression: str) -> None:
    code = f"helper = 1\ndf = rows.select({expression})"
    result = analyze_polars_lineage(code, {"rows": frozenset({"flag", "b", "c"})})

    assert not result.supported
    assert result.reason == "dynamic_select"


@pytest.mark.parametrize(
    "expression",
    [
        "pl.max_horizontal(helper).alias('m')",
        "pl.max_horizontal(['a', helper]).alias('m')",
        "pl.max_horizontal(**helpers).alias('m')",
        "pl.max_horizontal('a', unknown='z').alias('m')",
        "pl.when(**helpers).then(pl.col('a')).otherwise(None).alias('m')",
    ],
)
def test_horizontal_helper_with_unseeable_argument_fails_closed(expression: str) -> None:
    code = f"helper = 'a'\ndf = rows.select({expression})"
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "z"})})

    assert not result.supported
    assert result.reason == "dynamic_select"


def test_horizontal_helper_accepts_scalar_keyword_configuration() -> None:
    code = "df = rows.select(pl.sum_horizontal('a', 'b', ignore_nulls=True).alias('total'))"
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "b", "unused"})})

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"a", "b"})}

    frame = pl.DataFrame({"a": [1], "b": [2], "unused": [3]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


def test_filter_string_predicate_demands_its_column() -> None:
    code = "df = rows.filter('flag').select(['b'])"
    result = analyze_polars_lineage(code, {"rows": frozenset({"flag", "b", "unused"})})

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"flag", "b"})}

    frame = pl.DataFrame({"flag": [True, False], "b": [1, 2], "unused": [3, 4]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


def test_filter_with_unseeable_predicate_fails_closed() -> None:
    result = analyze_polars_lineage(
        "helper = 'flag'\ndf = rows.filter(helper)",
        {"rows": frozenset({"flag", "b"})},
    )

    assert not result.supported
    assert result.reason == "dynamic_filter"


def test_expression_keyword_outputs_demand_their_references() -> None:
    code = (
        "df = rows.with_columns(doubled=pl.col('a') * 2)"
        ".group_by('g').agg(total=pl.col('doubled').sum())"
    )
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "g", "unused"})})

    assert result.supported
    assert result.exact_output_columns == frozenset({"g", "total"})
    assert result.demands_by_input == {"rows": frozenset({"a", "g"})}

    frame = pl.DataFrame({"a": [1, 2], "g": ["x", "x"], "unused": [3, 4]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


def test_when_scalar_predicate_and_literal_horizontal_arguments_stay_supported() -> None:
    code = (
        "df = rows.select("
        "pl.when(True).then(pl.col('b')).otherwise(pl.col('c')).alias('x'), "
        "pl.max_horizontal('a', 1).alias('m'))"
    )
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "b", "c", "unused"})})

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"a", "b", "c"})}

    frame = pl.DataFrame({"a": [0], "b": [1], "c": [2], "unused": [3]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


def test_horizontal_expression_keyword_contributes_through_the_walk() -> None:
    # An expression keyword is a runtime TypeError either way; the analysis
    # stays sound because the nested reference is still demanded.
    result = analyze_polars_lineage(
        "df = rows.select(pl.max_horizontal('a', b=pl.col('z')))",
        {"rows": frozenset({"a", "z"})},
    )

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"a", "z"})}


def test_unknown_helper_with_clean_scalar_arguments_stays_supported() -> None:
    result = analyze_polars_lineage(
        "df = rows.select(pl.int_range(0, 5).alias('idx'))",
        {"rows": frozenset({"a"})},
    )

    assert result.supported
    assert result.exact_output_columns == frozenset({"idx"})
    # No column values are read, but the rows still carry through one column.
    assert result.demands_by_input == {"rows": frozenset({"a"})}


def test_filter_constraint_keywords_demand_their_columns() -> None:
    code = "df = rows.filter(flag=1).select(['b'])"
    result = analyze_polars_lineage(code, {"rows": frozenset({"flag", "b", "unused"})})

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"flag", "b"})}

    frame = pl.DataFrame({"flag": [1, 2], "b": [1, 2], "unused": [3, 4]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("df = rows.filter(flag=pl.all())", "dynamic_filter"),
        ("df = rows.with_columns(y=pl.all())", "dynamic_with_columns"),
        ("helper = 'a'\ndf = rows.group_by('g').agg(total=helper)", "dynamic_aggregate"),
        ("df = rows.group_by('g').agg(total=pl.all())", "dynamic_aggregate"),
        (
            "df = rows.select((pl.col('a') + f'{suffix}').alias('y'))",
            "dynamic_select",
        ),
    ],
)
def test_schema_dependent_keyword_values_fail_closed(code: str, reason: str) -> None:
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "flag", "g"})})

    assert not result.supported
    assert result.reason == reason


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        # ``or`` returns an operand outright, so a truthy helper string
        # bypasses the expression entirely and reads its own column.
        ("helper = 'a'\ndf = rows.select(copy=helper or pl.col('b'))", "dynamic_select"),
        (
            "prefix = 'fl'\nsuffix = 'ag'\ndf = rows.select("
            "pl.when(prefix + suffix).then(pl.col('b')).otherwise(pl.col('c')).alias('x'))",
            "dynamic_select",
        ),
        ("helper = 'a'\ndf = rows.select(pl.struct([helper]).alias('s'))", "dynamic_select"),
        ("df = rows.select('a'.upper())", "dynamic_select"),
        # Polars reads a bare string given to ``is_in`` as a column.
        ("df = rows.with_columns(x=pl.col('a').is_in('b'))", "dynamic_with_columns"),
        # A Series is read as values only in the typed form the step renderer writes.
        ("df = rows.with_columns(x=pl.col('a').is_in(pl.Series(['b'])))", "dynamic_with_columns"),
        ("df = rows.select(imported.str.upper().alias('y'))", "dynamic_select"),
        (
            "helper = 'b'\ndf = rows.select("
            "pl.when(pl.col('flag') if helper else helper).then(pl.col('b'))"
            ".otherwise(None).alias('x'))",
            "dynamic_select",
        ),
    ],
)
def test_python_value_expressions_cannot_smuggle_column_names(code: str, reason: str) -> None:
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "b", "c", "flag"})})

    assert not result.supported
    assert result.reason == reason


@pytest.mark.parametrize(
    ("code", "demand"),
    [
        ("df = rows.with_columns(x=pl.col('a') * weight)", {"x"}),
        ("df = rows.filter(pl.col('a') > weight)", {"a"}),
        ("df = rows.with_columns(x=-weight)", {"x"}),
        ("df = rows.with_columns(x=pl.col('a') * (weight if True else 1))", {"x"}),
        ("df = rows.with_columns(x=pl.col('a').replace_strict([1, 5, 9], weight))", {"x"}),
        ("scale = weight\ndf = rows.with_columns(x=pl.col('a') * scale)", {"x"}),
    ],
)
def test_a_name_the_analyser_cannot_resolve_fails_closed(code: str, demand: set[str]) -> None:
    """A preamble name can hold an expression that reads columns the walk cannot see."""
    frame = pl.DataFrame({"a": [1, 5, 9], "b": [2, 3, 4]})
    preamble = {"weight": pl.col("b")}
    _exec_user_code(code, ["rows"], (frame.lazy(),), extra_ns=preamble).collect()
    with pytest.raises(pl.exceptions.ColumnNotFoundError):
        _exec_user_code(code, ["rows"], (frame.select("a").lazy(),), extra_ns=preamble).collect()

    result = analyze_polars_lineage(code, {"rows": None}, demand)

    assert not result.supported
    assert result.reason == "unresolved_name"
    assert analyze_polars_cardinality(code, {"rows": 3}).supported


@pytest.mark.parametrize(
    ("code", "value_names"),
    [
        ("rate = 2\ndf = rows.with_columns(x=pl.col('a') * rate)", frozenset()),
        ("df = rows.with_columns(x=pl.col('a').map_batches(lambda s: s * 2))", frozenset()),
        (
            "df = rows.with_columns(x=pl.col('a').map_batches(lambda s, k=2, *, j: s * k))",
            frozenset(),
        ),
        ("df = rows.with_columns(x=pl.col('a') * obj['factor'])", frozenset({"obj"})),
        (
            "factor = obj['factor']\ndf = rows.with_columns(x=pl.col('a') * factor)",
            frozenset({"obj"}),
        ),
    ],
)
def test_names_the_analyser_can_resolve_stay_supported(
    code: str, value_names: frozenset[str]
) -> None:
    result = analyze_polars_lineage(code, {"rows": None}, {"x"}, value_names=value_names)

    assert result.supported, result
    assert result.demands_by_input == {"rows": frozenset({"a"})}


@pytest.mark.parametrize(
    "code",
    [
        # ``obj`` resolves only when the node declares it.
        "df = rows.with_columns(x=pl.col('a') * obj['factor'])",
        # A lambda default is evaluated where the lambda is written, not in its body.
        "df = rows.with_columns(x=pl.col('a').map_batches(lambda s, k=weight: s * k))",
    ],
)
def test_names_outside_the_resolved_scope_are_unresolved(code: str) -> None:
    result = analyze_polars_lineage(code, {"rows": None}, {"x"})

    assert not result.supported
    assert result.reason == "unresolved_name"


def test_a_variable_in_a_selector_predicate_keeps_the_row_count_proof() -> None:
    code = "bound = 2\ndf = rows.filter(pl.all().is_between(bound, 10))"

    assert analyze_polars_cardinality(code, {"rows": 3}).supported
    assert not analyze_polars_lineage(code, {"rows": frozenset({"a", "b"})}).supported


@pytest.mark.parametrize(
    ("code", "demand", "reason"),
    [
        (
            "label = 'b'\n"
            "df = rows.with_columns(x=pl.when(pl.col('a') > 1).then(label).otherwise(0))",
            {"x"},
            "dynamic_with_columns",
        ),
        ("df = rows.with_columns(x=pl.col('a').clip(obj['bound']))", {"x"}, "dynamic_with_columns"),
        (
            "df = rows.with_columns(x=pl.col('a').is_in(obj['levels']))",
            {"x"},
            "dynamic_with_columns",
        ),
        ("df = rows.filter(pl.col('a').is_between(obj['bound'], 10))", {"a"}, "dynamic_filter"),
        # A set literal is iterated into column expressions just like a list.
        ("df = rows.with_columns(x=pl.col('a').sort_by({'b'}))", {"x"}, "dynamic_with_columns"),
        # A mapping unpacked with ``**`` becomes ordinary keyword arguments.
        (
            "df = rows.with_columns(x=pl.col('a').sort_by(**{'by': 'b'}))",
            {"x"},
            "dynamic_with_columns",
        ),
        (
            "df = rows.with_columns(x=pl.col('a').clip(**{'lower_bound': 'b'}))",
            {"x"},
            "dynamic_with_columns",
        ),
    ],
)
def test_a_column_name_the_walk_cannot_see_fails_closed(
    code: str, demand: set[str], reason: str
) -> None:
    """Polars reads a string held in a variable or a set as a column, like a bare literal."""
    frame = pl.DataFrame({"a": [1, 5, 9], "b": [2, 2, 2]})
    obj = {"bound": "b", "levels": "b"}
    _exec_user_code(code, ["rows"], (frame.lazy(),), extra_ns={"obj": obj}).collect()
    with pytest.raises(pl.exceptions.ColumnNotFoundError):
        _exec_user_code(
            code, ["rows"], (frame.select("a").lazy(),), extra_ns={"obj": obj}
        ).collect()

    result = analyze_polars_lineage(code, {"rows": None}, demand)

    assert not result.supported
    assert result.reason == reason
    # Which column the variable names never changes the row count.
    assert analyze_polars_cardinality(code, {"rows": 3}).supported


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.with_columns(x=pl.col('a').cast(pl.Float64))",
        "df = rows.with_columns(x=pl.col('a').map_batches(lambda s: s * 2, return_dtype=pl.Int64))",
        "df = rows.with_columns(x=pl.col('a') * obj['factor'])",
        "df = rows.with_columns(x=pl.col('a').replace_strict({1: 10, 5: 50, 9: 90}))",
        "df = rows.with_columns(x=pl.col('a').replace_strict({1: 'b', 5: 'c'}, default='b'))",
        "df = rows.with_columns(x=pl.col('a').replace_strict(obj['mapping'], default=obj['name']))",
        "df = rows.with_columns(x=pl.col('a').cast(pl.String).replace(['1', '5'], ['b', 'c']))",
    ],
)
def test_arguments_that_are_never_column_names_stay_supported(code: str) -> None:
    frame = pl.DataFrame({"a": [1, 5, 9], "b": [2, 2, 2]})
    obj = {"factor": 3, "mapping": {1: "b", 5: "c"}, "name": "b"}
    result = analyze_polars_lineage(
        code, {"rows": frozenset(frame.columns)}, {"x"}, value_names=frozenset({"obj"})
    )

    assert result.supported, result
    assert result.demands_by_input == {"rows": frozenset({"a"})}
    full = _exec_user_code(code, ["rows"], (frame.lazy(),), extra_ns={"obj": obj}).collect()
    projected = _exec_user_code(
        code, ["rows"], (frame.select("a").lazy(),), extra_ns={"obj": obj}
    ).collect()
    assert_frame_equal(projected.select("x"), full.select("x"))


@pytest.mark.parametrize(
    ("code", "demand"),
    [
        ("name = 'b'\ndf = rows.with_columns(pl.lit(1).alias(name))", {"b"}),
        ("df = rows.with_columns(pl.lit(1).alias(obj['name']))", {"b"}),
        ("df = rows.with_columns(pl.col('a').name.to_uppercase())", {"A"}),
        ("prefix = 'p_'\ndf = rows.with_columns(pl.col('a').name.prefix(prefix))", {"p_a"}),
        (
            "df = rows.with_columns(pl.when(pl.col('k') > 0).then(pl.col('a')).name.suffix('_s'))",
            {"a_s"},
        ),
        ("df = rows.with_columns(pl.col('a').pipe(lambda e: e.alias('b')))", {"b"}),
        ("suffix = '_s'\ndf = rows.select(pl.col('a').name.suffix(suffix))", None),
        # Polars names this ``a``, but the analyser cannot prove ``bound`` is a literal
        # rather than an expression that would name the output itself.
        ("bound = 2\ndf = rows.select(bound < pl.col('a'))", {"a"}),
    ],
)
def test_an_output_name_the_syntax_cannot_read_fails_closed(
    code: str, demand: set[str] | None
) -> None:
    """A computed output name must not be mistaken for a pass-through input column."""
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "k"})}, demand)
    schema_less = analyze_polars_lineage(code, {"rows": None}, demand)

    assert not result.supported
    assert result.reason in {"dynamic_with_columns", "dynamic_select"}
    assert not schema_less.supported


def test_a_chained_comparison_is_not_mistaken_for_a_literal_output() -> None:
    """The scalar prefix is ``True``, so Polars returns ``1 < pl.col('a')``, named ``a``."""
    code = "df = rows.with_columns(0 < 1 < pl.col('a'))"
    frame = pl.DataFrame({"a": [1, 2, 3], "literal": [10, 20, 30]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    assert full.to_dict(as_series=False) == {"a": [False, True, True], "literal": [10, 20, 30]}

    for schema in (frozenset(frame.columns), None):
        result = analyze_polars_lineage(code, {"rows": schema}, {"literal"})
        assert not result.supported
        assert result.reason == "dynamic_with_columns"


@pytest.mark.parametrize(
    ("code", "output", "demand"),
    [
        ("df = rows.with_columns((pl.col('a') * 2).name.suffix('_s'))", "a_s", {"a"}),
        (
            "df = rows.with_columns((pl.col('a') + pl.col('b')).name.suffix('_s'))",
            "a_s",
            {"a", "b"},
        ),
        ("df = rows.with_columns((pl.lit(1) + pl.col('a')).name.suffix('_s'))", "literal_s", {"a"}),
        ("df = rows.with_columns(pl.col('a').alias('x').name.suffix('_s'))", "x_s", {"a"}),
        # A literal on the left of a comparison defers to the expression's reflected
        # comparison, which keeps the expression's name; reflected arithmetic does not.
        (
            "df = rows.with_columns((0 < pl.col('a')).name.suffix('_positive'))",
            "a_positive",
            {"a"},
        ),
        ("df = rows.select(-1 < pl.col('a'))", "a", {"a"}),
        ("df = rows.select(2 * pl.col('a'))", "literal", {"a"}),
        # pl.coalesce reads bare strings as columns and is named after its first part.
        ("df = rows.select(pl.coalesce('b', 'a'))", "b", {"a", "b"}),
        ("df = rows.select(pl.coalesce(pl.lit(0), pl.col('a')))", "literal", {"a"}),
        (
            "df = rows.with_columns(pl.coalesce(pl.col('a'), 'b', pl.lit(0)).alias('t'))",
            "t",
            {"a", "b"},
        ),
    ],
)
def test_output_names_match_the_columns_polars_emits(
    code: str, output: str, demand: set[str]
) -> None:
    frame = pl.DataFrame({"a": [1, 5], "b": [2, 2], "k": [0, 0]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    assert output in full.columns

    result = analyze_polars_lineage(code, {"rows": frozenset(frame.columns)}, {output})

    assert result.supported, result
    assert result.demands_by_input == {"rows": frozenset(demand)}
    projected = _exec_user_code(code, ["rows"], (frame.select(sorted(demand)).lazy(),)).collect()
    assert_frame_equal(projected.select(output), full.select(output))


def test_when_and_horizontal_expression_sequences_stay_supported() -> None:
    code = (
        "df = rows.select("
        "pl.when([pl.col('flag')]).then(pl.col('b')).otherwise(pl.col('c')).alias('x'), "
        "pl.when(['gate']).then(pl.col('b')).otherwise(pl.col('c')).alias('y'), "
        "pl.sum_horizontal([pl.col('a'), pl.lit(1)]).alias('m'))"
    )
    result = analyze_polars_lineage(
        code,
        {"rows": frozenset({"a", "b", "c", "flag", "gate", "unused"})},
    )

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"a", "b", "c", "flag", "gate"})}

    frame = pl.DataFrame(
        {"a": [1], "b": [2], "c": [3], "flag": [True], "gate": [False], "unused": [4]}
    )
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


def test_operator_string_literals_beside_expressions_stay_supported() -> None:
    # The chained spelling keeps a nested operator as the expression anchor.
    code = (
        "df = rows.select((pl.col('a') + '_sfx').alias('tagged'), tail=pl.col('a') + '_x' + '_y')"
    )
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "unused"})})

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"a"})}

    frame = pl.DataFrame({"a": ["x"], "unused": [1]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


def test_unary_wrapped_expression_operand_still_guarantees_an_expression() -> None:
    code = "df = rows.with_columns(shifted=-pl.col('a') + 1).select(['shifted'])"
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "unused"})})

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"a"})}

    frame = pl.DataFrame({"a": [3], "unused": [1]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


def test_identity_rename_pairs_stay_demanded() -> None:
    code = "df = rows.rename({'a': 'a'}).select(['c'])"
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "c", "unused"})})

    assert result.supported
    # A strict rename requires its identity source at runtime even though the
    # schema transfer treats the pair as a no-op.
    assert result.demands_by_input == {"rows": frozenset({"a", "c"})}

    frame = pl.DataFrame({"a": [1], "c": [2], "unused": [3]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)

    unknown_schema = analyze_polars_lineage(code, {"rows": None}, ["c"])
    assert unknown_schema.supported
    assert unknown_schema.demands_by_input == {"rows": frozenset({"a", "c"})}


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("df = rows.select(('a' + 'b'))", "dynamic_select"),
        ("helper = 'a'\ndf = rows.with_columns(copy=helper)", "dynamic_with_columns"),
        ("df = rows.select(pl.col(f'{1}'))", "dynamic_select"),
        ("df = rows.select(pl.struct(total='a').alias('s'))", "dynamic_select"),
    ],
)
def test_value_level_string_construction_fails_closed(code: str, reason: str) -> None:
    # A Python-level string can reach Polars as a column name the structural
    # walk never saw; each spelling must reject rather than under-demand.
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "b", "ab"})})

    assert not result.supported
    assert result.reason == reason


def test_composed_transforms_and_two_joins_route_each_parent_minimally() -> None:
    code = """\
df = left.with_columns((pl.col('amount') * pl.col('rate')).alias('priced'))
df = df.join(middle, on='id')
df = df.join(right, left_on='right_id', right_on='id')
df = df.select(['name', 'priced', 'middle_value', 'right_value'])
"""
    result = analyze_polars_lineage(
        code,
        {
            "left": frozenset({"id", "name", "amount", "rate", "right_id", "ignored"}),
            "middle": frozenset({"id", "middle_value", "ignored_middle"}),
            "right": frozenset({"id", "right_value", "ignored_right"}),
        },
    )

    assert result.supported
    assert result.exact_output_columns == frozenset(
        {"name", "priced", "middle_value", "right_value"}
    )
    assert result.demands_by_input == {
        "left": frozenset({"id", "name", "amount", "rate", "right_id"}),
        "middle": frozenset({"id", "middle_value"}),
        "right": frozenset({"id", "right_value"}),
    }


def test_group_by_aggregate_sort_select_composes() -> None:
    code = """\
df = rows.group_by('group').agg(
    pl.col('amount').sum().alias('total'),
    pl.col('weight').mean().alias('mean_weight'),
).sort('total').select(['group', 'total'])
"""
    result = analyze_polars_lineage(
        code,
        {"rows": frozenset({"group", "amount", "weight", "ignored"})},
    )

    assert result.supported
    assert result.exact_output_columns == frozenset({"group", "total"})
    assert result.demands_by_input == {"rows": frozenset({"group", "amount", "weight"})}


def test_unique_subset_and_explode_contribute_cardinality_columns() -> None:
    result = analyze_polars_lineage(
        "df = rows.unique(subset=['entity_id']).explode('items').select(['value'])",
        {"rows": frozenset({"entity_id", "items", "value", "unused"})},
    )

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"entity_id", "items", "value"})}


def test_unique_without_subset_requires_the_complete_exact_input_schema() -> None:
    result = analyze_polars_lineage(
        "df = rows.unique().select(['value'])",
        {"rows": frozenset({"entity_id", "value", "unused"})},
    )

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"entity_id", "value", "unused"})}


def test_unknown_schema_rename_fails_closed_and_a_regex_selector_resolves() -> None:
    rename = analyze_polars_lineage(
        "df = rows.rename({'raw': 'value'}).select(['value'])",
        {"rows": None},
    )
    selector = analyze_polars_lineage(
        "df = rows.select(pl.col('^value.*$'))",
        {"rows": frozenset({"value_a", "value_b", "other"})},
    )
    unknown = analyze_polars_lineage("df = rows.select(pl.col('^value.*$'))", {"rows": None})

    assert not rename.supported
    assert rename.reason == "rename_schema_ambiguous"
    assert selector.supported
    assert selector.exact_output_columns == {"value_a", "value_b"}
    assert selector.demands_by_input["rows"] == {"value_a", "value_b"}
    assert not unknown.supported
    assert unknown.reason == "selector_schema_unknown"


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.sort(sort_key).select(['a'])",
        "if enabled:\n    df = rows.select(['a'])",
    ],
)
def test_dynamic_operations_and_control_flow_fail_closed(code: str) -> None:
    result = analyze_polars_lineage(code, {"rows": None})

    assert not result.supported
    assert result.demands_by_input == {}
    assert result.unsupported_operation is not None


@pytest.mark.parametrize(
    ("code", "frames"),
    [
        (
            "df = rows.sort('sort_key').select(['a'])",
            {"rows": pl.DataFrame({"a": [2, 1], "sort_key": [1, 2], "unused": [0, 0]})},
        ),
        (
            (
                "df = rows.with_columns((pl.col('a') + pl.col('b')).alias('sum'))"
                ".filter(pl.col('sum') > 2).select(['sum'])"
            ),
            {"rows": pl.DataFrame({"a": [1, 2], "b": [2, 1], "unused": [0, 0]})},
        ),
        (
            "df = rows.with_columns(copy='a').select(['copy'])",
            {"rows": pl.DataFrame({"a": [1, 2], "unused": [0, 0]})},
        ),
        (
            (
                "df = rows.group_by('group').agg(pl.col('amount').sum().alias('total'))"
                ".sort('group').select(['group', 'total'])"
            ),
            {
                "rows": pl.DataFrame(
                    {"group": ["a", "a", "b"], "amount": [1, 2, 3], "unused": [0, 0, 0]}
                )
            },
        ),
        (
            (
                "df = left.join(middle, on='id', maintain_order='left_right')"
                ".join(right, on='id', maintain_order='left_right')"
                ".select(['left_value', 'middle_value', 'right_value'])"
            ),
            {
                "left": pl.DataFrame({"id": [1, 2], "left_value": [10, 20], "unused_left": [0, 0]}),
                "middle": pl.DataFrame(
                    {"id": [1, 2], "middle_value": [30, 40], "unused_middle": [0, 0]}
                ),
                "right": pl.DataFrame(
                    {"id": [1, 2], "right_value": [50, 60], "unused_right": [0, 0]}
                ),
            },
        ),
        (
            (
                "df = rows.unique(subset=['entity_id'], maintain_order=True)"
                ".explode('items').sort('entity_id')"
                ".select(['entity_id', 'items', 'value'])"
            ),
            {
                "rows": pl.DataFrame(
                    {
                        "entity_id": [2, 1],
                        "items": [[20, 21], [10]],
                        "value": [200, 100],
                        "unused": [0, 0],
                    }
                )
            },
        ),
    ],
)
def test_projected_inputs_execute_identically_to_full_inputs(
    code: str, frames: dict[str, pl.DataFrame]
) -> None:
    result = analyze_polars_lineage(
        code, {name: frozenset(frame.columns) for name, frame in frames.items()}
    )
    assert result.supported

    names = list(frames)
    full = _exec_user_code(code, names, tuple(frame.lazy() for frame in frames.values())).collect()
    projected = _exec_user_code(
        code,
        names,
        tuple(frames[name].select(sorted(result.demands_by_input[name])).lazy() for name in names),
    ).collect()

    assert_frame_equal(projected, full)


@pytest.mark.parametrize(
    ("code", "inputs", "demand", "output", "demands"),
    [
        (
            "df = rows.select(pl.col('a').len())",
            {"rows": frozenset({"a"})},
            None,
            {"a"},
            {"rows": {"a"}},
        ),
        # A bare row count reads no values but keeps one carrier column for the rows.
        ("df = rows.select(pl.len())", {"rows": frozenset({"a"})}, None, {"len"}, {"rows": {"a"}}),
        ("df = rows.select(pl.lit(1))", {"rows": None}, None, {"literal"}, {"rows": set()}),
        ("df = rows.select(True)", {"rows": None}, None, {"literal"}, {"rows": set()}),
        (
            "df = rows.select(pl.col('a').str.to_uppercase())",
            {"rows": frozenset({"a"})},
            None,
            {"a"},
            {"rows": {"a"}},
        ),
        (
            "df = rows.select(pl.col('a') & pl.col('b'))",
            {"rows": frozenset({"a", "b"})},
            None,
            {"a"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.select(pl.col('a') | pl.col('b'))",
            {"rows": frozenset({"a", "b"})},
            None,
            {"a"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.select(pl.sum_horizontal(pl.col('a') + pl.col('b')))",
            {"rows": frozenset({"a", "b"})},
            None,
            {"a"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.select(pl.col('a') and pl.col('b'))",
            {"rows": frozenset({"a", "b"})},
            None,
            {"a"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.select(-pl.col('a'))",
            {"rows": frozenset({"a"})},
            None,
            {"a"},
            {"rows": {"a"}},
        ),
        (
            "df = rows.select((pl.col('a') + 1) > 2)",
            {"rows": frozenset({"a"})},
            None,
            {"a"},
            {"rows": {"a"}},
        ),
        (
            "df = rows.select(pl.col('a').str.to_date('%Y').name.suffix('_date'))",
            {"rows": frozenset({"a"})},
            None,
            {"a_date"},
            {"rows": {"a"}},
        ),
        (
            "df = rows.select(pl.sum_horizontal('a', 'b'))",
            {"rows": frozenset({"a", "b"})},
            None,
            {"a"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.select(pl.all_horizontal(pl.col('a'), pl.col('b')).alias('both'))",
            {"rows": frozenset({"a", "b"})},
            None,
            {"both"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.select(['a', ('b',)])",
            {"rows": frozenset({"a", "b"})},
            None,
            {"a", "b"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.with_columns(pl.lit(1).alias('one')).select('one')",
            {"rows": None},
            None,
            {"one"},
            {"rows": set()},
        ),
        (
            "df = rows.rename({'a': 'b'}, strict=True).select('b')",
            {"rows": frozenset({"a", "x"})},
            None,
            {"b"},
            {"rows": {"a"}},
        ),
        (
            (
                "df = rows.filter(pl.col('a') > 0).fill_null(0).head(1).tail(1)"
                ".limit(1).slice(0, 1).select('b')"
            ),
            {"rows": frozenset({"a", "b"})},
            None,
            {"b"},
            {"rows": {"a", "b"}},
        ),
        (
            (
                "df = rows.sort(by=['a'], descending=True, nulls_last=False, "
                "maintain_order=True, multithreaded=True).select('b')"
            ),
            {"rows": frozenset({"a", "b"})},
            None,
            {"b"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.unique(['a'], keep='first', maintain_order=True).select('b')",
            {"rows": frozenset({"a", "b"})},
            None,
            {"b"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.explode(columns=['items']).select('a')",
            {"rows": frozenset({"a", "items"})},
            None,
            {"a"},
            {"rows": {"a", "items"}},
        ),
        (
            (
                "df = rows.group_by(by=['g'], maintain_order=True).agg("
                "[pl.col('a').sum().alias('total')], copied='b')"
            ),
            {"rows": frozenset({"g", "a", "b"})},
            None,
            {"g", "total", "copied"},
            {"rows": {"g", "a", "b"}},
        ),
        (
            "df = left.join(right, on=pl.col('id'), how='left', suffix='_r').select(['a', 'b'])",
            {"left": frozenset({"id", "a"}), "right": frozenset({"id", "b"})},
            None,
            {"a", "b"},
            {"left": {"id", "a"}, "right": {"id", "b"}},
        ),
        (
            (
                "df = left.join(right, left_on=['lid', 'x'], right_on=['rid', 'y'], "
                "how='inner').select(['a', 'b'])"
            ),
            {"left": frozenset({"lid", "x", "a"}), "right": frozenset({"rid", "y", "b"})},
            None,
            {"a", "b"},
            {"left": {"lid", "x", "a"}, "right": {"rid", "y", "b"}},
        ),
        (
            "df = left.join(right, on='id', how='semi').select('a')",
            {"left": frozenset({"id", "a"}), "right": frozenset({"id", "b"})},
            None,
            {"a"},
            {"left": {"id", "a"}, "right": {"id"}},
        ),
        (
            "df = left.join(right, on='id', how='anti').select('a')",
            {"left": frozenset({"id", "a"}), "right": frozenset({"id", "b"})},
            None,
            {"a"},
            {"left": {"id", "a"}, "right": {"id"}},
        ),
        (
            "import polars as pl\n'comment'\nvalue = 1\ndf = rows.select('a')",
            {"rows": frozenset({"a"})},
            None,
            {"a"},
            {"rows": {"a"}},
        ),
        (
            "df = rows\ndf = df.select('a')",
            {"rows": frozenset({"a"})},
            None,
            {"a"},
            {"rows": {"a"}},
        ),
        ("df = rows\ndf = df", {"rows": None}, ["a"], None, {"rows": {"a"}}),
        ("df = df.select('a')", {"rows": frozenset({"a"})}, None, {"a"}, {"rows": {"a"}}),
    ],
)
def test_closed_operations_have_exact_structured_lineage(
    code, inputs, demand, output, demands
) -> None:
    result = analyze_polars_lineage(code, inputs, demand)
    assert result.supported, result
    assert result.reason == "lineage_proven"
    assert result.unsupported_operation is None
    assert result.exact_output_columns == (None if output is None else frozenset(output))
    assert result.demands_by_input == {
        name: frozenset(columns) for name, columns in demands.items()
    }


@pytest.mark.parametrize(
    ("code", "inputs", "demand", "reason", "operation"),
    [
        ("df = rows.select()", {"rows": None}, None, "dynamic_select", "select"),
        ("df = rows.select('a', 'a')", {"rows": None}, None, "dynamic_select", "select"),
        ("df = rows.select(**values)", {"rows": None}, None, "dynamic_select", "select"),
        ("df = rows.select(pl.sum_horizontal())", {"rows": None}, None, "dynamic_select", "select"),
        ("df = rows.select(pl.concat_str('a'))", {"rows": None}, None, "dynamic_select", "select"),
        (
            "df = rows.select(pl.col('*'))",
            {"rows": None},
            None,
            "selector_schema_unknown",
            "select",
        ),
        ("df = rows.select(pl.all())", {"rows": None}, None, "selector_schema_unknown", "select"),
        ("df = rows.select(pl.concat_str())", {"rows": None}, None, "dynamic_select", "select"),
        (
            # A bare string given to ``is_in`` is a column to Polars; a list of constants is
            # values (``test_is_in_a_collection_of_constants_reads_only_its_receiver``).
            "df = rows.select(pl.col('a').is_in('x'))",
            {"rows": None},
            None,
            "dynamic_select",
            "select",
        ),
        ("df = rows.select(value=custom())", {"rows": None}, None, "dynamic_select", "select"),
        ("df = rows.sort(['a', columns])", {"rows": None}, None, "dynamic_sort", "sort"),
        (
            "df = rows.with_columns(['a'])",
            {"rows": None},
            None,
            "dynamic_with_columns",
            "with_columns",
        ),
        (
            "df = rows.with_columns(**values)",
            {"rows": None},
            None,
            "dynamic_with_columns",
            "with_columns",
        ),
        (
            "df = rows.select(pl.when(pl.col('a')).then(pl.col('b')).otherwise(pl.col('c')))",
            {"rows": frozenset({"a", "b", "c"})},
            None,
            "dynamic_select",
            "select",
        ),
        (
            "df = rows.rename({'a': 'b'}, strict=False)",
            {"rows": frozenset({"a"})},
            None,
            "dynamic_rename",
            "rename",
        ),
        (
            "df = rows.rename({'a': 'b'}, unknown=True)",
            {"rows": frozenset({"a"})},
            None,
            "dynamic_rename",
            "rename",
        ),
        (
            "df = rows.rename({'a': 'b'}, {'c': 'd'})",
            {"rows": None},
            None,
            "dynamic_rename",
            "rename",
        ),
        (
            "df = rows.rename({'a': 'b', 'c': 'b'})",
            {"rows": None},
            ["b"],
            "rename_schema_ambiguous",
            "rename",
        ),
        (
            "df = rows.rename({'a': 'b', 'a': 'c'})",
            {"rows": None},
            ["b"],
            "dynamic_rename",
            "rename",
        ),
        ("df = rows.rename({**mapping})", {"rows": None}, ["a"], "dynamic_rename", "rename"),
        ("df = rows.rename(['a'])", {"rows": None}, ["a"], "dynamic_rename", "rename"),
        (
            "df = rows.rename({'a': 'b'}, strict=1)",
            {"rows": None},
            ["b"],
            "dynamic_rename",
            "rename",
        ),
        (
            "df = rows.filter(pl.col('a'), **opts)",
            {"rows": frozenset({"a"})},
            None,
            "dynamic_filter",
            "filter",
        ),
        ("df = rows.fill_null(custom())", {"rows": None}, None, "dynamic_fill_null", "fill_null"),
        ("df = rows.sort()", {"rows": None}, None, "dynamic_sort", "sort"),
        ("df = rows.sort('a', unstable=True)", {"rows": None}, None, "dynamic_sort", "sort"),
        ("df = rows.unique('a', 'b')", {"rows": None}, None, "dynamic_unique", "unique"),
        ("df = rows.unique('a', subset='b')", {"rows": None}, None, "dynamic_unique", "unique"),
        ("df = rows.unique(foo=True)", {"rows": None}, None, "dynamic_unique", "unique"),
        ("df = rows.unique(subset=columns)", {"rows": None}, None, "dynamic_unique", "unique"),
        ("df = rows.explode()", {"rows": None}, None, "dynamic_explode", "explode"),
        ("df = rows.explode(a='b')", {"rows": None}, None, "dynamic_explode", "explode"),
        ("df = rows.explode(columns=columns)", {"rows": None}, None, "dynamic_explode", "explode"),
        ("df = rows.explode(columns)", {"rows": None}, None, "dynamic_explode", "explode"),
        (
            "df = rows.group_by().agg(pl.col('a').sum().alias('x'))",
            {"rows": None},
            None,
            "dynamic_group_by",
            "group_by",
        ),
        (
            "df = rows.group_by('g', bad=True).agg(pl.col('a').sum().alias('x'))",
            {"rows": None},
            None,
            "dynamic_group_by",
            "group_by",
        ),
        (
            "df = rows.group_by(g).agg(pl.col('a').sum().alias('x'))",
            {"rows": None},
            None,
            "dynamic_group_by",
            "group_by",
        ),
        (
            "df = rows.group_by('g').agg(pl.col('a').sum())",
            {"rows": None},
            None,
            "dynamic_aggregate",
            "agg",
        ),
        ("df = rows.group_by('g').agg(custom())", {"rows": None}, None, "dynamic_aggregate", "agg"),
        (
            "df = rows.group_by('g').agg(value=custom())",
            {"rows": None},
            None,
            "dynamic_aggregate",
            "agg",
        ),
        ("df = rows.group_by('g').agg(**values)", {"rows": None}, None, "dynamic_aggregate", "agg"),
        (
            "df = rows.group_by('g').agg(pl.col('a').sum().alias('g'))",
            {"rows": None},
            None,
            "ambiguous_aggregate_output",
            "agg",
        ),
        ("df = rows.group_by('g')", {"rows": None}, None, "incomplete_group_by", "group_by"),
        (
            "df = rows.group_by('g').select('g')",
            {"rows": None},
            None,
            "incomplete_group_by",
            "group_by",
        ),
        ("df = rows.agg(pl.col('a'))", {"rows": None}, None, "orphan_aggregate", "agg"),
        ("df = left.join(other, on='id')", {"left": None}, None, "unknown_join_input", "join"),
        (
            "df = left.join(right, 'id')",
            {"left": None, "right": None},
            None,
            "dynamic_join_input",
            "join",
        ),
        (
            "df = left.join(right, on='id', left_on='id', right_on='id')",
            {"left": None, "right": None},
            None,
            "ambiguous_join_keys",
            "join",
        ),
        ("df = left.join(right)", {"left": None, "right": None}, None, "dynamic_join_keys", "join"),
        (
            "df = left.join(right, how='outer', on='id')",
            {"left": None, "right": None},
            None,
            "unsupported_join_semantics",
            "join",
        ),
        (
            "df = left.join(right, on='id', validate='1:1')",
            {"left": None, "right": None},
            None,
            "join_schema_unknown",
            "join",
        ),
        (
            "df = left.join(right, on=['a', 'b'], left_on='a')",
            {"left": None, "right": None},
            None,
            "ambiguous_join_keys",
            "join",
        ),
        (
            "df = left.join(right, left_on=['a'], right_on=['x', 'y'])",
            {"left": None, "right": None},
            None,
            "dynamic_join_keys",
            "join",
        ),
        (
            "df = left.join(right, left_on=['a', 'a'], right_on='x')",
            {"left": None, "right": None},
            None,
            "dynamic_join_keys",
            "join",
        ),
        (
            "df = left.join(right, on=key)",
            {"left": None, "right": None},
            None,
            "dynamic_join_keys",
            "join",
        ),
        (
            "df = left.join(right, on='id')",
            {"left": None, "right": None},
            None,
            "join_schema_unknown",
            "join",
        ),
        (
            "df = left.join(right, on='id')",
            {"left": frozenset({"id", "v", "v_right"}), "right": frozenset({"id", "v"})},
            None,
            "join_schema_ambiguous",
            "join",
        ),
        (
            # A later join key already present with its suffixed name on the left
            # cannot be routed by the shared join router.
            "df = policies.join(rates, on='id').join(factors, on='x')",
            {
                "policies": frozenset({"id", "x"}),
                "rates": frozenset({"id", "x", "premium"}),
                "factors": frozenset({"x", "f"}),
            },
            None,
            "join_schema_ambiguous",
            "join",
        ),
        (
            "df = rows.select('missing')",
            {"rows": frozenset({"a"})},
            None,
            "operation_input_missing",
            "select",
        ),
        (
            "df = rows.rename({'missing': 'b'})",
            {"rows": frozenset({"a"})},
            None,
            "invalid_rename",
            "rename",
        ),
        (
            "df = rows.rename({'a': 'b'})",
            {"rows": frozenset({"a", "b"})},
            None,
            "invalid_rename",
            "rename",
        ),
        ("df = rows", {"rows": None}, None, "output_schema_unknown", None),
        ("pass", {"rows": None}, None, "no_frame_root", None),
        (
            "df = rows.rename({'a': 'b'})",
            {"rows": None},
            ["b"],
            "rename_schema_ambiguous",
            "rename",
        ),
        (
            "df = rows.join(right, on='id')",
            {"rows": frozenset({"a"}), "right": frozenset({"id"})},
            None,
            "join_schema_ambiguous",
            "join",
        ),
        ("df = rows.unique()", {"rows": None}, ["a"], "unique_schema_unknown", "unique"),
        (
            "df = rows.select('a')",
            {"rows": frozenset({"a"})},
            ["missing"],
            "demand_outside_output_schema",
            None,
        ),
        ("df = rows.select('a')", {"rows": frozenset({"a"})}, [""], "invalid_output_demand", None),
        ("if True:\n    df = rows", {"rows": None}, None, "non_linear_control_flow", "If"),
        ("(df,) = (rows,)", {"rows": None}, None, "non_linear_assignment", None),
        ("x = rows", {"rows": None}, None, "frame_dependent_helper", None),
        ("x = custom()\ndf = rows", {"rows": None}, None, "dynamic_helper", None),
        ("df = unknown.select('a')", {"rows": None}, None, "unknown_frame_root", None),
        (
            "df = left.select('a')\ndf = right.select('b')",
            {"left": None, "right": None},
            None,
            "frame_root_reset",
            None,
        ),
        ("df = rows.select('a')\ndf = df", {"rows": None}, None, "unknown_frame_root", None),
        ("df = 1", {"rows": None}, None, "unknown_frame_root", None),
        ("df = df.select('a')", {"left": None, "right": None}, None, "ambiguous_frame_root", None),
        ("df = df", {"left": None, "right": None}, None, "unknown_frame_root", None),
        ("df = rows.unsupported()", {"rows": None}, None, "unsupported_operation", "unsupported"),
        ("df = rows.select('a'", {"rows": None}, None, "syntax_error", None),
    ],
)
def test_rejected_syntax_has_a_precise_fail_closed_reason(
    code, inputs, demand, reason, operation
) -> None:
    result = analyze_polars_lineage(code, inputs, demand)
    assert not result.supported
    assert result.reason == reason
    assert result.unsupported_operation == operation
    assert result.exact_output_columns is None
    assert result.demands_by_input == {}


@pytest.mark.parametrize(
    ("code", "inputs", "reason"),
    [
        ("", {"rows": None}, "empty_code"),
        ("df = rows", {}, "invalid_inputs"),
        ("df = rows", {"": None}, "invalid_inputs"),
    ],
)
def test_invalid_public_inputs_fail_closed(code, inputs, reason) -> None:
    result = analyze_polars_lineage(code, inputs)
    assert not result.supported
    assert result.reason == reason


def test_unknown_schema_rename_permutation_translates_an_explicit_demand() -> None:
    result = analyze_polars_lineage("df = rows.rename({'a': 'b', 'b': 'a'})", {"rows": None}, ["a"])

    assert result.supported
    assert result.exact_output_columns is None
    # The demanded output "a" translates to its source "b", and the strict
    # rename additionally requires every mapping source at runtime.
    assert result.demands_by_input == {"rows": frozenset({"a", "b"})}


def test_unknown_schema_rename_permutation_demands_every_mapping_source() -> None:
    result = analyze_polars_lineage("df = rows.rename({'a': 'b', 'b': 'a'})", {"rows": None}, ["c"])

    assert result.supported
    # A demand outside the permutation passes through, but projecting away the
    # rename sources would make the strict runtime rename fail on missing
    # columns, so they stay demanded exactly as in the known-schema branch.
    assert result.demands_by_input == {"rows": frozenset({"a", "b", "c"})}


@pytest.mark.parametrize(
    ("code", "inputs", "demand", "output", "demands"),
    [
        # ``drop``
        (
            "df = rows.drop('b')",
            {"rows": frozenset({"a", "b", "c"})},
            None,
            {"a", "c"},
            {"rows": {"a", "b", "c"}},
        ),
        (
            "df = rows.drop(['b'], pl.col('c')).select('a')",
            {"rows": frozenset({"a", "b", "c"})},
            None,
            {"a"},
            {"rows": {"a", "b", "c"}},
        ),
        (
            "df = rows.drop('b', strict=False).select('a')",
            {"rows": frozenset({"a", "b", "c"})},
            None,
            {"a"},
            {"rows": {"a"}},
        ),
        # An unknown schema keeps the output unknown but the demand exact.
        ("df = rows.drop('b')", {"rows": None}, ["a"], None, {"rows": {"a", "b"}}),
        # ``drop_nulls``
        (
            "df = rows.drop_nulls(['a']).select('b')",
            {"rows": frozenset({"a", "b", "unused"})},
            None,
            {"b"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.drop_nulls(subset='a').select('b')",
            {"rows": frozenset({"a", "b", "unused"})},
            None,
            {"b"},
            {"rows": {"a", "b"}},
        ),
        (
            "df = rows.drop_nulls().select('b')",
            {"rows": frozenset({"a", "b", "unused"})},
            None,
            {"b"},
            {"rows": {"a", "b", "unused"}},
        ),
        (
            "df = rows.drop_nulls(subset=None).select('b')",
            {"rows": frozenset({"a", "b"})},
            None,
            {"b"},
            {"rows": {"a", "b"}},
        ),
        # ``with_row_index``
        (
            "df = rows.with_row_index()",
            {"rows": frozenset({"a"})},
            None,
            {"index", "a"},
            {"rows": {"a"}},
        ),
        (
            "df = rows.with_row_index('n', 5).select('n')",
            {"rows": frozenset({"a", "b"})},
            None,
            {"n"},
            # The index is generated, but its rows come from the input: one carrier.
            {"rows": {"a"}},
        ),
        (
            "df = rows.with_row_index(name='n', offset=0).select(['n', 'a'])",
            {"rows": frozenset({"a", "b"})},
            None,
            {"n", "a"},
            {"rows": {"a"}},
        ),
        # ``unpivot``
        (
            "df = rows.unpivot(['a', 'b'], index='g')",
            {"rows": frozenset({"g", "a", "b", "unused"})},
            None,
            {"g", "variable", "value"},
            {"rows": {"g", "a", "b"}},
        ),
        (
            "df = rows.unpivot(on=['a', 'b'], index=['g']).select('value')",
            {"rows": frozenset({"g", "a", "b", "unused"})},
            None,
            {"value"},
            {"rows": {"g", "a", "b"}},
        ),
        # Literal ``on``/``index`` prove the output without an upstream schema.
        (
            "df = rows.unpivot(on=['a', 'b'], index=['g'])",
            {"rows": None},
            None,
            {"g", "variable", "value"},
            {"rows": {"g", "a", "b"}},
        ),
        (
            "df = rows.unpivot(index=['g'], variable_name='k', value_name='v')",
            {"rows": frozenset({"g", "a", "b"})},
            None,
            {"g", "k", "v"},
            {"rows": {"g", "a", "b"}},
        ),
        (
            "df = rows.unpivot(on=['a'], index=None, variable_name=None, value_name=None)",
            {"rows": frozenset({"a", "b"})},
            None,
            {"variable", "value"},
            {"rows": {"a"}},
        ),
    ],
)
def test_new_frame_operations_have_exact_structured_lineage(
    code, inputs, demand, output, demands
) -> None:
    result = analyze_polars_lineage(code, inputs, demand)
    assert result.supported, result
    assert result.reason == "lineage_proven"
    assert result.exact_output_columns == (None if output is None else frozenset(output))
    assert result.demands_by_input == {
        name: frozenset(columns) for name, columns in demands.items()
    }


@pytest.mark.parametrize(
    ("code", "inputs", "demand", "reason", "operation"),
    [
        ("df = rows.drop()", {"rows": None}, ["a"], "dynamic_drop", "drop"),
        ("df = rows.drop(key)", {"rows": None}, ["a"], "dynamic_drop", "drop"),
        ("df = rows.drop('a', strict=flag)", {"rows": None}, ["b"], "dynamic_drop", "drop"),
        ("df = rows.drop('a', how='all')", {"rows": None}, ["b"], "dynamic_drop", "drop"),
        (
            "df = rows.drop_nulls(subset=key)",
            {"rows": None},
            ["a"],
            "dynamic_drop_nulls",
            "drop_nulls",
        ),
        (
            "df = rows.drop_nulls('a', 'b')",
            {"rows": None},
            ["a"],
            "dynamic_drop_nulls",
            "drop_nulls",
        ),
        (
            "df = rows.drop_nulls(how='any')",
            {"rows": None},
            ["a"],
            "dynamic_drop_nulls",
            "drop_nulls",
        ),
        (
            "df = rows.drop_nulls()",
            {"rows": None},
            ["a"],
            "drop_nulls_schema_unknown",
            "drop_nulls",
        ),
        (
            "df = rows.with_row_index(name)",
            {"rows": None},
            ["a"],
            "dynamic_with_row_index",
            "with_row_index",
        ),
        (
            "df = rows.with_row_index('n', -1)",
            {"rows": None},
            ["a"],
            "dynamic_with_row_index",
            "with_row_index",
        ),
        (
            "df = rows.with_row_index('n', True)",
            {"rows": None},
            ["a"],
            "dynamic_with_row_index",
            "with_row_index",
        ),
        (
            "df = rows.with_row_index('n', 0, 1)",
            {"rows": None},
            ["a"],
            "dynamic_with_row_index",
            "with_row_index",
        ),
        (
            "df = rows.with_row_index(order=1)",
            {"rows": None},
            ["a"],
            "dynamic_with_row_index",
            "with_row_index",
        ),
        (
            "df = rows.with_row_index('a')",
            {"rows": frozenset({"a"})},
            None,
            "invalid_with_row_index",
            "with_row_index",
        ),
        (
            "df = rows.with_row_index()",
            {"rows": None},
            ["index", "a"],
            "with_row_index_schema_unknown",
            "with_row_index",
        ),
        # Selector strings expand to zero or many columns on the lazy path.
        (
            "df = rows.unpivot(on='^m_.*$', index=['k'])",
            {"rows": None},
            ["value"],
            "dynamic_unpivot",
            "unpivot",
        ),
        ("df = rows.unpivot(on=['*'])", {"rows": None}, ["value"], "dynamic_unpivot", "unpivot"),
        (
            "df = rows.drop('^m_.*$')",
            {"rows": frozenset({"m_a", "k"})},
            None,
            "dynamic_drop",
            "drop",
        ),
        ("df = rows.drop('*')", {"rows": frozenset({"a"})}, None, "dynamic_drop", "drop"),
        (
            "df = rows.drop_nulls(subset='^m_.*$')",
            {"rows": frozenset({"m_a", "k"})},
            None,
            "dynamic_drop_nulls",
            "drop_nulls",
        ),
        ("df = rows.unpivot(on=cols)", {"rows": None}, ["value"], "dynamic_unpivot", "unpivot"),
        (
            "df = rows.unpivot(on=['a'], streamable=True)",
            {"rows": None},
            ["value"],
            "dynamic_unpivot",
            "unpivot",
        ),
        (
            "df = rows.unpivot(on=[], index=['g'])",
            {"rows": None},
            ["value"],
            "dynamic_unpivot",
            "unpivot",
        ),
        (
            "df = rows.unpivot(['a'], ['g'])",
            {"rows": None},
            ["value"],
            "dynamic_unpivot",
            "unpivot",
        ),
        (
            "df = rows.unpivot(on=['a'], variable_name=label)",
            {"rows": None},
            ["value"],
            "dynamic_unpivot",
            "unpivot",
        ),
        (
            "df = rows.unpivot(on=['a'], variable_name='x', value_name='x')",
            {"rows": None},
            ["x"],
            "invalid_unpivot",
            "unpivot",
        ),
        (
            "df = rows.unpivot(on=['a'], index=['g'], value_name='g')",
            {"rows": None},
            ["g"],
            "invalid_unpivot",
            "unpivot",
        ),
        (
            "df = rows.unpivot(on=['a', 'g'], index=['g'])",
            {"rows": None},
            ["value"],
            "invalid_unpivot",
            "unpivot",
        ),
        (
            "df = rows.unpivot(index=['g'])",
            {"rows": frozenset({"g"})},
            None,
            "invalid_unpivot",
            "unpivot",
        ),
        (
            "df = rows.unpivot(index=['g'])",
            {"rows": None},
            ["value"],
            "unpivot_schema_unknown",
            "unpivot",
        ),
        (
            "df = rows.drop('missing')",
            {"rows": frozenset({"a"})},
            None,
            "operation_input_missing",
            "drop",
        ),
    ],
)
def test_new_frame_operations_fail_closed_with_precise_reasons(
    code, inputs, demand, reason, operation
) -> None:
    result = analyze_polars_lineage(code, inputs, demand)
    assert not result.supported, result
    assert result.reason == reason
    assert result.unsupported_operation == operation


@pytest.mark.parametrize(
    ("code", "frame"),
    [
        (
            "df = rows.drop('b').select('a')",
            pl.DataFrame({"a": [1, 2], "b": [3, 4], "unused": [0, 0]}),
        ),
        (
            "df = rows.drop_nulls(['a']).select('b')",
            pl.DataFrame({"a": [1, None], "b": [3, 4], "unused": [0, 0]}),
        ),
        (
            "df = rows.with_row_index('n').select(['n', 'a'])",
            pl.DataFrame({"a": [1, 2], "unused": [0, 0]}),
        ),
        (
            "df = rows.unpivot(on=['a', 'b'], index=['g']).select(['g', 'variable', 'value'])",
            pl.DataFrame({"g": ["x", "y"], "a": [1, 2], "b": [3, 4], "unused": [0, 0]}),
        ),
        (
            "df = rows.drop('b', strict=False).select('a')",
            pl.DataFrame({"a": [1, 2], "b": [3, 4], "unused": [0, 0]}),
        ),
        (
            "df = rows.drop('missing', strict=False).select('a')",
            pl.DataFrame({"a": [1, 2], "unused": [0, 0]}),
        ),
    ],
)
def test_new_frame_operations_project_identically_to_full_inputs(
    code: str, frame: pl.DataFrame
) -> None:
    result = analyze_polars_lineage(code, {"rows": frozenset(frame.columns)})
    assert result.supported, result

    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


@pytest.mark.parametrize(
    ("code", "demands"),
    [
        ("df = rows.filter(pl.col('s').str.contains('x')).select('s')", {"s"}),
        ("df = rows.with_columns(pl.col('s').str.replace('a', 'b').alias('r')).select('r')", {"s"}),
        ("df = rows.with_columns(pl.col('t').dt.truncate('1mo').alias('m')).select('m')", {"t"}),
    ],
)
def test_registered_literal_argument_methods_demand_only_their_receiver(
    code: str, demands: set[str]
) -> None:
    result = analyze_polars_lineage(code, {"rows": frozenset({"s", "t", "x", "a", "b", "m"})})

    assert result.supported, result
    assert result.demands_by_input == {"rows": frozenset(demands)}


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("df = rows.filter(pl.col('l').list.contains('x'))", "dynamic_filter"),
        ("df = rows.with_columns(pl.col('s').str.slice('a').alias('r'))", "dynamic_with_columns"),
    ],
)
def test_literal_argument_registry_is_receiver_and_method_specific(code: str, reason: str) -> None:
    result = analyze_polars_lineage(code, {"rows": frozenset({"l", "s", "x", "a"})})

    assert not result.supported
    assert result.reason == reason


def _is_literal_string_argument_method(namespace: type, method: str) -> bool:
    """Whether Polars parses *method*'s string arguments as literals only."""
    source = inspect.getsource(getattr(namespace, method))
    if "str_as_lit=False" in source:
        return False
    parse_calls = source.count("parse_into_expression(") + source.count(
        "parse_into_list_of_expressions("
    )
    return parse_calls == source.count("str_as_lit=True")


def test_literal_string_argument_registry_matches_the_pinned_polars_source() -> None:
    namespaces = {
        "str": ExprStringNameSpace,
        "dt": ExprDateTimeNameSpace,
    }
    assert set(_LITERAL_STRING_ARGUMENT_METHODS) == set(namespaces)
    for namespace_name, methods in _LITERAL_STRING_ARGUMENT_METHODS.items():
        namespace = namespaces[namespace_name]
        for method in sorted(methods):
            assert _is_literal_string_argument_method(namespace, method), (
                f"{namespace_name}.{method} no longer parses its string arguments as literals"
            )


def test_literal_argument_expression_methods_match_the_pinned_polars_source() -> None:
    for method in sorted(_LITERAL_ARGUMENT_EXPRESSION_METHODS):
        assert _is_literal_string_argument_method(pl.Expr, method), (
            f"Expr.{method} no longer parses its arguments as literals"
        )
    # Negative control: ``sort_by`` reads strings (and set or list members) as columns.
    assert not _is_literal_string_argument_method(pl.Expr, "sort_by")
    assert "sort_by" not in _LITERAL_ARGUMENT_EXPRESSION_METHODS


@pytest.mark.parametrize("members", ["['1', '5']", "('1', '5')", "{'1', '5'}"])
def test_is_in_a_collection_of_constants_reads_only_its_receiver(members: str) -> None:
    """The step renderer writes an "is one of" condition as ``is_in`` of a list of literals,
    which Polars reads as values: a window filtered so stays inside both models."""
    frame = pl.DataFrame({"a": [1, 5, 9], "b": [2, 2, 3]})
    code = (
        "df = rows.with_columns("
        f"x=pl.col('a').filter(pl.col('a').cast(pl.String).is_in({members})).sum().over('b'))"
    )

    result = analyze_polars_lineage(code, {"rows": frozenset(frame.columns)}, {"x"})

    assert result.supported, result
    assert result.demands_by_input == {"rows": frozenset({"a", "b"})}
    bound = analyze_polars_cardinality(code, {"rows": 3})
    assert bound.supported and bound.output_upper_bound == 3, bound.reason
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    assert full["x"].to_list() == [6, 6, 0]


def test_is_in_reads_a_collection_as_values_and_a_string_as_a_column_in_the_pinned_polars() -> None:
    """What the lineage model's ``is_in`` rule rests on, checked against Polars itself."""
    frame = pl.DataFrame({"x": ["a", "b"], "y": ["b", "b"]})

    # The members of a list, tuple or set are values: no column is named "zzz".
    for members in (["a", "zzz"], ("a", "zzz"), {"a", "zzz"}):
        held = frame.select(pl.col("x").is_in(members)).to_series().to_list()
        assert held == [True, False]
    # A bare string is a column, so the model leaves it out of the rule.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        assert frame.select(pl.col("x").is_in("y")).to_series().to_list() == [False, True]
    # The step renderer's typed lists (dates, decimals) are one literal of values too.
    dated = pl.DataFrame({"d": [date(2026, 1, 1), date(2026, 3, 1)]})
    typed = pl.Series(["2026-01-01", "2026-06-30"]).str.to_date().implode()
    assert dated.select(pl.col("d").is_in(typed)).to_series().to_list() == [True, False]
    priced = pl.DataFrame({"a": pl.Series(["1.50", "9.00"]).str.to_decimal(scale=2)})
    decimals = pl.Series(["1.50", "2.25"]).str.to_decimal(scale=2).implode()
    assert priced.select(pl.col("a").is_in(decimals)).to_series().to_list() == [True, False]


@pytest.mark.parametrize("method", ["contains_any", "to_integer"])
def test_literal_string_argument_audit_discriminates_column_reading_methods(method: str) -> None:
    # Negative control: these read a bare string as a column expression, so the
    # audit predicate must reject them and the registry must not list them.
    assert not _is_literal_string_argument_method(ExprStringNameSpace, method)
    assert method not in _LITERAL_STRING_ARGUMENT_METHODS["str"]


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.drop('b')",
        "df = rows.drop_nulls()",
        "df = rows.drop_nulls(['a'])",
        "df = rows.with_row_index()",
        "df = rows.filter(pl.col('a').str.starts_with('x'))",
    ],
)
def test_cardinality_analysis_keeps_the_bound_for_row_non_increasing_operations(code: str) -> None:
    result = analyze_polars_cardinality(code, {"rows": 7})

    assert result.supported, result
    assert result.output_upper_bound == 7
    assert result.peak_upper_bound == 7


def test_cardinality_analysis_multiplies_unpivot_by_its_literal_column_count() -> None:
    result = analyze_polars_cardinality(
        "df = rows.unpivot(on=['a', 'b'], index=['g'])",
        {"rows": 5},
    )

    assert result.supported
    assert result.output_upper_bound == 10
    assert result.peak_upper_bound == 10
    assert "operation[0].unpivot_factor=2" in result.evidence


def test_cardinality_analysis_fails_closed_for_unpivot_without_a_literal_on_list() -> None:
    result = analyze_polars_cardinality("df = rows.unpivot(index=['g'])", {"rows": 5})

    assert not result.supported
    assert result.reason == "dynamic_unpivot"
    assert result.unsupported_operation == "unpivot"


@pytest.mark.parametrize(
    ("code", "reason", "operation"),
    [
        ("df = rows.select('*')", "dynamic_select", "select"),
        ("df = rows.select(['a', '^m_.*$'])", "dynamic_select", "select"),
        ("df = rows.with_columns(r='^m_.*$')", "dynamic_with_columns", "with_columns"),
        ("df = rows.sort('^m_.*$')", "dynamic_sort", "sort"),
        ("df = rows.unique(subset='*')", "dynamic_unique", "unique"),
        ("df = rows.explode('^l_.*$')", "dynamic_explode", "explode"),
        ("df = rows.group_by('^m_.*$').agg(pl.len().alias('n'))", "dynamic_group_by", "group_by"),
        ("df = rows.group_by('k').agg(total='^m_.*$')", "dynamic_aggregate", "agg"),
        ("df = rows.filter('^m_.*$')", "dynamic_filter", "filter"),
        (
            "df = rows.with_columns(pl.sum_horizontal('^m_.*$').alias('s'))",
            "dynamic_with_columns",
            "with_columns",
        ),
    ],
)
def test_selector_strings_never_prove_one_literal_column(
    code: str, reason: str, operation: str
) -> None:
    """``*`` and ``^...$`` expand at runtime, so they are dynamic everywhere."""
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "k", "m_a", "m_b", "l_a"})})

    assert not result.supported, result
    assert result.reason == reason
    assert result.unsupported_operation == operation


def test_cardinality_analysis_fails_closed_for_selector_unpivot_columns() -> None:
    """A regex ``on`` selector is not one column, so it must not yield factor 1."""
    result = analyze_polars_cardinality("df = rows.unpivot(on='^m_.*$', index=['k'])", {"rows": 2})

    assert not result.supported
    assert result.reason == "dynamic_unpivot"
    assert result.unsupported_operation == "unpivot"
    # Lazy Polars expands the selector to both ``m_`` columns: two rows become four.
    frame = pl.DataFrame({"m_a": [1, 2], "m_b": [3, 4], "k": ["x", "y"]})
    assert frame.lazy().unpivot(on="^m_.*$", index="k").collect().height == 4


# --------------------------------------------------- EXEC-P07 global operations


@pytest.mark.parametrize(
    "code",
    [
        "df = src.reverse()",
        "df = src.top_k(5, by='premium')",
        "df = src.bottom_k(5, by='premium')",
    ],
)
def test_row_non_increasing_global_operations_keep_the_cardinality_bound(code: str) -> None:
    """A permutation or a truncation cannot add rows, so the bound survives."""
    result = analyze_polars_cardinality(code, {"src": 1000})

    assert result.supported, result.reason
    assert result.output_upper_bound == 1000
    assert result.peak_upper_bound == 1000


def test_join_asof_bounds_output_by_the_left_input_and_peaks_over_both() -> None:
    """An as-of join matches at most one right row per left row."""
    result = analyze_polars_cardinality(
        "df = fact.sort('ts').join_asof(dim.sort('ts'), on='ts', by='key')",
        {"fact": 1000, "dim": 4000},
    )

    assert result.supported, result.reason
    assert result.output_upper_bound == 1000
    assert result.peak_upper_bound == 4000


def test_join_asof_rejects_two_positional_operands() -> None:
    result = analyze_polars_cardinality(
        "df = fact.join_asof(dim, 'ts')", {"fact": 1000, "dim": 4000}
    )

    assert not result.supported
    assert result.reason == "dynamic_join_asof_input"
    assert result.unsupported_operation == "join_asof"


@pytest.mark.parametrize(
    "code",
    [
        "df = fact.join_asof(build_dim(), on='ts')",
        "df = fact.join_asof(dim.explode('l'), on='ts')",
        "df = fact.join_asof(dim, on='ts', mystery=1)",
    ],
)
def test_join_asof_with_an_unresolvable_operand_stays_unavailable(code: str) -> None:
    result = analyze_polars_cardinality(code, {"fact": 1000, "dim": 40})

    assert not result.supported
    assert result.unsupported_operation == "join_asof"


def test_window_expression_partitions_are_column_references() -> None:
    """``over`` names columns, so the closed model can prove the shape."""
    lineage = analyze_polars_lineage(
        "df = src.with_columns(pl.col('premium').sum().over('segment').alias('total'))",
        {"src": frozenset({"premium", "segment"})},
    )

    assert lineage.supported, lineage.reason
    assert lineage.demands_by_input["src"] == frozenset({"premium", "segment"})


def test_window_partition_keyword_keeps_cardinality_bounded() -> None:
    code = "df = src.with_columns(pl.col('premium').sum().over(partition_by='segment'))"
    result = analyze_polars_cardinality(code, {"src": 7})

    assert result.supported, result.reason
    assert result.output_upper_bound == 7


@pytest.mark.parametrize(
    "code",
    [
        "df = src.with_columns(pl.col('premium').sum().over())",
        "df = src.with_columns(pl.col('premium').sum().over(partition_by=columns))",
    ],
)
def test_unresolvable_window_partitions_fail_closed(code: str) -> None:
    result = analyze_polars_cardinality(code, {"src": 7})

    assert not result.supported
    assert result.reason == "dynamic_with_columns"
    assert result.unsupported_operation == "with_columns"


@pytest.mark.parametrize(
    "expression",
    [
        "pl.int_range(pl.len())",
        "pl.int_range(1, pl.len() + 1)",
        "pl.int_range(5, pl.len() + 2)",
        "pl.int_range(1, 1 + pl.len())",
    ],
)
def test_frame_length_range_keeps_cardinality_bounded(expression: str) -> None:
    result = analyze_polars_cardinality(
        f"df = rows.with_columns({expression}.over(['g']).alias('rn'))",
        {"rows": 100},
    )

    assert result.supported, result.reason
    assert result.output_upper_bound == 100


@pytest.mark.parametrize(
    "expression",
    [
        "pl.int_range(0, 1000)",
        "pl.int_range(pl.len(), step=2)",
        "pl.int_range(pl.len(), dtype=pl.Int64)",
        "pl.int_range(0, pl.len() * 2)",
        "pl.int_range(0, pl.len() + pl.len())",
        "pl.int_range(0, pl.len() + n)",
        "pl.int_range(pl.len() + 100)",
        "pl.int_range(pl.len(), 100)",
        "pl.int_range(-5, pl.len())",
        "pl.int_range(0, pl.len() - 1)",
        "pl.int_range(pl.len() - 4294967295)",
        "pl.int_range(pl.len() - 1, pl.len() + 1)",
        "pl.int_range(True, pl.len())",
        "pl.int_range(pl.lit(1000))",
    ],
)
def test_other_int_ranges_stay_unbounded(expression: str) -> None:
    for method in ("with_columns", "select"):
        result = analyze_polars_cardinality(
            f"df = rows.{method}({expression}.alias('rn'))",
            {"rows": 100},
        )

        assert not result.supported, expression
        assert result.reason == "row_expansion_unbounded"


def test_frame_length_range_bound_is_witnessed_by_execution() -> None:
    """The accepted shapes never exceed the input height; a refused one can."""
    frame = pl.DataFrame({"g": ["a", "a", "b"]})
    for expression in ("pl.int_range(pl.len())", "pl.int_range(1, pl.len() + 1)"):
        analysis = analyze_polars_cardinality(
            f"df = rows.select({expression}.alias('rn'))", {"rows": 3}
        )
        assert analysis.supported and analysis.output_upper_bound == 3
        assert eval(f"frame.select({expression}.alias('rn'))").height == 3
        assert eval(f"frame.select({expression}.over('g').alias('rn'))").height == 3
    assert frame.select(pl.int_range(pl.len() + 100).alias("rn")).height == 103
    assert frame.head(0).select(pl.int_range(1, pl.len() + 1).alias("rn")).height == 0
    # ``pl.len()`` is unsigned: subtracting past zero wraps instead of clamping.
    assert frame.select(pl.int_range(pl.len() - 4294967295).alias("rn")).height == 4


def test_horizontal_helper_keywords_cannot_smuggle_columns() -> None:
    demanded = analyze_polars_lineage(
        "df = rows.select(pl.concat_str(exprs=['a', 'b'], separator='|').alias('x'))",
        {"rows": frozenset({"a", "b", "c"})},
    )
    assert demanded.supported
    assert demanded.demands_by_input == {"rows": frozenset({"a", "b"})}

    for expression in (
        "pl.max_horizontal('a', ignore_nulls=['b'])",
        "pl.concat_str(exprs=column_names)",
    ):
        hidden = analyze_polars_lineage(
            f"df = rows.select({expression}.alias('x'))",
            {"rows": frozenset({"a", "b"})},
        )
        assert not hidden.supported
        assert hidden.reason == "dynamic_select"


def test_ordered_window_keeps_cardinality_bounded() -> None:
    """Literal ``descending``/``nulls_last`` flags only order rows within a partition."""
    code = (
        "df = src.with_columns(pl.lit(1, dtype=pl.Int64).cum_sum()"
        ".over(['segment'], order_by=['premium', 'quote_id'], descending=False, nulls_last=True)"
        ".alias('rn'))"
    )
    result = analyze_polars_cardinality(code, {"src": 7})

    assert result.supported, result.reason
    assert result.output_upper_bound == 7
    lineage = analyze_polars_lineage(code, {"src": frozenset({"premium", "segment", "quote_id"})})
    assert lineage.supported, lineage.reason
    assert lineage.demands_by_input["src"] == frozenset({"premium", "segment", "quote_id"})


def test_ordered_window_with_a_dynamic_direction_fails_closed() -> None:
    result = analyze_polars_cardinality(
        "df = src.with_columns(pl.col('premium').cum_sum()"
        ".over('segment', order_by='premium', descending=flag))",
        {"src": 7},
    )

    assert not result.supported


@pytest.mark.parametrize(
    "expression",
    [
        "pl.col('p').rank(method='dense', descending=True).over(['r'])",
        "pl.col('p').fill_null(strategy='forward').over(['r'], order_by=['q'], descending=False)",
        "pl.col('p').quantile(0.5, interpolation='linear')",
        "pl.concat_str([pl.col('r'), pl.lit('x')], separator='|')",
    ],
)
def test_configuration_keywords_are_not_column_references(expression: str) -> None:
    """Named string options on these methods configure them; they never name a column."""
    result = analyze_polars_cardinality(
        f"df = src.with_columns(({expression}).alias('x'))", {"src": 7}
    )

    assert result.supported, result.reason
    assert result.output_upper_bound == 7


def test_positional_string_on_a_configured_method_still_fails_closed() -> None:
    """Only the named configuration keyword is literal; a bare positional string is not."""
    result = analyze_polars_cardinality(
        "df = src.with_columns(pl.col('p').rank('dense').alias('x'))",
        {"src": 7},
    )

    assert not result.supported


def test_window_expression_with_an_unaudited_option_is_rejected() -> None:
    """``mapping_strategy='explode'`` changes the row count."""
    result = analyze_polars_cardinality(
        "df = src.with_columns("
        "pl.col('premium').sum().over('segment', mapping_strategy='explode'))",
        {"src": 1000},
    )

    assert not result.supported


def test_dynamic_unpivot_index_fails_closed_for_cardinality() -> None:
    result = analyze_polars_cardinality("df = rows.unpivot(index=columns)", {"rows": 3})

    assert not result.supported
    assert result.reason == "dynamic_unpivot"
    assert result.unsupported_operation == "unpivot"


@pytest.mark.parametrize(
    "code",
    [
        "df = fact.join_asof(dim.select('ts', 'rate'), on='ts')",
        "df = fact.join_asof(dim.select(['ts', 'rate']), on='ts')",
        "df = fact.join_asof(dim.select(('ts', 'rate')), on='ts')",
        "df = fact.join_asof(dim.select(pl.col('ts'), pl.col('rate').alias('r')), on='ts')",
        "df = fact.join_asof(dim.sort('ts').select('ts'), on='ts')",
    ],
)
def test_join_asof_accepts_a_column_only_projection_as_a_right_operand(code: str) -> None:
    """A projection that only names columns cannot change the operand's height."""
    result = analyze_polars_cardinality(code, {"fact": 1000, "dim": 40})

    assert result.supported, result.reason
    assert result.output_upper_bound == 1000
    assert result.peak_upper_bound == 1000


@pytest.mark.parametrize(
    "code",
    [
        "df = fact.join_asof(dim.select(pl.int_range(0, 1000000).alias('ts')), on='ts')",
        "df = fact.join_asof(dim.with_columns(pl.int_range(0, 99).alias('ts')), on='ts')",
        "df = fact.join_asof(dim.select(pl.col('ts').repeat_by(9)), on='ts')",
        "df = fact.join_asof(dim.select(helper()), on='ts')",
        "df = fact.join_asof(dim.select(column), on='ts')",
    ],
)
def test_join_asof_rejects_a_projection_that_can_synthesise_rows(code: str) -> None:
    """``select`` evaluates arbitrary expressions, so it is not row-bounded."""
    result = analyze_polars_cardinality(code, {"fact": 1000, "dim": 40})

    assert not result.supported
    assert result.reason == "dynamic_join_asof_input"
    assert result.unsupported_operation == "join_asof"


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (
            "df = left.join(right, on='k')",
            {"left": 1, "right": 1},
        ),
        (
            "df = df.join(df, on='k')",
            {"df": 2},
        ),
        (
            "df = left.join(lookup, on='k', validate='m:1').join(lookup, on='j', validate='m:1')",
            {"left": 1, "lookup": 2},
        ),
    ],
)
def test_join_operands_are_counted_per_input_name(
    code: str,
    expected: dict[str, int],
) -> None:
    """One graph edge can supply more than one resident join operand."""
    inputs = {name: 100 for name in expected}
    result = analyze_polars_cardinality(code, inputs)

    assert result.supported, result.reason
    assert dict(result.operand_reference_counts) == expected


# ---------------------------------------------------------------------------
# cast / shift: schema-preserving, row-preserving lineage transfers.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "demand", "expected_demand"),
    [
        # A dict mapping demands the columns it names: Polars raises
        # ColumnNotFound if a mapped column is projected away.
        (
            "df = rows.cast({'a': pl.Float64}).select(['b'])",
            None,
            {"a", "b"},
        ),
        # A whole-frame cast demands nothing beyond the downstream demand.
        ("df = rows.cast(pl.Float64).select(['b'])", None, {"b"}),
        ("df = rows.shift(1).select(['b'])", None, {"b"}),
    ],
)
def test_cast_and_shift_transfer_lineage_and_survive_projection(
    code: str, demand: list[str] | None, expected_demand: set[str]
) -> None:
    schema = frozenset({"a", "b", "unused"})
    result = analyze_polars_lineage(code, {"rows": schema}, demand)

    assert result.supported, result
    assert result.demands_by_input == {"rows": frozenset(expected_demand)}

    frame = pl.DataFrame({"a": [1, 2], "b": [3, 4], "unused": [5, 6]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert_frame_equal(projected, full)


@pytest.mark.parametrize(
    ("code", "reason", "operation"),
    [
        ("df = rows.cast(dtype)", "dynamic_cast", "cast"),
        ("df = rows.cast({key: pl.Float64})", "dynamic_cast", "cast"),
        ("df = rows.cast({'a': dtype})", "dynamic_cast", "cast"),
        ("df = rows.cast()", "dynamic_cast", "cast"),
        ("df = rows.cast(pl.Float64, strict=flag)", "dynamic_cast", "cast"),
        ("df = rows.shift(n)", "dynamic_shift", "shift"),
        ("df = rows.shift()", "dynamic_shift", "shift"),
        ("df = rows.shift(1, fill_value=other)", "dynamic_shift", "shift"),
    ],
)
def test_dynamic_cast_and_shift_arguments_fail_closed(
    code: str, reason: str, operation: str
) -> None:
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "b"})})

    assert not result.supported
    assert result.reason == reason
    assert result.unsupported_operation == operation


def test_a_root_demand_consumed_by_drops_keeps_its_rows_without_a_carrier() -> None:
    """Every demanded root column is dropped before the row index; Polars keeps the height.

    On Polars 1 the projected run reached a zero-column frame and produced no
    rows (the projected-versus-full property test falsified it), so a carrier
    was added; Polars 2 keeps a frame's height through a ``drop``.
    """
    code = (
        "df = rows\n"
        "df = df.drop_nulls(['a'])\n"
        "df = df.drop('a')\n"
        "df = df.drop('b')\n"
        "df = df.drop('c')\n"
        "df = df.drop('d')\n"
        "df = df.with_row_index('index_0')"
    )
    frame = pl.DataFrame(
        {
            "a": [1, None, 3],
            "b": [1, 2, 3],
            "c": [1, 2, 3],
            "d": [1, 2, 3],
            "s": ["x", "y", "z"],
            "t": [1.0, 2.0, 3.0],
        }
    )
    # Only the generated column is wanted downstream, so the backward demand is
    # exactly the dropped columns, and the zero-column frame still has its rows.
    result = analyze_polars_lineage(code, {"rows": frozenset(frame.columns)}, {"index_0"})
    assert result.supported, result
    assert result.demands_by_input["rows"] == frozenset({"a", "b", "c", "d"})

    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
    ).collect()
    assert full.height == 2
    assert projected.height == full.height
    assert projected.get_column("index_0").to_list() == full.get_column("index_0").to_list()


def test_an_empty_root_demand_carries_the_first_column() -> None:
    """``select(pl.len())`` reads no column values but still needs every row."""
    result = analyze_polars_lineage(
        "df = rows.select(pl.len())",
        {"rows": frozenset({"b", "a"})},
        {"len"},
    )
    assert result.supported, result
    assert result.demands_by_input["rows"] == frozenset({"a"})


def test_df_input_names_the_frame_df_holds_before_the_code_assigns_it() -> None:
    inputs: dict[str, frozenset[str] | None] = {
        "first": frozenset({"a", "k"}),
        "second": frozenset({"b", "k"}),
    }

    bound = analyze_polars_lineage(
        "df = df.with_columns(x=pl.col('a') * 2)", inputs, {"x"}, df_input="first"
    )
    assert bound.supported, bound
    assert bound.demands_by_input == {"first": frozenset({"a"}), "second": frozenset()}

    reassigned = analyze_polars_lineage(
        "df = second\ndf = df.select('b')", inputs, {"b"}, df_input="first"
    )
    assert reassigned.supported, reassigned
    assert reassigned.demands_by_input == {"first": frozenset(), "second": frozenset({"b"})}

    # After the first statement ``df`` is the live frame, never an input to join.
    self_join = analyze_polars_lineage(
        "df = df.join(df, on='k', how='left')", inputs, df_input="first"
    )
    assert not self_join.supported
    assert self_join.reason == "unknown_join_input"

    missing = analyze_polars_lineage("df = df.select('a')", inputs, df_input="third")
    assert not missing.supported
    assert missing.reason == "invalid_inputs"
    assert analyze_polars_lineage("df = df.select('a')", inputs).reason == "ambiguous_frame_root"


@pytest.mark.parametrize(
    ("code", "narrowed"),
    [
        ("df = rows.drop('a', 'b').with_columns(x=pl.int_range(pl.len()))", ["a", "b"]),
        # An empty demand is carried by the edge's first column, which a drop can remove.
        ("df = rows.drop('a', strict=False).with_columns(x=pl.int_range(pl.len()))", ["a"]),
        (
            "df = rows.with_columns(a=pl.lit(0)).drop('a').with_columns(x=pl.int_range(pl.len()))",
            ["a"],
        ),
    ],
)
def test_without_a_root_schema_a_program_that_drops_its_last_column_keeps_its_rows(
    code: str, narrowed: list[str]
) -> None:
    """A ``drop`` of the last column keeps the frame's height, so no carrier is needed."""
    frame = pl.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6], "keep": [7, 8, 9]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    assert full.height == 3
    narrowed_run = _exec_user_code(code, ["rows"], (frame.select(narrowed).lazy(),)).collect()
    assert_frame_equal(narrowed_run.select("x"), full.select("x"))

    for schema in (None, frozenset(frame.columns)):
        result = analyze_polars_lineage(code, {"rows": schema}, {"x"})
        assert result.supported, result
        projected = _exec_user_code(
            code,
            ["rows"],
            (frame.select(sorted(result.demands_by_input["rows"]) or ["a"]).lazy(),),
        ).collect()
        assert_frame_equal(projected.select("x"), full.select("x"))


def test_a_select_left_with_no_column_still_needs_a_carrier() -> None:
    """A ``select`` with no output column has no rows, so the carrier rule still applies."""
    code = "df = rows.select(cs.starts_with('n')).with_columns(x=pl.int_range(pl.len()))"
    frame = pl.DataFrame({"s": ["p", "q", "r"], "n": [1, 2, 3]})
    namespace = {"cs": cs}
    full = _exec_user_code(code, ["rows"], (frame.lazy(),), namespace).collect()
    assert full.height == 3
    narrowed = _exec_user_code(code, ["rows"], (frame.select("s").lazy(),), namespace)
    assert narrowed.collect().height == 0

    result = analyze_polars_lineage(
        code, {"rows": frozenset(frame.columns)}, {"x"}, selector_aliases=_SELECTORS
    )

    assert result.supported, result
    assert "n" in result.demands_by_input["rows"]
    projected = _exec_user_code(
        code,
        ["rows"],
        (frame.select(sorted(result.demands_by_input["rows"])).lazy(),),
        namespace,
    ).collect()
    assert_frame_equal(projected.select("x"), full.select("x"))


@pytest.mark.parametrize(
    ("code", "demand", "expected"),
    [
        # An empty demand is carried by the edge or scan that applies it.
        ("df = rows.select(pl.len())", {"len"}, frozenset()),
        ("df = rows.drop('a').with_columns(x=pl.col('b') + 1)", {"x"}, frozenset({"a", "b"})),
        ("df = rows.filter(pl.col('a') > 1)", set(), frozenset({"a"})),
        (
            "df = rows.with_columns(y=pl.lit(1)).drop('a', strict=False)"
            ".with_columns(x=pl.int_range(pl.len()))",
            {"x", "y"},
            frozenset(),
        ),
    ],
)
def test_without_a_root_schema_a_frame_that_keeps_a_column_stays_supported(
    code: str, demand: set[str], expected: frozenset[str]
) -> None:
    result = analyze_polars_lineage(code, {"rows": None}, demand)

    assert result.supported, result
    assert result.demands_by_input["rows"] == expected


def test_a_projected_program_that_cannot_be_evaluated_is_unsupported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The carrier rule fails closed when the projected program has no evaluation."""
    import haute._column_lineage as lineage

    real = lineage._evaluate_program
    calls: list[int] = []

    def failing_projection(program: object, schemas: object, *args: object) -> object:
        calls.append(len(calls))
        if len(calls) == 1:
            return real(program, schemas, *args)  # type: ignore[arg-type]
        return lineage._ParseFailure("evaluation_unavailable", "select")

    monkeypatch.setattr(lineage, "_evaluate_program", failing_projection)
    result = analyze_polars_lineage("df = rows.select('a')", {"rows": frozenset({"a", "b"})})
    assert not result.supported
    assert result.reason == "carrier_unresolvable"


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.cast()",
        "df = rows.cast(pl.Float64, strict=flag)",
        "df = rows.cast(pl.Float64, other=1)",
        "df = rows.cast({**mapping})",
        "df = rows.cast({'a': dtype})",
        "df = rows.cast({})",
        "df = rows.cast({'a': pl.Datetime(unit)})",
        "df = rows.cast({'a': pl.Datetime(time_unit=unit)})",
        "df = rows.cast(dtype)",
    ],
)
def test_cast_rejects_every_shape_the_analyser_cannot_prove(code: str) -> None:
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "b"})})

    assert not result.supported
    assert result.reason == "dynamic_cast"
    assert result.unsupported_operation == "cast"


def test_cast_accepts_a_literal_dtype_call() -> None:
    frame = pl.DataFrame({"a": [1, 2], "b": [3, 4]})
    code = "df = rows.cast({'a': pl.Int64()}).select('a')"
    result = analyze_polars_lineage(code, {"rows": frozenset(frame.columns)})

    assert result.supported, result
    assert result.demands_by_input["rows"] == frozenset({"a"})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code, ["rows"], (frame.select(sorted(result.demands_by_input["rows"])).lazy(),)
    ).collect()
    assert_frame_equal(projected, full)


def test_cardinality_rejects_a_select_the_analyser_cannot_read() -> None:
    """A selection through a call the analyser cannot see through is not row-bounded."""
    analysis = analyze_polars_cardinality(
        "df = rows.select(helper(pl.col('a')))",
        {"rows": 3},
    )

    assert not analysis.supported
    assert analysis.unsupported_operation == "select"
    assert analysis.reason == "dynamic_select"


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.shift()",
        "df = rows.shift(1, 2)",
        "df = rows.shift(n)",
        "df = rows.shift(1, other=2)",
        "df = rows.shift(1, fill_value=x)",
        "df = rows.shift(True)",
    ],
)
def test_shift_rejects_every_shape_the_analyser_cannot_prove(code: str) -> None:
    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "b"})})

    assert not result.supported
    assert result.reason == "dynamic_shift"
    assert result.unsupported_operation == "shift"


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.shift(n=1).select('a')",
        "df = rows.shift(1, fill_value=0).select('a')",
        "df = rows.cast({'a': pl.Int64}, strict=False).select('a')",
    ],
)
def test_shift_and_cast_keyword_forms_project_identically_to_full_inputs(code: str) -> None:
    frame = pl.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
    result = analyze_polars_lineage(code, {"rows": frozenset(frame.columns)})

    assert result.supported, result
    assert result.demands_by_input["rows"] == frozenset({"a"})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    projected = _exec_user_code(
        code, ["rows"], (frame.select(sorted(result.demands_by_input["rows"])).lazy(),)
    ).collect()
    assert_frame_equal(projected, full)


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.select(pl.all())",
        "df = rows.select(pl.exclude('a'))",
        "df = rows.select(pl.exclude(['a', 'b']))",
    ],
)
def test_cardinality_proves_a_column_selector_it_cannot_name(code: str) -> None:
    """A selector names no output column, but every row it emits is an input row."""
    analysis = analyze_polars_cardinality(code, {"rows": 3})

    assert analysis.supported, analysis
    assert analysis.output_upper_bound == 3


def test_cardinality_rejects_a_computed_column_selector() -> None:
    analysis = analyze_polars_cardinality("df = rows.select(pl.exclude(names))", {"rows": 3})

    assert not analysis.supported
    assert analysis.reason == "dynamic_select"


# ---------------------------------------------------------------------------
# Carried-column proof: which input values a program provably leaves unchanged
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "inputs", "assigned", "join_keys", "carried_only"),
    [
        ("df = src.with_columns(y=pl.col('x') * 2)", ("src",), {"y"}, {}, None),
        ("df = src.select((pl.col('x') * 2).alias('x'), 'y')", ("src",), {"x"}, {}, {"y"}),
        ("df = src.select(pl.col('x'), 'y')", ("src",), set(), {}, {"x", "y"}),
        ("df = src.select(pl.all())", ("src",), set(), {}, None),
        ("df = src.select(pl.exclude('y'))", ("src",), set(), {}, None),
        ("df = src.select(['x', 'y'])", ("src",), set(), {}, {"x", "y"}),
        ("df = src.with_columns(pl.col('x').str.to_uppercase())", ("src",), {"x"}, {}, None),
        ("df = src.with_columns(pl.col('x').map_elements(str))", ("src",), {"x"}, {}, None),
        (
            "df = src.filter(pl.col('x') > 1).sort('x').head(3).drop('y')",
            ("src",),
            set(),
            {},
            None,
        ),
        ("df = src.rename({'x': 'z'})", ("src",), {"x", "z"}, {}, None),
        ("df = src.with_row_index('row')", ("src",), {"row"}, {}, None),
        ("df = src.with_row_index(name='row', offset=1)", ("src",), {"row"}, {}, None),
        ("df = src.with_row_index(offset=1)", ("src",), {"index"}, {}, None),
        (
            "import polars as pl\n\"Carry the frame.\"\ndf = src.sort('x')",
            ("src",),
            set(),
            {},
            None,
        ),
        ("df = src.with_columns(-pl.col('x'))", ("src",), {"x"}, {}, None),
        ("df = src.with_columns(pl.lit(1))", ("src",), {"literal"}, {}, None),
        (
            "df = src.join(pl.DataFrame({'id': [1], 'z': [2]}).lazy(), on='id')",
            ("src",),
            {"id", "z"},
            {},
            None,
        ),
        (
            "df = quotes.join(prices, on='id', how='left')",
            ("quotes", "prices"),
            set(),
            {"prices": {"id"}},
            None,
        ),
        (
            "df = policies.join(rates, how='cross').join(factors, on='x')",
            ("policies", "rates", "factors"),
            set(),
            {"rates": set(), "factors": {"x"}},
            None,
        ),
        (
            "df = src.group_by('region').agg(pl.col('x').sum())",
            ("src",),
            {"x"},
            {},
            {"region"},
        ),
        (
            "df = src.group_by(['region'], maintain_order=True).agg([pl.len().alias('n')])",
            ("src",),
            {"n"},
            {},
            {"region"},
        ),
    ],
)
def test_carried_column_proof_names_every_rewritten_column(
    code: str,
    inputs: tuple[str, ...],
    assigned: set[str],
    join_keys: dict[str, set[str]],
    carried_only: set[str] | None,
) -> None:
    from haute._column_lineage import carried_column_proof

    proof = carried_column_proof(code, inputs)

    assert proof is not None
    assert proof.root_input == inputs[0]
    assert proof.assigned == assigned
    assert proof.join_keys == {name: frozenset(keys) for name, keys in join_keys.items()}
    assert proof.carried_only == (None if carried_only is None else frozenset(carried_only))


@pytest.mark.parametrize(
    ("code", "inputs", "carried_only", "dropped", "join_keys"),
    [
        # A select keeps only its unchanged pass-through columns.
        ("df = src.select('a', pl.col('b').alias('b_new'))", ("src",), {"a"}, set(), {}),
        ("df = src.select((pl.col('a') * 2).alias('a'))", ("src",), set(), set(), {}),
        ("df = src.select(pl.col('a', 'b'))", ("src",), {"a", "b"}, set(), {}),
        # A regex name list in ``with_columns`` selects without writing.
        ("df = src.with_columns(['^a$'])", ("src",), None, set(), {}),
        ("df = src.select('a', 'b').select('b')", ("src",), {"b"}, set(), {}),
        # A column a later join brings in is not the root input's.
        (
            "df = src.select('a').join(other, on='a')",
            ("src", "other"),
            {"a"},
            set(),
            {"other": {"a"}},
        ),
        # A key the select drops holds no joined input's value any more.
        (
            "df = src.join(other, on='a').select('b')",
            ("src", "other"),
            {"b"},
            set(),
            {"other": set()},
        ),
        # Selecting every column keeps the frame's restriction unchanged.
        ("df = src.select(pl.all())", ("src",), None, set(), {}),
        ("df = src.select(pl.exclude('c'))", ("src",), None, {"c"}, {}),
        ("df = src.drop('c').join(other, on='a')", ("src", "other"), None, {"c"}, {"other": {"a"}}),
        ("df = src.drop(['a', 'c'], strict=False)", ("src",), None, {"a", "c"}, {}),
        ("df = src.join(other, on='a').drop('a')", ("src", "other"), None, {"a"}, {"other": set()}),
    ],
)
def test_carried_proof_keeps_only_the_columns_a_select_or_drop_leaves(
    code: str,
    inputs: tuple[str, ...],
    carried_only: set[str] | None,
    dropped: set[str],
    join_keys: dict[str, set[str]],
) -> None:
    from haute._column_lineage import carried_column_proof

    proof = carried_column_proof(code, inputs)

    assert proof is not None
    assert proof.carried_only == (None if carried_only is None else frozenset(carried_only))
    assert proof.dropped == dropped
    assert proof.join_keys == {name: frozenset(keys) for name, keys in join_keys.items()}
    for column in dropped:
        assert not proof.carries(column, inputs[0])


@pytest.mark.parametrize(
    "code",
    [
        "df = src.select('id').join(other, on='id')",
        "df = src.drop('c').join(other, on='id')",
        "df = src.group_by('id').agg(pl.len().alias('n')).join(other, on='id')",
    ],
)
def test_carried_proof_restricts_only_the_inputs_in_the_frame_when_it_runs(code: str) -> None:
    from haute._column_lineage import carried_column_proof

    proof = carried_column_proof(code, ("src", "other"))

    assert proof is not None
    # A column the later join brings in is the joined input's own value.
    assert proof.carries("rate", "other")
    assert proof.carries("c", "other")
    assert not proof.carries("c", "src")


def test_carried_proof_reads_the_implicit_df_input_as_its_root() -> None:
    from haute._column_lineage import carried_column_proof

    proof = carried_column_proof("df = df.group_by('id').agg(pl.col('amount').sum())", ("df",))

    assert proof is not None
    assert proof.carried_only == {"id"}
    assert proof.whole_groups


def test_carried_proof_keeps_an_aggregate_from_identifying_a_later_joined_input() -> None:
    from haute._column_lineage import carried_column_proof

    named = carried_column_proof(
        "df = src.group_by('id').agg(pl.col('amount').sum().alias('rate')).join(other, on='id')",
        ("src", "other"),
    )
    unnamed = carried_column_proof(
        "df = src.group_by('id').agg(pl.len()).join(other, on='id')", ("src", "other")
    )

    keyword = carried_column_proof(
        "df = src.group_by('id').agg(rate=pl.col('amount').sum()).join(other, on='id')",
        ("src", "other"),
    )

    assert named is not None
    assert not named.carries("rate", "other")
    assert keyword is not None
    assert not keyword.carries("rate", "other")
    assert named.carries("id", "other")
    # ``pl.len()``'s output name is not in the syntax, so it could be any column.
    assert unnamed is None


@pytest.mark.parametrize(
    ("code", "carried", "not_carried"),
    [
        # The selection names the excluded column again, so it is kept unchanged.
        ("df = src.select(pl.exclude('x'), 'x').sort('x')", {"id", "x"}, set()),
        ("df = src.select(pl.exclude(['x', 'y']), 'x')", {"id", "x"}, {"y"}),
        # ``'*'`` in a name list keeps every column.
        ("df = src.select(['*']).sort('id', descending=True)", {"id", "x"}, set()),
    ],
)
def test_carried_proof_reads_a_selection_as_polars_keeps_it(
    code: str, carried: set[str], not_carried: set[str]
) -> None:
    from haute._column_lineage import carried_column_proof

    proof = carried_column_proof(code, ("src",))

    assert proof is not None
    assert {column for column in carried | not_carried if proof.carries(column, "src")} == carried


@pytest.mark.parametrize(
    "code",
    [
        # The columns a selector keeps are not named in the syntax.
        "df = src.select(cs.numeric())",
        "df = src.select(pl.col('^a.*$'))",
        "df = src.select(['^a.*$'])",
        "df = src.select(pl.exclude('^a.*$'))",
        "df = src.drop(cs.numeric())",
        "df = src.drop(names)",
        "df = src.drop()",
        "df = src.drop('a', strict=flag)",
        "df = src.group_by('a').agg(**aggregates)",
    ],
)
def test_carried_proof_refuses_a_select_or_drop_whose_columns_it_cannot_name(code: str) -> None:
    from haute._column_lineage import carried_column_proof

    assert (
        carried_column_proof(
            code,
            ("src",),
            input_columns={"src": ["a", "b"]},
            selector_aliases=frozenset({"cs"}),
        )
        is None
    )


@pytest.mark.parametrize(
    "code",
    [
        "df = src.with_columns(pl.col('^x.*$') * 2)",
        "df = src.with_columns(pl.col('*') * 2)",
        "df = src.with_columns(pl.all() * 2)",
        "df = src.with_columns(pl.col('s').struct.field('x'))",
        "df = src.with_columns(pl.col('s').struct.unnest())",
        "df = src.with_columns(pl.col('x').pipe(lambda e: e.alias('y')))",
        "df = src.with_columns(pl.col('x').name.suffix('_2'))",
        "df = src.with_columns(cs.numeric() * 2)",
        "df = src.explode('x')",
        "df = src.pipe(transform)",
        "df = src.join(other_frame, on='id')",
        "df = src.join(prices, on='id', how='full')",
        "df = src.join(prices, on='id').join(prices, on='x')",
        "tmp = src.filter(pl.col('x') > 1)\ndf = tmp",
        "df = src.filter(",
        "import polars as pl",
        "df = 1",
        "df = df.sort('x')",
        "df = unknown.sort('x')",
        "df = src.with_columns(**exprs)",
        "df = src.with_columns(pl.col(name) * 2)",
        "df = src.with_columns(make_expr())",
        "df = src.with_columns(pl.col('x').alias(name))",
        "df = src.with_row_index(name)",
        "df = src.rename(mapping)",
        "df = src.rename({'x': new_name})",
        "df = src.join(on='id')",
        "df = src.join(load_prices(), on='id')",
        "df = src.join(pl.DataFrame(rows), on='id')",
        "df = src.join(pl.DataFrame({key: [1]}), on='id')",
        "df = src.join(prices, **options)",
        "df = src.join(prices, on='id', how=kind)",
        "df = src.join(prices, on=keys)",
        "df = src.join(prices, on=['id', 1])",
        "df = src.group_by('region')",
        "df = src.group_by(keys).agg(pl.col('x').sum())",
        "df = src.group_by('region', maintain_order=keep).agg(pl.len())",
        "df = src.group_by(band=pl.col('x') // 10).agg(pl.len())",
    ],
)
def test_carried_column_proof_refuses_programs_whose_rewrites_it_cannot_name(code: str) -> None:
    from haute._column_lineage import carried_column_proof

    assert carried_column_proof(code, ("src", "prices")) is None


@pytest.mark.parametrize(
    "code",
    [
        "factor = 2\ndf = src.with_columns(y=pl.col('x') * factor)\nfactor = 3",
        "factor: float = 2.0\ndf = src.with_columns(y=pl.col('x') * factor)",
        "factor = 2\nfactor *= 3\ndf = src.with_columns(y=pl.col('x') * factor)",
        "df = src.with_columns(y=pl.col('x') * 2)\nnote = 'priced'",
    ],
    ids=["plain", "annotated", "augmented", "after-the-frame"],
)
def test_carried_column_proof_skips_a_binding_no_frame_flows_into(code: str) -> None:
    from haute._column_lineage import carried_column_proof

    proof = carried_column_proof(code, ("src",))

    assert proof is not None
    assert proof.root_input == "src"
    assert proof.assigned == frozenset({"y"})


@pytest.mark.parametrize(
    "code",
    [
        # A binding that reads a frame.
        "n = src.height\ndf = src.with_columns(y=pl.lit(n))",
        "rows = df.filter(pl.col('x') > 0)\ndf = src",
        # A binding of an input or of ``df``.
        "src = 2\ndf = src.with_columns(y=pl.lit(1))",
        "df: int = 2\ndf = src.with_columns(y=pl.lit(1))",
        # A bound name used as a frame.
        "tmp = 1\ndf = tmp.with_columns(y=pl.lit(1))",
        "rates = load()\ndf = src.join(rates, on='id')",
        # Several targets or unpacking.
        "a = b = 1\ndf = src",
        "a, b = 1, 2\ndf = src",
    ],
)
def test_carried_column_proof_refuses_a_binding_that_touches_a_frame(code: str) -> None:
    from haute._column_lineage import carried_column_proof

    assert carried_column_proof(code, ("src",)) is None


def test_carried_column_proof_matches_executed_values() -> None:
    from haute._column_lineage import carried_column_proof

    src = pl.DataFrame({"x": [3, 1, 2], "y": ["a", "b", "c"], "s": [1.0, 2.0, 3.0]})
    code = (
        "df = src.filter(pl.col('x') > 1).with_columns((pl.col('s') * 10).alias('s'), "
        "z=pl.col('x') + 1).select(pl.exclude('x'), (pl.col('x') - 1).alias('x'))"
    )
    proof = carried_column_proof(code, ("src",))
    assert proof is not None
    output = _exec_user_code(code, ["src"], [src.lazy()]).collect()

    carried = [
        name for name in output.columns if name in src.columns and name not in proof.assigned
    ]
    assert carried == ["y"]
    source_rows = set(src.select(carried).iter_rows())
    assert all(row in source_rows for row in output.select(carried).iter_rows())


# ---------------------------------------------------------------------------
# Schema-resolved selectors (EXE-P05)
# ---------------------------------------------------------------------------

_SELECTOR_INPUTS = {"rows": frozenset({"id", "a", "big"})}
_SELECTOR_DTYPES = {"rows": {"id": pl.String(), "a": pl.Int64(), "big": pl.Float64()}}
_SELECTORS = frozenset({"cs"})


@pytest.mark.parametrize(
    ("code", "output", "demand"),
    [
        ("df = rows.select(pl.exclude('big'))", {"id", "a"}, {"id", "a"}),
        (
            "df = rows.with_columns(pl.all().fill_null(0)).select('a')",
            {"a"},
            {"id", "a", "big"},
        ),
        (
            "df = rows.filter(pl.all_horizontal(pl.exclude('id').is_not_null())).select('id')",
            {"id"},
            {"id", "a", "big"},
        ),
        ("df = rows.group_by('id').agg(pl.all().sum())", {"id", "a", "big"}, {"id", "a", "big"}),
        ("df = rows.select(pl.exclude('id').name.suffix('_x'))", {"a_x", "big_x"}, {"a", "big"}),
        ("df = rows.drop(pl.col('^b.*$'))", {"id", "a"}, {"id", "a"}),
        ("df = rows.unique(subset=pl.exclude('big')).select('big')", {"big"}, {"id", "a", "big"}),
        ("df = rows.sort(pl.exclude('big')).select('big')", {"big"}, {"id", "a", "big"}),
        ("df = rows.drop_nulls(pl.col('^a$')).select('id')", {"id"}, {"id", "a"}),
        ("df = rows.select(pl.col('^i.*$').str.to_uppercase())", {"id"}, {"id"}),
        (
            "df = rows.select(pl.sum_horizontal(pl.exclude('id')).alias('total'))",
            {"total"},
            {"a", "big"},
        ),
        (
            "df = rows.select(pl.sum_horizontal(pl.col('^a$'), pl.col('big')))",
            {"a"},
            {"a", "big"},
        ),
        ("df = rows.select(a='a')", {"a"}, {"a"}),
        ("df = rows.with_columns(a=pl.col('a'))", {"id", "a", "big"}, {"id", "a", "big"}),
    ],
)
def test_name_selectors_resolve_against_the_exact_input_columns(
    code: str, output: set[str], demand: set[str]
) -> None:
    result = analyze_polars_lineage(code, _SELECTOR_INPUTS)

    assert result.supported, result.reason
    assert result.exact_output_columns == output
    assert result.demands_by_input == {"rows": demand}

    frame = pl.DataFrame({"id": ["x", "y", "x"], "a": [1, None, 3], "big": [1.5, 2.5, None]})
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    kept = [column for column in frame.columns if column in result.demands_by_input["rows"]]
    projected = _exec_user_code(code, ["rows"], (frame.select(kept).lazy(),)).collect()
    assert_frame_equal(projected, full, check_row_order=False)


def test_a_computed_selector_expression_keeps_its_argument_references() -> None:
    inputs = {"rows": frozenset({"a", "fill"})}

    filled = analyze_polars_lineage(
        "df = rows.select(pl.exclude('fill').fill_null(pl.col('fill')))", inputs
    )
    nested = analyze_polars_lineage(
        "df = rows.select(pl.exclude('fill').fill_null(pl.exclude('a')))", inputs
    )
    bare_string = analyze_polars_lineage(
        "df = rows.select(pl.exclude('cap').clip(upper_bound='cap'))",
        {"rows": frozenset({"a", "cap"})},
    )
    explicit_bare_string = analyze_polars_lineage(
        "df = rows.select(pl.col('a').clip(upper_bound='cap'))",
        {"rows": frozenset({"a", "cap"})},
    )

    assert filled.supported
    assert filled.exact_output_columns == {"a"}
    assert filled.demands_by_input == {"rows": {"a", "fill"}}
    assert (nested.supported, nested.reason) == (False, "selector_nested")
    assert (bare_string.supported, bare_string.reason) == (False, "dynamic_select")
    assert (explicit_bare_string.supported, explicit_bare_string.reason) == (
        False,
        "dynamic_select",
    )


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("df = rows.select(pl.col('^a$').alias(name))", "dynamic_select"),
        ("df = rows.select((pl.col('^a.*$') * 2).alias(name))", "dynamic_select"),
        ("df = rows.select((-pl.col('^a.*$')).alias(name))", "dynamic_select"),
        ("df = rows.select(x=pl.col('^a$').name.suffix('_s'))", "dynamic_select"),
        (
            "df = rows.select(pl.sum_horizontal(pl.struct('a'), pl.exclude('id')))",
            "dynamic_select",
        ),
        (
            "df = rows.select(pl.sum_horizontal("
            "pl.when(pl.col('a') > 1).then(1).otherwise(0), pl.exclude('id')))",
            "dynamic_select",
        ),
        ("df = rows.select(pl.col('^a$'), 'a')", "dynamic_select"),
        ("df = rows.select(pl.col('^a.*$') > 1)", "selector_nested"),
        ("df = rows.select((pl.col('^a.*$') > 1).alias('x'))", "selector_nested"),
        ("df = rows.filter(pl.exclude('id') > pl.col(name))", "dynamic_filter"),
        ("df = rows.sort(pl.col('^zzz$'))", "dynamic_sort"),
        ("df = rows.group_by('id').agg(pl.exclude('id').alias(name))", "dynamic_aggregate"),
        (
            "df = rows.group_by('id').agg(x=pl.exclude('id').name.suffix('_s'))",
            "dynamic_aggregate",
        ),
        (
            "df = rows.group_by('id').agg(pl.col('^a$'), a=pl.col('big').sum())",
            "ambiguous_aggregate_output",
        ),
    ],
)
def test_selector_expressions_whose_outputs_cannot_be_named_fail_closed(
    code: str, reason: str
) -> None:
    result = analyze_polars_lineage(code, _SELECTOR_INPUTS)

    assert (result.supported, result.reason) == (False, reason)


def test_dtype_selectors_read_dtypes_carried_through_joins_and_row_indexes() -> None:
    frame = pl.DataFrame({"id": ["x", "y"], "a": [1, 2], "big": [1.5, 2.5]})
    other = pl.DataFrame({"id": ["x", "y"], "a": [1.0, 2.0], "z": [True, False]})
    inputs = {**_SELECTOR_INPUTS, "other": frozenset(other.columns)}
    dtypes = {**_SELECTOR_DTYPES, "other": dict(other.schema)}
    joined = "df = rows.join(other, on='id').select(cs.numeric())"
    indexed = "df = rows.with_row_index('i').select(cs.integer())"

    join_result = analyze_polars_lineage(
        joined, inputs, input_dtypes=dtypes, selector_aliases=_SELECTORS
    )
    right_unknown = analyze_polars_lineage(
        joined, inputs, input_dtypes=_SELECTOR_DTYPES, selector_aliases=_SELECTORS
    )
    index_result = analyze_polars_lineage(
        indexed, _SELECTOR_INPUTS, input_dtypes=_SELECTOR_DTYPES, selector_aliases=_SELECTORS
    )

    assert join_result.supported, join_result.reason
    executed_join = frame.lazy().join(other.lazy(), on="id").select(cs.numeric())
    assert join_result.exact_output_columns == set(executed_join.collect_schema().names())
    assert join_result.demands_by_input == {"rows": {"id", "a", "big"}, "other": {"id", "a"}}
    assert (right_unknown.supported, right_unknown.reason) == (False, "selector_dtypes_unknown")
    assert index_result.supported, index_result.reason
    executed_index = frame.lazy().with_row_index("i").select(cs.integer())
    assert index_result.exact_output_columns == set(executed_index.collect_schema().names())
    assert index_result.demands_by_input == {"rows": {"a"}}


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.group_by('id').agg(total=pl.col('a').sum()).select(cs.string())",
        "df = rows.unpivot(index='id').select(cs.string())",
    ],
)
def test_dtype_selectors_after_computed_dtypes_need_a_schema(code: str) -> None:
    result = analyze_polars_lineage(
        code, _SELECTOR_INPUTS, input_dtypes=_SELECTOR_DTYPES, selector_aliases=_SELECTORS
    )

    assert (result.supported, result.reason) == (False, "selector_dtypes_unknown")


def test_dtype_selectors_need_every_input_dtype() -> None:
    code = "df = rows.select(cs.numeric())"

    with_dtypes = analyze_polars_lineage(
        code, _SELECTOR_INPUTS, input_dtypes=_SELECTOR_DTYPES, selector_aliases=_SELECTORS
    )
    names_only = analyze_polars_lineage(code, _SELECTOR_INPUTS, selector_aliases=_SELECTORS)
    computed_first = analyze_polars_lineage(
        "df = rows.with_columns(z=pl.col('a') * 2).select(cs.numeric())",
        _SELECTOR_INPUTS,
        input_dtypes=_SELECTOR_DTYPES,
        selector_aliases=_SELECTORS,
    )
    without_alias = analyze_polars_lineage(code, _SELECTOR_INPUTS, input_dtypes=_SELECTOR_DTYPES)

    assert with_dtypes.supported
    assert with_dtypes.demands_by_input == {"rows": {"a", "big"}}
    assert (names_only.supported, names_only.reason) == (False, "selector_dtypes_unknown")
    assert (computed_first.supported, computed_first.reason) == (False, "selector_dtypes_unknown")
    assert not without_alias.supported
    assert without_alias.reason != "lineage_proven"


def test_carried_dtypes_let_a_dtype_selector_follow_value_preserving_steps() -> None:
    result = analyze_polars_lineage(
        "df = rows.filter(pl.col('a') > 0).rename({'big': 'large'}).select(cs.float())",
        _SELECTOR_INPUTS,
        input_dtypes=_SELECTOR_DTYPES,
        selector_aliases=_SELECTORS,
    )

    assert result.supported, result.reason
    assert result.exact_output_columns == {"large"}
    assert result.demands_by_input == {"rows": {"a", "big"}}


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.select(pl.nth(0))",
        "df = rows.select(pl.sum_horizontal(pl.exclude('id')))",
    ],
)
def test_order_dependent_selector_use_stays_unsupported(code: str) -> None:
    result = analyze_polars_lineage(code, _SELECTOR_INPUTS)

    assert (result.supported, result.reason) == (False, "selector_order_unknown")


def test_a_horizontal_helper_named_by_an_explicit_first_argument_reads_its_selector() -> None:
    result = analyze_polars_lineage(
        "df = rows.select(pl.sum_horizontal(pl.col('a'), pl.exclude('id', 'a')))",
        _SELECTOR_INPUTS,
    )

    assert result.supported, result.reason
    assert result.exact_output_columns == {"a"}
    assert result.demands_by_input == {"rows": {"a", "big"}}


@pytest.mark.parametrize(
    "code",
    [
        "df = rows.select(~pl.all())",
        "df = rows.select(pl.all() - pl.col('a'))",
    ],
)
def test_value_operations_over_a_selector_are_computations(code: str) -> None:
    result = analyze_polars_lineage(code, _SELECTOR_INPUTS)

    assert result.supported, result.reason
    assert result.exact_output_columns == {"id", "a", "big"}
    assert result.demands_by_input["rows"] >= {"id", "a", "big"}


def test_carried_proof_distinguishes_value_operations_from_pure_selections() -> None:
    from haute._column_lineage import carried_column_proof

    columns = {"src": ["id", "a", "b"]}
    negated = carried_column_proof("df = src.select(~pl.all())", ("src",), input_columns=columns)
    complement = carried_column_proof(
        "df = src.with_columns(~cs.numeric())",
        ("src",),
        input_columns=columns,
        selector_aliases=frozenset({"cs"}),
    )

    assert negated is not None
    assert negated.assigned == {"id", "a", "b"}
    assert complement is not None
    assert complement.assigned == frozenset()


def test_carried_proof_expands_a_selector_over_join_suffixed_names() -> None:
    from haute._column_lineage import carried_column_proof

    proof = carried_column_proof(
        "df = left.join(right, on='id').with_columns(pl.col('^a_right$').name.suffix('_x'))",
        ("left", "right"),
        input_columns={"left": ["id", "a", "a_right_x"], "right": ["id", "a"]},
    )
    unknown_suffix = carried_column_proof(
        "df = left.join(right, on='id', suffix=tag).with_columns(pl.col('^a.*$') * 2)",
        ("left", "right"),
        input_columns={"left": ["id", "a"], "right": ["id", "a"]},
    )

    assert proof is not None
    assert "a_right_x" in proof.assigned
    assert unknown_suffix is None


def test_carried_proof_expands_a_dtype_selector_only_over_known_dtypes() -> None:
    from haute._column_lineage import carried_column_proof

    columns = {"src": ["x", "s"]}
    dtypes = {"src": {"x": pl.Int64(), "s": pl.String()}}
    code = "df = src.with_columns(cs.numeric() * 2)"

    proof = carried_column_proof(
        code, ("src",), input_columns=columns, input_dtypes=dtypes, selector_aliases=_SELECTORS
    )

    assert proof is not None
    assert proof.assigned == {"x"}
    assert (
        carried_column_proof(code, ("src",), input_columns=columns, selector_aliases=_SELECTORS)
        is None
    )
    for unexpandable in ("cs.by_name('missing') * 2", "pl.col('^(x$') * 2"):
        assert (
            carried_column_proof(
                f"df = src.with_columns({unexpandable})",
                ("src",),
                input_columns=columns,
                selector_aliases=_SELECTORS,
            )
            is None
        )


def test_carried_proof_needs_schemas_for_a_computed_selector() -> None:
    from haute._column_lineage import carried_column_proof

    code = "df = src.with_columns(pl.exclude('id') * 2)"

    assert carried_column_proof(code, ("src",)) is None
    proof = carried_column_proof(code, ("src",), input_columns={"src": ["id", "a", "b"]})
    assert proof is not None
    assert proof.assigned == {"a", "b"}


@pytest.mark.parametrize(
    ("expression", "supported"),
    [
        ("pl.col('^a.*$').fill_null(0).name.suffix('_f')", True),
        ("pl.exclude('id').cast(pl.Float64).name.prefix('p_')", True),
        ("pl.col('^a$').alias('x')", True),
        ("pl.exclude('id').name.suffix('_s')", True),
        ("pl.col('^a$').name.suffix('_x').cast(pl.Int64)", False),
        ("pl.col('^a$').alias('x').fill_null(0)", False),
        ("pl.col('^a.*$').name.keep()", False),
        ("(pl.col('^a.*$') * 2).alias('only')", False),
    ],
)
def test_selector_output_names_match_the_columns_polars_emits(
    expression: str, supported: bool
) -> None:
    schema = pl.Schema({"id": pl.String, "a": pl.Int64, "a2": pl.Float64})
    code = f"df = rows.select({expression})"

    result = analyze_polars_lineage(code, {"rows": frozenset(schema.names())})

    assert result.supported is supported, result.reason
    if not supported:
        assert result.reason == "dynamic_select"
    if supported:
        polars_columns = (
            _exec_user_code(code, ["rows"], (pl.LazyFrame(schema=schema),)).collect_schema().names()
        )
        assert result.exact_output_columns == set(polars_columns)
        assert not any("\x00" in column for column in result.exact_output_columns or ())


def test_carried_proof_refuses_a_selector_renamed_before_its_last_step() -> None:
    from haute._column_lineage import carried_column_proof

    columns = {"src": ["a", "x"]}

    assert (
        carried_column_proof(
            "df = src.with_columns(pl.col('^a$').alias('x').fill_null(0))",
            ("src",),
            input_columns=columns,
        )
        is None
    )
    assert (
        carried_column_proof(
            "df = src.with_columns(pl.col('^a$').name.suffix('_x').cast(pl.Int64))",
            ("src",),
            input_columns=columns,
        )
        is None
    )
    renamed_last = carried_column_proof(
        "df = src.with_columns(pl.col('^a$').fill_null(0).alias('x'))",
        ("src",),
        input_columns=columns,
    )
    assert renamed_last is not None
    assert renamed_last.assigned == {"x"}


@pytest.mark.parametrize(
    ("code", "assigned"),
    [
        ("df = src.with_columns(pl.col(['a']).fill_null(0))", {"a"}),
        ("df = src.with_columns(pl.col(['a', 'x']) * 2)", {"a", "x"}),
        ("df = src.with_columns(pl.col('a', 'x') * 2)", {"a", "x"}),
        ("df = src.with_columns(pl.col(('a', 'x')).cast(pl.Float64))", {"a", "x"}),
        ("df = src.with_columns(-pl.col(['a', 'x']))", {"a", "x"}),
        (
            "df = src.with_columns(pl.col(['a', 'x']).fill_null(0).name.suffix('_f'))",
            {"a_f", "x_f"},
        ),
        ("df = src.with_columns(pl.col(['a']).fill_null(0).alias('z'))", {"z"}),
        ("df = src.select(pl.col(['a', 'x']), 'y')", set()),
    ],
)
def test_carried_proof_names_the_columns_a_literal_name_list_writes(
    code: str, assigned: set[str]
) -> None:
    from haute._column_lineage import carried_column_proof

    src = pl.DataFrame({"a": [1, None], "x": [2.0, 3.0], "y": ["p", "q"]})
    proof = carried_column_proof(code, ("src",))

    assert proof is not None
    assert proof.assigned == assigned
    output = _exec_user_code(code, ["src"], [src.lazy()]).collect()
    for name in output.columns:
        if name not in proof.assigned:
            assert output[name].equals(src[name], check_dtypes=True), name


@pytest.mark.parametrize(
    ("code", "whole_groups"),
    [
        ("df = src.group_by('k').agg(pl.col('x').sum())", True),
        ("df = src.sort('x').with_columns(y=pl.col('x') * 2).group_by('k').agg(pl.len())", True),
        ("df = src.filter(pl.col('x') > 0).group_by('k').agg(pl.len())", False),
        ("df = src.unique().group_by('k').agg(pl.len())", False),
        ("df = src.head(5).group_by('k').agg(pl.len())", False),
        ("df = src.select('k', 'x').group_by('k').agg(pl.len())", False),
        ("df = src.join(other, on='k').group_by('k').agg(pl.len())", False),
        ("df = src.group_by('k').agg(pl.len()).group_by('k').agg(pl.len())", False),
        # Every key carried to the output names the group; one lost afterwards does not.
        ("df = src.group_by(['k', 'j']).agg(pl.len()).select(['k', 'j', 'len'])", True),
        ("df = src.group_by(['k', 'j']).agg(pl.len()).select(['k', 'len'])", False),
        ("df = src.group_by(['k', 'j']).agg(pl.len()).drop('j')", False),
        ("df = src.group_by(['k', 'j']).agg(pl.len()).with_columns(j=pl.lit(0))", False),
        ("df = src.group_by(['k', 'j']).agg(pl.len()).rename({'j': 'peril'})", False),
    ],
)
def test_carried_proof_says_whether_its_grouping_reads_every_input_row(
    code: str, whole_groups: bool
) -> None:
    from haute._column_lineage import carried_column_proof

    proof = carried_column_proof(code, ("src", "other"))

    assert proof is not None
    assert proof.whole_groups is whole_groups


@pytest.mark.parametrize(
    "code",
    [
        # A ``.name`` step before the last one renames what the list names.
        "df = src.with_columns(pl.col(['a']).name.suffix('_z').fill_null(0))",
        "df = src.with_columns(pl.col(['a']).name.keep())",
        # A regex, wildcard, or computed entry names no fixed column.
        "df = src.with_columns(pl.col(['^a.*$']) * 2)",
        "df = src.with_columns(pl.col(['a', '*']) * 2)",
        "df = src.with_columns(pl.col(['a', name]) * 2)",
        "df = src.with_columns(pl.col([]) * 2)",
    ],
)
def test_carried_proof_refuses_a_name_list_it_cannot_name(code: str) -> None:
    from haute._column_lineage import carried_column_proof

    assert carried_column_proof(code, ("src",)) is None


@pytest.mark.parametrize(
    ("code", "demanded", "added", "demand"),
    [
        ("df = rows.with_columns(pl.col(['a']).fill_null(0))", {"a"}, set(), {"a"}),
        ("df = rows.with_columns(pl.col(['a', 'x']) * 2)", {"a"}, set(), {"a", "x"}),
        ("df = rows.with_columns(pl.col('a', 'x') * 2)", {"x"}, set(), {"a", "x"}),
        ("df = rows.with_columns(pl.col(('a', 'x')).cast(pl.Float64))", {"a"}, set(), {"a", "x"}),
        ("df = rows.with_columns(-pl.col(['a', 'x']))", {"x", "w"}, set(), {"a", "x", "w"}),
        (
            "df = rows.with_columns(pl.col(['a', 'x']).fill_null(pl.col('w')))",
            {"a"},
            set(),
            {"a", "x", "w"},
        ),
        (
            "df = rows.with_columns(pl.col(['a', 'x']).fill_null(0).name.suffix('_f'))",
            {"a_f"},
            {"a_f", "x_f"},
            {"a", "x"},
        ),
        ("df = rows.with_columns(pl.col(['a']).fill_null(0).alias('z'))", {"z"}, {"z"}, {"a"}),
        ("df = rows.with_columns(z=pl.col(['a']).fill_null(0))", {"z"}, {"z"}, {"a"}),
        ("df = rows.with_columns(pl.col(['a', 'x']))", {"w"}, set(), {"a", "x", "w"}),
    ],
)
def test_a_computation_over_a_literal_name_list_has_exact_lineage(
    code: str, demanded: set[str], added: set[str], demand: set[str]
) -> None:
    frame = pl.DataFrame({"a": [1, None], "x": [2.0, None], "w": [5, 6], "unused": ["p", "q"]})

    exact = analyze_polars_lineage(code, {"rows": frozenset(frame.columns)})
    narrowed = analyze_polars_lineage(code, {"rows": None}, demanded)

    assert exact.supported
    full = _exec_user_code(code, ["rows"], (frame.lazy(),)).collect()
    assert exact.exact_output_columns == frozenset(full.columns) == set(frame.columns) | added
    assert narrowed.supported
    assert narrowed.demands_by_input == {"rows": frozenset(demand)}
    projected = _exec_user_code(code, ["rows"], (frame.select(sorted(demand)).lazy(),)).collect()
    assert_frame_equal(projected.select(sorted(demanded)), full.select(sorted(demanded)))


def test_a_listed_name_fill_null_narrows_an_unknown_input() -> None:
    # The motor demo's fill_na node: before this was proven, every node above
    # it read full width and the preview warned that projection was limited.
    code = (
        "df = rows\n"
        "df = df.with_columns(pl.col(['SaleFlag']).fill_null(0))\n"
        "df = df.with_columns((pl.col('premium')).alias('BurnCost'))\n"
    )

    result = analyze_polars_lineage(code, {"rows": None}, {"quote_id", "SaleFlag", "BurnCost"})

    assert result.supported
    assert result.demands_by_input == {"rows": frozenset({"quote_id", "SaleFlag", "premium"})}


@pytest.mark.parametrize(
    "expression",
    [
        # Several listed names cannot share one output name.
        "pl.col(['a', 'x']).alias('z')",
        "z=pl.col(['a', 'x'])",
        "pl.col(['a', 'a']) * 2",
        # A ``.name`` step before the last one renames what the list names.
        "pl.col(['a']).name.suffix('_z').fill_null(0)",
        "pl.col(['a']).name.keep()",
        # A regex, wildcard, computed, or missing entry names no fixed column.
        "pl.col(['^a.*$']) * 2",
        "pl.col(['a', '*']) * 2",
        "pl.col(['a', helper]) * 2",
        "pl.col([]) * 2",
        # The list is not the root, or another multi-column input joins it.
        "2 * pl.col(['a', 'x'])",
        "pl.col(['a', 'x']) * pl.col(['w', 'a'])",
        "pl.col('a').over(pl.col(['x', 'w']))",
        "pl.sum_horizontal(pl.col(['a', 'w']))",
    ],
)
def test_a_literal_name_list_the_model_cannot_name_fails_closed(expression: str) -> None:
    code = f"helper = 'x'\ndf = rows.with_columns({expression})"

    result = analyze_polars_lineage(code, {"rows": frozenset({"a", "x", "w"})})

    assert not result.supported
    assert result.reason == "dynamic_with_columns"


def test_cardinality_does_not_need_selector_output_names() -> None:
    renamed = analyze_polars_cardinality(
        "df = rows.sort('a').with_columns(pl.col('^a$').alias('x').fill_null(0))", {"rows": 5}
    )
    module = analyze_polars_cardinality(
        "df = rows.sort('a').with_columns(cs.numeric().fill_null(0))",
        {"rows": 5},
        selector_aliases=frozenset({"cs"}),
    )
    without_alias = analyze_polars_cardinality(
        "df = rows.with_columns(cs.numeric().fill_null(0))", {"rows": 5}
    )
    unnamed_keyword = analyze_polars_cardinality(
        "df = rows.select(['a', 'id'], pl.all(), x=pl.col('^a$').alias('y'))", {"rows": 5}
    )

    assert renamed.supported, renamed.reason
    assert renamed.output_upper_bound == 5
    assert unnamed_keyword.supported, unnamed_keyword.reason
    assert unnamed_keyword.output_upper_bound == 5
    assert module.supported, module.reason
    assert module.output_upper_bound == 5
    assert not without_alias.supported


def test_carried_proof_reports_the_input_an_input_mapping_alias_stands_for() -> None:
    from haute._column_lineage import carried_column_proof

    proof = carried_column_proof(
        "df = raw_rows.join(scores, on='id').with_columns(y=pl.col('value') * 2)",
        ("Edge_Join_3", "scores"),
        input_aliases={"raw_rows": "Edge_Join_3"},
    )
    implicit = carried_column_proof(
        "df = df.filter(pl.col('value') > 0)",
        ("Edge_Join_3",),
        input_aliases={"raw_rows": "Edge_Join_3"},
    )

    assert proof is not None
    assert proof.root_input == "Edge_Join_3"
    assert proof.join_keys == {"scores": frozenset({"id"})}
    assert implicit is not None
    assert implicit.root_input == "Edge_Join_3"


@pytest.mark.parametrize(
    ("code", "column", "reads"),
    [
        ("df = src.select('d', (pl.col('n') + 1).alias('n'))", "n", {"n"}),
        ("df = src.filter(pl.col('d') == 'x').with_columns(m=pl.col('n') * 2)", "m", {"n"}),
        ("df = src.sort('d').rename({'n': 'k'})", "k", {"n"}),
        ("df = src.group_by('d').agg(pl.col('n').sum().alias('total'))", "total", {"n"}),
        ("df = src.with_columns(pl.col('d').alias('n'))", "n", {"d"}),
        ("df = src.fill_null(pl.col('d')).select(pl.col('n').alias('r'))", "r", {"n", "d"}),
        ("df = src.fill_null(0).select(pl.col('n').alias('r'))", "r", {"n"}),
    ],
)
def test_value_dependencies_name_only_what_a_column_is_computed_from(
    code: str, column: str, reads: set[str]
) -> None:
    """EXE-08: a column's value dependencies leave out what execution reads to evaluate
    other expressions or choose rows; what it reads to run is still the default."""
    inputs = {"src": frozenset({"n", "d"})}
    value = analyze_polars_lineage(code, inputs, {column}, value_dependencies=True)
    executed = analyze_polars_lineage(code, inputs, {column})

    assert value.supported, value.reason
    assert value.demands_by_input["src"] == frozenset(reads)
    assert value.demands_by_input["src"] <= executed.demands_by_input["src"]


def test_a_join_s_value_dependencies_leave_out_its_keys() -> None:
    """EXE-08: a computed column after a join comes from its own side's columns; the join
    keys are what executing the join reads, not what the column holds."""
    inputs = {"left": frozenset({"n", "d"}), "right": frozenset({"d", "x"})}
    code = (
        "df = left.join(right, on='d', how='left', validate='m:1')"
        ".select((pl.col('n') + 1).alias('n'), pl.col('x'))"
    )

    value = analyze_polars_lineage(code, inputs, {"n"}, value_dependencies=True)
    executed = analyze_polars_lineage(code, inputs, {"n"})

    assert value.supported, value.reason
    assert dict(value.demands_by_input) == {"left": frozenset({"n"}), "right": frozenset()}
    assert executed.demands_by_input["left"] >= {"n", "d"}


def test_a_column_fill_null_fills_from_another_is_recomputed() -> None:
    """A ``fill_null`` from a column can give every column that column's values."""
    result = analyze_polars_lineage(
        "df = src.fill_null(pl.col('d'))", {"src": frozenset({"n", "d"})}
    )

    assert result.supported, result.reason
    assert result.recomputed_columns >= {"n", "d"}


def test_a_left_column_named_like_the_right_key_comes_from_the_left() -> None:
    """With keys of different names, a left column named like the right key is the one
    Polars keeps, so its value never comes from the right key."""
    inputs = {"left": frozenset({"lookup_key", "id"}), "right": frozenset({"id", "x"})}
    code = (
        "df = left.join(right, left_on='lookup_key', right_on='id', how='left', "
        "validate='m:1').select(pl.col('id').alias('result'))"
    )

    value = analyze_polars_lineage(code, inputs, {"result"}, value_dependencies=True)

    assert value.supported, value.reason
    assert dict(value.demands_by_input) == {"left": frozenset({"id"}), "right": frozenset()}
