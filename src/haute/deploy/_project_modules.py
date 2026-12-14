"""Project code a deploy bundle carries, project imports it cannot, and the installed
packages the served code imports.

The project's ``utility`` package is the one piece of project code a preamble
imports: the executor's finder answers it from the pipeline directory and the
project root (:func:`haute._project_imports.utility_search_dirs`), and deploy
ships the same package. Every other import is judged as execution resolves it, on a path
that never holds the project's folders: one that resolves there is an installed package's,
whatever file of that name the project holds, and one that does not, where a project file
answers it, is project code the bundle does not carry, which validation refuses.

Every other import the served code makes comes from an installed package, and a
deployment installs that package at the version installed here (specs/deploy,
Scoring runtime): the import is traced to the distribution that provides it, which
:class:`ProjectModules` records for the deployment's lock.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import json
import sys
import tokenize
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from importlib import metadata
from importlib.machinery import PathFinder
from pathlib import Path

from packaging.utils import canonicalize_name

from haute._global_constants import parse_node_body
from haute._project_imports import UTILITY_PACKAGE, utility_search_dirs, utility_tree_files
from haute.errors import DeployError

__all__ = ["UTILITY_PACKAGE", "ProjectModules", "resolve_project_modules"]

_DistributionLookup = Callable[[str], metadata.Distribution]


@dataclass(frozen=True)
class ProjectModules:
    """The project modules of one resolved deploy."""

    utility: Path | None
    """The ``utility`` package directory or ``utility.py`` file to bundle, if any."""
    unbundled_imports: tuple[str, ...]
    """One message per import a deployment cannot carry: a project-local module outside
    ``utility``, a module no installed package provides, or one from a package installed
    from a path or a URL. Resolving the deploy refuses with them, so a resolved deploy
    carries none."""
    distributions: tuple[tuple[str, tuple[str, ...]], ...] = ()
    """Each installed distribution the served code imports from, by canonical name, with
    where it is imported (the preamble, a ``utility`` file, a node), sorted: what a
    deployment installs beside its runtime, at the version installed here."""


@dataclass(frozen=True)
class _Import:
    """One static absolute import: where it is, and the dotted names it gives, the most
    specific first (``from a.b import c`` gives ``a.b.c``, ``a.b``, ``a``)."""

    label: str
    line: int
    names: tuple[str, ...]

    @property
    def root(self) -> str:
        return self.names[-1]


def _execution_path(project_dirs: Sequence[str]) -> list[str]:
    """The import path as execution searches it: this process's, without the project's
    folders or the current directory, which Haute never puts on it."""
    excluded = {_same(Path(folder)) for folder in project_dirs}
    return [entry for entry in sys.path if entry and _same(Path(entry)) not in excluded]


def _same(path: Path) -> str:
    """*path* as a key that compares one folder equal however it is spelled."""
    try:
        return str(path.resolve()).casefold()
    except OSError:
        return str(path.absolute()).casefold()


def _installed(root: str, searched: Sequence[str]) -> bool:
    """Whether the top-level module *root* resolves on *searched*, the execution path, or
    is built into the interpreter."""
    return (
        root in sys.builtin_module_names or PathFinder.find_spec(root, list(searched)) is not None
    )


def resolve_project_modules(
    preamble: str,
    pipeline_dir: Path,
    node_code: Sequence[tuple[str, str]] = (),
    *,
    installed_anyway: Collection[str] = (),
) -> ProjectModules:
    """Resolve the project modules a pipeline's preamble depends on, and the installed
    distributions the served code imports from: the preamble, each bundled ``utility``
    file and *node_code*, each served node's id with a piece of its own code.
    *installed_anyway* names the distributions a deployment pins whatever the pipeline
    imports, its scoring runtime's: an import of one adds nothing and is not judged.

    Raises:
        DeployError: ``utility`` is a namespace package spanning both project
            directories, or a bundled ``utility`` file does not parse.
    """
    # The directories the executor's utility finder searches; a pipeline directory
    # that is also the project root is one entry, so one namespace package is
    # never reported as split.
    project_dirs = utility_search_dirs(pipeline_dir)
    importlib.invalidate_caches()
    utility = _project_utility(project_dirs)

    sources: list[tuple[str, str]] = [("the preamble", preamble)] if preamble.strip() else []
    if utility is not None:
        sources.extend(_utility_sources(utility))

    unbundled: list[str] = []
    installed: list[_Import] = []
    # Each import is judged as execution resolves it: the project's own folders are never
    # on its path, so a project file named like an installed package hides nothing there
    # (second branch review P03-2), and ``utility`` is the project's only when the project
    # has one, else an installed package's like any other (P03-3).
    searched = _execution_path(project_dirs)

    def judge(imported: _Import) -> None:
        if imported.root in _NON_PROJECT_NAMES:
            return
        if imported.root == UTILITY_PACKAGE and utility is not None:
            return
        if _installed(imported.root, searched):
            installed.append(imported)
        elif PathFinder.find_spec(imported.root, project_dirs) is not None:
            unbundled.append(
                f"{imported.label} imports project module {imported.root!r} (line "
                f"{imported.line}), which the deploy bundle does not carry. Move it into the "
                "pipeline's utility package or install it as a package."
            )
        else:
            # Neither installed nor the project's: distribution discovery says so.
            installed.append(imported)

    for label, source in sources:
        for imported in _absolute_imports(_parsed(source, label=label), label):
            judge(imported)
    for node_id, code in node_code:
        # Code that does not parse holds no import Python would run: the dry run refuses it.
        tree = parse_node_body(code)
        if tree is None:
            continue
        for imported in _absolute_imports(tree, f"node {node_id!r}"):
            judge(imported)
    distributions, uninstallable = _imported_distributions(
        installed, frozenset({_HAUTE, *installed_anyway})
    )
    return ProjectModules(
        utility=utility,
        unbundled_imports=(*unbundled, *uninstallable),
        distributions=distributions,
    )


_NON_PROJECT_NAMES = frozenset(sys.builtin_module_names) | frozenset(sys.stdlib_module_names)

#: The distribution every deployment installs as itself, whatever the pipeline imports.
_HAUTE = "haute"


def _project_utility(project_dirs: list[str]) -> Path | None:
    spec = PathFinder.find_spec(UTILITY_PACKAGE, project_dirs)
    if spec is None:
        return None
    locations = list(spec.submodule_search_locations or [])
    if not locations:
        assert spec.origin is not None  # a path-based module always has a file
        return Path(spec.origin).resolve()
    if len(locations) != 1:
        raise DeployError(
            "The utility package is a namespace package split across "
            f"{len(locations)} directories. Deploy bundles one utility package; add an "
            "__init__.py to the one the pipeline uses and remove the other.",
            locations=", ".join(locations),
        )
    return Path(locations[0]).resolve()


def _utility_sources(utility: Path) -> list[tuple[str, str]]:
    if utility.is_file():
        files = [(utility.name, utility)]
    else:
        files = [
            (f"{UTILITY_PACKAGE}/{path.relative_to(utility).as_posix()}", path)
            for path in utility_tree_files(utility)
            if path.suffix == ".py"
        ]
    return [(label, _read_source(path, label=label)) for label, path in files]


def _read_source(path: Path, *, label: str) -> str:
    # Decode as the import system does: a BOM or a coding declaration.
    try:
        with tokenize.open(path) as handle:
            return handle.read()
    except (SyntaxError, UnicodeDecodeError) as exc:
        raise DeployError(
            f"{label} cannot be decoded, so deploy cannot check its imports: {exc}",
        ) from exc


def _parsed(source: str, *, label: str) -> ast.Module:
    try:
        return ast.parse(source)
    except SyntaxError as exc:
        raise DeployError(
            f"{label} does not parse, so deploy cannot check its imports: {exc}",
        ) from exc


def _absolute_imports(tree: ast.Module, label: str) -> list[_Import]:
    """Each static absolute import in *tree*: one per imported name."""
    imports: list[_Import] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(
                _Import(label, node.lineno, _dotted_names(alias.name)) for alias in node.names
            )
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for alias in node.names:
                module = node.module if alias.name == "*" else f"{node.module}.{alias.name}"
                imports.append(_Import(label, node.lineno, _dotted_names(module)))
    return imports


def _dotted_names(module: str) -> tuple[str, ...]:
    """*module* and each package above it, the most specific first."""
    parts = module.split(".")
    return tuple(".".join(parts[:end]) for end in range(len(parts), 0, -1))


# ── The installed distributions the served code imports from ─────────────────


def _providers() -> Mapping[str, list[str]]:
    """Each top-level package installed here, with the distributions that provide it."""
    return metadata.packages_distributions()


def _distribution(name: str) -> metadata.Distribution:
    return metadata.distribution(name)


def _importable(root: str) -> bool:
    """Whether the top-level package *root* imports in this environment, without importing
    it: one already imported, or one a finder answers."""
    if root in sys.modules:
        return True
    try:
        return importlib.util.find_spec(root) is not None
    except (ImportError, ValueError):
        return False


def _imported_distributions(
    imports: Sequence[_Import],
    installed_anyway: Collection[str],
) -> tuple[tuple[tuple[str, tuple[str, ...]], ...], tuple[str, ...]]:
    """The distributions *imports* come from, but those in *installed_anyway*, which a
    deployment pins itself and this rule leaves to it, each with where it is imported, and a message
    for each import a deployment cannot install: a module that imports here and that no
    installed distribution provides, and one whose distribution was installed from a path
    or a URL, which ``name==version`` from the package index does not reproduce. A module
    that does not import here is not judged: the dry run runs the code."""
    if not imports:
        return (), ()
    providers = _providers()
    importers: dict[str, set[str]] = {}
    refused: list[str] = []
    known: dict[str, metadata.Distribution] = {}

    def distribution(name: str) -> metadata.Distribution:
        if name not in known:
            known[name] = _distribution(name)
        return known[name]

    for imported in imports:
        names = providers.get(imported.root)
        if not names:
            if _importable(imported.root):
                refused.append(
                    f"{imported.label} imports module {imported.root!r} (line {imported.line}), "
                    "which no installed package provides, so a deployment cannot install it. "
                    "Install it as a package, or move the code into the pipeline's utility "
                    "package."
                )
            continue
        owners = sorted({canonicalize_name(name) for name in names})
        for name in _holders(owners, imported, distribution):
            if name in installed_anyway:
                continue
            origin = _installed_from(distribution(name))
            if origin is not None:
                refused.append(
                    f"{imported.label} imports module {imported.root!r} (line {imported.line}) "
                    f"from the package {name!r}, which is installed from {origin} and not "
                    "from a package index, so a deployment cannot install the same code by "
                    f"its version. Install a released build of {name!r}, or move the code "
                    "into the pipeline's utility package."
                )
                continue
            importers.setdefault(name, set()).add(imported.label)
    return (
        tuple((name, tuple(sorted(labels))) for name, labels in sorted(importers.items())),
        tuple(dict.fromkeys(refused)),
    )


def _holders(
    owners: Sequence[str],
    imported: _Import,
    distribution: _DistributionLookup,
) -> Sequence[str]:
    """Which of *owners*, the distributions providing an import's top-level package, the
    import comes from: the one there is, or of several (a namespace package) those whose
    recorded files hold the most specific name the import gives, and all of them when no
    file settles it."""
    if len(owners) == 1:
        return owners
    for dotted in imported.names:
        holding = [name for name in owners if _holds(distribution(name), dotted)]
        if holding:
            return holding
    return owners


def _holds(dist: metadata.Distribution, dotted: str) -> bool:
    """Whether *dist*'s recorded files hold the module or package *dotted*."""
    path = dotted.replace(".", "/")
    parent, _, leaf = path.rpartition("/")
    for file in dist.files or ():
        text = file.as_posix()
        if text.startswith(f"{path}/"):
            return True
        folder, _, name = text.rpartition("/")
        # A module's own file: ``leaf.py``, or an extension module ``leaf.<tag>.so``.
        if folder == parent and name.startswith(f"{leaf}."):
            return True
    return False


def _installed_from(dist: metadata.Distribution) -> str | None:
    """Where *dist* was installed from when that is a path or a URL and not a package
    index (PEP 610's ``direct_url.json``), else None."""
    raw = dist.read_text("direct_url.json")
    if raw is None:
        return None
    try:
        url = json.loads(raw).get("url")
    except (ValueError, AttributeError):
        url = None
    return str(url) if url else "a direct reference"
