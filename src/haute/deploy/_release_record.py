"""A run's release record (specs/deploy, Production releases what the approved run checked).

The staging job of a generated pipeline hands one record from step to step, a JSON file each
step writes and the next is given: the staging deploy names what it put into service, the
smoke test and the impact analysis each mark the record theirs once they have passed on that
artefact, and the production step releases exactly the artefact the impact analysis's record
names, writing the receipt of what it released. Every reader goes through :func:`read_record`,
one validator, so a record of the wrong step, target or model, or one edited into another
shape, is refused in words before anything is changed.

A record says which step wrote it, not that the step ran: what vouches for it is the CI run
that made it and the provider's artifact store that carried it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, get_args

from haute._file_ops import atomic_write_bytes
from haute._workbench_rollout import DIGEST_REFERENCE
from haute.errors import DeployError

__all__ = [
    "RECORD_FORMAT",
    "TAKES",
    "AppImage",
    "CiJob",
    "ModelVersion",
    "ReleaseRecord",
    "Step",
    "ci_job",
    "passed",
    "read_record",
    "release_code",
    "release_tag",
    "released",
    "staged",
    "write_record",
]

#: The record's format; a record of another is refused, never read as this one.
RECORD_FORMAT = 1

Step = Literal["staged", "smoked", "checked", "released"]
_STEPS: tuple[Step, ...] = get_args(Step)

#: The record each step takes: the smoke test the staging deploy's, the impact analysis the
#: smoke test's, the production step the impact analysis's.
TAKES: dict[Step, Step] = {"smoked": "staged", "checked": "smoked", "released": "checked"}

#: The step that writes a record, as a refusal names it.
_WRITER: dict[Step, str] = {
    "staged": "the staging deploy",
    "smoked": "the smoke test",
    "checked": "the impact analysis",
    "released": "the production step",
}
#: What reads a record of each step, as a refusal names it.
_READER: dict[Step, str] = {
    "staged": "the smoke test",
    "smoked": "the impact analysis",
    "checked": "the production step",
    "released": "the release tag",
}

_COMMIT = re.compile(r"[0-9a-f]{40}")
_CODE = re.compile(r"[0-9a-f]{8}")
#: The steps whose record carries a release code: the impact analysis's, which makes it, and
#: the production step's, which repeats it.
_CODED: frozenset[Step] = frozenset({"checked", "released"})


@dataclass(frozen=True)
class ModelVersion:
    """A Databricks model version: the endpoint that serves it, the registered model's full
    name, the version, and the identity Unity Catalog gives it (``id``, ``metastore_id``)."""

    endpoint: str
    model: str
    version: str
    version_id: str
    metastore_id: str


@dataclass(frozen=True)
class AppImage:
    """An image on an Azure container app: the app, the image by digest, its version and the
    revision that runs it."""

    app: str
    image: str
    version: str
    revision: str


Artefact = ModelVersion | AppImage

_KINDS: dict[str, type[ModelVersion] | type[AppImage]] = {
    "model_version": ModelVersion,
    "app_image": AppImage,
}


@dataclass(frozen=True)
class CiJob:
    """The CI job that wrote a record, as its provider's own variables name it."""

    provider: str
    run: str
    attempt: str


@dataclass(frozen=True)
class ReleaseRecord:
    """One step's record of a run's release (module docstring)."""

    step: Step
    target: str
    model: str
    commit: str
    ci_job: CiJob | None
    staging: Artefact
    production: Artefact | None = None
    release_code: str | None = None


#: Each provider's variables naming a job: the one that says it is the provider, then the
#: run's and the attempt's (or job's).
_PROVIDERS: tuple[tuple[str, str, str, str], ...] = (
    ("github", "GITHUB_ACTIONS", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"),
    ("azure-devops", "TF_BUILD", "BUILD_BUILDID", "SYSTEM_JOBATTEMPT"),
    ("gitlab", "GITLAB_CI", "CI_PIPELINE_ID", "CI_JOB_ID"),
)


def ci_job(environ: Mapping[str, str] | None = None) -> CiJob | None:
    """The CI job this process runs in, read from its provider's own variables; None outside
    the three providers' CI."""
    env = os.environ if environ is None else environ
    for provider, flag, run, attempt in _PROVIDERS:
        if env.get(flag, "").lower() == "true":
            return CiJob(provider=provider, run=env.get(run, ""), attempt=env.get(attempt, ""))
    return None


def _artefact_document(artefact: Artefact) -> dict[str, str]:
    kind = "model_version" if isinstance(artefact, ModelVersion) else "app_image"
    return {"kind": kind, **artefact.__dict__}


def _document(record: ReleaseRecord) -> dict[str, Any]:
    return {
        "format": RECORD_FORMAT,
        "step": record.step,
        "target": record.target,
        "model": record.model,
        "commit": record.commit,
        "ci_job": None if record.ci_job is None else dict(record.ci_job.__dict__),
        "staging": _artefact_document(record.staging),
        "production": None if record.production is None else _artefact_document(record.production),
        "release_code": record.release_code,
    }


def _canonical(record: ReleaseRecord) -> str:
    """The record as canonical JSON: keys sorted, compact, ASCII, one line."""
    return json.dumps(_document(record), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def release_code(record: ReleaseRecord) -> str:
    """The first eight hexadecimal digits of the SHA-256 of *record*'s canonical JSON without
    its code: it names the artefact, the commit and the job that checked it, so a check run
    again makes another code but by a one-in-four-billion chance."""
    digest = hashlib.sha256(_canonical(replace(record, release_code=None)).encode("ascii"))
    return digest.hexdigest()[:8]


def write_record(path: Path, record: ReleaseRecord) -> None:
    """Write *record* to *path* as its canonical JSON and a newline, atomically."""
    atomic_write_bytes(path, (_canonical(record) + "\n").encode("ascii"))


def staged(
    *,
    target: str,
    model: str,
    commit: str,
    artefact: Artefact,
    environ: Mapping[str, str] | None = None,
) -> ReleaseRecord:
    """The staging deploy's record of *artefact*, put into service for *commit*."""
    return ReleaseRecord(
        step="staged",
        target=target,
        model=model,
        commit=commit,
        ci_job=ci_job(environ),
        staging=artefact,
    )


def passed(
    record: ReleaseRecord,
    step: Literal["smoked", "checked"],
    *,
    environ: Mapping[str, str] | None = None,
) -> ReleaseRecord:
    """The record *step* writes once it has passed on the artefact *record* names, *record*
    being the one it takes: written by this job, and for the impact analysis with its code."""
    if TAKES[step] != record.step:
        raise ValueError(
            f"{_WRITER[step]} takes {_WRITER[TAKES[step]]}'s record, not {record.step}"
        )
    written = replace(record, step=step, ci_job=ci_job(environ), release_code=None)
    if step == "checked":
        written = replace(written, release_code=release_code(written))
    return written


def released(
    record: ReleaseRecord, production: Artefact, *, environ: Mapping[str, str] | None = None
) -> ReleaseRecord:
    """The production step's receipt: the impact analysis's *record* released as
    *production*, its release code kept."""
    if record.step != "checked":
        raise ValueError(
            f"the production step releases the impact analysis's record, not {record.step}"
        )
    return replace(record, step="released", ci_job=ci_job(environ), production=production)


def release_tag(record: ReleaseRecord) -> str:
    """The git tag a generated production job pushes for the release *record* received:
    ``deploy/v<version>`` for a Databricks model version, ``deploy/<short commit>`` for an
    image, which marks the commit released and not the image."""
    if record.step != "released" or record.production is None:
        raise ValueError("a release tag is read from the production step's record")
    if isinstance(record.production, ModelVersion):
        return f"deploy/v{record.production.version}"
    return f"deploy/{record.commit[:7]}"


# ── Reading ───────────────────────────────────────────────────────────────


class _RecordShapeError(Exception):
    """What is wrong with a record, before the file is named."""


def _text(document: Mapping[str, Any], key: str, where: str) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value:
        raise _RecordShapeError(f"{where}{key} is missing or not a text")
    return value


def _artefact(value: object, where: str) -> Artefact:
    if not isinstance(value, dict):
        raise _RecordShapeError(f"{where} is missing or not an object")
    kind = value.get("kind")
    shape = _KINDS.get(kind) if isinstance(kind, str) else None
    if shape is None:
        raise _RecordShapeError(f"{where}.kind is not one of {', '.join(sorted(_KINDS))}")
    names = list(shape.__dataclass_fields__)
    extra = sorted(set(value) - {"kind", *names})
    if extra:
        raise _RecordShapeError(f"{where} holds fields a record does not: {', '.join(extra)}")
    fields = {name: _text(value, name, f"{where}.") for name in names}
    artefact = shape(**fields)
    if isinstance(artefact, AppImage) and not DIGEST_REFERENCE.fullmatch(artefact.image):
        raise _RecordShapeError(
            f"{where}.image does not name the image by digest: {artefact.image}"
        )
    return artefact


def _ci_job(value: object) -> CiJob | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"provider", "run", "attempt"}:
        raise _RecordShapeError("ci_job is not an object of provider, run and attempt")
    if not all(isinstance(value[key], str) for key in value):
        raise _RecordShapeError("ci_job's provider, run and attempt are not all texts")
    return CiJob(provider=value["provider"], run=value["run"], attempt=value["attempt"])


def _record(document: object) -> ReleaseRecord:
    if not isinstance(document, dict):
        raise _RecordShapeError("it is not a JSON object")
    if document.get("format") != RECORD_FORMAT:
        raise _RecordShapeError(f"its format is {document.get('format')!r}, not {RECORD_FORMAT}")
    known = {"format", *ReleaseRecord.__dataclass_fields__}
    extra = sorted(set(document) - known)
    if extra:
        raise _RecordShapeError(f"it holds fields a record does not: {', '.join(extra)}")
    step = document.get("step")
    if step not in _STEPS:
        raise _RecordShapeError(f"its step is {step!r}, not one of {', '.join(_STEPS)}")
    commit = _text(document, "commit", "")
    if not _COMMIT.fullmatch(commit):
        raise _RecordShapeError(f"its commit is not 40 lower-case hexadecimal digits: {commit}")
    code = document.get("release_code")
    if step in _CODED:
        if not isinstance(code, str) or not _CODE.fullmatch(code):
            raise _RecordShapeError("its release_code is not eight lower-case hexadecimal digits")
    elif code is not None:
        raise _RecordShapeError(f"{_WRITER[step]}'s record carries no release code")
    production = document.get("production")
    if step == "released":
        production_artefact: Artefact | None = _artefact(production, "production")
    elif production is not None:
        raise _RecordShapeError(f"{_WRITER[step]}'s record names no production release")
    else:
        production_artefact = None
    record = ReleaseRecord(
        step=step,
        target=_text(document, "target", ""),
        model=_text(document, "model", ""),
        commit=commit,
        ci_job=_ci_job(document.get("ci_job")),
        staging=_artefact(document.get("staging"), "staging"),
        production=production_artefact,
        release_code=code if step in _CODED else None,
    )
    if step == "checked" and release_code(record) != code:
        raise _RecordShapeError("its release_code is not the one its fields give: it was changed")
    return record


def read_record(
    path: Path, *, written_by: Step, target: str | None = None, model: str | None = None
) -> ReleaseRecord:
    """The record the step *written_by* wrote at *path*, of *target* and *model* when given,
    or a :class:`~haute.errors.DeployError` naming the file and what is wrong with it."""
    try:
        text = path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        raise DeployError(
            f"{path}: there is no release record here. {_READER[written_by].capitalize()} "
            f"takes {_WRITER[written_by]}'s record of this run."
        ) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise DeployError(f"{path}: the release record could not be read: {exc}") from None
    try:
        record = _record(json.loads(text))
    except json.JSONDecodeError:
        raise DeployError(f"{path} is not a release record: it is not JSON.") from None
    except _RecordShapeError as exc:
        raise DeployError(f"{path} is not a release record: {exc}.") from None
    if record.step != written_by:
        raise DeployError(
            f"{path} is {_WRITER[record.step]}'s record: {_READER[written_by]} takes "
            f"{_WRITER[written_by]}'s."
        )
    if target is not None and record.target != target:
        raise DeployError(
            f"{path} is a record of a release to {record.target}, and this project deploys "
            f"to {target}."
        )
    if model is not None and record.model != model:
        raise DeployError(
            f"{path} is a record of the model {record.model}, and this project's is {model}."
        )
    return record
