"""The node-by-node three-way merge of a project's pipelines (specs/git-integration "Node by
node", low-level "Node by node").

The pipelines are read at three versions, each a scratch folder holding that version's
pipeline artifacts, and merged as one: every node by its module file and id, every
connection, every node's position, each submodel's interface and each module file's parts.
A part both sides changed differently is a conflict the analyst chooses yours or theirs for.
A submodel shared by several pipelines is merged once, so one choice reaches them all. Pure
over its inputs: no git subprocess, no ref, no file of the project.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from haute._git_core import GitMergeUnloadableError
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
    from haute.discovery import discover_pipelines
    from haute.routes._helpers import parse_pipeline_to_graph

    if not (folder / "haute.toml").is_file():
        return {}
    try:
        paths = discover_pipelines(folder)
    except Exception as exc:  # the loader's own refusal, said as it is
        raise GitMergeUnloadableError("haute.toml", str(exc)) from exc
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


# ---------------------------------------------------------------------------
# Values compared
# ---------------------------------------------------------------------------


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _dumped(value: object) -> object:
    if isinstance(value, list):
        return [_dumped(v) for v in value]
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else value


def _node_value(node: GraphNode | None) -> str | None:
    """A node as the merge compares it: its type, label, description and config, its code
    among them; never its position or the editor's saved forms."""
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


def _definition_value(definition: SubmodelDefinition | None) -> str | None:
    return None if definition is None else _canonical(definition.model_dump(mode="json"))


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


def _node_side(node: GraphNode | None, base: GraphNode | None) -> GitConflictSide:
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
class _Scope:
    """One module file's merged nodes and connections, the conflicts' choices read late."""

    nodes: dict[str, Callable[[], GraphNode | None]] = field(default_factory=dict)
    edges: dict[EdgeKey, GraphEdge] = field(default_factory=dict)

    def built(self) -> tuple[list[GraphNode], list[GraphEdge]]:
        nodes = [node for make in self.nodes.values() if (node := make()) is not None]
        ids = {node.id for node in nodes}
        edges = [e for e in self.edges.values() if e.source in ids and e.target in ids]
        return nodes, edges


@dataclass
class PipelineSetMerge:
    """The merged pipelines: the conflicts to choose and, once chosen, the graphs."""

    conflicts: list[GitMergeConflict]
    _choices: dict[str, _Choice]
    _builders: dict[str, Callable[[], PipelineGraph | None]]

    def graphs(self, choices: Mapping[str, Take]) -> dict[str, PipelineGraph | None]:
        """The merged graph of each pipeline path, None for one the merge deletes, with
        *choices* (one per conflict id) applied."""
        for conflict_id, choice in self._choices.items():
            choice.take = choices[conflict_id]
        return {path: build() for path, build in self._builders.items()}


class _Merger:
    def __init__(self) -> None:
        self.choices: dict[str, _Choice] = {}
        # Each submodel module merged once, however many pipelines use it.
        self.definitions: dict[str, Callable[[], SubmodelDefinition | None]] = {}

    def conflict(self, wire: GitMergeConflict) -> _Choice:
        return self.choices.setdefault(wire.id, _Choice(wire))

    # -- nodes, connections, positions ----------------------------------------------

    def scope(
        self, module_file: str, base: PipelineGraph, ours: PipelineGraph, theirs: PipelineGraph
    ) -> _Scope:
        merged = _Scope()
        b_nodes = {n.id: n for n in base.nodes}
        o_nodes = {n.id: n for n in ours.nodes}
        t_nodes = {n.id: n for n in theirs.nodes}
        for node_id in sorted(set(b_nodes) | set(o_nodes) | set(t_nodes)):
            b, o, t = b_nodes.get(node_id), o_nodes.get(node_id), t_nodes.get(node_id)
            value = _three_way(_node_value(b), _node_value(o), _node_value(t))
            if value == _CONFLICT:
                choice = self.conflict(
                    GitMergeConflict(
                        id=f"node:{module_file}:{node_id}",
                        kind="node",
                        module_file=module_file,
                        node=node_id,
                        label=node_id,
                        yours=_node_side(o, b),
                        theirs=_node_side(t, b),
                    )
                )
                merged.nodes[node_id] = _chosen_node(choice, b, o, t)
            elif value is not None:
                merged.nodes[node_id] = _fixed_node(o if _node_value(o) == value else t, b, o, t)
        b_edges = {_edge_key(e): e for e in base.edges}
        o_edges = {_edge_key(e): e for e in ours.edges}
        t_edges = {_edge_key(e): e for e in theirs.edges}
        for key in sorted(set(b_edges) | set(o_edges) | set(t_edges), key=str):
            kept = (key in o_edges and key in t_edges) if key in b_edges else True
            if kept:
                merged.edges[key] = o_edges.get(key) or t_edges[key]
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
        self,
        b: SubmodelDefinition | None,
        o: SubmodelDefinition | None,
        t: SubmodelDefinition | None,
    ) -> Callable[[], SubmodelDefinition | None]:
        file = next(d.file for d in (o, t, b) if d is not None)
        if file not in self.definitions:
            if o is None or t is None:
                self.definitions[file] = self._present_on_one_side(file, b, o, t)
            else:
                self.definitions[file] = self._on_both_sides(file, b, o, t)
        return self.definitions[file]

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
        b: SubmodelDefinition | None,
        o: SubmodelDefinition,
        t: SubmodelDefinition,
    ) -> Callable[[], SubmodelDefinition | None]:
        scope = self.scope(file, b.graph if b else PipelineGraph(), o.graph, t.graph)
        interface = _three_way(_interface_value(b), _interface_value(o), _interface_value(t))
        choice: _Choice | None = None
        if interface == _CONFLICT:
            choice = self.conflict(
                GitMergeConflict(
                    id=f"interface:{file}",
                    kind="interface",
                    module_file=file,
                    label=file,
                    yours=_text_side(_interface_value(o)),
                    theirs=_text_side(_interface_value(t)),
                )
            )
        fixed = o if interface == _interface_value(o) else t

        def as_merged() -> SubmodelDefinition | None:
            ports = fixed if choice is None else (o if choice.side() == "yours" else t)
            graph = o.graph.model_copy(deep=True)
            graph.nodes, graph.edges = scope.built()
            return SubmodelDefinition.model_construct(
                definition_id=o.definition_id,
                file=o.file,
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
        if ours is None and theirs is None:
            return lambda: None
        if base is None and (ours is None or theirs is None):
            added = ours or theirs
            return lambda: added  # added on one side only
        empty = PipelineGraph(source_file=path)
        b, o, t = base or empty, ours or empty, theirs or empty
        deleted_on_one_side = ours is None or theirs is None
        if deleted_on_one_side and _graph_value(ours or theirs) == _graph_value(b):  # type: ignore[arg-type]
            return lambda: None  # deleted on one side, unchanged on the other
        root = self.scope(path, b, o, t)
        module = self.module_parts(path, b, o, t)
        defs_b = {d.file: d for d in (b.submodels or {}).values()}
        defs_o = {d.file: d for d in (o.submodels or {}).values()}
        defs_t = {d.file: d for d in (t.submodels or {}).values()}
        keys = {d.file: key for g in (b, t, o) for key, d in (g.submodels or {}).items()}
        definitions = {
            keys[file]: self.definition(defs_b.get(file), defs_o.get(file), defs_t.get(file))
            for file in sorted(set(defs_b) | set(defs_o) | set(defs_t))
        }
        template = ours or theirs
        assert template is not None

        def build() -> PipelineGraph | None:
            graph = template.model_copy(deep=True)
            for part, value in module.items():
                setattr(graph, part, value())
            graph.nodes, graph.edges = root.built()
            if deleted_on_one_side and not graph.nodes:
                return None  # every node the other side changed was let go with the pipeline
            merged = {key: made() for key, made in definitions.items()}
            graph.submodels = {key: d for key, d in merged.items() if d is not None} or None
            return graph

        return build


def _chosen_node(
    choice: _Choice, b: GraphNode | None, o: GraphNode | None, t: GraphNode | None
) -> Callable[[], GraphNode | None]:
    def made() -> GraphNode | None:
        return _positioned(o if choice.side() == "yours" else t, b, o, t)

    return made


def _fixed_node(
    node: GraphNode | None, b: GraphNode | None, o: GraphNode | None, t: GraphNode | None
) -> Callable[[], GraphNode | None]:
    def made() -> GraphNode | None:
        return _positioned(node, b, o, t)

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


def _graph_value(graph: PipelineGraph) -> str:
    return _canonical(graph.model_dump(mode="json", exclude={"source_revision"}))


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
    """Merge every pipeline the three versions hold, node by node, as one."""
    merger = _Merger()
    builders = {
        path: merger.pipeline(path, base.get(path), ours.get(path), theirs.get(path))
        for path in sorted(set(base) | set(ours) | set(theirs))
    }
    return PipelineSetMerge(
        conflicts=[choice.wire for _, choice in sorted(merger.choices.items())],
        _choices=merger.choices,
        _builders=builders,
    )
