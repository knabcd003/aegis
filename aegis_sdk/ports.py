"""Ports: a typed, named connection point on a library item."""
from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Union

from aegis_sdk.types import PortType

MinHistory = Union[int, str]


@dataclass(frozen=True)
class Port:
    """A typed input or output on an item.

    ``min_history`` is how many rows of this input the item needs, as an int or as an
    arithmetic expression over its params, e.g. ``"lookback + 1"`` or
    ``"max(fast, slow)"``. It is ignored on outputs.
    """

    type: type[PortType]
    description: str = ""
    unit: Optional[str] = None
    min_history: MinHistory = 1
    categories: Optional[tuple[str, ...]] = None
    #: Table ports only: column name -> "str", "float", "int", "bool" or "time"
    columns: Optional[Mapping[str, str]] = None

    def describe(self, params: Any = None) -> dict:
        out = {"type": self.type.name, "description": self.description}
        if self.unit:
            out["unit"] = self.unit
        if self.categories:
            out["categories"] = list(self.categories)
        if self.columns:
            out["columns"] = dict(self.columns)
        if self.min_history != 1:
            out["min_history"] = self.min_history
            if params is not None and isinstance(self.min_history, str):
                try:
                    out["min_history_at_defaults"] = resolve_min_history(self.min_history, params)
                except ValueError:
                    pass
        return out


_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.FloorDiv)
_ALLOWED_FUNCS = {"max": max, "min": min}


def _validate_expr(node: ast.AST, names: set[str]) -> None:
    if isinstance(node, ast.Expression):
        return _validate_expr(node.body, names)
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return
    if isinstance(node, ast.Name):
        if node.id not in names:
            raise ValueError(f"unknown param '{node.id}' (params: {sorted(names)})")
        return
    if isinstance(node, ast.BinOp) and isinstance(node.op, _ALLOWED_BINOPS):
        _validate_expr(node.left, names)
        _validate_expr(node.right, names)
        return
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _ALLOWED_FUNCS
        and not node.keywords
        and node.args
    ):
        for a in node.args:
            _validate_expr(a, names)
        return
    raise ValueError(
        f"unsupported syntax '{ast.unparse(node)}'; use ints, param names, + - * //, max(), min()"
    )


def resolve_min_history(spec: MinHistory, params: Any) -> int:
    """Evaluate a min_history spec against a params instance. Raises ValueError if invalid."""
    if isinstance(spec, bool):
        raise ValueError("min_history must be an int or an expression string")
    if isinstance(spec, int):
        value = spec
    elif isinstance(spec, str):
        values = dict(params) if params is not None else {}
        try:
            tree = ast.parse(spec, mode="eval")
        except SyntaxError as e:
            raise ValueError(f"cannot parse '{spec}': {e.msg}") from None
        _validate_expr(tree, set(values))
        value = eval(compile(tree, "<min_history>", "eval"), {"__builtins__": {}, **_ALLOWED_FUNCS}, values)
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"'{spec}' evaluated to {value!r}, not an int")
    else:
        raise ValueError("min_history must be an int or an expression string")
    if value < 1:
        raise ValueError(f"min_history must be >= 1, got {value}")
    return value
