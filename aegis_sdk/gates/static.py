"""Gate 1 (static): structure, params, ports, manifest, and a source scan.

The source scan covers the module's imports, the item class body, and any module-level
functions the class refers to by name. It enforces the rules in SDK_CONTRACT §3.2:
no data access outside ports (Blocks / Models), no clock reads, no global RNG, no
dynamic code execution.
"""
from __future__ import annotations

import ast
import inspect
import re
import sys
import textwrap
from typing import Any

from pydantic import BaseModel

from aegis_sdk.gates.report import GateResult, Issue
from aegis_sdk.items import TRUST_LEVELS, Block, Item, Model, Source
from aegis_sdk.manifest import COSTS, VISIBILITIES, Example, Manifest, SourceExample
from aegis_sdk.params import BlockParams
from aegis_sdk.ports import Port, resolve_min_history
from aegis_sdk.types import COLUMN_KINDS, PortType, RegimeSeries, Table

ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
PORT_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")

#: Modules a Block or Model may not import (data, network, filesystem, processes, global RNG).
FORBIDDEN_IMPORTS_TRANSFORM = {
    "requests", "urllib", "urllib3", "http", "httpx", "aiohttp", "socket", "websockets", "ftplib",
    "yfinance", "alpaca", "alpaca_trade_api", "fredapi", "finnhub", "sec_edgar_downloader",
    "sqlite3", "subprocess", "multiprocessing", "os", "shutil", "pathlib", "glob", "pickle",
    "random", "importlib",
}
FORBIDDEN_IMPORT_PREFIXES_TRANSFORM = ("engines.data_ingestion",)
#: Forbidden for every item: global RNG module.
FORBIDDEN_IMPORTS_ALL = {"random"}

CLOCK_ATTRS = {"now", "utcnow", "today"}
CLOCK_BASES = ("datetime", "date", "timestamp", "pd.timestamp", "pandas.timestamp")
TIME_CALLS = {"time.time", "time.time_ns", "time.localtime", "time.gmtime"}
DYNAMIC_CALLS = {"eval", "exec", "compile", "__import__"}


def _dotted(node: ast.AST) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    if isinstance(node, ast.Call):  # e.g. datetime.now().date() -> look at the inner call separately
        return ""
    return ""


def _source_units(cls: type) -> tuple[list[ast.AST], list[ast.AST], str | None]:
    """(module-level import nodes, nodes to scan for calls, error).

    Covers the item class and every user-defined ancestor (inherited methods run too),
    each with its own module's top-level imports and the module-level helpers it uses.
    """
    imports: list[ast.AST] = []
    scan: list[ast.AST] = []
    seen_modules: set[str] = set()
    for klass in cls.__mro__:
        if klass is object or klass in (Item, Block, Model, Source) or klass.__module__.startswith("aegis_sdk."):
            continue
        module = sys.modules.get(klass.__module__)
        try:
            mod_src = inspect.getsource(module) if module else None
            cls_tree = ast.parse(textwrap.dedent(inspect.getsource(klass)))
        except (OSError, TypeError) as e:
            return [], [], f"cannot read source of {klass.__name__}: {e}"
        scan.append(cls_tree)
        if not mod_src:
            continue
        mod_tree = ast.parse(mod_src)
        if klass.__module__ not in seen_modules:
            seen_modules.add(klass.__module__)
            imports += _top_level_imports(mod_tree.body)
        funcs = {n.name: n for n in mod_tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        done: set[str] = set()
        frontier = [n.id for n in ast.walk(cls_tree) if isinstance(n, ast.Name) and n.id in funcs]
        while frontier:  # follow helper -> helper references
            name = frontier.pop()
            if name in done:
                continue
            done.add(name)
            scan.append(funcs[name])
            frontier.extend(n.id for n in ast.walk(funcs[name]) if isinstance(n, ast.Name) and n.id in funcs)
    return imports, scan, None


def _top_level_imports(body: list[ast.stmt]) -> list[ast.AST]:
    """Module-level imports, including those under top-level if / try blocks."""
    out: list[ast.AST] = []
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            out.append(node)
        elif isinstance(node, ast.If):
            out += _top_level_imports(node.body) + _top_level_imports(node.orelse)
        elif isinstance(node, ast.Try):
            out += _top_level_imports(node.body)
            for h in node.handlers:
                out += _top_level_imports(h.body)
            out += _top_level_imports(node.orelse) + _top_level_imports(node.finalbody)
    return out


def scan_source(cls: type, kind: str, trust: str) -> list[Issue]:
    imports, scan, err = _source_units(cls)
    if err:
        return [Issue("source_unreadable", err, "Define the item in a .py module, not in a REPL or notebook.", fatal=True)]
    issues: list[Issue] = []
    restrict_io = kind in ("block", "model") and trust != "external"
    forbidden = FORBIDDEN_IMPORTS_TRANSFORM if restrict_io else FORBIDDEN_IMPORTS_ALL

    all_nodes = list(imports)
    for unit in scan:
        all_nodes.extend(n for n in ast.walk(unit) if isinstance(n, (ast.Import, ast.ImportFrom)))
    for node in all_nodes:
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
        for name in names:
            root = name.split(".")[0]
            if root in forbidden or (restrict_io and name.startswith(FORBIDDEN_IMPORT_PREFIXES_TRANSFORM)):
                issues.append(Issue(
                    "forbidden_import",
                    f"imports '{name}' (line {node.lineno})",
                    "Blocks and Models get data only through input ports; use a Source for external data, "
                    "ctx.rng for randomness. Wrap code that needs this as trust='external'."
                    if root != "random" else "Use ctx.rng (a seeded numpy Generator) instead of the random module.",
                ))

    for unit in scan:
        for node in ast.walk(unit):
            if not isinstance(node, ast.Call):
                continue
            name = _dotted(node.func)
            low = name.lower()
            if isinstance(node.func, ast.Name) and node.func.id in DYNAMIC_CALLS:
                issues.append(Issue("dynamic_code", f"calls {node.func.id}() (line {node.lineno})",
                                    "Items may not execute dynamic code."))
            elif isinstance(node.func, ast.Name) and node.func.id == "open" and restrict_io:
                issues.append(Issue("file_io", f"calls open() (line {node.lineno})",
                                    "Blocks and Models may not read or write files; data arrives through ports."))
            elif low in TIME_CALLS or (
                "." in low and low.rsplit(".", 1)[1] in CLOCK_ATTRS and low.rsplit(".", 1)[0].endswith(CLOCK_BASES)
            ):
                issues.append(Issue("clock_read", f"calls {name}() (line {node.lineno})",
                                    "Use ctx.as_of for the evaluation date; items never read the wall clock."))
            elif low.startswith(("np.random.", "numpy.random.")) and not (
                low.endswith(".default_rng") and (node.args or any(k.arg == "seed" for k in node.keywords))
            ):
                issues.append(Issue("global_rng", f"calls {name}() (line {node.lineno})",
                                    "Use ctx.rng, which is seeded per run, node and date."))
    return issues


def _numeric_schema(prop: dict) -> bool:
    if prop.get("type") in ("integer", "number"):
        return True
    return any(p.get("type") in ("integer", "number") for p in prop.get("anyOf", []))


def _has_bounds(prop: dict) -> tuple[bool, bool]:
    cands = [prop] + [p for p in prop.get("anyOf", []) if p.get("type") in ("integer", "number")]
    lo = any(("minimum" in p) or ("exclusiveMinimum" in p) for p in cands)
    hi = any(("maximum" in p) or ("exclusiveMaximum" in p) for p in cands)
    return lo, hi


def check_params(cls: type[Item]) -> tuple[list[Issue], Any]:
    P = getattr(cls, "Params", None)
    if not (isinstance(P, type) and issubclass(P, BlockParams)):
        return [Issue("params_type", "Params must subclass aegis_sdk.BlockParams",
                      "class Params(BlockParams): ...", fatal=True)], None
    issues: list[Issue] = []
    if P.model_config.get("extra") != "forbid":
        issues.append(Issue("params_extra", "Params must keep extra='forbid'",
                            "Don't override model_config['extra']; unknown keys must be rejected."))
    schema = P.model_json_schema()
    props = schema.get("properties", {})
    for name, finfo in P.model_fields.items():
        prop = props.get(name, {})
        if not finfo.description:
            issues.append(Issue("param_no_description", f"param '{name}' has no description",
                                f"{name}: ... = Field(default, description='what it controls')"))
        if finfo.is_required():
            issues.append(Issue("param_no_default", f"param '{name}' has no default",
                                "Every param needs a default so the item runs with Params()."))
        if finfo.annotation is bool:
            continue
        if _numeric_schema(prop):
            lo, hi = _has_bounds(prop)
            if not (lo and hi):
                issues.append(Issue("param_unbounded", f"numeric param '{name}' needs both bounds",
                                    f"{name}: ... = Field(default, ge=LOW, le=HIGH); bounds are the agent's search space."))
    defaults = None
    missing = [i for i in issues if i.code == "param_no_default"]
    for i in missing:
        i.fatal = True
    if not missing:
        try:
            defaults = P()
        except Exception as e:
            issues.append(Issue("params_defaults_invalid", f"Params() fails with defaults: {e}",
                                "Defaults must satisfy their own bounds and validators.", fatal=True))
    return issues, defaults


def _check_ports(cls: type[Item], defaults: Any) -> list[Issue]:
    issues: list[Issue] = []
    kind = cls.kind
    ins, outs = getattr(cls, "inputs", {}), getattr(cls, "outputs", {})
    if not isinstance(ins, dict) or not isinstance(outs, dict):
        return [Issue("ports_type", "inputs and outputs must be dicts of name -> Port", fatal=True)]
    if kind == "source":
        if ins:
            issues.append(Issue("source_inputs", "Sources take no input ports", "Remove inputs; a Source only loads data.", fatal=True))
        if len(outs) != 1:
            issues.append(Issue("source_outputs", f"a Source declares exactly one output, has {len(outs)}", fatal=True))
    else:
        if not ins:
            issues.append(Issue("no_inputs", "Blocks and Models need at least one input port",
                                "Items that produce data from nothing are Sources.", fatal=True))
        if not outs:
            issues.append(Issue("no_outputs", "item declares no outputs", fatal=True))
    for side, ports in (("input", ins), ("output", outs)):
        for name, port in ports.items():
            where = f"{side} '{name}'"
            if not isinstance(port, Port):
                issues.append(Issue("port_not_port", f"{where} is not a Port", f"'{name}': Port(ScoreFrame, ...)", fatal=True))
                continue
            if not (isinstance(port.type, type) and issubclass(port.type, PortType) and port.type is not PortType):
                issues.append(Issue("port_unknown_type", f"{where} has unknown type {port.type!r}",
                                    "Use one of the aegis_sdk types (ScoreFrame, MaskFrame, ...).", fatal=True))
                continue
            if not PORT_NAME_RE.match(name):
                issues.append(Issue("port_name", f"{where}: port names must be snake_case"))
            if port.type is RegimeSeries and not port.categories:
                issues.append(Issue("regime_categories", f"{where} is a RegimeSeries without categories",
                                    "Port(RegimeSeries, categories=('bull', 'bear'))"))
            if port.type is Table:
                bad = sorted(set((port.columns or {}).values()) - set(COLUMN_KINDS))
                if not port.columns or bad:
                    issues.append(Issue("table_columns", f"{where} is a Table and must declare its columns"
                                        + (f"; unknown kinds {bad}" if bad else ""),
                                        f"Port(Table, columns={{'player_id': 'str', 'yards': 'float'}}); kinds: {sorted(COLUMN_KINDS)}",
                                        fatal=True))
            if side == "output":
                if kind == "source":
                    if not port.type.source_providable:
                        issues.append(Issue("source_type", f"{where}: Sources cannot provide {port.type.name}", fatal=True))
                elif not port.type.emittable:
                    issues.append(Issue("not_emittable", f"{where}: {port.type.name} can only come from a Source", fatal=True))
            if side == "input" and defaults is not None:
                try:
                    resolve_min_history(port.min_history, defaults)
                except ValueError as e:
                    issues.append(Issue("min_history", f"{where}: invalid min_history {port.min_history!r}: {e}",
                                        "Use an int or an expression over params like 'lookback + 1'.", fatal=True))
    return issues


def _check_manifest(cls: type[Item]) -> list[Issue]:
    m = getattr(cls, "manifest", None)
    if not isinstance(m, Manifest):
        return [Issue("manifest_missing", "item has no Manifest", "manifest = Manifest(summary=..., ...)", fatal=True)]
    issues: list[Issue] = []
    if not (10 <= len(m.summary.strip()) <= 140):
        issues.append(Issue("summary_length", f"summary must be 10-140 chars, is {len(m.summary.strip())}",
                            "One sentence shown in search results."))
    if len(m.explanation.strip()) < 40:
        issues.append(Issue("explanation_short", "explanation must be at least 40 chars",
                            "Explain what it does, when it helps and how it behaves, for an agent that never reads the code."))
    if not [f for f in m.failure_modes if str(f).strip()]:
        issues.append(Issue("no_failure_modes", "manifest lists no failure modes",
                            "List NaN behavior, degenerate inputs and known biases."))
    if m.cost not in COSTS:
        issues.append(Issue("cost_unknown", f"cost '{m.cost}' is not one of {list(COSTS)}"))
    if m.visibility not in VISIBILITIES:
        issues.append(Issue("visibility_unknown", f"visibility '{m.visibility}' is not one of {list(VISIBILITIES)}"))
    if m.cost == "llm" and not m.llm_calls_per_date:
        issues.append(Issue("llm_calls_undeclared", "cost='llm' items must declare llm_calls_per_date",
                            "The planner uses it to keep graphs within the free-tier token budget."))
    want = SourceExample if cls.kind == "source" else Example
    if not m.examples:
        issues.append(Issue("no_examples", "manifest has no examples", f"Add at least one {want.__name__}."))
    for i, ex in enumerate(m.examples):
        if not isinstance(ex, want):
            issues.append(Issue("example_type", f"example {i} is {type(ex).__name__}, expected {want.__name__}"))
        elif not str(ex.description).strip():
            issues.append(Issue("example_description", f"example {i} has no description"))
    return issues


def run(cls: type) -> tuple[GateResult, Any]:
    """Returns the gate result and the default Params instance (or None)."""
    if not (isinstance(cls, type) and issubclass(cls, (Block, Model, Source))):
        return GateResult("static", "fail", [Issue("not_an_item", f"{cls!r} is not a Block, Model or Source subclass", fatal=True)]), None

    issues: list[Issue] = []
    if not ID_RE.match(str(getattr(cls, "id", ""))):
        issues.append(Issue("bad_id", f"id {getattr(cls, 'id', None)!r} must be snake_case, 3-64 chars", fatal=True))
    if not SEMVER_RE.match(str(getattr(cls, "version", ""))):
        issues.append(Issue("bad_version", f"version {getattr(cls, 'version', None)!r} must be semver like '1.0.0'", fatal=True))
    if cls.trust not in TRUST_LEVELS:
        issues.append(Issue("bad_trust", f"trust {cls.trust!r} must be one of {list(TRUST_LEVELS)}", fatal=True))

    required = {"block": ("compute",), "model": ("fit", "compute"), "source": ("load",)}[cls.kind]
    base = {"block": Block, "model": Model, "source": Source}[cls.kind]
    for meth in required:
        if getattr(cls, meth) is getattr(base, meth):
            issues.append(Issue("method_missing", f"{cls.kind} must implement {meth}()", fatal=True))
    if cls.kind == "model" and not hasattr(cls, "label"):
        issues.append(Issue("label_missing", "Models must declare label = Label(kind='forward_return', horizon=N)", fatal=True))

    p_issues, defaults = check_params(cls)
    issues += p_issues
    issues += _check_ports(cls, defaults)
    issues += _check_manifest(cls)
    issues += scan_source(cls, cls.kind, cls.trust)

    return GateResult("static", "fail" if issues else "pass", issues), defaults
