"""System graphs: the JSON document agents assemble, and its validation (SDK contract §9)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aegis_sdk import Library, LibraryError, Picks, Table, Weights
from aegis_sdk.items import Item

#: Types a system may output, each scored by its own engine.
RECOMMENDATION_TYPES = {Weights, Picks}
DAILY_SCHEDULES = {
    "daily_close": {0, 1, 2, 3, 4},
    "twice_weekly_mon_thu_close": {0, 3},
    "weekly_friday_close": {4},
}
BEFORE_EVENT = "before_event"
EVENT_COLUMNS = {"event_id": "str", "start_at": "time"}


class GraphError(ValueError):
    def __init__(self, issues: list[str]):
        self.issues = issues
        super().__init__("invalid graph:\n" + "\n".join(f"- {i}" for i in issues))


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: str
    params: dict[str, Any] = Field(default_factory=dict)


class SystemGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str = ""
    universe: list[str] = Field(default_factory=list)
    benchmark: Optional[str] = None
    schedule: str
    nodes: dict[str, Node]
    edges: list[tuple[str, str]]
    output: str
    #: For schedule 'before_event': the Table output listing event_id and start_at, and how early to decide
    events: Optional[str] = None
    lead_minutes: int = Field(60, ge=0, le=7 * 24 * 60)
    derived_from: Optional[str] = None

    @property
    def system_id(self) -> str:
        """Hash of what the system does. Description and lineage don't change it."""
        d = self.model_dump(mode="json", exclude={"description", "derived_from"})
        d["edges"] = sorted(d["edges"])
        if self.schedule != BEFORE_EVENT:
            del d["events"], d["lead_minutes"]
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]


@dataclass
class CompiledNode:
    name: str
    cls: type[Item]
    params: Any
    #: input port -> "node.port" that feeds it
    feeds: dict[str, str]


def _split(ref: str) -> tuple[str, str]:
    node, _, port = ref.partition(".")
    return node, port


def compile_graph(graph: SystemGraph, library: Library) -> list[CompiledNode]:
    """Validate and return nodes in execution order. Raises GraphError listing every problem."""
    issues: list[str] = []
    nodes: dict[str, CompiledNode] = {}
    for name, node in graph.nodes.items():
        if "." in name or not name:
            issues.append(f"node name '{name}' must be non-empty and contain no '.'")
        if "@" not in node.item:
            issues.append(f"node '{name}': pin a version, e.g. '{node.item}@1.0.0'")
            continue
        try:
            cls = library.get(node.item)
        except LibraryError as e:
            issues.append(f"node '{name}': {e.args[0]}")
            continue
        try:
            params = cls.Params(**node.params)
        except ValidationError as e:
            issues += [f"node '{name}': param '{'.'.join(map(str, x['loc']))}': {x['msg']}" for x in e.errors()]
            continue
        nodes[name] = CompiledNode(name, cls, params, {})

    def port(ref: str, side: str):
        n, p = _split(ref)
        if n not in graph.nodes:
            issues.append(f"'{ref}': no node '{n}'")
        elif n in nodes:
            ports = getattr(nodes[n].cls, side)
            if p in ports:
                return ports[p]
            issues.append(f"'{ref}': {nodes[n].cls.key()} has no {side[:-1]} '{p}' (has {sorted(ports)})")
        return None

    for src, dst in graph.edges:
        a, b = port(src, "outputs"), port(dst, "inputs")
        if a is None or b is None:
            continue
        if a.type is not b.type:
            issues.append(f"{src} → {dst}: {a.type.name} cannot feed {b.type.name}")
            continue
        if a.type is Table:
            lacking = sorted(k for k, kind in b.columns.items()
                             if a.columns.get(k) != kind and not (kind == "float" and a.columns.get(k) == "int"))
            if lacking:
                issues.append(f"{src} → {dst}: needs columns {lacking}, which {src} does not provide")
                continue
        n, p = _split(dst)
        if p in nodes[n].feeds:
            issues.append(f"'{dst}' is fed by both {nodes[n].feeds[p]} and {src}")
        nodes[n].feeds[p] = src
    for n in nodes.values():
        missing = sorted(set(n.cls.inputs) - set(n.feeds))
        if missing and not issues:
            issues.append(f"node '{n.name}': inputs {missing} are not connected")
    out = port(graph.output, "outputs")
    if out is not None and out.type not in RECOMMENDATION_TYPES:
        issues.append(f"output '{graph.output}' is {out.type.name}; a system must output one of "
                      f"{sorted(t.name for t in RECOMMENDATION_TYPES)}")
    if graph.schedule == BEFORE_EVENT:
        ev = port(graph.events, "outputs") if graph.events else None
        if not graph.events:
            issues.append("schedule 'before_event' needs 'events': a Table output with event_id and start_at")
        elif ev is not None and (ev.type is not Table or any(ev.columns.get(k) != v for k, v in EVENT_COLUMNS.items())
                                 or nodes[_split(graph.events)[0]].cls.kind != "source"):
            issues.append(f"events '{graph.events}' must be a Source's Table with columns {EVENT_COLUMNS}")
    elif graph.schedule not in DAILY_SCHEDULES:
        issues.append(f"unknown schedule '{graph.schedule}' (known: {sorted([*DAILY_SCHEDULES, BEFORE_EVENT])})")
    if out is not None and (out.type is Picks) != (graph.schedule == BEFORE_EVENT):
        issues.append(f"output type {out.type.name} does not go with schedule '{graph.schedule}': Picks use 'before_event', Weights a daily one")
    order: list[str] = []
    try:
        order = list(TopologicalSorter({n.name: {_split(s)[0] for s in n.feeds.values()} for n in nodes.values()}).static_order())
    except CycleError as e:
        issues.append(f"the graph has a cycle: {' → '.join(e.args[1])}")
    if issues:
        raise GraphError(issues)
    return [nodes[n] for n in order]
