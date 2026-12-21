"""Manifests: everything an agent knows about a library item.

Construction is deliberately lenient. Completeness rules (length limits, at least one
failure mode, an example, and so on) are checked by the registration gates, so a
coding agent gets every problem in one report instead of an import-time exception.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, Optional

import pandas as pd

Cost = Literal["deterministic", "ml", "llm"]
COSTS = ("deterministic", "ml", "llm")


@dataclass
class Example:
    """A small, runnable input -> output pair for a Block or Model.

    ``inputs`` maps input port names to histories. ``expected`` maps output port names
    to the row the item must emit at ``as_of`` (default: the last date in the inputs).
    For Models, ``labels`` is the label history passed to ``fit``.
    """

    description: str
    inputs: dict[str, Any]
    expected: dict[str, Any]
    params: dict[str, Any] = field(default_factory=dict)
    universe: Optional[list[str]] = None
    as_of: Optional[pd.Timestamp] = None
    labels: Any = None
    atol: float = 1e-9


@dataclass
class SourceRequest:
    tickers: list[str]
    start: date
    end: date
    fields: Optional[list[str]] = None


@dataclass
class SourceExample:
    """A small request a Source must be able to serve. Used by the contract and leakage gates."""

    description: str
    request: SourceRequest
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class Manifest:
    summary: str = ""
    explanation: str = ""
    failure_modes: list[str] = field(default_factory=list)
    cost: str = "deterministic"
    examples: list[Any] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    #: Required when cost == "llm": expected LLM calls per evaluation date.
    llm_calls_per_date: Optional[int] = None

    def describe(self) -> dict:
        out = {
            "summary": self.summary,
            "explanation": self.explanation,
            "failure_modes": list(self.failure_modes),
            "cost": self.cost,
            "tags": list(self.tags),
            "examples": [getattr(e, "description", repr(e)) for e in self.examples],
        }
        if self.llm_calls_per_date is not None:
            out["llm_calls_per_date"] = self.llm_calls_per_date
        return out
