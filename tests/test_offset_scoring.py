"""Offset threading: fit → predict → metrics → contract → serve.

A model trained with an offset column must carry that offset through every
prediction surface, not just the fit:

* ``BaseAlgorithm.predict`` re-applies the offset (GLM: the rustystats model
  extracts its fit-time offset column from the scoring frame; CatBoost: the
  baseline is re-supplied via a ``Pool``).
* Training metrics/diagnostics are computed on offset-inclusive predictions.
* The offset column is declared in the MLflow signature and the feature
  contract, so a scoring payload without it fails loud — predictions are
  never silently produced on an offset-0/absent basis.
* Both scorers (canvas ``_run_score_pipeline`` and the deploy container
  path) apply the offset at score time.

Unit-basis semantics: an offset column that is constant 1 reproduces the
no-offset fit (for the log-link GLM exposure workflow this is exact — the
column is exposure on the response scale and ``log(1) == 0``).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl
import pytest

from haute.errors import ConfigError, FeatureMismatchError, HauteValidationError
from haute.modelling._feature_contract import (
    build_contract,
    load_contract,
    save_contract,
)
from haute.modelling._signature import build_signature
from tests._deploy_internals_helpers import quote_input_config, quote_request

# ---------------------------------------------------------------------------
# Shared synthetic data: Poisson frequency with a real exposure effect
# ---------------------------------------------------------------------------


def _freq_frame(n: int = 1500, seed: int = 42) -> pl.DataFrame:
    """Poisson counts whose rate is proportional to an exposure column.

    Carries a categorical ``region`` column so the CatBoost legs exercise
    the categorical pool path; ``TestNumericOnlyCatBoostFeatureNames`` covers
    the all-numeric path separately.
    """
    rng = np.random.default_rng(seed)
    age = rng.uniform(20.0, 60.0, n)
    region = rng.choice(["north", "south"], n)
    exposure = rng.uniform(0.25, 2.0, n)
    lam = exposure * np.exp(-2.0 + 0.03 * age + np.where(region == "north", 0.2, 0.0))
    return pl.DataFrame(
        {
            "age": age,
            "region": region,
            "exposure": exposure,
            "claim_count": rng.poisson(lam).astype(np.float64),
        }
    )


def _fit_glm(df: pl.DataFrame, *, offset: str | None):
    """Fit a tiny Poisson log-link GLM via the haute algorithm wrapper."""
    from haute.modelling._rustystats import GLMAlgorithm

    algo = GLMAlgorithm()
    params: dict = {
        "terms": {"age": {"type": "linear"}},
        "family": "poisson",
        "link": "log",
    }
    fit = algo.fit(
        df,
        ["age"],
        [],
        "claim_count",
        None,
        params,
        "regression",
        offset=offset,
    )
    return algo, fit.model


def _fit_catboost(df: pl.DataFrame, *, offset: str | None, loss: str = "Poisson"):
    from haute.modelling._algorithms import CatBoostAlgorithm

    algo = CatBoostAlgorithm()
    fit = algo.fit(
        df,
        ["age", "region"],
        ["region"],
        "claim_count",
        None,
        {"iterations": 30, "depth": 3, "verbose": 0, "loss_function": loss},
        "regression",
        offset=offset,
    )
    return algo, fit.model


# ---------------------------------------------------------------------------
# 1. Algorithm-level predict re-applies the offset
# ---------------------------------------------------------------------------


class TestGLMPredictOffset:
    def test_predict_scales_linearly_with_exposure(self) -> None:
        """Response-scale GLM predictions must carry the exposure effect:
        doubling the offset column doubles the prediction (log link)."""
        pytest.importorskip("rustystats", reason="rustystats optional dependency not installed")
        df = _freq_frame()
        algo, model = _fit_glm(df, offset="exposure")

        preds = algo.predict(model, df, ["age"], offset="exposure")
        doubled = algo.predict(
            model,
            df.with_columns(pl.col("exposure") * 2),
            ["age"],
            offset="exposure",
        )
        np.testing.assert_allclose(doubled, preds * 2.0, rtol=1e-10)

    def test_predict_missing_offset_column_fails_loud(self) -> None:
        """A scoring frame without the offset column must raise, never
        silently score on an offset-absent basis."""
        pytest.importorskip("rustystats", reason="rustystats optional dependency not installed")
        df = _freq_frame()
        algo, model = _fit_glm(df, offset="exposure")

        with pytest.raises((ValueError, FeatureMismatchError), match="exposure"):
            algo.predict(model, df.drop("exposure"), ["age"], offset="exposure")

    def test_constant_one_offset_reproduces_no_offset_fit(self) -> None:
        """offset ≡ 1 is the unit basis: identical predictions to a model
        trained without any offset (log(1) == 0, exactly)."""
        pytest.importorskip("rustystats", reason="rustystats optional dependency not installed")
        df = _freq_frame().with_columns(pl.lit(1.0).alias("unit"))
        algo_u, model_u = _fit_glm(df, offset="unit")
        algo_n, model_n = _fit_glm(df, offset=None)

        preds_unit = algo_u.predict(model_u, df, ["age"], offset="unit")
        preds_none = algo_n.predict(model_n, df, ["age"])
        np.testing.assert_allclose(preds_unit, preds_none, rtol=1e-6)


class TestCatBoostPredictOffset:
    def test_catboost_poisson_offset_is_a_multiplier(self) -> None:
        """CatBoost predictions with the offset kwarg must include the
        baseline: for a Poisson loss the offset is an exposure multiplier, so
        the prediction scales exactly with it (baseline log(exposure))."""
        df = _freq_frame()
        algo, model = _fit_catboost(df, offset="exposure")

        with_offset = algo.predict(model, df, ["age", "region"], offset="exposure")
        without = algo.predict(model, df, ["age", "region"])
        expected_ratio = df["exposure"].to_numpy()
        np.testing.assert_allclose(with_offset / without, expected_ratio, rtol=1e-5)

    def test_catboost_rmse_offset_is_additive(self) -> None:
        """Under an identity-link loss the offset enters the raw score verbatim."""
        df = _freq_frame()
        algo, model = _fit_catboost(df, offset="exposure", loss="RMSE")

        with_offset = algo.predict(model, df, ["age", "region"], offset="exposure")
        without = algo.predict(model, df, ["age", "region"])
        np.testing.assert_allclose(with_offset - without, df["exposure"].to_numpy(), rtol=1e-6)

    def test_catboost_model_without_offset_link_metadata_is_refused(
        self, haute_scratch: Path
    ) -> None:
        """A model recording an offset column but not its transform cannot be
        scored the way it was trained, so loading it asks for a retrain."""
        from haute._mlflow_io import load_local_model
        from haute.modelling._algorithms import CATBOOST_OFFSET_LINK_METADATA_KEY

        df = _freq_frame()
        algo, model = _fit_catboost(df, offset="exposure")
        del model.get_metadata()[CATBOOST_OFFSET_LINK_METADATA_KEY]
        model_path = haute_scratch / "freq_without_link.cbm"
        algo.save(model, model_path)

        with pytest.raises(ConfigError, match="records offset column 'exposure' but not how"):
            load_local_model(str(model_path), "regression")

    def _save_with_unreadable_metadata(
        self, haute_scratch: Path, monkeypatch: pytest.MonkeyPatch
    ) -> Path:
        from catboost import CatBoostRegressor

        algo, model = _fit_catboost(_freq_frame(), offset="exposure")
        model_path = haute_scratch / "freq_unreadable_metadata.cbm"
        algo.save(model, model_path)

        def _unreadable(_model: object) -> object:
            raise RuntimeError("metadata store unavailable")

        monkeypatch.setattr(CatBoostRegressor, "get_metadata", _unreadable)
        return model_path

    def test_catboost_model_with_unreadable_metadata_is_refused(
        self, haute_scratch: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An unreadable metadata cannot tell an offset-free model from one
        trained with an offset, so the model is refused, naming its file,
        rather than scored from baseline zero."""
        from haute._mlflow_io import load_local_model

        model_path = self._save_with_unreadable_metadata(haute_scratch, monkeypatch)

        with pytest.raises(ConfigError, match="freq_unreadable_metadata.cbm") as refused:
            load_local_model(str(model_path), "regression")
        assert isinstance(refused.value.__cause__, RuntimeError)

    def test_mlflow_catboost_model_with_unreadable_metadata_is_refused_once(
        self, haute_scratch: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The refusal names the run artifact and is not retried as a corrupt
        download: re-fetching the same bytes cannot make the metadata readable."""
        from unittest.mock import MagicMock, patch

        from haute._mlflow_io import FetchedFiles, _load_with_bounded_retry
        from haute._mlflow_model import ResolvedModel, StoredArtifact
        from haute._mlflow_utils import ResolvedBackend
        from haute._model_flavors import model_family

        model_path = self._save_with_unreadable_metadata(haute_scratch, monkeypatch)
        backend = ResolvedBackend(
            mode="local",
            tracking_uri="file:///mlruns",
            registry_uri="file:///mlruns",
            identity="local:mlruns|registry=file:///mlruns",
            digest="0123456789abcdef",
        )
        resolved = ResolvedModel(
            backend=backend,
            run_id="run-7",
            artifact=StoredArtifact("model.cbm", f"size:{model_path.stat().st_size}"),
            family=model_family("catboost"),
            contract=None,
            version="",
            reference="MLflow run 'run-7'",
        )

        with (
            patch(
                "haute._mlflow_io.fetch_resolved_files",
                return_value=FetchedFiles(model_path, None),
            ) as fetch,
            pytest.raises(ConfigError, match=r"run 'run-7'.*artifact 'model\.cbm'"),
        ):
            _load_with_bounded_retry(mlflow_mod=MagicMock(), resolved=resolved, task="regression")
        # The model's files are fetched once: the refusal is never retried.
        assert fetch.call_count == 1
        assert model_path.is_file()

    def test_predict_missing_offset_column_fails_loud(self) -> None:
        pytest.importorskip("catboost", reason="catboost optional dependency not installed")
        df = _freq_frame()
        algo, model = _fit_catboost(df, offset="exposure")

        with pytest.raises((ValueError, FeatureMismatchError), match="exposure"):
            algo.predict(model, df.drop("exposure"), ["age", "region"], offset="exposure")

    def test_saved_model_self_describes_offset(self, haute_scratch: Path) -> None:
        """The .cbm artifact records the offset column so scorers loading
        the bare model file know the offset must be re-supplied."""
        pytest.importorskip("catboost", reason="catboost optional dependency not installed")
        from haute._mlflow_io import load_local_model

        df = _freq_frame()
        algo, model = _fit_catboost(df, offset="exposure")
        model_path = haute_scratch / "freq.cbm"
        algo.save(model, model_path)

        scoring_model = load_local_model(str(model_path), "regression")
        assert scoring_model.offset_column == "exposure"

    def test_saved_model_without_offset_has_none(self, haute_scratch: Path) -> None:
        pytest.importorskip("catboost", reason="catboost optional dependency not installed")
        from haute._mlflow_io import load_local_model

        df = _freq_frame()
        algo, model = _fit_catboost(df, offset=None)
        model_path = haute_scratch / "freq_no_offset.cbm"
        algo.save(model, model_path)

        scoring_model = load_local_model(str(model_path), "regression")
        assert scoring_model.offset_column is None


class TestNumericOnlyCatBoostFeatureNames:
    """An all-numeric CatBoost model must keep its real column names in the
    saved .cbm — the numeric-only pool path took a bare numpy matrix and
    baked positional names ('0', '1', …), so name-based scoring rejected
    every frame when the model was reloaded from disk.
    """

    def _fit_numeric(self, haute_scratch: Path, *, offset: str | None):
        from haute.modelling._algorithms import CatBoostAlgorithm

        rng = np.random.default_rng(3)
        n = 400
        df = pl.DataFrame(
            {
                "age": rng.uniform(20.0, 60.0, n),
                "bmi": rng.uniform(18.0, 35.0, n),
                "exposure": rng.uniform(0.5, 2.0, n),
                "y": rng.poisson(0.3, n).astype(np.float64),
            }
        )
        algo = CatBoostAlgorithm()
        fit = algo.fit(
            df,
            ["age", "bmi"],
            [],
            "y",
            None,
            {"iterations": 20, "depth": 3, "verbose": 0},
            "regression",
            offset=offset,
        )
        return df, algo, fit.model

    def test_saved_numeric_model_keeps_real_feature_names(self, haute_scratch: Path) -> None:
        pytest.importorskip("catboost", reason="catboost optional dependency not installed")
        from haute._mlflow_io import load_local_model

        _df, algo, model = self._fit_numeric(haute_scratch, offset=None)
        model_path = haute_scratch / "numeric.cbm"
        algo.save(model, model_path)

        scoring_model = load_local_model(str(model_path), "regression")
        assert scoring_model.feature_names == ["age", "bmi"]

    def test_reloaded_numeric_model_scores_named_frame(self, haute_scratch: Path) -> None:
        """Reload from disk and score through the real scoring pipeline: the
        name-based feature validation must accept a named input frame."""
        pytest.importorskip("catboost", reason="catboost optional dependency not installed")
        from haute._mlflow_io import load_local_model
        from haute._model_scorer import _run_score_pipeline

        df, _algo, model = self._fit_numeric(haute_scratch, offset=None)
        model_path = haute_scratch / "numeric_score.cbm"
        _algo.save(model, model_path)
        scoring_model = load_local_model(str(model_path), "regression")

        scored = (
            _run_score_pipeline(
                scoring_model,
                df.select("age", "bmi").lazy(),
                task="regression",
                output_col="prediction",
            )
            .collect()["prediction"]
            .to_numpy()
        )
        assert scored.shape == (df.height,)
        assert np.all(np.isfinite(scored))

    def test_numeric_model_keeps_names_with_offset(self, haute_scratch: Path) -> None:
        """The names fix and the offset baseline (also a Pool) coexist."""
        pytest.importorskip("catboost", reason="catboost optional dependency not installed")
        from haute._mlflow_io import load_local_model

        _df, algo, model = self._fit_numeric(haute_scratch, offset="exposure")
        model_path = haute_scratch / "numeric_offset.cbm"
        algo.save(model, model_path)

        scoring_model = load_local_model(str(model_path), "regression")
        assert scoring_model.feature_names == ["age", "bmi"]
        assert scoring_model.offset_column == "exposure"


# ---------------------------------------------------------------------------
# 2. Training metrics are computed on offset-inclusive predictions
# ---------------------------------------------------------------------------


class TestTrainingMetricsIncludeOffset:
    def test_glm_training_with_offset_runs_and_scales(self, haute_scratch: Path) -> None:
        """End-to-end TrainingJob with a GLM offset: the run completes (the
        metrics step must predict WITH the offset — an offset-less predict
        raises inside rustystats) and the saved model still carries the
        exposure effect."""
        pytest.importorskip("rustystats", reason="rustystats optional dependency not installed")
        from haute.modelling._training_job import TrainingJob

        df = _freq_frame()
        job = TrainingJob(
            name="glm_offset",
            data=df,
            target="claim_count",
            algorithm="glm",
            params={
                "terms": {"age": {"type": "linear"}},
                "family": "poisson",
                "link": "log",
            },
            offset="exposure",
            metrics=["rmse"],
            output_dir=str(haute_scratch),
        )
        result = job.run()
        assert "exposure" not in result.features
        assert np.isfinite(result.metrics["rmse"])

    @pytest.mark.parametrize(
        ("loss_function", "variance_power", "link"),
        [
            ("Poisson", None, "log"),
            ("Tweedie", 1.5, "log"),
            (None, None, "identity"),
            ("RMSE", None, "identity"),
        ],
    )
    def test_catboost_offset_link_follows_the_loss_the_fit_uses(
        self, loss_function: str | None, variance_power: float | None, link: str
    ) -> None:
        """The training baseline and the link stamped on the model both follow
        the job's loss setting (``params`` cannot name one)."""
        from haute.modelling._training_job import TrainingJob

        job = TrainingJob(
            name="cb_link",
            data=_freq_frame(n=10),
            target="claim_count",
            loss_function=loss_function,
            variance_power=variance_power,
            offset="exposure",
        )
        assert job._offset_link() == link

    @pytest.mark.parametrize("algorithm", ["glm", "catboost"])
    def test_non_positive_log_link_offset_is_refused_before_fitting(
        self, haute_scratch: Path, monkeypatch: pytest.MonkeyPatch, algorithm: str
    ) -> None:
        from haute.modelling._training_job import TrainingJob

        def fit_must_not_run(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("the model was fitted with a non-positive exposure")

        algorithm_class = (
            "haute.modelling._rustystats.GLMAlgorithm.fit"
            if algorithm == "glm"
            else "haute.modelling._algorithms.CatBoostAlgorithm.fit"
        )
        monkeypatch.setattr(algorithm_class, fit_must_not_run)
        df = _freq_frame().with_columns(
            pl.when(pl.int_range(pl.len()) == 0)
            .then(0.0)
            .when(pl.int_range(pl.len()) == 1)
            .then(-1.0)
            .when(pl.int_range(pl.len()) == 2)
            .then(None)
            .otherwise(pl.col("exposure"))
            .alias("exposure")
        )
        params = (
            {"terms": {"age": {"type": "linear"}}, "family": "poisson"}
            if algorithm == "glm"
            else {"iterations": 5, "depth": 2, "verbose": 0}
        )
        job = TrainingJob(
            name=f"{algorithm}_bad_exposure",
            data=df,
            target="claim_count",
            algorithm=algorithm,
            params=params,
            loss_function="Poisson" if algorithm == "catboost" else None,
            offset="exposure",
            metrics=["rmse"],
            output_dir=str(haute_scratch),
        )
        with pytest.raises(
            HauteValidationError,
            match="'exposure' must be positive under a log link, but 3 training rows",
        ):
            job.run()

    def test_catboost_metrics_use_offset_inclusive_predictions(
        self, haute_scratch: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """RMSE-loss CatBoost with a large additive offset: if the metrics
        step dropped the baseline, every prediction would be off by ~10 and
        RMSE would blow up.  Offset-inclusive predictions keep it small."""
        pytest.importorskip("catboost", reason="catboost optional dependency not installed")
        from haute.modelling._training_job import TrainingJob

        monkeypatch.delattr("haute.modelling._algorithms.CatBoostAlgorithm.shap_values")
        monkeypatch.setattr(
            "haute.modelling._algorithms.CatBoostAlgorithm.feature_importance_typed",
            lambda *a, **kw: [],
        )
        monkeypatch.setattr("haute.modelling._metrics.compute_pdp", lambda *a, **kw: [])

        rng = np.random.default_rng(7)
        n = 600
        x = rng.uniform(0.0, 1.0, n)
        base = np.full(n, 10.0)
        df = pl.DataFrame(
            {
                "x": x,
                "base": base,
                "y": x + base + rng.normal(0.0, 0.05, n),
            }
        )
        job = TrainingJob(
            name="cb_offset_metrics",
            data=df,
            target="y",
            offset="base",
            params={"iterations": 60, "depth": 3, "verbose": 0},
            loss_function="RMSE",
            metrics=["rmse"],
            output_dir=str(haute_scratch),
        )
        result = job.run()
        assert result.metrics["rmse"] < 2.0, (
            "validation RMSE must be computed on offset-inclusive predictions; "
            f"an offset-dropping metrics path scores ~10 off (got {result.metrics['rmse']})"
        )


# ---------------------------------------------------------------------------
# 3. Signature + feature contract declare the offset column
# ---------------------------------------------------------------------------


class TestOffsetInSignatureAndContract:
    @pytest.mark.parametrize(("link", "required"), [("log", False), ("identity", True)])
    def test_build_signature_declares_offset_input(self, link: str, required: bool) -> None:
        """An exposure is optional (a full policy term without it); a base premium is not."""
        sig = build_signature(
            features=["age"],
            feature_types={"age": "Float64"},
            categorical_features=[],
            target_name="claim_count",
            target_type="Float64",
            task="regression",
            offset_name="exposure",
            offset_type="Float64",
            offset_link=link,
        )
        assert "exposure" in sig.inputs.input_names()
        (spec,) = [spec for spec in sig.inputs.inputs if spec.name == "exposure"]
        assert spec.required is required

    def test_build_signature_rejects_offset_shadowing_feature(self) -> None:
        with pytest.raises(ValueError, match="offset"):
            build_signature(
                features=["age"],
                feature_types={"age": "Float64"},
                categorical_features=[],
                target_name="claim_count",
                target_type="Float64",
                task="regression",
                offset_name="age",
                offset_type="Float64",
            )

    def test_contract_roundtrips_offset_column(self, haute_scratch: Path) -> None:
        contract = build_contract(
            features=["age"],
            feature_types={"age": "Float64"},
            categorical_features=[],
            target_name="claim_count",
            target_type="Float64",
            task="regression",
            offset_column="exposure",
        )
        assert contract.offset_column == "exposure"
        path = haute_scratch / "contract.json"
        save_contract(contract, path)
        loaded = load_contract(path)
        assert loaded.offset_column == "exposure"
        assert loaded.contract_hash == contract.contract_hash

    def test_contract_offset_mismatch_is_loud(self) -> None:
        from haute.modelling._feature_contract import assert_contracts_match

        with_offset = build_contract(
            features=["age"],
            feature_types={"age": "Float64"},
            categorical_features=[],
            target_name="y",
            target_type="Float64",
            task="regression",
            offset_column="exposure",
        )
        without_offset = build_contract(
            features=["age"],
            feature_types={"age": "Float64"},
            categorical_features=[],
            target_name="y",
            target_type="Float64",
            task="regression",
        )
        with pytest.raises(FeatureMismatchError, match="offset_column"):
            assert_contracts_match(with_offset, without_offset)

    def test_offsetless_contract_hash_is_stable(self) -> None:
        """An offset-free contract hashes exactly its version-2 canonical payload."""
        contract = build_contract(
            features=["age", "region"],
            feature_types={"age": "Int64", "region": "String"},
            categorical_features=["region"],
            target_name="ClaimCount",
            target_type="Int64",
            task="regression",
        )
        # Canonical contracts include explicit empty categorical-level and
        # offset fields, so the hash covers the complete current schema.
        payload = {
            "features": ["age", "region"],
            "feature_types": {"age": "Int64", "region": "String"},
            "categorical_features": ["region"],
            "target_name": "ClaimCount",
            "target_type": "Int64",
            "task": "regression",
            "offset_column": None,
            "offset_link": None,
            "offset_type": None,
            "contract_version": 5,
            "model": None,
        }
        import hashlib
        import json

        expected = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        assert contract.contract_hash == expected

    def test_training_writes_offset_into_contract(self, haute_scratch: Path) -> None:
        pytest.importorskip("rustystats", reason="rustystats optional dependency not installed")
        from haute.modelling._training_job import TrainingJob, model_contract_filename

        df = _freq_frame()
        job = TrainingJob(
            name="glm_offset_contract",
            data=df,
            target="claim_count",
            algorithm="glm",
            params={
                "terms": {"age": {"type": "linear"}},
                "family": "poisson",
                "link": "log",
            },
            offset="exposure",
            metrics=["rmse"],
            output_dir=str(haute_scratch),
        )
        job.run()
        contract = load_contract(haute_scratch / model_contract_filename("glm_offset_contract"))
        assert contract.offset_column == "exposure"
        assert "exposure" not in contract.features


# ---------------------------------------------------------------------------
# 4. Scorers: canvas path and deploy container path
# ---------------------------------------------------------------------------


def _glm_scoring_model(haute_scratch: Path):
    from haute._mlflow_io import load_local_model

    df = _freq_frame()
    algo, model = _fit_glm(df, offset="exposure")
    model_path = haute_scratch / "glm_offset.rsglm"
    algo.save(model, model_path)
    return df, load_local_model(str(model_path), "regression")


class TestCanvasScorerOffset:
    def test_glm_scoring_without_its_offset_prices_a_full_policy_term(
        self, haute_scratch: Path
    ) -> None:
        pytest.importorskip("rustystats", reason="rustystats optional dependency not installed")
        from haute._model_scorer import _run_score_pipeline

        df, scoring_model = _glm_scoring_model(haute_scratch)

        def scored(frame: pl.DataFrame) -> pl.DataFrame:
            return _run_score_pipeline(
                scoring_model, frame.lazy(), task="regression", output_col="prediction"
            ).collect()

        without = scored(df.drop("exposure", "claim_count"))
        full_term = scored(df.drop("claim_count").with_columns(exposure=pl.lit(1.0)))
        np.testing.assert_allclose(without["prediction"], full_term["prediction"], rtol=1e-12)
        # Scoring fills its own copy: the output gains no exposure column.
        assert "exposure" not in without.columns

    @pytest.mark.parametrize("source", ["live", "batch"])
    def test_scoring_refuses_non_positive_log_link_exposure(
        self, haute_scratch: Path, source: str
    ) -> None:
        from haute._model_scorer import _run_score_pipeline

        df, scoring_model = _glm_scoring_model(haute_scratch)
        assert scoring_model.offset_link == "log"
        frame = df.drop("claim_count").with_columns(
            pl.when(pl.int_range(pl.len()) < 2)
            .then(0.0)
            .otherwise(pl.col("exposure"))
            .alias("exposure")
        )
        with pytest.raises(
            HauteValidationError,
            match="Scoring: offset column 'exposure' must be positive under a log link, but 2 rows",
        ):
            _run_score_pipeline(
                scoring_model,
                frame.lazy(),
                task="regression",
                output_col="prediction",
                source=source,
            ).collect()

    def test_glm_scoring_applies_offset(self, haute_scratch: Path) -> None:
        pytest.importorskip("rustystats", reason="rustystats optional dependency not installed")
        from haute._model_scorer import _run_score_pipeline

        df, scoring_model = _glm_scoring_model(haute_scratch)
        base = (
            _run_score_pipeline(
                scoring_model,
                df.drop("claim_count").lazy(),
                task="regression",
                output_col="prediction",
            )
            .collect()["prediction"]
            .to_numpy()
        )
        doubled = (
            _run_score_pipeline(
                scoring_model,
                df.drop("claim_count").with_columns(pl.col("exposure") * 2).lazy(),
                task="regression",
                output_col="prediction",
            )
            .collect()["prediction"]
            .to_numpy()
        )
        np.testing.assert_allclose(doubled, base * 2.0, rtol=1e-8)

    @pytest.mark.parametrize("source", ["live", "batch"])
    def test_catboost_scoring_applies_offset(self, haute_scratch: Path, source: str) -> None:
        """Both the eager and the batched scorer must re-supply the CatBoost
        baseline recorded on the model."""
        pytest.importorskip("catboost", reason="catboost optional dependency not installed")
        from haute._mlflow_io import load_local_model
        from haute._model_scorer import _run_score_pipeline

        df = _freq_frame()
        algo, model = _fit_catboost(df, offset="exposure")
        model_path = haute_scratch / "cb_offset.cbm"
        algo.save(model, model_path)
        scoring_model = load_local_model(str(model_path), "regression")

        scored = (
            _run_score_pipeline(
                scoring_model,
                df.drop("claim_count").lazy(),
                task="regression",
                output_col="prediction",
                source=source,
            )
            .collect()["prediction"]
            .to_numpy()
        )
        expected = algo.predict(model, df, ["age", "region"], offset="exposure")
        np.testing.assert_allclose(scored, expected, rtol=1e-6)

    @pytest.mark.parametrize("source", ["live", "batch"])
    def test_catboost_scoring_without_its_offset_prices_a_full_policy_term(
        self, haute_scratch: Path, source: str
    ) -> None:
        pytest.importorskip("catboost", reason="catboost optional dependency not installed")
        from haute._mlflow_io import load_local_model
        from haute._model_scorer import _run_score_pipeline

        df = _freq_frame()
        algo, model = _fit_catboost(df, offset="exposure")
        model_path = haute_scratch / "cb_offset_missing.cbm"
        algo.save(model, model_path)
        scoring_model = load_local_model(str(model_path), "regression")

        def scored(frame: pl.DataFrame) -> np.ndarray:
            return (
                _run_score_pipeline(
                    scoring_model,
                    frame.lazy(),
                    task="regression",
                    output_col="prediction",
                    source=source,
                )
                .collect()["prediction"]
                .to_numpy()
            )

        np.testing.assert_allclose(
            scored(df.drop("exposure", "claim_count")),
            scored(df.drop("claim_count").with_columns(exposure=pl.lit(1.0))),
            rtol=1e-12,
        )

    @staticmethod
    def _score_raw_catboost(model: object, df: pl.DataFrame) -> pl.DataFrame:
        from haute._model_scorer import score_frame

        return score_frame(
            model=model,
            lf=df.drop("claim_count").lazy(),
            features=["age", "region"],
            cat_feature_names=frozenset({"region"}),
            flavor="catboost",
        ).collect()

    def test_raw_catboost_scoring_propagates_an_unreadable_offset_column(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A raw model's offset is read from its metadata; a failed read is
        raised, never taken as "no offset" and scored from baseline zero."""
        from catboost import CatBoostRegressor

        df = _freq_frame()
        _algo, model = _fit_catboost(df, offset="exposure")

        def _unreadable(_model: object) -> object:
            raise RuntimeError("offset metadata unavailable")

        monkeypatch.setattr(CatBoostRegressor, "get_metadata", _unreadable)

        with pytest.raises(RuntimeError, match="offset metadata unavailable"):
            self._score_raw_catboost(model, df)

    def test_raw_catboost_scoring_propagates_an_unreadable_offset_link(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A link read that fails is that failure, not the "retrain" refusal
        meant for a model that recorded its offset column without a link."""
        from catboost import CatBoostRegressor

        from haute.modelling._algorithms import CATBOOST_OFFSET_METADATA_KEY

        df = _freq_frame()
        _algo, model = _fit_catboost(df, offset="exposure")

        class _LinkUnreadable:
            def get(self, key: str) -> str:
                if key == CATBOOST_OFFSET_METADATA_KEY:
                    return "exposure"
                raise RuntimeError("offset link metadata unavailable")

        monkeypatch.setattr(CatBoostRegressor, "get_metadata", lambda _model: _LinkUnreadable())

        with pytest.raises(RuntimeError, match="offset link metadata unavailable"):
            self._score_raw_catboost(model, df)


class _FakePyfunc:
    """Minimal pyfunc-shaped model: predict multiplies age by the offset.

    Receives a pandas DataFrame per the pyfunc contract; applies the offset
    itself (as a wrapped GLM would) when the column is present.
    """

    def predict(self, pdf: object) -> np.ndarray:
        base = pdf["age"].to_numpy() * 0.1  # type: ignore[index]
        if "exposure" in pdf.columns:  # type: ignore[attr-defined]
            return base * pdf["exposure"].to_numpy()  # type: ignore[index]
        return base


class TestPyfuncScorerOffset:
    """A pyfunc model whose offset is tracked separately from its features
    (the offset is not a design-matrix column) must still have the offset
    passed through to the model and required loud — pyfunc cannot
    self-describe an offset, so the offset rides via the contract.
    """

    def _model(self, link: str = "log") -> object:
        from haute._mlflow_io import ScoringModel

        # offset_column set, but NOT in feature_names — the case that
        # silently dropped the offset before the passthrough fix.
        return ScoringModel(
            model=_FakePyfunc(),
            feature_names=["age"],
            flavor="pyfunc",
            offset_column="exposure",
            offset_link=link,
        )

    @pytest.mark.parametrize("row_limit", [None, 2])
    def test_a_missing_additive_offset_is_refused(self, row_limit: int | None) -> None:
        """An additive offset is a base premium, not an exposure: it has no default."""
        from haute._model_scorer import _run_score_pipeline

        with pytest.raises(FeatureMismatchError, match="offset column 'exposure'.*base premium"):
            _run_score_pipeline(
                self._model("identity"),
                self._frame().drop("exposure").lazy(),
                task="regression",
                output_col="prediction",
                row_limit=row_limit,
            ).collect()

    @pytest.mark.parametrize("value", [None, float("nan"), float("inf")])
    def test_an_empty_or_non_finite_additive_offset_is_refused(self, value: float | None) -> None:
        from haute._model_scorer import _run_score_pipeline

        frame = self._frame().with_columns(
            pl.when(pl.int_range(pl.len()) == 1)
            .then(pl.lit(value, dtype=pl.Float64))
            .otherwise(pl.col("exposure"))
            .alias("exposure")
        )
        with pytest.raises(HauteValidationError, match="1 rows are empty or not finite"):
            _run_score_pipeline(
                self._model("identity"),
                frame.lazy(),
                task="regression",
                output_col="prediction",
            ).collect()

    def _frame(self) -> pl.DataFrame:
        return pl.DataFrame({"age": [10.0, 20.0, 30.0], "exposure": [2.0, 3.0, 4.0]})

    @pytest.mark.parametrize("source", ["live", "batch"])
    def test_offset_passed_through_to_model(self, source: str) -> None:
        from haute._model_scorer import _run_score_pipeline

        df = self._frame()
        scored = (
            _run_score_pipeline(
                self._model(),
                df.lazy(),
                task="regression",
                output_col="prediction",
                source=source,
            )
            .collect()["prediction"]
            .to_numpy()
        )
        expected = df["age"].to_numpy() * 0.1 * df["exposure"].to_numpy()
        np.testing.assert_allclose(scored, expected, rtol=1e-10)

    @pytest.mark.parametrize("row_limit", [None, 2])
    def test_a_missing_offset_is_a_full_policy_term(self, row_limit: int | None) -> None:
        from haute._model_scorer import _run_score_pipeline

        df = self._frame().drop("exposure")
        scored = _run_score_pipeline(
            self._model(),
            df.lazy(),
            task="regression",
            output_col="prediction",
            row_limit=row_limit,
        ).collect()

        np.testing.assert_allclose(
            scored["prediction"].to_numpy(), df["age"].to_numpy()[: scored.height] * 0.1
        )
        assert "exposure" not in scored.columns

    @pytest.mark.parametrize(
        "required_output_columns", [None, frozenset({"prediction"})], ids=["all", "narrow"]
    )
    def test_limited_preview_scores_with_the_offset(
        self, required_output_columns: frozenset[str] | None
    ) -> None:
        from haute._model_scorer import _run_score_pipeline

        df = self._frame().with_columns(unused=pl.lit("x"))
        scored = (
            _run_score_pipeline(
                self._model(),
                df.lazy(),
                task="regression",
                output_col="prediction",
                row_limit=2,
                required_output_columns=required_output_columns,
            )
            .head(2)
            .collect()
        )

        expected = (df["age"].to_numpy() * 0.1 * df["exposure"].to_numpy())[:2]
        np.testing.assert_allclose(scored["prediction"].to_numpy(), expected, rtol=1e-10)
        if required_output_columns is not None:
            assert scored.columns == ["prediction"]

    def test_contract_offset_overrides_when_model_cannot_self_describe(self) -> None:
        """When the model carries no offset but its contract declares one (the
        contract-driven pyfunc path), binding applies and requires it."""
        from haute._mlflow_io import ScoringModel, bind_feature_contract
        from haute._model_scorer import _run_score_pipeline
        from haute.modelling._feature_contract import build_contract

        model = ScoringModel(
            model=_FakePyfunc(),
            feature_names=["age"],
            flavor="pyfunc",
            offset_column=None,  # model cannot self-describe
        )
        contract = build_contract(
            features=["age"],
            feature_types={"age": "Float64"},
            categorical_features=[],
            target_name="y",
            target_type="Float64",
            task="regression",
            offset_column="exposure",
        )
        bound = bind_feature_contract(model, contract, model_name="'pyfunc'")
        df = self._frame()
        scored = (
            _run_score_pipeline(
                bound,
                df.lazy(),
                task="regression",
                output_col="prediction",
            )
            .collect()["prediction"]
            .to_numpy()
        )
        expected = df["age"].to_numpy() * 0.1 * df["exposure"].to_numpy()
        np.testing.assert_allclose(scored, expected, rtol=1e-10)


class TestDeployScorerOffset:
    """Container path: bundled model + contract, scored via score_graph."""

    def _graph(self, contract_path: Path):
        from haute.graph_utils import PipelineGraph
        from tests.conftest import make_output_config

        return PipelineGraph.model_validate(
            {
                "nodes": [
                    {
                        "id": "api_in",
                        "data": {
                            "label": "api_in",
                            "nodeType": "apiInput",
                            "config": quote_input_config(
                                {"age": "float", "exposure": "float"}, label="api_in"
                            ),
                        },
                    },
                    {
                        "id": "ms",
                        "data": {
                            "label": "ms",
                            "nodeType": "modelScore",
                            "config": {
                                "source_type": "run",
                                "run_id": "run_offset",
                                "artifact_path": "glm_offset.rsglm",
                                "feature_contract_path": str(contract_path),
                                "output_column": "prediction",
                            },
                        },
                    },
                    {
                        "id": "output",
                        "data": {
                            "label": "output",
                            "nodeType": "output",
                            "config": make_output_config(["prediction"]),
                        },
                    },
                ],
                "edges": [
                    {
                        "id": "e1",
                        "source": "api_in",
                        "target": "ms",
                        "sourceHandle": "api_in",
                    },
                    {"id": "e2", "source": "ms", "target": "output"},
                ],
            }
        )

    def _bundle(self, haute_scratch: Path):
        from haute.modelling._feature_contract import CONTRACT_FILENAME

        df = _freq_frame()
        algo, model = _fit_glm(df, offset="exposure")
        model_path = haute_scratch / "glm_offset.rsglm"
        algo.save(model, model_path)
        contract = build_contract(
            features=["age"],
            feature_types={"age": "Float64"},
            categorical_features=[],
            target_name="claim_count",
            target_type="Float64",
            task="regression",
            offset_column="exposure",
            offset_link="log",
        )
        contract_path = haute_scratch / CONTRACT_FILENAME
        save_contract(contract, contract_path)
        artifact_paths = {
            "ms__glm_offset.rsglm": str(model_path),
            f"ms__{CONTRACT_FILENAME}": str(contract_path),
        }
        return df, algo, model, contract_path, artifact_paths

    def test_a_deploy_payload_without_its_offset_prices_a_full_policy_term(
        self, haute_scratch: Path
    ) -> None:
        """A quote is priced for a full policy term: no exposure, or an empty one, is one."""
        pytest.importorskip("rustystats", reason="rustystats optional dependency not installed")
        from haute.deploy._scorer import score_graph

        df, algo, model, contract_path, artifact_paths = self._bundle(haute_scratch)
        full_term = algo.predict(
            model, df.with_columns(exposure=pl.lit(1.0)), ["age"], offset="exposure"
        )

        def served(payload: pl.DataFrame) -> np.ndarray:
            return score_graph(
                graph=self._graph(contract_path),
                input_df=quote_request(payload),
                input_node_ids=["api_in"],
                output_node_id="output",
                artifact_paths=artifact_paths,
            )["prediction"].to_numpy()

        np.testing.assert_allclose(served(df.drop("exposure", "claim_count")), full_term, rtol=1e-8)
        empty = df.drop("claim_count").with_columns(
            pl.lit(None, dtype=pl.Float64).alias("exposure")
        )
        np.testing.assert_allclose(served(empty), full_term, rtol=1e-8)

    def test_deploy_served_score_includes_offset(self, haute_scratch: Path) -> None:
        pytest.importorskip("rustystats", reason="rustystats optional dependency not installed")
        from haute.deploy._scorer import score_graph

        df, algo, model, contract_path, artifact_paths = self._bundle(haute_scratch)
        served = score_graph(
            graph=self._graph(contract_path),
            input_df=quote_request(df.drop("claim_count")),
            input_node_ids=["api_in"],
            output_node_id="output",
            artifact_paths=artifact_paths,
        )
        expected = algo.predict(model, df, ["age"], offset="exposure")
        np.testing.assert_allclose(
            served["prediction"].to_numpy(),
            expected,
            rtol=1e-8,
        )
