"""A run's release record (specs/deploy, Production releases what the approved run checked):
every step's record written and read back through the one validator, each refusal naming the
file and the steps, and the release code."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from haute.deploy._release_record import (
    AppImage,
    CiJob,
    ModelVersion,
    ReleaseRecord,
    Step,
    ci_job,
    passed,
    read_record,
    release_code,
    release_tag,
    released,
    staged,
    write_record,
)
from haute.errors import DeployError

COMMIT = "0123456789abcdef0123456789abcdef01234567"
IMAGE = "registry.example/pricing@sha256:" + "a" * 64
GITHUB = {"GITHUB_ACTIONS": "true", "GITHUB_RUN_ID": "77", "GITHUB_RUN_ATTEMPT": "1"}
APP = AppImage(app="pricing-staging", image=IMAGE, version="1.4.0", revision="pricing-staging--r1")
PROD_APP = AppImage(app="pricing", image=IMAGE, version="1.4.0", revision="pricing--r9")
VERSION = ModelVersion(
    endpoint="pricing-staging",
    model="main.pricing.pricing_staging",
    version="12",
    version_id="5b0c7f0e-1d1e-4f3a-9a52-6f9d0f3b8c11",
    metastore_id="0f6a6a52-2d0b-4a0f-8f1d-6b1c4e2a9d77",
)
PROD_VERSION = ModelVersion(
    endpoint="pricing",
    model="main.pricing.pricing",
    version="3",
    version_id="a1f0c9e2-71aa-4b2b-9d0d-3c4b5a6f7e80",
    metastore_id="0f6a6a52-2d0b-4a0f-8f1d-6b1c4e2a9d77",
)


def _chain(
    artefact: ModelVersion | AppImage, production: ModelVersion | AppImage
) -> dict[Step, ReleaseRecord]:
    """Every step's record of one run, the staging deploy's to the production step's."""
    target = "databricks" if isinstance(artefact, ModelVersion) else "azure-container-apps"
    first = staged(target=target, model="pricing", commit=COMMIT, artefact=artefact, environ=GITHUB)
    smoked = passed(first, "smoked", environ=GITHUB)
    checked = passed(smoked, "checked", environ=GITHUB)
    return {
        "staged": first,
        "smoked": smoked,
        "checked": checked,
        "released": released(checked, production, environ=GITHUB),
    }


@pytest.mark.parametrize(("artefact", "production"), [(APP, PROD_APP), (VERSION, PROD_VERSION)])
def test_every_steps_record_is_read_back_as_written(
    tmp_path: Path, artefact: ModelVersion | AppImage, production: ModelVersion | AppImage
) -> None:
    for step, record in _chain(artefact, production).items():
        path = tmp_path / f"{step}.json"
        write_record(path, record)
        assert read_record(path, written_by=step, target=record.target, model="pricing") == record


def test_the_record_is_canonical_json_on_one_line(tmp_path: Path) -> None:
    path = tmp_path / "checked.json"
    record = _chain(APP, PROD_APP)["checked"]
    write_record(path, record)
    raw = path.read_bytes()
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1 and b"\r" not in raw
    document = json.loads(raw)
    assert raw.decode("ascii") == json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n"
    assert document["format"] == 1


def test_each_step_keeps_the_artefact_and_the_commit_and_names_its_own_job() -> None:
    chain = _chain(VERSION, PROD_VERSION)
    second = {**GITHUB, "GITHUB_RUN_ATTEMPT": "2"}
    smoked = passed(chain["staged"], "smoked", environ=second)
    assert (smoked.staging, smoked.commit) == (VERSION, COMMIT)
    assert smoked.ci_job == CiJob(provider="github", run="77", attempt="2")
    assert chain["staged"].release_code is None and chain["smoked"].release_code is None
    assert chain["checked"].release_code == release_code(chain["checked"])
    assert chain["released"].release_code == chain["checked"].release_code
    assert chain["released"].production == PROD_VERSION


def test_the_release_code_names_the_artefact_and_the_job_that_checked_it() -> None:
    checked = _chain(APP, PROD_APP)["checked"]
    code = release_code(checked)
    assert len(code) == 8 and set(code) <= set("0123456789abcdef")
    assert release_code(checked) == code
    other_job = passed(
        _chain(APP, PROD_APP)["smoked"], "checked", environ={**GITHUB, "GITHUB_RUN_ATTEMPT": "2"}
    )
    assert other_job.release_code != code
    other_image = AppImage(
        app=APP.app, image=IMAGE.replace("a" * 64, "b" * 64), version="1.4.0", revision="r2"
    )
    assert _chain(other_image, PROD_APP)["checked"].release_code != code


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        (GITHUB, CiJob("github", "77", "1")),
        (
            {"TF_BUILD": "True", "BUILD_BUILDID": "68", "SYSTEM_JOBATTEMPT": "2"},
            CiJob("azure-devops", "68", "2"),
        ),
        (
            {"GITLAB_CI": "true", "CI_PIPELINE_ID": "901", "CI_JOB_ID": "4410"},
            CiJob("gitlab", "901", "4410"),
        ),
        ({"CI": "true"}, None),
        ({}, None),
    ],
)
def test_the_job_is_read_from_its_providers_variables(
    environ: dict[str, str], expected: CiJob | None
) -> None:
    assert ci_job(environ) == expected


def test_a_record_names_its_release_tag() -> None:
    assert release_tag(_chain(VERSION, PROD_VERSION)["released"]) == "deploy/v3"
    assert release_tag(_chain(APP, PROD_APP)["released"]) == f"deploy/{COMMIT[:7]}"
    with pytest.raises(ValueError):
        release_tag(_chain(APP, PROD_APP)["checked"])


# ── Refusals ──────────────────────────────────────────────────────────────


def _written(tmp_path: Path, document: object) -> Path:
    path = tmp_path / "record.json"
    path.write_bytes(json.dumps(document).encode("utf-8"))
    return path


def _document(step: Step = "checked") -> dict[str, object]:
    path_free = _chain(APP, PROD_APP)[step]
    from haute.deploy._release_record import _document as document

    return document(path_free)


def _refusal(path: Path, written_by: Step = "checked", **given: str) -> str:
    with pytest.raises(DeployError) as caught:
        read_record(path, written_by=written_by, **given)
    message = str(caught.value)
    assert str(path) in message
    return message


def test_a_missing_file_is_refused_naming_whose_record_was_wanted(tmp_path: Path) -> None:
    message = _refusal(tmp_path / "checked.json")
    assert "no release record" in message and "the impact analysis's record" in message


@pytest.mark.parametrize("text", ["", "not json", "[1, 2]", '"text"'])
def test_what_is_not_a_json_object_is_refused(tmp_path: Path, text: str) -> None:
    path = tmp_path / "record.json"
    path.write_text(text, encoding="utf-8")
    assert "is not a release record" in _refusal(path)


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"format": 2}, "format is 2"),
        ({"surprise": 1}, "fields a record does not: surprise"),
        ({"step": "approved"}, "step is 'approved'"),
        ({"commit": COMMIT[:12]}, "40 lower-case"),
        ({"commit": COMMIT.upper()}, "40 lower-case"),
        ({"target": ""}, "target is missing"),
        ({"model": 3}, "model is missing"),
        ({"release_code": None}, "release_code is not eight"),
        ({"release_code": "ABCDEF12"}, "release_code is not eight"),
        ({"release_code": "00000000"}, "was changed"),
        ({"production": {"kind": "app_image", **PROD_APP.__dict__}}, "names no production release"),
        ({"ci_job": {"provider": "github"}}, "ci_job"),
        ({"staging": None}, "staging is missing"),
        ({"staging": {"kind": "vm"}}, "staging.kind"),
        (
            {
                "staging": {
                    "kind": "app_image",
                    **APP.__dict__,
                    "image": "registry.example/pricing:1.4.0",
                }
            },
            "by digest",
        ),
        (
            {"staging": {"kind": "app_image", **APP.__dict__, "revision": ""}},
            "staging.revision is missing",
        ),
        (
            {"staging": {"kind": "app_image", **APP.__dict__, "region": "uk"}},
            "fields a record does not: region",
        ),
    ],
)
def test_a_record_out_of_shape_is_refused_saying_what_is_wrong(
    tmp_path: Path, change: dict[str, object], says: str
) -> None:
    path = _written(tmp_path, {**_document(), **change})
    message = _refusal(path)
    assert "is not a release record" in message and says in message, message


def test_a_code_on_an_earlier_steps_record_and_none_on_the_receipt_are_refused(
    tmp_path: Path,
) -> None:
    coded = _written(tmp_path, {**_document("smoked"), "release_code": "0123abcd"})
    assert "carries no release code" in _refusal(coded, "smoked")
    receipt = _written(tmp_path, {**_document("released"), "production": None})
    assert "production is missing" in _refusal(receipt, "released")


@pytest.mark.parametrize("found", ["staged", "smoked", "checked", "released"])
@pytest.mark.parametrize("wanted", ["staged", "smoked", "checked", "released"])
def test_every_steps_record_is_refused_by_every_reader_of_another(
    tmp_path: Path, found: Step, wanted: Step
) -> None:
    path = tmp_path / "record.json"
    write_record(path, _chain(APP, PROD_APP)[found])
    if found == wanted:
        assert read_record(path, written_by=wanted).step == found
        return
    writers = {
        "staged": "the staging deploy",
        "smoked": "the smoke test",
        "checked": "the impact analysis",
        "released": "the production step",
    }
    readers = {
        "staged": "the smoke test",
        "smoked": "the impact analysis",
        "checked": "the production step",
        "released": "the release tag",
    }
    assert f"is {writers[found]}'s record: {readers[wanted]} takes {writers[wanted]}'s" in _refusal(
        path, wanted
    )


def test_a_record_of_another_target_or_model_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "checked.json"
    write_record(path, _chain(APP, PROD_APP)["checked"])
    assert "deploys to databricks" in _refusal(path, target="databricks")
    assert "this project's is motor" in _refusal(path, model="motor")
