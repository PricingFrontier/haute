"""A CI job's environment, read as its provider means it.

The CI files haute generates give each step that resolves a pipeline the credentials that
takes (``haute._scaffold.PIPELINE_READ_SECRETS``), whether or not the project has set them.
GitHub gives a secret the repository lacks as an empty value, which reads as unset
everywhere. Azure DevOps leaves the macro of a variable it lacks as written, so the step's
``NAME: $(NAME)`` reaches the command as the text ``$(NAME)``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, MutableMapping

__all__ = ["drop_unexpanded_macros", "missing_credentials_hint"]


def drop_unexpanded_macros(environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Remove each variable whose value is its own Azure DevOps macro, ``$(NAME)``, and
    answer their names: the pipeline has no such variable, so the value says it is unset.
    Any other value is left alone, the macro of another variable included."""
    env = os.environ if environ is None else environ
    unset = [name for name, value in env.items() if value == f"$({name})"]
    for name in unset:
        del env[name]
    return unset


def missing_credentials_hint(error: BaseException, environ: Mapping[str, str]) -> str | None:
    """What to add to a CI job's provider when *error* is MLflow on Databricks holding no
    credentials there, or None for any other failure, another destination (a server's
    address is no secret the generated files pass, and the error's own words say where it
    goes), or outside a CI job (second branch review P05-7)."""
    from haute._scaffold import PIPELINE_READ_SECRETS
    from haute.modelling._mlflow_settings import MlflowDestinationUnconfigured

    if not isinstance(error, MlflowDestinationUnconfigured) or not environ.get("CI"):
        return None
    if error.destination != "databricks":
        return None
    names = " and ".join(PIPELINE_READ_SECRETS)
    return (
        f"This job was given no MLflow credentials. Add {names} where your CI provider keeps "
        "the project's secrets: the generated files pass them to every step that resolves "
        "the pipeline."
    )
