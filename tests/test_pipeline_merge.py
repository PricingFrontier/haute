"""The node-by-node merge of a project's pipelines, through a real bring-in (specs/git-
integration "Node by node", low-level "Node by node"): git's own conflicts in a pipeline
become node choices, Haute's generated parts never conflict, and a merged pipeline is only
recorded when it loads."""

from __future__ import annotations

from pathlib import Path

import pytest

from haute._git import (
    GitMergeUnloadableError,
    bring_in,
    check_bring_in,
    commit_milestone,
    commit_save,
    prepare_bring_in,
    push_working_pair,
    set_working_branch,
    snapshot_for_bring_in,
)
from haute.routes._helpers import parse_pipeline_to_graph
from haute.schemas import GitBringInCheck, GitBringInRequest, GitConflictChoice
from tests._git_helpers import git_run, init_repo
from tests._project import use_project

W = "mine-rates"
HEADER = (
    "import polars as pl\n\nimport haute\n\n"
    'pipeline = haute.Pipeline("main", description="merge")\n'
)


def _node(name: str, body: str, inputs: tuple[str, ...] = ()) -> str:
    params = ", ".join(f"{i}: pl.LazyFrame" for i in inputs)
    return f"\n\n@pipeline.polars\ndef {name}({params}) -> pl.LazyFrame:\n    return {body}\n"


def _pipeline(*nodes: str) -> str:
    return HEADER + "".join(nodes)


QUOTES = _node("quotes", 'pl.DataFrame({"x": [1]}).lazy()')
PRICED = _node("priced", "quotes.with_columns(rate=pl.lit(1.0))", ("quotes",))


def _commit_on_branch(repo: Path, files: dict[str, str | None], message: str = "m") -> None:
    for name, text in files.items():
        path = repo / name
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    assert commit_save(sorted(files), W, cwd=repo) is not None
    commit_milestone(message, repo, cwd=repo)


def _on_main(other: Path, files: dict[str, str | None], message: str) -> str:
    git_run(other, "checkout", "-q", "main")
    git_run(other, "pull", "-q", "--ff-only", "origin", "main")
    for name, text in files.items():
        path = other / name
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    git_run(other, "add", "-A")
    git_run(other, "commit", "-q", "-m", message)
    git_run(other, "push", "-q", "origin", "main")
    return git_run(other, "rev-parse", "HEAD")


@pytest.fixture
def team(tmp_path: Path) -> tuple[Path, Path]:
    bare = tmp_path / "origin.git"
    git_run(tmp_path, "init", "--bare", "-b", "main", str(bare))
    mine = tmp_path / "mine"
    mine.mkdir()
    init_repo(mine, user="Me")
    (mine / "haute.toml").write_text("[project]\n", encoding="utf-8")
    (mine / ".gitignore").write_text(".haute/\n", encoding="utf-8")
    (mine / "main.py").write_text(_pipeline(QUOTES, PRICED), encoding="utf-8", newline="\n")
    (mine / "utility").mkdir()
    (mine / "utility" / "rates.py").write_text("BASE = 1.0\n", encoding="utf-8", newline="\n")
    git_run(mine, "add", "-A")
    git_run(mine, "commit", "-q", "-m", "pipeline")
    git_run(mine, "remote", "add", "origin", str(bare))
    git_run(mine, "push", "-q", "origin", "main")
    use_project(mine)
    set_working_branch(W, mine, create=True, cwd=mine)
    other = tmp_path / "other"
    git_run(tmp_path, "clone", "-q", str(bare), str(other))
    git_run(other, "config", "user.name", "Teammate")
    git_run(other, "config", "user.email", "teammate@example.com")
    return mine, other


def _check(mine: Path) -> GitBringInCheck:
    return check_bring_in(prepare_bring_in("origin", mine, cwd=mine), mine, cwd=mine)


def _bring_in(
    mine: Path, check: GitBringInCheck, choices: dict[str, str], whole: str | None = None
):  # type: ignore[no-untyped-def]
    request = GitBringInRequest(
        remote="origin",
        working_branch=check.working_branch,
        default_branch=check.default_branch,
        default_sha=check.default_sha,
        working_sha=check.working_sha,
        choices=[GitConflictChoice(id=cid, take=take) for cid, take in choices.items()],  # type: ignore[arg-type]
        whole_pipelines=whole,  # type: ignore[arg-type]
    )
    snapshot = snapshot_for_bring_in("origin", check.default_branch, check.working_branch, cwd=mine)
    return bring_in(request, snapshot, mine, cwd=mine)


def _codes(mine: Path) -> dict[str, str]:
    graph = parse_pipeline_to_graph(mine / "main.py", project_root=mine)
    return {node.id: str(node.data.config.get("code", "")) for node in graph.nodes}


class TestNodeByNode:
    def test_the_same_node_changed_on_both_sides_is_a_node_conflict(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        mine_priced = _node("priced", "quotes.with_columns(rate=pl.lit(1.1))", ("quotes",))
        theirs_priced = _node("priced", "quotes.with_columns(rate=pl.lit(1.2))", ("quotes",))
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, mine_priced)})
        push_working_pair("origin", mine, cwd=mine)
        _on_main(other, {"main.py": _pipeline(QUOTES, theirs_priced)}, "pr")
        check = _check(mine)
        assert check.pipelines_merged
        (conflict,) = check.conflicts
        assert (conflict.kind, conflict.node, conflict.module_file) == ("node", "priced", "main.py")
        assert "1.1" in (conflict.yours.code or "") and "1.2" in (conflict.theirs.code or "")

        _bring_in(mine, check, {conflict.id: "theirs"})
        assert "1.2" in _codes(mine)["priced"]
        assert "<<<<<<<" not in (mine / "main.py").read_text()

    def test_two_nodes_added_on_each_side_merge_with_no_conflict(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        mine_node = _node("discounted", "priced.with_columns(d=pl.lit(0.9))", ("priced",))
        theirs_node = _node("loaded", "priced.with_columns(l=pl.lit(1.1))", ("priced",))
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, PRICED, mine_node)})
        push_working_pair("origin", mine, cwd=mine)
        _on_main(other, {"main.py": _pipeline(QUOTES, PRICED, theirs_node)}, "pr")
        check = _check(mine)
        assert check.pipelines_merged and check.conflicts == [] and check.unloadable is None
        _bring_in(mine, check, {})
        assert set(_codes(mine)) == {"quotes", "priced", "discounted", "loaded"}

    def test_deleted_on_one_side_and_changed_on_the_other(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        extra = _node("extra", "quotes.with_columns(e=pl.lit(1))", ("quotes",))
        changed = _node("extra", "quotes.with_columns(e=pl.lit(2))", ("quotes",))
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, PRICED, extra)})
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")  # main holds extra too
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, PRICED, changed)}, "change extra")
        push_working_pair("origin", mine, cwd=mine)
        _on_main(other, {"main.py": _pipeline(QUOTES, PRICED)}, "pr deletes extra")
        check = _check(mine)
        (conflict,) = check.conflicts
        assert (conflict.node, conflict.theirs.state, conflict.yours.state) == (
            "extra",
            "deleted",
            "changed",
        )
        _bring_in(mine, check, {conflict.id: "theirs"})
        assert "extra" not in _codes(mine)

    def test_the_whole_choice_takes_one_side_exactly(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        mine_priced = _node("priced", "quotes.with_columns(rate=pl.lit(1.1))", ("quotes",))
        theirs_text = _pipeline(
            QUOTES, _node("priced", "quotes.with_columns(rate=pl.lit(1.2))", ("quotes",))
        )
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, mine_priced)})
        push_working_pair("origin", mine, cwd=mine)
        _on_main(other, {"main.py": theirs_text}, "pr")
        check = _check(mine)
        _bring_in(mine, check, {}, whole="theirs")
        assert (mine / "main.py").read_text() == theirs_text

    def test_a_merge_that_does_not_load_is_offered_the_whole_choice(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        # Each side adds a node; their names differ only in letter case, which a pipeline
        # cannot hold. No part conflicts, and the merge cannot load.
        mine_node = _node("rates", "priced.with_columns(r=pl.lit(1))", ("priced",))
        theirs_node = _node("Rates", "priced.with_columns(r=pl.lit(2))", ("priced",))
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, PRICED, mine_node)})
        push_working_pair("origin", mine, cwd=mine)
        _on_main(other, {"main.py": _pipeline(QUOTES, PRICED, theirs_node)}, "pr")
        check = _check(mine)
        assert check.conflicts == [] and check.pipelines_merged
        assert check.unloadable is not None and check.unloadable.path == "main.py"
        with pytest.raises(GitMergeUnloadableError):
            _bring_in(mine, check, {})
        _bring_in(mine, check, {}, whole="yours")
        assert set(_codes(mine)) == {"quotes", "priced", "rates"}

    def test_a_utility_conflict_beside_node_changes_keeps_both_node_changes(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        mine_quotes = _node("quotes", 'pl.DataFrame({"x": [2]}).lazy()')
        theirs_priced = _node("priced", "quotes.with_columns(rate=pl.lit(1.5))", ("quotes",))
        _commit_on_branch(
            mine, {"main.py": _pipeline(mine_quotes, PRICED), "utility/rates.py": "BASE = 1.1\n"}
        )
        push_working_pair("origin", mine, cwd=mine)
        _on_main(
            other,
            {"main.py": _pipeline(QUOTES, theirs_priced), "utility/rates.py": "BASE = 1.2\n"},
            "pr",
        )
        check = _check(mine)
        assert check.unloadable is None
        (conflict,) = [c for c in check.conflicts if c.kind == "file"]
        assert conflict.label == "utility/rates.py"
        _bring_in(mine, check, {c.id: "yours" for c in check.conflicts})
        codes = _codes(mine)
        assert "[2]" in codes["quotes"] and "1.5" in codes["priced"]
        assert (mine / "utility" / "rates.py").read_text() == "BASE = 1.1\n"


FACTORS = """import haute
import polars as pl

RATE = {rate}

submodel = haute.Submodel(
    "factors",
    definition_id="definition_factors",
    input_ports=[{{"name": "rows", "targets": [{{"node_id": "scaled"}}]}}],
    output_ports=[{{"name": "factored", "source": {{"node_id": "factor"}}}}],
    pipeline_dir="..",
)


@submodel.polars
def scaled(rows: pl.LazyFrame) -> pl.LazyFrame:
    return rows.with_columns(y=pl.col("x") * {scale})


@submodel.polars
def factor(scaled: pl.LazyFrame) -> pl.LazyFrame:
    return scaled.with_columns(factor=pl.lit(RATE))


submodel.connect("scaled", "factor")
"""


def _with_factors(name: str, report: str = "factored") -> str:
    return (
        "import polars as pl\n\nimport haute\n\nfrom modules import factors\n\n"
        f'pipeline = haute.Pipeline("{name}", description="merge")\n'
        + QUOTES
        + _node("report", report, ("factored",))
        + '\n\npipeline.submodel(factors.submodel, "factors")\n'
        'pipeline.connect("quotes", "factors", target_port="rows")\n'
        'pipeline.connect("factors", "report", source_port="factored")\n'
    )


class TestSubmodelsAndPipelines:
    @pytest.fixture
    def shared(self, team: tuple[Path, Path]) -> tuple[Path, Path]:
        """Two pipelines beside each other share one submodel module."""
        mine, other = team
        _commit_on_branch(
            mine,
            {
                "main.py": _with_factors("main"),
                "second.py": _with_factors("second"),
                "modules/__init__.py": "",
                "modules/factors.py": FACTORS.format(rate="1.0", scale="3"),
            },
            "submodel",
        )
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")
        return mine, other

    def test_a_shared_submodel_is_merged_once_and_its_module_code_kept(
        self, shared: tuple[Path, Path]
    ) -> None:
        mine, other = shared
        # Both sides change the first pipeline's `report` (a conflict, so the pipelines are
        # merged node by node), and main also changes the shared submodel's module code and
        # one of its nodes. Nothing of main's submodel change is lost.
        mine_report = _with_factors("main", "factored.with_columns(z=pl.lit(1))")
        theirs_report = _with_factors("main", "factored.with_columns(z=pl.lit(2))")
        _commit_on_branch(mine, {"main.py": mine_report})
        _on_main(
            other,
            {"main.py": theirs_report, "modules/factors.py": FACTORS.format(rate="2.0", scale="4")},
            "pr",
        )
        check = _check(mine)
        assert check.pipelines_merged
        (conflict,) = check.conflicts
        assert conflict.id == "node:main.py:report"
        _bring_in(mine, check, {conflict.id: "yours"})
        module = (mine / "modules" / "factors.py").read_text()
        assert "RATE = 2.0" in module and "* 4" in module
        assert "z=pl.lit(1)" in (mine / "main.py").read_text()
        for pipeline in ("main.py", "second.py"):
            graph = parse_pipeline_to_graph(mine / pipeline, project_root=mine)
            (definition,) = (graph.submodels or {}).values()
            assert definition.graph.preamble == "RATE = 2.0"

    def test_a_shared_submodel_changed_on_both_sides_is_one_conflict(
        self, shared: tuple[Path, Path]
    ) -> None:
        mine, other = shared
        _commit_on_branch(mine, {"modules/factors.py": FACTORS.format(rate="1.5", scale="3")})
        _on_main(other, {"modules/factors.py": FACTORS.format(rate="2.0", scale="3")}, "pr")
        check = _check(mine)
        (conflict,) = check.conflicts
        assert (conflict.kind, conflict.id) == ("module", "module:modules/factors.py")
        _bring_in(mine, check, {conflict.id: "theirs"})
        assert "RATE = 2.0" in (mine / "modules" / "factors.py").read_text()

    def test_a_pipeline_deleted_on_one_side_and_changed_on_the_other_is_one_choice(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        second = _pipeline(QUOTES).replace('"main"', '"second"')
        _commit_on_branch(mine, {"second.py": second}, "second pipeline")
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")
        changed = second.replace('description="merge"', 'description="changed"')
        _commit_on_branch(mine, {"second.py": changed}, "describe second")
        _on_main(other, {"second.py": None}, "pr deletes second")
        check = _check(mine)
        (conflict,) = check.conflicts
        assert (conflict.kind, conflict.yours.state, conflict.theirs.state) == (
            "pipeline",
            "kept",
            "deleted",
        )
        _bring_in(mine, check, {conflict.id: "yours"})
        assert 'description="changed"' in (mine / "second.py").read_text()

    def test_a_node_that_takes_an_input_the_merge_drops_is_refused(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        # Main renames `quotes` and points `priced` at the new name; mine changes `priced`
        # but still reads `quotes`. Keeping mine would take an input the merge drops.
        mine_priced = _node("priced", "quotes.with_columns(rate=pl.lit(1.1))", ("quotes",))
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, mine_priced)})
        renamed = _node("quotes_in", 'pl.DataFrame({"x": [1]}).lazy()')
        theirs_priced = _node("priced", "quotes_in.with_columns(rate=pl.lit(1.0))", ("quotes_in",))
        _on_main(other, {"main.py": _pipeline(renamed, theirs_priced)}, "pr renames quotes")
        check = _check(mine)
        (conflict,) = check.conflicts
        before = git_run(mine, "rev-parse", W)
        with pytest.raises(GitMergeUnloadableError, match="'priced' takes 'quotes' as an input"):
            _bring_in(mine, check, {conflict.id: "yours"})
        assert git_run(mine, "rev-parse", W) == before
        _bring_in(mine, check, {conflict.id: "theirs"})
        assert set(_codes(mine)) == {"quotes_in", "priced"}


class TestIdentityAndBindings:
    def test_two_folders_with_one_definition_id_keep_their_own_modules(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        _commit_on_branch(
            mine,
            {
                "haute.toml": '[project]\npipeline = "rating/main.py"\n',
                "main.py": _with_factors("main"),
                "modules/__init__.py": "",
                "modules/factors.py": FACTORS.format(rate="1.0", scale="3"),
                "rating/main.py": _with_factors("rating"),
                "rating/modules/__init__.py": "",
                "rating/modules/factors.py": FACTORS.format(rate="5.0", scale="3"),
            },
            "two folders",
        )
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")
        # A conflict in the root pipeline merges the pipelines node by node; main also
        # changes the rating folder's own module.
        _commit_on_branch(mine, {"main.py": _with_factors("main", "factored.select('x')")})
        _on_main(
            other,
            {
                "main.py": _with_factors("main", "factored.select('y')"),
                "rating/modules/factors.py": FACTORS.format(rate="9.0", scale="3"),
            },
            "pr",
        )
        check = _check(mine)
        assert check.pipelines_merged
        _bring_in(mine, check, {c.id: "yours" for c in check.conflicts})
        assert "RATE = 1.0" in (mine / "modules" / "factors.py").read_text()
        assert "RATE = 9.0" in (mine / "rating" / "modules" / "factors.py").read_text()

    def test_a_node_keeps_the_connections_of_the_version_chosen(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        extra = _node("other_rows", 'pl.DataFrame({"x": [9]}).lazy()')
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, PRICED, extra)}, "add other_rows")
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")
        # Mine rewires `priced` to `other_rows`, keeping `quotes`; main changes `priced`'s
        # code, still reading `quotes`. The node and its inputs are one choice.
        rewired = _node("priced", "other_rows.with_columns(rate=pl.lit(1.0))", ("other_rows",))
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, rewired, extra)})
        changed = _node("priced", "quotes.with_columns(rate=pl.lit(2.0))", ("quotes",))
        _on_main(other, {"main.py": _pipeline(QUOTES, changed, extra)}, "pr")
        check = _check(mine)
        (conflict,) = check.conflicts
        assert conflict.id == "node:main.py:priced"
        _bring_in(mine, check, {conflict.id: "theirs"})
        graph = parse_pipeline_to_graph(mine / "main.py", project_root=mine)
        assert {(e.source, e.target) for e in graph.edges} == {("quotes", "priced")}
        assert "pl.lit(2.0)" in _codes(mine)["priced"]

    def test_a_node_keeps_its_inputs_in_their_order(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        lookup = _node("a_lookup", 'pl.DataFrame({"x": [2]}).lazy()')
        joined = _node("joined", "z_quotes.join(a_lookup, on='x')", ("z_quotes", "a_lookup"))
        z_quotes = _node("z_quotes", 'pl.DataFrame({"x": [1]}).lazy()')
        start = _pipeline(z_quotes, lookup, joined, PRICED.replace("quotes", "z_quotes"))
        _commit_on_branch(mine, {"main.py": start}, "joined")
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")
        # A conflict on `priced` merges the pipeline node by node; `joined` is untouched.
        mine_priced = _node("priced", "z_quotes.with_columns(rate=pl.lit(1.1))", ("z_quotes",))
        theirs_priced = _node("priced", "z_quotes.with_columns(rate=pl.lit(1.2))", ("z_quotes",))
        _commit_on_branch(mine, {"main.py": _pipeline(z_quotes, lookup, joined, mine_priced)})
        _on_main(other, {"main.py": _pipeline(z_quotes, lookup, joined, theirs_priced)}, "pr")
        check = _check(mine)
        (conflict,) = check.conflicts
        _bring_in(mine, check, {conflict.id: "yours"})
        graph = parse_pipeline_to_graph(mine / "main.py", project_root=mine)
        into_joined = [e.source for e in graph.edges if e.target == "joined"]
        assert into_joined == ["z_quotes", "a_lookup"]
        assert (
            "def joined(z_quotes: pl.LazyFrame, a_lookup: pl.LazyFrame)"
            in (mine / "main.py").read_text()
        )

    def test_a_conflict_names_each_sides_inputs(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        extra = _node("other_rows", 'pl.DataFrame({"x": [9]}).lazy()')
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, PRICED, extra)}, "add other_rows")
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")
        rewired = _node("priced", "other_rows.with_columns(rate=pl.lit(1.0))", ("other_rows",))
        _commit_on_branch(mine, {"main.py": _pipeline(QUOTES, rewired, extra)})
        changed = _node("priced", "quotes.with_columns(rate=pl.lit(2.0))", ("quotes",))
        _on_main(other, {"main.py": _pipeline(QUOTES, changed, extra)}, "pr")
        (conflict,) = _check(mine).conflicts
        assert (conflict.yours.inputs, conflict.theirs.inputs) == (["other_rows"], ["quotes"])

    @staticmethod
    def _uses(module: str, report: str, *, twice: bool = False, rewired: bool = False) -> str:
        """The root pipeline using the `factors` definition from *module*, once or twice."""
        source = _with_factors("main", report)
        source = source.replace("from modules import factors", f"from modules import {module}")
        source = source.replace("factors.submodel", f"{module}.submodel")
        if twice:
            source += (
                f'pipeline.submodel({module}.submodel, "again", instance_of="factors")\n'
                f'pipeline.connect("{"factors" if rewired else "quotes"}", "again", '
                f"{'source_port=' + chr(34) + 'factored' + chr(34) + ', ' if rewired else ''}"
                'target_port="rows")\n'
            )
        return source

    def _rename_setup(self, team: tuple[Path, Path], *, twice: bool) -> tuple[Path, Path]:
        mine, other = team
        _commit_on_branch(
            mine,
            {
                "main.py": self._uses("factors", "factored", twice=twice),
                "modules/__init__.py": "",
                "modules/factors.py": FACTORS.format(rate="1.0", scale="3"),
            },
            "submodel",
        )
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")
        # Mine changes the module's rate; main renames the module, keeping its content. Both
        # change `report`, so the pipelines are merged node by node.
        _commit_on_branch(
            mine,
            {
                "main.py": self._uses("factors", "factored.select('x')", twice=twice),
                "modules/factors.py": FACTORS.format(rate="2.0", scale="3"),
            },
        )
        _on_main(
            other,
            {
                "main.py": self._uses(
                    "renamed", "factored.select('y')", twice=twice, rewired=twice
                ),
                "modules/factors.py": None,
                "modules/renamed.py": FACTORS.format(rate="1.0", scale="3"),
            },
            "pr renames the module",
        )
        return mine, other

    def test_a_module_renamed_on_one_side_keeps_the_other_sides_change(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, _other = self._rename_setup(team, twice=False)
        check = _check(mine)
        assert [c.kind for c in check.conflicts] == ["node"]  # the rename is no conflict
        _bring_in(mine, check, {c.id: "yours" for c in check.conflicts})
        assert not (mine / "modules" / "factors.py").exists()
        assert "RATE = 2.0" in (mine / "modules" / "renamed.py").read_text()
        graph = parse_pipeline_to_graph(mine / "main.py", project_root=mine)
        (definition,) = (graph.submodels or {}).values()
        assert definition.graph.preamble == "RATE = 2.0"

    def test_every_use_of_a_renamed_definition_shares_one_merged_definition(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, _other = self._rename_setup(team, twice=True)
        check = _check(mine)
        _bring_in(
            mine, check, {c.id: "yours" if c.kind == "node" else "theirs" for c in check.conflicts}
        )
        graph = parse_pipeline_to_graph(mine / "main.py", project_root=mine)
        occurrences = [n for n in graph.nodes if n.data.nodeType == "submodel"]
        assert len(occurrences) == 2
        (definition,) = (graph.submodels or {}).values()
        assert definition.graph.preamble == "RATE = 2.0"
        assert definition.file == "modules/renamed.py"


def _module(definition: str, first: str, second: str, rate: str) -> str:
    """A submodel module whose definition id and node names are its own."""
    return (
        FACTORS.format(rate=rate, scale="3")
        .replace("RATE", f"RATE_{definition.upper()}")
        .replace('"factors"', f'"{definition}"')
        .replace("definition_factors", f"definition_{definition}")
        .replace("scaled", first)
        .replace("def factor(", f"def {second}(")
        .replace('"factor"', f'"{second}"')
        .replace(f'connect("{first}", "factor")', f'connect("{first}", "{second}")')
    )


def _two_submodels(first_module: str, second_module: str, report: str) -> str:
    return (
        "import polars as pl\n\nimport haute\n\n"
        f"from modules import {first_module}, {second_module}\n\n"
        'pipeline = haute.Pipeline("main", description="merge")\n'
        + QUOTES
        + _node("report", report, ("factored",))
        + f'\n\npipeline.submodel({first_module}.submodel, "alpha")\n'
        f'pipeline.submodel({second_module}.submodel, "beta")\n'
        'pipeline.connect("quotes", "alpha", target_port="rows")\n'
        'pipeline.connect("alpha", "beta", source_port="factored", target_port="rows")\n'
        'pipeline.connect("beta", "report", source_port="factored")\n'
    )


class TestRenames:
    def test_a_shared_module_renamed_on_one_side_saves_for_every_pipeline(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        uses = TestIdentityAndBindings._uses
        _commit_on_branch(
            mine,
            {
                "main.py": uses("factors", "factored"),
                "second.py": uses("factors", "factored").replace('"main"', '"second"'),
                "modules/__init__.py": "",
                "modules/factors.py": FACTORS.format(rate="1.0", scale="3"),
            },
            "shared submodel",
        )
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")
        _commit_on_branch(
            mine,
            {
                "main.py": uses("factors", "factored.select('x')"),
                "modules/factors.py": FACTORS.format(rate="2.0", scale="3"),
            },
        )
        _on_main(
            other,
            {
                "main.py": uses("renamed", "factored.select('y')"),
                "second.py": uses("renamed", "factored").replace('"main"', '"second"'),
                "modules/factors.py": None,
                "modules/renamed.py": FACTORS.format(rate="1.0", scale="3"),
            },
            "pr renames the shared module",
        )
        check = _check(mine)
        _bring_in(mine, check, {c.id: "yours" for c in check.conflicts})
        assert not (mine / "modules" / "factors.py").exists()
        assert "RATE = 2.0" in (mine / "modules" / "renamed.py").read_text()
        for pipeline in ("main.py", "second.py"):
            graph = parse_pipeline_to_graph(mine / pipeline, project_root=mine)
            (definition,) = (graph.submodels or {}).values()
            assert (definition.file, definition.graph.preamble) == (
                "modules/renamed.py",
                "RATE = 2.0",
            )

    def test_a_rename_onto_another_modules_old_path_keeps_both(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        alpha = _module("alpha_def", "alpha_in", "alpha_out", "1.0")
        beta = _module("beta_def", "beta_in", "beta_out", "5.0")
        _commit_on_branch(
            mine,
            {
                "main.py": _two_submodels("first", "second", "factored"),
                "modules/__init__.py": "",
                "modules/first.py": alpha,
                "modules/second.py": beta,
            },
            "two submodels",
        )
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")
        # Mine renames alpha first -> renamed and beta second -> first; main changes alpha's
        # rate and `report`, so the pipelines are merged node by node.
        _commit_on_branch(
            mine,
            {
                "main.py": _two_submodels("renamed", "first", "factored.select('x')"),
                "modules/renamed.py": alpha,
                "modules/first.py": beta,
                "modules/second.py": None,
            },
        )
        _on_main(
            other,
            {
                "main.py": _two_submodels("first", "second", "factored.select('y')"),
                "modules/first.py": _module("alpha_def", "alpha_in", "alpha_out", "2.0"),
            },
            "pr",
        )
        check = _check(mine)
        _bring_in(mine, check, {c.id: "yours" for c in check.conflicts})
        assert "RATE_ALPHA_DEF = 2.0" in (mine / "modules" / "renamed.py").read_text()
        assert "definition_beta_def" in (mine / "modules" / "first.py").read_text()
        assert not (mine / "modules" / "second.py").exists()


def _reads(name: str) -> str:
    return (
        "import polars as pl\n\nimport haute\n\n"
        f'pipeline = haute.Pipeline("{name}", description="merge")\n\n\n'
        '@pipeline.data_input(config="config/data_input/quotes.json")\n'
        "def quotes(): ...\n" + PRICED
    )


def _quotes_config(path: str) -> str:
    return (
        '{\n  "format": "parquet",\n  "input_type": "file",\n  "mode": "scan",\n'
        f'  "path": "{path}"\n}}\n'
    )


class TestSharedConfig:
    @pytest.fixture
    def shared_config(self, team: tuple[Path, Path]) -> Path:
        mine, other = team
        _commit_on_branch(
            mine,
            {
                "main.py": _reads("main"),
                "second.py": _reads("second"),
                "config/data_input/quotes.json": _quotes_config("data/base.parquet"),
            },
            "shared config",
        )
        push_working_pair("origin", mine, cwd=mine)
        git_run(mine, "push", "-q", "origin", f"{W}:main")
        _commit_on_branch(
            mine, {"config/data_input/quotes.json": _quotes_config("data/mine.parquet")}
        )
        _on_main(
            other,
            {"config/data_input/quotes.json": _quotes_config("data/theirs.parquet")},
            "pr",
        )
        return mine

    def test_one_choice_for_both_pipelines_writes_the_shared_file(
        self, shared_config: Path
    ) -> None:
        check = _check(shared_config)
        assert sorted(c.id for c in check.conflicts) == [
            "node:main.py:quotes",
            "node:second.py:quotes",
        ]
        _bring_in(shared_config, check, {c.id: "yours" for c in check.conflicts})
        config = (shared_config / "config" / "data_input" / "quotes.json").read_text()
        assert "data/mine.parquet" in config

    def test_different_choices_for_a_shared_file_refuse(self, shared_config: Path) -> None:
        check = _check(shared_config)
        before = git_run(shared_config, "rev-parse", W)
        # Yours for main.py is the scratch copy's own bytes: still its output, still compared.
        choices = {"node:main.py:quotes": "yours", "node:second.py:quotes": "theirs"}
        with pytest.raises(GitMergeUnloadableError, match="Choose the same version"):
            _bring_in(shared_config, check, choices)
        assert git_run(shared_config, "rev-parse", W) == before
