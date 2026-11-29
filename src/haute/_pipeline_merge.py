"""The node-by-node three-way merge of a project's pipelines (specs/git-integration "Node by
node", low-level "Node by node").

The pipelines are read at three versions, each a scratch folder holding that version's
pipeline artifacts, and merged as one: every node by its module file and id, every
connection, every node's position, each submodel's interface and each module file's parts.
A part both sides changed differently is a conflict the analyst chooses yours or theirs for.
A submodel is merged once, by its project-relative module file, however many pipelines use
it, so one choice reaches them all. Pure over its inputs: no git subprocess, no ref, no file
of the project.
"""

from __future__ import annotations

import json
import posixpath
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from haute._git_core import GitMergeUnloadableError
from haute._node_specs import node_spec
from haute._types import GraphEdge, GraphNode, PipelineGraph, SubmodelDefinition
from haute.schemas import GitConflictSide, GitMergeConflict

__all__ = ["PipelineSetMerge", "Take", "merge_pipelines", "pipeline_set_paths", "read_version"]

Take = Literal["yours", "theirs"]
#: A side's text in a conflict is shown up to this size; beyond it the side says so.
TEXT_LIMIT = 256 * 1024
#: A module file's parts, each merged as one value.
_MODULE_PARTS = (
    "pipeline_name",
    "pipeline_description",
    "preamble",
    "preserved_blocks",
    "global_constants",
    "sources",
    "active_source",
)
_CONFLICT = "\0conflict"
EdgeKey = tuple[str, str, str | None, str | None]


# ---------------------------------------------------------------------------
# Reading a version
# ---------------------------------------------------------------------------


def _relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def read_version(folder: Path) -> dict[str, PipelineGraph]:
    """Every pipeline of the project in *folder*, by its project-relative path, as the
    strict parser reads it (submodel definitions included); none without a ``haute.toml``.
    A version that does not load is a :class:`GitMergeUnloadableError` naming the file."""
    from haute._project_settings import has_settings, settings_path
    from haute.discovery import discover_pipelines
    from haute.routes._helpers import parse_pipeline_to_graph

    if not has_settings(folder):
        return {}
    try:
        paths = discover_pipelines(folder)
    except Exception as exc:  # the loader's own refusal, said as it is
        raise GitMergeUnloadableError(_relative(settings_path(folder), folder), str(exc)) from exc
    graphs: dict[str, PipelineGraph] = {}
    for path in paths:
        rel = _relative(path, folder)
        try:
            graphs[rel] = parse_pipeline_to_graph(path, project_root=folder)
        except Exception as exc:
            raise GitMergeUnloadableError(rel, str(exc)) from exc
    return graphs


def pipeline_set_paths(folder: Path, graphs: Mapping[str, PipelineGraph]) -> set[str]:
    """The files a version's pipelines are made of, which the save owns: each pipeline's
    ``.py`` and ``.haute.json``, and everything under its folder's ``modules/`` and
    ``config/``, once however many pipelines share them."""
    paths: set[str] = set()
    for rel in graphs:
        py = folder / rel
        paths.update((rel, _relative(py.with_suffix(".haute.json"), folder)))
        for owned in ("modules", "config"):
            root = py.parent / owned
            if root.is_dir():
                paths.update(_relative(f, folder) for f in root.rglob("*") if f.is_file())
    return {path for path in paths if (folder / path).is_file()}


def module_path(pipeline: str, definition: SubmodelDefinition) -> str:
    """A submodel's module file, project-relative: its ``file`` is its pipeline folder's."""
    return posixpath.normpath(posixpath.join(posixpath.dirname(pipeline), definition.file))


#: A submodel's identity: the folder of the pipelines using it and its definition id. Its
#: module file is one of its parts, so a rename merges like any other change.
Identity = tuple[str, str]
Located = tuple[str, SubmodelDefinition]


def _registry(version: Mapping[str, PipelineGraph]) -> dict[Identity, Located]:
    """Every submodel definition of a version, by its identity, with its project-relative
    module file."""
    found: dict[Identity, Located] = {}
    for pipeline, graph in sorted(version.items()):
        folder = posixpath.dirname(pipeline)
        for definition in (graph.submodels or {}).values():
            found.setdefault(
                (folder, definition.definition_id), (module_path(pipeline, definition), definition)
            )
    return found


# ---------------------------------------------------------------------------
# Values compared
# ---------------------------------------------------------------------------


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _dumped(value: object) -> object:
    if isinstance(value, list):
        return [_dumped(v) for v in value]
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else value


def _node_value(node: GraphNode | None, incoming: tuple[EdgeKey, ...]) -> str | None:
    """A node as the merge compares it: its type, label, description and config, its code
    among them, and the connections into it, which its code's inputs are; never its
    position or the editor's saved forms."""
    if node is None:
        return None
    data = node.data
    return _canonical(
        {
            "type": node.type,
            "label": data.label,
            "description": data.description,
            "nodeType": data.nodeType,
            "config": data.config,
            "incoming": [list(key) for key in incoming],
        }
    )


def _edge_key(edge: GraphEdge) -> EdgeKey:
    return edge.source, edge.target, edge.sourceHandle, edge.targetHandle


def _interface_value(definition: SubmodelDefinition | None) -> str | None:
    if definition is None:
        return None
    return _canonical(
        {
            "input_ports": _dumped(definition.input_ports),
            "output_ports": _dumped(definition.output_ports),
        }
    )


def _graph_value(graph: PipelineGraph | None) -> str | None:
    if graph is None:
        return None
    return _canonical(graph.model_dump(mode="json", exclude={"source_revision"}))


def _definition_value(definition: SubmodelDefinition | None) -> str | None:
    """A definition's content: everything but its file, which merges as a part of its own."""
    if definition is None:
        return None
    return _canonical(definition.model_dump(mode="json", exclude={"file"}))


def _three_way(base: str | None, ours: str | None, theirs: str | None) -> str | None:
    """The merged value of one part, ``_CONFLICT`` when both sides changed it differently:
    a side that did not change it takes the other's; both the same way take that."""
    if ours == theirs or theirs == base:
        return ours
    if ours == base:
        return theirs
    return _CONFLICT


def _clipped(text: str | None) -> tuple[str | None, bool]:
    if text is None or len(text.encode("utf-8")) <= TEXT_LIMIT:
        return text, False
    return None, True


def _input_words(key: EdgeKey) -> str:
    source, _target, out, into = key
    ports = " -> ".join(port for port in (out, into) if port)
    return f"{source} ({ports})" if ports else source


def _node_side(
    node: GraphNode | None, base: GraphNode | None, incoming: tuple[EdgeKey, ...]
) -> GitConflictSide:
    if node is None:
        return GitConflictSide(state="deleted")
    config = dict(node.data.config)
    code = config.pop("code", None)
    config.pop("steps", None)
    code_text, code_large = _clipped(code if isinstance(code, str) else None)
    settings, settings_large = _clipped(json.dumps(config, sort_keys=True, indent=2, default=str))
    return GitConflictSide(
        state="added" if base is None else "changed",
        code=code_text,
        settings=settings,
        inputs=[_input_words(key) for key in incoming],
        too_large=code_large or settings_large,
    )


def _text_side(text: str | None) -> GitConflictSide:
    shown, large = _clipped(text)
    return GitConflictSide(state="changed", text=shown, too_large=large)


# ---------------------------------------------------------------------------
# The merge
# ---------------------------------------------------------------------------


@dataclass
class _Choice:
    """One conflict and the side chosen for it, which the builders read."""

    wire: GitMergeConflict
    take: Take | None = None

    def side(self) -> Take:
        if self.take is None:
            raise RuntimeError(f"No choice was given for {self.wire.id}.")
        return self.take


@dataclass
class _Merged:
    """One merged node, with the connections into it its version has: its code's inputs."""

    node: GraphNode | None
    # The connections into it, in its version's order: the order its code binds them.
    incoming: tuple[EdgeKey, ...]


@dataclass
class _Scope:
    """One module file's merged nodes and connections, the conflicts' choices read late."""

    module_file: str
    nodes: dict[str, Callable[[], _Merged]] = field(default_factory=dict)
    edges: dict[EdgeKey, GraphEdge] = field(default_factory=dict)

    def built(self) -> tuple[list[GraphNode], list[GraphEdge]]:
        """The merged nodes, each with the connections into it its version has. A node one
        of whose inputs the merge drops is refused: codegen would write it a signature its
        code does not match."""
        merged = {node_id: make() for node_id, make in self.nodes.items()}
        kept = {node_id: m for node_id, m in merged.items() if m.node is not None}
        edges: list[GraphEdge] = []
        for node_id, m in kept.items():
            for key in m.incoming:
                if key[0] not in kept:
                    raise GitMergeUnloadableError(
                        self.module_file,
                        f"'{node_id}' takes '{key[0]}' as an input, which this merge drops. "
                        f"Choose the other version of '{node_id}' or of '{key[0]}'.",
                    )
                edges.append(self.edges[key])
        nodes = [m.node for m in kept.values() if m.node is not None]
        return nodes, edges


@dataclass
class PipelineSetMerge:
    """The merged pipelines: the conflicts to choose and, once chosen, the graphs."""

    conflicts: list[GitMergeConflict]
    _choices: dict[str, _Choice]
    _builders: dict[str, Callable[[], PipelineGraph | None]]
    _definitions: dict[Identity, _Definition]

    def graphs(self, choices: Mapping[str, Take]) -> dict[str, PipelineGraph | None]:
        """The merged graph of each pipeline path, None for one the merge deletes, with
        *choices* (one per conflict id) applied."""
        for conflict_id, choice in self._choices.items():
            choice.take = choices[conflict_id]
        return {path: build() for path, build in self._builders.items()}

    def dropped_modules(self) -> list[str]:
        """The submodel module files the merge leaves behind, once *graphs* has applied the
        choices: a module the merge deletes, and the old file of one it renames."""
        every: set[str] = set()
        surviving: set[str] = set()
        for merged in self._definitions.values():
            every |= merged.files
            kept = merged.make()
            if kept is not None:
                surviving.add(merged.file_of(kept))
        # A file another definition now lives in stays: one rename can take another's old path.
        return sorted(every - surviving)


@dataclass
class _Definition:
    """One merged submodel: how to make it once chosen, its folder, and every module file
    it had at any version."""

    make: Callable[[], SubmodelDefinition | None]
    folder: str
    files: set[str]

    def file_of(self, definition: SubmodelDefinition) -> str:
        return posixpath.normpath(posixpath.join(self.folder, definition.file))


def _incoming(edges: list[GraphEdge], node_id: str) -> tuple[EdgeKey, ...]:
    return tuple(_edge_key(e) for e in edges if e.target == node_id)


class _Merger:
    def __init__(self) -> None:
        self.choices: dict[str, _Choice] = {}
        # Each submodel, by its identity, merged once.
        self.definitions: dict[Identity, _Definition] = {}

    def conflict(self, wire: GitMergeConflict) -> _Choice:
        return self.choices.setdefault(wire.id, _Choice(wire))

    # -- nodes, connections, positions ----------------------------------------------

    def scope(
        self, module_file: str, base: PipelineGraph, ours: PipelineGraph, theirs: PipelineGraph
    ) -> _Scope:
        merged = _Scope(module_file)
        b_nodes = {n.id: n for n in base.nodes}
        o_nodes = {n.id: n for n in ours.nodes}
        t_nodes = {n.id: n for n in theirs.nodes}
        for side in (base, ours, theirs):
            for edge in side.edges:
                merged.edges.setdefault(_edge_key(edge), edge)
        for node_id in sorted(set(b_nodes) | set(o_nodes) | set(t_nodes)):
            b, o, t = b_nodes.get(node_id), o_nodes.get(node_id), t_nodes.get(node_id)
            b_in, o_in, t_in = (_incoming(g.edges, node_id) for g in (base, ours, theirs))
            value = _three_way(_node_value(b, b_in), _node_value(o, o_in), _node_value(t, t_in))
            if value == _CONFLICT:
                choice = self.conflict(
                    GitMergeConflict(
                        id=f"node:{module_file}:{node_id}",
                        kind="node",
                        module_file=module_file,
                        node=node_id,
                        label=node_id,
                        yours=_node_side(o, b, o_in),
                        theirs=_node_side(t, b, t_in),
                    )
                )
                merged.nodes[node_id] = _chosen_node(choice, b, o, t, o_in, t_in)
            elif value is not None:
                from_ours = _node_value(o, o_in) == value
                if from_ours:
                    merged.nodes[node_id] = _fixed_node(o, b, o, t, o_in)
                else:
                    merged.nodes[node_id] = _fixed_node(t, b, o, t, t_in)
        return merged

    # -- module parts ---------------------------------------------------------------

    def module_parts(
        self, module_file: str, base: PipelineGraph, ours: PipelineGraph, theirs: PipelineGraph
    ) -> dict[str, Callable[[], Any]]:
        parts: dict[str, Callable[[], Any]] = {}
        clashing: list[str] = []
        for part in _MODULE_PARTS:
            values = [_canonical(_dumped(getattr(g, part, None))) for g in (base, ours, theirs)]
            merged = _three_way(*values)
            if merged == _CONFLICT:
                clashing.append(part)
            else:
                parts[part] = _fixed_part(ours if merged == values[1] else theirs, part)
        if clashing:

            def text(graph: PipelineGraph) -> str:
                return "\n\n".join(
                    f"{part}:\n{_canonical(_dumped(getattr(graph, part, None)))}"
                    for part in clashing
                )

            choice = self.conflict(
                GitMergeConflict(
                    id=f"module:{module_file}",
                    kind="module",
                    module_file=module_file,
                    label=module_file,
                    yours=_text_side(text(ours)),
                    theirs=_text_side(text(theirs)),
                )
            )
            for part in clashing:
                parts[part] = _chosen_part(choice, ours, theirs, part)
        return parts

    # -- submodel definitions -------------------------------------------------------

    def definition(
        self, identity: Identity, b: Located | None, o: Located | None, t: Located | None
    ) -> None:
        folder, _definition_id = identity
        located = [x for x in (o, t, b) if x is not None]
        shown = located[0][0]  # the file the editor names it by: ours', else theirs'
        files = {path for path, _ in located}
        b_def, o_def, t_def = (None if x is None else x[1] for x in (b, o, t))
        if o_def is None or t_def is None:
            make = self._present_on_one_side(shown, b_def, o_def, t_def)
        else:
            make = self._on_both_sides(shown, folder, b, o, t)  # type: ignore[arg-type]
        self.definitions[identity] = _Definition(make, folder, files)

    def _present_on_one_side(
        self,
        file: str,
        b: SubmodelDefinition | None,
        o: SubmodelDefinition | None,
        t: SubmodelDefinition | None,
    ) -> Callable[[], SubmodelDefinition | None]:
        presence = _three_way(_definition_value(b), _definition_value(o), _definition_value(t))
        if presence != _CONFLICT:
            kept = None if presence is None else (o if presence == _definition_value(o) else t)

            def as_merged() -> SubmodelDefinition | None:
                return kept

            return as_merged
        choice = self.conflict(
            GitMergeConflict(
                id=f"submodel:{file}",
                kind="submodel",
                module_file=file,
                label=file,
                yours=GitConflictSide(state="kept" if o is not None else "deleted"),
                theirs=GitConflictSide(state="kept" if t is not None else "deleted"),
            )
        )

        def as_chosen() -> SubmodelDefinition | None:
            return o if choice.side() == "yours" else t

        return as_chosen

    def _on_both_sides(
        self,
        file: str,
        folder: str,
        b: Located | None,
        o: Located,
        t: Located,
    ) -> Callable[[], SubmodelDefinition | None]:
        """Both sides have the submodel: its nodes, module code and interface merge as
        parts, and so does its module file, so a rename on one side keeps the other side's
        changes in the renamed file. Two different renames are one choice."""
        b_def = None if b is None else b[1]
        o_def, t_def = o[1], t[1]
        base_graph = b_def.graph if b_def else PipelineGraph()
        scope = self.scope(file, base_graph, o_def.graph, t_def.graph)
        module = self.module_parts(file, base_graph, o_def.graph, t_def.graph)
        interface = _three_way(
            _interface_value(b_def), _interface_value(o_def), _interface_value(t_def)
        )
        ports_choice: _Choice | None = None
        if interface == _CONFLICT:
            ports_choice = self.conflict(
                GitMergeConflict(
                    id=f"interface:{file}",
                    kind="interface",
                    module_file=file,
                    label=file,
                    yours=_text_side(_interface_value(o_def)),
                    theirs=_text_side(_interface_value(t_def)),
                )
            )
        fixed = o_def if interface == _interface_value(o_def) else t_def
        where = _three_way(None if b is None else b[0], o[0], t[0])
        path_choice: _Choice | None = None
        if where == _CONFLICT:
            path_choice = self.conflict(
                GitMergeConflict(
                    id=f"submodel:{file}",
                    kind="submodel",
                    module_file=file,
                    label=file,
                    yours=GitConflictSide(state="kept", text=o[0]),
                    theirs=GitConflictSide(state="kept", text=t[0]),
                )
            )

        def as_merged() -> SubmodelDefinition | None:
            ports = (
                fixed
                if ports_choice is None
                else (o_def if ports_choice.side() == "yours" else t_def)
            )
            if path_choice is not None:
                at = o[0] if path_choice.side() == "yours" else t[0]
            else:
                at = o[0] if where == o[0] else t[0]
            graph = o_def.graph.model_copy(deep=True)
            for part, value in module.items():
                setattr(graph, part, value())
            graph.nodes, graph.edges = scope.built()
            return SubmodelDefinition.model_construct(
                definition_id=o_def.definition_id,
                file=posixpath.relpath(at, folder or "."),
                graph=graph,
                input_ports=ports.input_ports,
                output_ports=ports.output_ports,
            )

        return as_merged

    # -- one pipeline ---------------------------------------------------------------

    def pipeline(
        self,
        path: str,
        base: PipelineGraph | None,
        ours: PipelineGraph | None,
        theirs: PipelineGraph | None,
    ) -> Callable[[], PipelineGraph | None]:
        if ours is None or theirs is None:
            survivor = ours if ours is not None else theirs
            presence = _three_way(_graph_value(base), _graph_value(ours), _graph_value(theirs))
            if presence != _CONFLICT:
                # Added on one side, deleted on one side and unchanged on the other, or gone.
                kept = None if presence is None else survivor
                return self._with_definitions(path, _constant(kept))
            # Deleted on one side and changed on the other: one choice, the changed pipeline
            # kept as it is, or deleted.
            choice = self.conflict(
                GitMergeConflict(
                    id=f"pipeline:{path}",
                    kind="pipeline",
                    module_file=path,
                    label=path,
                    yours=GitConflictSide(state="kept" if ours is not None else "deleted"),
                    theirs=GitConflictSide(state="kept" if theirs is not None else "deleted"),
                )
            )
            return self._with_definitions(path, _chosen_graph(choice, ours, theirs))
        b = base or PipelineGraph(source_file=path)
        root = self.scope(path, b, ours, theirs)
        module = self.module_parts(path, b, ours, theirs)
        template = ours

        def merged() -> PipelineGraph | None:
            graph = template.model_copy(deep=True)
            for part, value in module.items():
                setattr(graph, part, value())
            graph.nodes, graph.edges = root.built()
            return graph

        return self._with_definitions(path, merged)

    def _with_definitions(
        self, path: str, build: Callable[[], PipelineGraph | None]
    ) -> Callable[[], PipelineGraph | None]:
        """*build* with each submodel its nodes use taken from the project-wide merge, by
        its identity: this pipeline's folder and the node's definition id, so every node
        using one definition shares one merged definition, whatever versions they came
        from, and two folders keep their own modules under one id."""
        folder = posixpath.dirname(path)

        def built() -> PipelineGraph | None:
            graph = build()
            if graph is None:
                return None
            graph = graph.model_copy(deep=True)
            definitions: dict[str, SubmodelDefinition] = {}
            for node in graph.nodes:
                if node_spec(node.data.nodeType).structural_role != "occurrence":
                    continue
                definition_id = str(node.data.config.get("definition_id"))
                merged = self.definitions.get((folder, definition_id))
                definition = merged.make() if merged is not None else None
                if definition is not None:
                    definitions[definition_id] = definition
            graph.submodels = definitions or None
            return graph

        return built


def _constant(graph: PipelineGraph | None) -> Callable[[], PipelineGraph | None]:
    def made() -> PipelineGraph | None:
        return graph

    return made


def _chosen_graph(
    choice: _Choice, ours: PipelineGraph | None, theirs: PipelineGraph | None
) -> Callable[[], PipelineGraph | None]:
    def made() -> PipelineGraph | None:
        return ours if choice.side() == "yours" else theirs

    return made


def _chosen_node(
    choice: _Choice,
    b: GraphNode | None,
    o: GraphNode | None,
    t: GraphNode | None,
    o_in: tuple[EdgeKey, ...],
    t_in: tuple[EdgeKey, ...],
) -> Callable[[], _Merged]:
    def made() -> _Merged:
        if choice.side() == "yours":
            return _Merged(_positioned(o, b, o, t), o_in)
        return _Merged(_positioned(t, b, o, t), t_in)

    return made


def _fixed_node(
    node: GraphNode | None,
    b: GraphNode | None,
    o: GraphNode | None,
    t: GraphNode | None,
    inputs: tuple[EdgeKey, ...],
) -> Callable[[], _Merged]:
    def made() -> _Merged:
        return _Merged(_positioned(node, b, o, t), inputs)

    return made


def _fixed_part(source: PipelineGraph, part: str) -> Callable[[], Any]:
    def value() -> Any:
        return getattr(source, part, None)

    return value


def _chosen_part(
    choice: _Choice, ours: PipelineGraph, theirs: PipelineGraph, part: str
) -> Callable[[], Any]:
    def value() -> Any:
        return getattr(ours if choice.side() == "yours" else theirs, part, None)

    return value


def _positioned(
    node: GraphNode | None, b: GraphNode | None, o: GraphNode | None, t: GraphNode | None
) -> GraphNode | None:
    """The node at each side's move from the base: ours where both moved it."""
    if node is None:
        return None
    base_at = None if b is None else b.position
    if o is not None and o.position != base_at:
        at = o.position
    elif t is not None and t.position != base_at:
        at = t.position
    else:
        at = node.position
    return node.model_copy(update={"position": dict(at)})


def merge_pipelines(
    base: Mapping[str, PipelineGraph],
    ours: Mapping[str, PipelineGraph],
    theirs: Mapping[str, PipelineGraph],
) -> PipelineSetMerge:
    """Merge every pipeline the three versions hold, node by node, as one: each submodel
    module first, once, then each pipeline with the submodels its nodes use."""
    merger = _Merger()
    registries = [_registry(version) for version in (base, ours, theirs)]
    for identity in sorted(set().union(*registries)):
        merger.definition(identity, *(registry.get(identity) for registry in registries))
    builders = {
        path: merger.pipeline(path, base.get(path), ours.get(path), theirs.get(path))
        for path in sorted(set(base) | set(ours) | set(theirs))
    }
    return PipelineSetMerge(
        conflicts=[choice.wire for _, choice in sorted(merger.choices.items())],
        _choices=merger.choices,
        _builders=builders,
        _definitions=merger.definitions,
    )
