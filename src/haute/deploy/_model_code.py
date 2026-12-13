"""MLflow models-from-code entrypoint for HauteModel."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import mlflow.pyfunc
from mlflow.models import set_model
from mlflow.pyfunc import PythonModelContext

from haute._types import PipelineGraph


def _require_deployed_polars(deployed: str) -> None:
    """Refuse to serve under a Polars other than the one the pipeline was deployed with.

    A Polars release can change what a pipeline computes and the memory it takes,
    and the deploy's checks measured this one. The logged requirements pin it, so
    another means the serving environment did not install them.
    """
    import polars

    if polars.__version__ != deployed:
        raise RuntimeError(
            f"This model was deployed with Polars {deployed} and is loading under Polars "
            f"{polars.__version__}. A Polars release can change a pipeline's results, so the "
            f"model serves only under the Polars it was deployed with: serve it where "
            f"polars=={deployed} is installed, or deploy it again from this environment."
        )


class HauteModel(mlflow.pyfunc.PythonModel):  # type: ignore[name-defined]
    """MLflow PythonModel wrapper for a deployed haute pipeline."""

    def load_context(self, context: PythonModelContext) -> None:
        """Called once when the model is loaded for serving."""
        manifest_path = Path(context.artifacts["deploy_manifest"])
        # The model scores in its own project, the folder its manifest ships in,
        # whatever the serving process's working directory.
        from haute._project_context import ProjectContext

        # MLflow copies the bundled ``utility`` (a code path) into the model's ``code``
        # folder and puts that on the import path: it is the project's code, so the
        # finder and the cache identities search it as a project folder.
        self._project = ProjectContext.at(
            manifest_path.parent, utility_root=manifest_path.parent.parent / "code"
        )
        self._manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        _require_deployed_polars(self._manifest["polars_version"])
        self._graph = PipelineGraph.model_validate(self._manifest["pruned_graph"])
        self._input_node_ids = self._manifest["input_node_ids"]
        self._output_node_id = self._manifest["output_node_id"]
        self._output_fields = self._manifest.get("output_fields")
        # Whether a request of several quotes is answered in request order, or refused.
        from haute.deploy._request_rows import RequestRows

        self._request_rows = RequestRows.from_manifest(self._manifest["request_rows"])

        manifest_artifacts = set(self._manifest.get("artifacts", {}))
        missing_artifacts = sorted(manifest_artifacts - set(context.artifacts))
        if missing_artifacts:
            raise RuntimeError(
                "MLflow model context is missing deployment artifact(s) declared "
                f"by the manifest: {', '.join(missing_artifacts)}."
            )
        self._artifact_paths = {
            artifact_name: context.artifacts[artifact_name] for artifact_name in manifest_artifacts
        }

    def predict(
        self,
        context: PythonModelContext,
        model_input: list[dict[str, Any]],
        params: dict | None = None,
    ) -> list[dict[str, Any]]:
        """Score the request's quotes through the pipeline, in the model's project.

        The type hints are the model's signature: MLflow records an object of any values per
        quote, in and out, so a request is ``inputs``, a list of quotes, which MLflow hands
        over as they were sent, never as a pandas frame typed by the whole batch. The
        request input reads and types each quote, as a container's ``/quote`` does
        (specs/deploy).
        """

        from haute._project_context import project_scope

        with project_scope(self._project):
            return self._predict(model_input)

    def _predict(self, quotes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        from haute.deploy._response_json import response_values
        from haute.deploy._scorer import QuoteRequest, admit_deploy_execution, score_graph

        execution_context = admit_deploy_execution(
            operation="deploy_pyfunc_predict",
            row_count=len(quotes),
        )
        preserve_primary_error = False
        try:
            result = score_graph(
                graph=self._graph,
                input_df=QuoteRequest(tuple(quotes)),
                input_node_ids=self._input_node_ids,
                output_node_id=self._output_node_id,
                artifact_paths=self._artifact_paths,
                output_fields=self._output_fields,
                execution_context=execution_context,
                retain_admission_on_success=True,
                request_rows=self._request_rows,
            )
            # The container's response rows, as the JSON its response writes: MLflow's own
            # writer takes no date, time or decimal, and a NaN or an infinity is refused
            # naming its column and quote, as a container's /quote refuses it.
            with execution_context.stage("deploy_answer_rows"):
                answer = response_values(result, first_quote=None if len(quotes) == 1 else 0)
            execution_context.checkpoint(label="after_deploy_answer_rows")
            return answer
        except BaseException:
            preserve_primary_error = True
            raise
        finally:
            execution_context.release_admission(
                preserve_primary_error=preserve_primary_error,
            )


set_model(HauteModel())
