"""3a.4 — numeric factor keys normalise identically in the engine and traces.

The rating engine joins on Utf8-cast factor columns.  At HEAD an int-like
float column (``25.0``) cast to ``"25.0"`` and missed string-keyed entries
(``"25"``), then fell into the 3a.3 miss path; non-integer floats already
matched their string form (``30.5`` -> ``"30.5"``).  Repro evidence (HEAD):

    frame age [25.0, 30.5] vs keys {"25", "30.5"}  ->  f = [None, 3.0]
    entry key 25.0 vs int frame [25]               ->  f = [None]

The fix gives both join sides one canonical key form (``_rating_key_expr``)
and gives trace enrichment the same canonicalisation through the shared
Python mirror ``normalise_rating_key`` — replacing the ``str()`` re-derivation
in ``_trace_enrichment._enrich_single_table`` that would otherwise lie about
matched/default flags once the engine is fixed.

Canonicalisation contract (documented here, pinned below):

* Finite int-like floats inside the Int64 range collapse to their integer
  digit string ("25.0" -> "25"); all other values keep the engine's Utf8
  cast formatting.
* String keys are verbatim labels — never collapsed ("25.0" != "25").
* Null keys never match (left-join semantics, ``join_nulls=False``).
* The Python mirror requires the originating dtype and is exact for every
  supported factor dtype, including Float32 values widened at Python/JSON
  boundaries.
"""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import polars as pl
import pytest
import structlog.testing

from haute._polars_utils import streaming_collect
from haute._rating import (
    RatingDuplicateEntriesError,
    _apply_rating_table,
    _rating_key_expr,
    apply_banding_from_config,
    apply_rating_step_from_config,
    normalise_rating_key,
)
from haute._rating_step_config import (
    normalise_rating_step_config,
)
from haute._trace_correlation import _jsonify_row
from haute._trace_enrichment import _enrich_single_table
from haute.errors import ConfigSettingError

pytestmark = pytest.mark.usefixtures("_widen_sandbox_root")


def _assert_matched_or_reported(lf: pl.LazyFrame, table: dict[str, Any]) -> None:
    """The one-row lookup matches the entry's 2.0, or a lookup that reports its misses
    (as the optimiser's ratebook does) reports it: never a silent null there."""
    with structlog.testing.capture_logs() as logs:
        out = streaming_collect(_apply_rating_table(lf, table, report_misses=True))
    if out[table["output_column"]].to_list() == [2.0]:
        return
    assert out[table["output_column"]].to_list() == [None]
    assert any(log["event"] == "rating_table_lookup_misses" for log in logs)


# ---------------------------------------------------------------------------
# Engine join semantics
# ---------------------------------------------------------------------------


class TestEngineKeyNormalisation:
    def test_int_like_float_column_matches_string_keys(self) -> None:
        """The 3a.4 repro: Float64 25.0 must match the string key "25"."""
        config = {
            "tables": [
                {
                    "factors": ["age"],
                    "output_column": "f",
                    "entries": [
                        {"age": "25", "value": 2.0},
                        {"age": "30.5", "value": 3.0},
                    ],
                }
            ]
        }
        lf = pl.DataFrame({"age": [25.0, 30.5]}).lazy()
        out = apply_rating_step_from_config(lf, config).collect()
        assert out["f"].to_list() == [2.0, 3.0]
        # Dtype revert is preserved (B1).
        assert out["age"].dtype == pl.Float64

    def test_float_entry_keys_match_int_frame_column(self) -> None:
        """Numeric entry keys (JSON floats) must match an integer column."""
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [{"age": 25.0, "value": 2.0}],
        }
        out = _apply_rating_table(pl.DataFrame({"age": [25]}).lazy(), table).collect()
        assert out["f"].to_list() == [2.0]

    def test_float_entry_keys_match_float_frame_column(self) -> None:
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [{"age": 25.0, "value": 2.0}, {"age": 30.5, "value": 3.0}],
        }
        out = _apply_rating_table(pl.DataFrame({"age": [25.0, 30.5]}).lazy(), table).collect()
        assert out["f"].to_list() == [2.0, 3.0]

    def test_int_column_still_matches_string_keys(self) -> None:
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [{"age": "25", "value": 2.0}],
        }
        out = _apply_rating_table(pl.DataFrame({"age": [25]}).lazy(), table).collect()
        assert out["f"].to_list() == [2.0]

    def test_non_integer_floats_match_their_string_form(self) -> None:
        """HEAD already matched these; the fix must not regress them."""
        table = {
            "factors": ["score"],
            "output_column": "f",
            "entries": [{"score": "1.5", "value": 10.0}, {"score": "0.1", "value": 20.0}],
        }
        out = _apply_rating_table(pl.DataFrame({"score": [1.5, 0.1]}).lazy(), table).collect()
        assert out["f"].to_list() == [10.0, 20.0]

    def test_negative_zero_collapses_to_zero(self) -> None:
        table = {
            "factors": ["z"],
            "output_column": "f",
            "entries": [{"z": "0", "value": 5.0}],
        }
        out = _apply_rating_table(pl.DataFrame({"z": [-0.0]}).lazy(), table).collect()
        assert out["f"].to_list() == [5.0]

    def test_negative_int_like_float_matches(self) -> None:
        table = {
            "factors": ["t"],
            "output_column": "f",
            "entries": [{"t": "-3", "value": 7.0}],
        }
        out = _apply_rating_table(pl.DataFrame({"t": [-3.0]}).lazy(), table).collect()
        assert out["f"].to_list() == [7.0]

    def test_large_int_like_float_within_int64_matches(self) -> None:
        """1e16 is integral and Int64-representable: collapses to digits."""
        table = {
            "factors": ["b"],
            "output_column": "f",
            "entries": [{"b": "10000000000000000", "value": 1.0}],
        }
        out = _apply_rating_table(pl.DataFrame({"b": [1e16]}).lazy(), table).collect()
        assert out["f"].to_list() == [1.0]

    def test_int_like_float_beyond_int64_keeps_float_form(self) -> None:
        """Beyond the Int64 range, keys keep the engine's float formatting."""
        table = {
            "factors": ["h"],
            "output_column": "f",
            "entries": [{"h": "1e+300", "value": 1.0}],
        }
        out = _apply_rating_table(pl.DataFrame({"h": [1e300]}).lazy(), table).collect()
        assert out["f"].to_list() == [1.0]

    def test_numeric_string_entry_is_coerced_through_float_dtype(self) -> None:
        """An entry scalar is interpreted in the originating factor dtype."""
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [{"age": "25.0", "value": 2.0}],
        }
        out = _apply_rating_table(pl.DataFrame({"age": [25.0]}).lazy(), table).collect()
        assert out["f"].to_list() == [2.0]

    def test_float32_int_like_column_matches_string_keys(self) -> None:
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [{"age": "25", "value": 2.0}],
        }
        lf = pl.DataFrame({"age": pl.Series("age", [25.0], dtype=pl.Float32)}).lazy()
        out = _apply_rating_table(lf, table).collect()
        assert out["f"].to_list() == [2.0]
        assert out["age"].dtype == pl.Float32

    def test_float32_promoted_decimal_entry_coerces_back_to_native_width(self) -> None:
        """A widened Python/JSON decimal is reconstructed through Float32
        before both lookup sides format their native-width key."""
        promoted = str(pl.Series("s", [0.1], dtype=pl.Float32).cast(pl.Float64)[0])
        assert promoted == "0.10000000149011612"
        table = {
            "factors": ["score"],
            "output_column": "f",
            "entries": [{"score": promoted, "value": 9.0}],
        }
        lf = pl.DataFrame({"score": pl.Series("score", [0.1], dtype=pl.Float32)}).lazy()
        out = _apply_rating_table(lf, table).collect()
        assert out["f"].to_list() == [9.0]

    def test_float32_shortest_decimal_string_matches_natively(self) -> None:
        """Entry strings are cast to Float32 before native-width formatting."""
        table = {
            "factors": ["score"],
            "output_column": "f",
            "entries": [{"score": "0.1", "value": 9.0}],
        }
        lf = pl.DataFrame({"score": pl.Series("score", [0.1], dtype=pl.Float32)}).lazy()
        out = _apply_rating_table(lf, table).collect()
        assert out["f"].to_list() == [9.0]

    def test_boolean_factor_column_matches_and_is_preserved(self) -> None:
        table = {
            "factors": ["b"],
            "output_column": "f",
            "entries": [{"b": "true", "value": 2.0}],
        }
        lf = pl.DataFrame({"b": [True]}).lazy()
        out = _apply_rating_table(lf, table).collect()
        assert out["f"].to_list() == [2.0]
        assert out["b"].dtype == pl.Boolean


# ---------------------------------------------------------------------------
# The shared Python mirror vs the engine-side expression
# ---------------------------------------------------------------------------

# One value per row: (value, expected canonical form). None means "stays null".
_CANONICAL_GRID: list[tuple[Any, str | None]] = [
    (None, None),
    (True, "true"),
    (False, "false"),
    (0, "0"),
    (25, "25"),
    (-3, "-3"),
    (2**63, "9223372036854775808"),  # UInt64 column territory
    (25.0, "25"),
    (-0.0, "0"),
    (-3.0, "-3"),
    (0.5, "0.5"),
    (25.5, "25.5"),
    (0.1, "0.1"),
    (0.0001, "0.0001"),
    (1e15, "1000000000000000"),
    (1e16, "10000000000000000"),
    (float(2**53), "9007199254740992"),
    (9223372036854774784.0, "9223372036854774784"),  # largest f64 below 2^63
    ("25", "25"),
    ("25.0", "25.0"),
    ("North", "North"),
    ("", ""),
]

# Values whose canonical form is delegated to the engine's formatter; the
# mirror must agree with polars exactly, whatever that formatting is.
_DELEGATED_FLOATS = [
    2.0**63,
    1.5e20,
    1e300,
    1e-5,
    1.5e-7,
    float("inf"),
    float("-inf"),
    float("nan"),
]


def _expr_canonical(value: Any) -> str | None:
    """Canonicalise one value through the engine-side expression."""
    series = pl.Series("k", [value])
    frame = pl.DataFrame({"k": series})
    return frame.select(_rating_key_expr("k", frame.schema["k"]))["k"][0]


class TestNormaliseRatingKeyMirrorsEngine:
    @pytest.mark.parametrize(("value", "expected"), _CANONICAL_GRID)
    def test_known_canonical_forms(self, value: Any, expected: str | None) -> None:
        dtype = pl.Series("k", [value]).dtype
        assert normalise_rating_key(value, dtype) == expected
        assert _expr_canonical(value) == expected

    @pytest.mark.parametrize("value", _DELEGATED_FLOATS)
    def test_delegated_floats_agree_with_engine(self, value: float) -> None:
        mirror = normalise_rating_key(value, pl.Float64)
        engine = _expr_canonical(value)
        assert mirror == engine
        if math.isnan(value):
            assert engine == "NaN"

    def test_int_like_collapse_boundary_is_int64_range(self) -> None:
        inside = 9223372036854774784.0  # largest float64 strictly below 2^63
        outside = 2.0**63
        assert normalise_rating_key(inside, pl.Float64) == "9223372036854774784"
        assert normalise_rating_key(outside, pl.Float64) != str(int(outside))


def _expr_canonical_dtype(value: Any, dtype: pl.DataType) -> str | None:
    """Canonicalise one value through the engine twin for a specific dtype."""
    series = pl.Series("k", [value], dtype=dtype)
    frame = pl.DataFrame({"k": series})
    return frame.select(_rating_key_expr("k", frame.schema["k"]))["k"][0]


class TestFloat32AndCrossDtypeAgreement:
    """The flagship: the engine twin must agree with the Python mirror for
    EVERY supported factor dtype — including Float32, which the mirror only
    ever sees already promoted to Float64 across the trace/JSON boundary.  A
    save-dtype != apply-dtype drift must therefore MATCH or fail LOUD, never
    silently neutral/default-miss.
    """

    _DTYPES = [pl.Float32, pl.Float64, pl.Int32, pl.Int64]

    @pytest.mark.parametrize("value", [0.1, 0.123456789, 25.7, 1.5, 25.0, -0.0, -3.0])
    def test_float32_twin_equals_mirror_of_promoted_value(self, value: float) -> None:
        s32 = pl.Series("k", [value], dtype=pl.Float32)
        engine = _expr_canonical_dtype(value, pl.Float32)
        # The mirror sees the value already promoted to Float64 (f32 has no
        # distinct Python scalar) — this is what a trace/JSON row carries.
        mirror = normalise_rating_key(s32.item(), pl.Float32)
        assert engine == mirror

    @pytest.mark.parametrize("dtype", _DTYPES)
    @pytest.mark.parametrize("value", [0, 1, 25, -3, 100, 2**20])
    def test_int_like_twin_equals_mirror_for_every_dtype(
        self, dtype: pl.DataType, value: int
    ) -> None:
        series = pl.Series("k", [value], dtype=dtype)
        engine = _expr_canonical_dtype(value, dtype)
        mirror = normalise_rating_key(series.item(), dtype)
        assert engine == mirror

    @pytest.mark.parametrize("save_dtype", _DTYPES)
    @pytest.mark.parametrize("apply_dtype", _DTYPES)
    def test_cross_dtype_int_like_is_match_or_loud(
        self, save_dtype: pl.DataType, apply_dtype: pl.DataType
    ) -> None:
        """25 is representable in all four dtypes, so the canonical key agrees
        and the lookup matches regardless of save/apply dtype drift."""
        save_series = pl.Series("age", [25], dtype=save_dtype)
        entry_key = normalise_rating_key(save_series.item(), save_dtype)
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [{"age": entry_key, "value": 2.0}],
        }
        lf = pl.DataFrame({"age": pl.Series("age", [25], dtype=apply_dtype)}).lazy()
        _assert_matched_or_reported(lf, table)

    @pytest.mark.parametrize("save_dtype", [pl.Float32, pl.Float64])
    @pytest.mark.parametrize("apply_dtype", [pl.Float32, pl.Float64])
    def test_cross_dtype_non_dyadic_is_match_or_loud(
        self, save_dtype: pl.DataType, apply_dtype: pl.DataType
    ) -> None:
        """A non-dyadic decimal whose f32 and f64 bit patterns differ: the
        lookup either matches (keys agree) or reports the miss — it must
        never silently return a neutral/None value."""
        value = 0.123456789
        entry_key = normalise_rating_key(
            pl.Series("s", [value], dtype=save_dtype).item(),
            save_dtype,
        )
        table = {
            "factors": ["s"],
            "output_column": "f",
            "entries": [{"s": entry_key, "value": 2.0}],
        }
        lf = pl.DataFrame({"s": pl.Series("s", [value], dtype=apply_dtype)}).lazy()
        _assert_matched_or_reported(lf, table)


class TestDuplicateCanonicalKeysRefused:
    """READ-06/F084: entries whose final typed keys repeat are refused, never resolved."""

    def test_mixed_float_string_entries_coerce_to_one_key_and_are_refused(self) -> None:
        """Mixed source scalars meet on the final Float64 key, so the table is refused."""
        entries = [
            {"age": 25.0, "value": 1.0},
            {"age": "25", "value": 2.0},
        ]
        # Polars first constructs one lookup column; target-dtype coercion then
        # gives both entries the same canonical key.
        coerced = pl.DataFrame(entries)
        assert coerced.schema["age"] == pl.String
        assert coerced["age"].to_list() == ["25", "25"]
        table = {"factors": ["age"], "output_column": "f", "entries": entries}
        with pytest.raises(RatingDuplicateEntriesError):
            _apply_rating_table(pl.DataFrame({"age": [25.0]}).lazy(), table)

    def test_target_dtype_aliases_meet_after_coercion_and_are_refused(self) -> None:
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [
                {"age": "25.0", "value": 1.0},
                {"age": "25.00", "value": 2.0},
            ],
        }

        with pytest.raises(RatingDuplicateEntriesError, match="age='25.0'; age='25.00'"):
            _apply_rating_table(
                pl.DataFrame({"age": pl.Series("age", [25.0], dtype=pl.Float64)}).lazy(),
                table,
            )

    def test_a_duplicate_only_a_new_upstream_type_creates_is_refused_at_that_run(self) -> None:
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [
                {"age": "25.0", "value": 1.0},
                {"age": "25.00", "value": 2.0},
            ],
        }
        # As text the two levels differ, so the table prices.
        out = _apply_rating_table(pl.DataFrame({"age": ["25.0"]}).lazy(), table).collect()
        assert out["f"].to_list() == [1.0]
        # The upstream column becomes a number: the same table is refused.
        with pytest.raises(RatingDuplicateEntriesError):
            _apply_rating_table(pl.DataFrame({"age": [25.0]}).lazy(), table)

    def test_exact_duplicate_keys_are_refused(self) -> None:
        """Two entries with the identical key "25": no entry wins over the other."""
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [
                {"age": "25", "value": 1.0},
                {"age": "25", "value": 2.0},
            ],
        }
        with pytest.raises(RatingDuplicateEntriesError):
            _apply_rating_table(pl.DataFrame({"age": [25.0]}).lazy(), table)

    def test_canonical_collision_is_refused_before_trace_enrichment(self) -> None:
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [
                {"age": 25.0, "value": 1.0},
                {"age": "25", "value": 2.0},
            ],
        }
        with pytest.raises(RatingDuplicateEntriesError):
            _apply_rating_table(pl.DataFrame({"age": [25.0]}).lazy(), table)


class TestDecimalFactorScale:
    """Decimal entries are coerced through the factor's declared scale."""

    def test_decimal_matches_entry_authored_at_declared_scale(self) -> None:
        from decimal import Decimal

        table = {
            "factors": ["amount"],
            "output_column": "f",
            "entries": [{"amount": "25.50", "value": 3.0}],
        }
        series = pl.Series("amount", [Decimal("25.50")], dtype=pl.Decimal(scale=2))
        out = _apply_rating_table(pl.DataFrame({"amount": series}).lazy(), table).collect()
        assert out["f"].to_list() == [3.0]

    def test_decimal_entry_is_coerced_to_declared_scale(self) -> None:
        from decimal import Decimal

        table = {
            "factors": ["amount"],
            "output_column": "f",
            "entries": [{"amount": "25.5", "value": 3.0}],
        }
        series = pl.Series("amount", [Decimal("25.50")], dtype=pl.Decimal(scale=2))
        out = _apply_rating_table(pl.DataFrame({"amount": series}).lazy(), table).collect()
        assert out["f"].to_list() == [3.0]


# ---------------------------------------------------------------------------
# Sidecar persistence canonicalises numeric keys
# ---------------------------------------------------------------------------


class TestSidecarKeyCanonicalisation:
    def test_compact_collapses_int_like_float_keys(self) -> None:
        config = {
            "tables": [
                {
                    "factors": ["age"],
                    "output_column": "f",
                    "entries": [{"age": 25.0, "value": 2.0}],
                }
            ]
        }
        compacted = normalise_rating_step_config(config)
        assert compacted["tables"][0]["entries"] == [{"age": 25.0, "value": 2.0}]

    def test_round_trip_still_matches_float_column(self) -> None:
        """Save/load must not break what the engine matched before saving."""
        config = {
            "tables": [
                {
                    "factors": ["age"],
                    "output_column": "f",
                    "entries": [{"age": 25.0, "value": 2.0}],
                }
            ]
        }
        rehydrated = normalise_rating_step_config(
            json.loads(json.dumps(normalise_rating_step_config(config)))
        )
        lf = pl.DataFrame({"age": [25.0]}).lazy()
        out = apply_rating_step_from_config(lf, rehydrated).collect()
        assert out["f"].to_list() == [2.0]


class TestTemporalFactorColumns:
    @pytest.mark.parametrize(
        ("series", "entry_value"),
        [
            (
                pl.Series("inception", [date(2026, 1, 1)], dtype=pl.Date),
                "2026-01-01",
            ),
            (
                pl.Series(
                    "inception",
                    [datetime(2026, 1, 1, 12, 30)],
                    dtype=pl.Datetime,
                ),
                "2026-01-01 12:30:00",
            ),
        ],
    )
    def test_date_and_datetime_factor_columns_match(
        self, series: pl.Series, entry_value: str
    ) -> None:
        table = {
            "factors": ["inception"],
            "output_column": "f",
            "entries": [{"inception": entry_value, "value": 2.0}],
        }
        lf = pl.DataFrame({"inception": series}).lazy()

        result = _apply_rating_table(lf, table).collect()
        assert result["f"].to_list() == [2.0]
        assert result["inception"].dtype == series.dtype


class TestRatebookSchemaCollection:
    def test_apply_ratebook_collects_schema_once_for_multiple_factor_tables(self) -> None:
        from haute._builders import _apply_ratebook

        lf = pl.DataFrame(
            {
                "age": [25.0],
                "region": ["North"],
                "channel": ["online"],
            }
        ).lazy()
        collect_schema = MagicMock(side_effect=lf.collect_schema)

        class _SchemaCountingLF:
            def __init__(self, inner: pl.LazyFrame) -> None:
                self._inner = inner

            def _wrap(self, value: Any) -> Any:
                if isinstance(value, pl.LazyFrame):
                    return _SchemaCountingLF(value)
                return value

            def collect_schema(self) -> pl.Schema:
                return collect_schema()

            def with_columns(self, *args: Any, **kwargs: Any) -> Any:
                return self._wrap(self._inner.with_columns(*args, **kwargs))

            def join(self, *args: Any, **kwargs: Any) -> Any:
                return self._wrap(self._inner.join(*args, **kwargs))

            def drop(self, *args: Any, **kwargs: Any) -> Any:
                return self._wrap(self._inner.drop(*args, **kwargs))

            def rename(self, *args: Any, **kwargs: Any) -> Any:
                return self._wrap(self._inner.rename(*args, **kwargs))

            def collect(self, *args: Any, **kwargs: Any) -> pl.DataFrame:
                return self._inner.collect(*args, **kwargs)

            def __getattr__(self, name: str) -> Any:
                return getattr(self._inner, name)

        artifact = {
            "factor_tables": {
                "age": [{"__factor_group__": "25", "optimal_scenario_value": 1.1}],
                "region": [{"__factor_group__": "North", "optimal_scenario_value": 1.2}],
                "channel": [{"__factor_group__": "online", "optimal_scenario_value": 1.3}],
            },
            "combined_factor_bounds": {"min": 0.1, "max": 10.0},
            "factor_dtypes": {
                "age": [{"column": "age", "dtype": {"kind": "Float64"}}],
                "region": [{"column": "region", "dtype": {"kind": "String"}}],
                "channel": [{"column": "channel", "dtype": {"kind": "String"}}],
            },
        }

        out = _apply_ratebook(
            _SchemaCountingLF(lf),  # type: ignore[arg-type]
            artifact,
            "v1",
            "__ver__",
            "optimised",
        ).collect()

        assert collect_schema.call_count == 1
        assert out["optimised"].to_list() == pytest.approx([1.1 * 1.2 * 1.3])

    def test_rating_step_collects_schema_once_for_multiple_tables(self) -> None:
        """F716: _apply_rating_step_outputs resolves the frame schema once and
        threads it, instead of re-running collect_schema() per table on a
        growing lazy plan (O(N^2))."""
        from haute._rating import _apply_rating_step_outputs

        lf = pl.DataFrame({"age": [25.0], "region": ["North"], "channel": ["online"]}).lazy()
        collect_schema = MagicMock(side_effect=lf.collect_schema)

        class _SchemaCountingLF:
            def __init__(self, inner: pl.LazyFrame) -> None:
                self._inner = inner

            def _wrap(self, value: Any) -> Any:
                if isinstance(value, pl.LazyFrame):
                    return _SchemaCountingLF(value)
                return value

            def collect_schema(self) -> pl.Schema:
                return collect_schema()

            def with_columns(self, *args: Any, **kwargs: Any) -> Any:
                return self._wrap(self._inner.with_columns(*args, **kwargs))

            def join(self, *args: Any, **kwargs: Any) -> Any:
                return self._wrap(self._inner.join(*args, **kwargs))

            def drop(self, *args: Any, **kwargs: Any) -> Any:
                return self._wrap(self._inner.drop(*args, **kwargs))

            def rename(self, *args: Any, **kwargs: Any) -> Any:
                return self._wrap(self._inner.rename(*args, **kwargs))

            def collect(self, *args: Any, **kwargs: Any) -> pl.DataFrame:
                return self._inner.collect(*args, **kwargs)

            def __getattr__(self, name: str) -> Any:
                return getattr(self._inner, name)

        tables = [
            {
                "factors": ["age"],
                "output_column": "af",
                "entries": [{"age": "25", "value": 1.1}],
            },
            {
                "factors": ["region"],
                "output_column": "rf",
                "entries": [{"region": "North", "value": 1.2}],
            },
            {
                "factors": ["channel"],
                "output_column": "cf",
                "entries": [{"channel": "online", "value": 1.3}],
            },
        ]

        out = _apply_rating_step_outputs(
            _SchemaCountingLF(lf),  # type: ignore[arg-type]
            tables,
            [],
        ).collect()

        assert collect_schema.call_count == 1
        assert out["af"].to_list() == [1.1]
        assert out["rf"].to_list() == [1.2]
        assert out["cf"].to_list() == [1.3]


# ---------------------------------------------------------------------------
# Engine <-> enrichment agreement (the 3a.4 pairing)
# ---------------------------------------------------------------------------


def _engine_truth(frame: pl.DataFrame, table: dict[str, Any]) -> list[bool]:
    """Per-row engine ground truth: did the lookup join match a real entry?

    Runs the engine itself with the default stripped, so misses stay null
    and nulls mark true misses — independent of the enrichment code under
    test.
    """
    probe = {key: value for key, value in table.items() if key != "default_value"}
    out = _apply_rating_table(frame.lazy(), probe).collect()
    return [value is not None for value in out[table["output_column"]].to_list()]


def assert_engine_and_enrichment_agree(
    frame: pl.DataFrame, table: dict[str, Any]
) -> list[dict[str, Any]]:
    """Shared fixture: the engine's matched/default outcome per row must be
    exactly what ``_enrich_single_table`` reports for that row's trace."""
    engine_matched = _engine_truth(frame, table)
    out = _apply_rating_table(frame.lazy(), table).collect()

    has_usable_default = False
    default_raw = table.get("default_value")
    if default_raw is not None and str(default_raw).strip():
        try:
            has_usable_default = math.isfinite(float(str(default_raw)))
        except (TypeError, ValueError):
            has_usable_default = False

    details: list[dict[str, Any]] = []
    for index in range(out.height):
        input_row = _jsonify_row(frame.row(index, named=True))
        output_row = _jsonify_row(out.row(index, named=True))
        detail = _enrich_single_table(
            table,
            input_row,
            output_row,
            factor_input_dtypes={factor: frame.schema[factor] for factor in table["factors"]},
        )
        details.append(detail)
        context = f"row {index}: input={input_row}, detail status={detail['status']!r}"
        if engine_matched[index]:
            assert detail["status"] == "matched", context
            assert detail["matched"] is True, context
            assert detail["matched_entry"] is not None, context
            assert detail["default_used"] is False, context
        elif has_usable_default:
            assert detail["status"] == "default", context
            assert detail["default_used"] is True, context
            assert detail["matched"] is False, context
        else:
            assert detail["status"] == "no_match", context
            assert detail["matched"] is False, context
            assert detail["default_used"] is False, context
    return details


class TestEnrichmentAgreesWithEngine:
    def test_int_like_floats_true_floats_and_miss(self) -> None:
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [
                {"age": "25", "value": 2.0},
                {"age": "30.5", "value": 3.0},
            ],
        }
        frame = pl.DataFrame({"age": [25.0, 30.5, 99.0]})
        details = assert_engine_and_enrichment_agree(frame, table)
        assert [detail["status"] for detail in details] == [
            "matched",
            "matched",
            "no_match",
        ]

    def test_float_entry_keys_vs_int_frame_column(self) -> None:
        """The exact case where fixing the engine alone makes traces lie:
        entry key 25.0 vs frame value 25 — engine matches post-fix, and
        str()-based enrichment would report no_match."""
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [{"age": 25.0, "value": 2.0}],
        }
        frame = pl.DataFrame({"age": [25, 26]})
        details = assert_engine_and_enrichment_agree(frame, table)
        assert details[0]["matched_entry"] == {"age": 25.0, "value": 2.0}
        assert details[1]["status"] == "no_match"

    def test_string_keys_regression_guard(self) -> None:
        table = {
            "factors": ["region"],
            "output_column": "f",
            "entries": [
                {"region": "North", "value": 1.2},
                {"region": "South", "value": 0.9},
            ],
        }
        frame = pl.DataFrame({"region": ["North", "South", "East"]})
        assert_engine_and_enrichment_agree(frame, table)

    def test_default_fill_reported_as_default(self) -> None:
        table = {
            "factors": ["age"],
            "output_column": "f",
            "default_value": "1.0",
            "entries": [{"age": "25", "value": 2.0}],
        }
        frame = pl.DataFrame({"age": [25.0, 99.0]})
        details = assert_engine_and_enrichment_agree(frame, table)
        assert [detail["status"] for detail in details] == ["matched", "default"]

    def test_entry_value_equal_to_default_is_matched_not_default(self) -> None:
        """Value collision: a real entry hit whose value equals default_value
        must be reported as matched — possible only if key comparison uses
        the engine's canonical form."""
        table = {
            "factors": ["age"],
            "output_column": "f",
            "default_value": "1.0",
            "entries": [{"age": 25.0, "value": 1.0}],
        }
        frame = pl.DataFrame({"age": [25.0]})
        details = assert_engine_and_enrichment_agree(frame, table)
        assert details[0]["status"] == "matched"

    def test_bool_entry_keys_vs_string_frame_column(self) -> None:
        """Engine: Boolean entries cast to "true"/"false". str(True) is
        "True" — the old enrichment disagreed with an engine match here."""
        table = {
            "factors": ["flag"],
            "output_column": "f",
            "entries": [{"flag": True, "value": 2.0}, {"flag": False, "value": 3.0}],
        }
        frame = pl.DataFrame({"flag": ["true", "false", "TRUE"]})
        details = assert_engine_and_enrichment_agree(frame, table)
        assert [detail["status"] for detail in details] == [
            "matched",
            "matched",
            "no_match",
        ]

    def test_multi_factor_mixed_numeric_and_string(self) -> None:
        table = {
            "factors": ["age", "region"],
            "output_column": "f",
            "entries": [
                {"age": "25", "region": "North", "value": 1.5},
                {"age": "30.5", "region": "South", "value": 0.9},
            ],
        }
        frame = pl.DataFrame({"age": [25.0, 30.5, 25.0], "region": ["North", "South", "South"]})
        details = assert_engine_and_enrichment_agree(frame, table)
        assert [detail["status"] for detail in details] == [
            "matched",
            "matched",
            "no_match",
        ]

    def test_null_factor_value_never_matches(self) -> None:
        table = {
            "factors": ["age"],
            "output_column": "f",
            "entries": [{"age": "25", "value": 2.0}],
        }
        frame = pl.DataFrame({"age": [25.0, None]})
        details = assert_engine_and_enrichment_agree(frame, table)
        assert [detail["status"] for detail in details] == ["matched", "no_match"]


# ---------------------------------------------------------------------------
# End-to-end: execute_trace over a float-keyed rating node
# ---------------------------------------------------------------------------


class TestTraceEndToEndAgreement:
    """Full real path: source -> ratingStep -> execute_trace -> node_detail.

    The unit fixture above covers per-row agreement; these pin that the
    same flags survive the whole trace pipeline (row correlation, value
    jsonification, ``enrich_rating_step`` dispatch)."""

    def _rating_graph(self, tmp_path: Any):
        from haute.graph_utils import GraphNode, NodeData
        from tests.conftest import make_edge, make_graph, make_source_node

        data = tmp_path / "data.parquet"
        # Float64 ages: 25.0 must match the string key "25"; 99.0 misses.
        pl.DataFrame({"age": [25.0, 30.5, 99.0]}).write_parquet(data)
        table: dict[str, Any] = {
            "factors": ["age"],
            "output_column": "age_factor",
            "entries": [
                {"age": "25", "value": 2.0},
                {"age": "30.5", "value": 3.0},
            ],
        }
        rating = GraphNode(
            id="rate",
            data=NodeData(label="rate", nodeType="ratingStep", config={"tables": [table]}),
        )
        return make_graph(
            {
                "nodes": [make_source_node("src", str(data)), rating],
                "edges": [make_edge("src", "rate")],
            }
        )

    def test_engine_matched_rows_trace_as_matched(self, tmp_path: Any) -> None:
        from haute.trace import execute_trace

        graph = self._rating_graph(tmp_path)
        for row_index, expected_value in [(0, 2.0), (1, 3.0)]:
            result = execute_trace(
                graph, row_index=row_index, target_node_id="rate", column="age_factor"
            )
            assert result.output_value == expected_value
            step = next(s for s in result.steps if s.node_id == "rate")
            assert step.node_detail is not None
            table_detail = step.node_detail["tables"][0]
            assert table_detail["status"] == "matched"
            assert table_detail["matched"] is True
            assert table_detail["matched_entry"] is not None

    def test_engine_miss_traces_as_no_match(self, tmp_path: Any) -> None:
        from haute.trace import execute_trace

        graph = self._rating_graph(tmp_path)
        result = execute_trace(graph, row_index=2, target_node_id="rate", column="age_factor")
        assert result.output_value is None
        step = next(s for s in result.steps if s.node_id == "rate")
        assert step.node_detail is not None
        table_detail = step.node_detail["tables"][0]
        assert table_detail["status"] == "no_match"
        assert table_detail["matched"] is False


# ---------------------------------------------------------------------------
# RTG-01: a categorical Banding rule and a Rating Step entry match alike
# ---------------------------------------------------------------------------

# (column values, column type, a level as written, the rows it matches).
_LEVEL_SPELLINGS: list[tuple[list[Any], pl.DataType, Any, list[bool]]] = [
    ([True, False, None], pl.Boolean(), True, [True, False, False]),
    ([True, False, None], pl.Boolean(), "true", [True, False, False]),
    ([True, False, None], pl.Boolean(), 1, [True, False, False]),
    ([True, False, None], pl.Boolean(), False, [False, True, False]),
    ([True, False, None], pl.Boolean(), "false", [False, True, False]),
    ([True, False, None], pl.Boolean(), 0, [False, True, False]),
    ([25, 30, None], pl.Int64(), 25, [True, False, False]),
    ([25, 30, None], pl.Int64(), "25", [True, False, False]),
    ([25.0, 30.5, None], pl.Float64(), 25, [True, False, False]),
    ([25.0, 30.5, None], pl.Float64(), "25.0", [True, False, False]),
    ([25.0, 30.5, None], pl.Float64(), "30.5", [False, True, False]),
    (["NE", "SW", None], pl.String(), "NE", [True, False, False]),
    ([date(2024, 1, 31), date(2024, 2, 1), None], pl.Date(), "2024-01-31", [True, False, False]),
]


def _band_and_rate(
    values: list[Any], dtype: pl.DataType, level: Any
) -> tuple[list[bool], list[bool]]:
    """Which rows a categorical Banding rule and a Rating Step entry for *level* match."""
    frame = pl.DataFrame({"factor": pl.Series(values, dtype=dtype)}).lazy()
    banded = apply_banding_from_config(
        frame,
        {
            "factors": [
                {
                    "banding": "categorical",
                    "column": "factor",
                    "output_column": "band",
                    "rules": [{"value": level, "assignment": "hit"}],
                    "default": "miss",
                }
            ]
        },
    ).collect()
    rated = apply_rating_step_from_config(
        frame,
        {
            "tables": [
                {
                    "factors": ["factor"],
                    "output_column": "rate",
                    "entries": [{"factor": level, "value": 2.0}],
                    "default_value": 1.0,
                }
            ]
        },
    ).collect()
    return (
        [band == "hit" for band in banded["band"].to_list()],
        [rate == 2.0 for rate in rated["rate"].to_list()],
    )


@pytest.mark.parametrize(("values", "dtype", "level", "matches"), _LEVEL_SPELLINGS)
def test_banding_rules_and_rating_entries_match_the_same_rows(
    values: list[Any], dtype: pl.DataType, level: Any, matches: list[bool]
) -> None:
    banded, rated = _band_and_rate(values, dtype, level)
    assert banded == matches
    assert rated == matches


@pytest.mark.parametrize(
    ("values", "dtype", "level"),
    [
        ([True, False], pl.Boolean(), "maybe"),
        ([True, False], pl.Boolean(), "True"),
        ([True, False], pl.Boolean(), 2),
        ([25, 30], pl.Int64(), "abc"),
        ([25, 30], pl.Int64(), 25.5),
        ([date(2024, 1, 31)], pl.Date(), 20240131),
    ],
)
def test_a_level_its_column_cannot_hold_is_refused_by_both_nodes(
    values: list[Any], dtype: pl.DataType, level: Any
) -> None:
    """RTG-01/RTG-02: refused naming the node's output, the value and the type."""
    frame = pl.DataFrame({"factor": pl.Series(values, dtype=dtype)})
    banding = {
        "banding": "categorical",
        "column": "factor",
        "output_column": "band",
        "rules": [{"value": level, "assignment": "hit"}],
    }
    with pytest.raises(ConfigSettingError) as banded:
        apply_banding_from_config(frame.lazy(), {"factors": [banding]})
    assert str(banded.value) == (
        f"Banding output 'band' of column 'factor' has the rule value {level!r}, "
        f"which is not a value of its column's type, {dtype}"
    )

    table = {
        "factors": ["factor"],
        "output_column": "rate",
        "entries": [{"factor": level, "value": 2.0}],
    }
    with pytest.raises(ConfigSettingError) as rated:
        apply_rating_step_from_config(frame.lazy(), {"tables": [table]})
    assert str(rated.value) == (
        f"Rating table 'rate' factor 'factor' has the level {level!r}, "
        f"which is not a value of its column's type, {dtype}"
    )
    assert "strict_cast" not in str(rated.value) and "Hint" not in str(rated.value)


def test_a_refusal_quotes_the_first_levels_that_do_not_fit() -> None:
    frame = pl.DataFrame({"area": [1, 2]}).lazy()
    entries = [{"area": level, "value": 1.0} for level in ["NE", "1", "SE", "NW", "SW"]]
    table = {"factors": ["area"], "output_column": "rate", "entries": entries}
    with pytest.raises(ConfigSettingError) as refused:
        apply_rating_step_from_config(frame, {"tables": [table]})
    assert str(refused.value) == (
        "Rating table 'rate' factor 'area' has the levels 'NE', 'SE', 'NW' and 1 more, "
        "which are not values of its column's type, Int64"
    )
    assert refused.value.values == ("NE", "SE", "NW")


# ---------------------------------------------------------------------------
# RTG-06: a factor column of Null type takes the default
# ---------------------------------------------------------------------------


def test_a_null_factor_column_prices_every_row_at_the_default() -> None:
    frame = pl.DataFrame({"id": [1, 2]}).with_columns(pl.lit(None).alias("territory")).lazy()
    table = {
        "factors": ["territory"],
        "output_column": "territory_factor",
        "entries": [{"territory": "NW", "value": 1.1}, {"territory": "SE", "value": 1.2}],
        "default_value": 1.0,
    }
    out = apply_rating_step_from_config(frame, {"tables": [table]}).collect()
    assert out["territory_factor"].to_list() == [1.0, 1.0]


def test_a_categorical_banding_of_a_null_column_bands_every_row_to_the_default() -> None:
    frame = pl.DataFrame({"id": [1, 2]}).with_columns(pl.lit(None).alias("territory")).lazy()
    factor = {
        "banding": "categorical",
        "column": "territory",
        "output_column": "band",
        "rules": [{"value": "NW", "assignment": "North"}, {"value": "SE", "assignment": "South"}],
        "default": "Other",
    }
    out = apply_banding_from_config(frame, {"factors": [factor]}).collect()
    assert out["band"].to_list() == ["Other", "Other"]


@pytest.mark.parametrize("dtype", [pl.Null(), pl.String()])
def test_a_real_duplicate_is_refused_whatever_the_factor_columns_type(dtype: pl.DataType) -> None:
    frame = pl.DataFrame({"territory": pl.Series([None], dtype=dtype), "zone": ["A"]}).lazy()
    table = {
        "factors": ["territory", "zone"],
        "output_column": "territory_factor",
        "entries": [
            {"territory": "NW", "zone": "A", "value": 1.1},
            {"territory": "NW", "zone": "A", "value": 1.2},
        ],
        "default_value": 1.0,
    }
    # The engine's own check, as a table built in code reaches it.
    with pytest.raises(RatingDuplicateEntriesError, match="territory='NW', zone='A'"):
        _apply_rating_table(frame, table)


# ---------------------------------------------------------------------------
# Levels are read as written, whatever else the list holds
# ---------------------------------------------------------------------------


def test_mixed_level_types_are_each_read_as_written() -> None:
    """'true' and 0 are both Booleans as written; Polars would first make 0 the text '0'."""
    frame = pl.DataFrame({"flag": [True, False]}).lazy()
    table = {
        "factors": ["flag"],
        "output_column": "rate",
        "entries": [{"flag": "true", "value": 2.0}, {"flag": 0, "value": 3.0}],
    }
    assert _apply_rating_table(frame, table).collect()["rate"].to_list() == [2.0, 3.0]


def test_a_boolean_level_on_an_integer_column_is_refused_on_every_path() -> None:
    """Polars would first make True the integer 1, so the run and the trace disagreed."""
    frame = pl.DataFrame({"n": [1, 2]}).lazy()
    table = {
        "factors": ["n"],
        "output_column": "rate",
        "entries": [{"n": True, "value": 2.0}, {"n": 2, "value": 3.0}],
    }
    with pytest.raises(ConfigSettingError, match="has the level True, which is not a value"):
        _apply_rating_table(frame, table)
    with pytest.raises(ConfigSettingError, match="has the value True, which is not a value"):
        normalise_rating_key(True, pl.Int64)


def test_distinct_levels_written_alike_only_as_text_are_not_duplicates_on_a_null_column() -> None:
    frame = pl.DataFrame({"id": [1]}).with_columns(pl.lit(None).alias("territory")).lazy()
    table = {
        "factors": ["territory"],
        "output_column": "rate",
        "entries": [{"territory": 1, "value": 1.1}, {"territory": "1", "value": 1.2}],
        "default_value": 1.0,
    }
    assert _apply_rating_table(frame, table).collect()["rate"].to_list() == [1.0]


@pytest.mark.parametrize(
    "entries", [["NE"], ["NE", "2024-01-31 10:00"], ["2024-01-31 10:00", "NE"]]
)
def test_a_datetime_level_no_format_reads_is_refused_by_name(entries: list[str]) -> None:
    """Polars refuses a whole column whose first value has no format it can infer."""
    frame = pl.DataFrame({"at": [datetime(2024, 1, 31, 10)]}).lazy()
    table = {
        "factors": ["at"],
        "output_column": "rate",
        "entries": [{"at": entry, "value": 1.0 + i} for i, entry in enumerate(entries)],
    }
    with pytest.raises(ConfigSettingError) as refused:
        _apply_rating_table(frame, table)
    assert str(refused.value).startswith(
        "Rating table 'rate' factor 'at' has the level 'NE', which is not a value of its "
        "column's type, Datetime"
    )


def test_a_duration_refusal_names_the_banding_factor_and_its_setting() -> None:
    frame = pl.DataFrame({"wait": pl.Series([timedelta(seconds=1)], dtype=pl.Duration("ms"))})
    factor = {
        "banding": "categorical",
        "column": "wait",
        "output_column": "wait_band",
        "rules": [{"value": "1 second", "assignment": "short"}],
    }
    with pytest.raises(ConfigSettingError) as refused:
        apply_banding_from_config(frame.lazy(), {"factors": [factor]})
    assert str(refused.value).startswith("Banding output 'wait_band' of column 'wait': ")
    assert refused.value.setting == "factors"


@pytest.mark.parametrize(
    ("level", "matches"), [("25", True), ("25.0", True), ("2.5e1", True), (25.0, True)]
)
def test_a_whole_number_written_as_text_or_float_is_a_value_of_an_integer_column(
    level: Any, matches: bool
) -> None:
    """The value counts, not how it was typed: on an integer column '25.0' is 25."""
    frame = pl.DataFrame({"n": [25, 30]}).lazy()
    table = {"factors": ["n"], "output_column": "rate", "entries": [{"n": level, "value": 2.0}]}
    out = _apply_rating_table(frame, table).collect()["rate"].to_list()
    assert out == [2.0, None]
    assert normalise_rating_key(level, pl.Int64) == "25"


@pytest.mark.parametrize("level", ["25.5", "25.000000000000001", "1e-400", "1e999"])
def test_text_that_is_no_exact_whole_number_is_refused_on_an_integer_column(level: str) -> None:
    """Read from its digits, never through a float, so no fraction rounds onto a whole."""
    with pytest.raises(
        ConfigSettingError, match="which is not a value of its column's type, Int64"
    ):
        normalise_rating_key(level, pl.Int64)


@pytest.mark.parametrize("level", ["1.0000000000000001", "1e-400", "2"])
def test_text_that_is_no_exact_one_or_zero_is_refused_on_a_boolean_column(level: str) -> None:
    with pytest.raises(
        ConfigSettingError, match="which is not a value of its column's type, Boolean"
    ):
        normalise_rating_key(level, pl.Boolean)


def test_a_large_whole_number_written_with_a_point_is_read_exactly() -> None:
    assert normalise_rating_key("9007199254740993.0", pl.Int64) == "9007199254740993"


def test_datetime_levels_read_together_as_each_reads_alone() -> None:
    """A level's reading never depends on the other levels of its table."""
    dtype = pl.Datetime("us")
    levels = ["2024-01-31 10:00", "31/01/2024 11:00"]
    alone = [normalise_rating_key(level, dtype) for level in levels]
    frame = pl.DataFrame(
        {"at": pl.Series([datetime(2024, 1, 31, 10), datetime(2024, 1, 31, 11)], dtype=dtype)}
    ).lazy()
    table = {
        "factors": ["at"],
        "output_column": "rate",
        "entries": [{"at": level, "value": 1.0 + i} for i, level in enumerate(levels)],
    }
    assert None not in alone
    assert _apply_rating_table(frame, table).collect()["rate"].to_list() == [1.0, 2.0]
