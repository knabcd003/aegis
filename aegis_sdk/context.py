"""The context object: an item's only window onto the platform."""
from __future__ import annotations

import hashlib
from typing import Any, Optional

import numpy as np
import pandas as pd


def derive_seed(run_id: str, node_id: str, as_of: pd.Timestamp) -> int:
    key = f"{run_id}|{node_id}|{pd.Timestamp(as_of).date().isoformat()}".encode()
    return int.from_bytes(hashlib.sha256(key).digest()[:8], "big")


class Context:
    """Passed to every compute / fit / load call.

    * ``as_of``: the evaluation date (read-only).
    * ``rng``: a numpy Generator seeded from (run_id, node_id, as_of). Never use global RNG.
    * ``note(key, value)``: record an annotation in this node's trace.
    * ``llm``: routed, cached LLM client; only for items with ``cost="llm"``.
    """

    __slots__ = ("_as_of", "_run_id", "_node_id", "_rng", "_llm", "notes")

    def __init__(self, as_of, run_id: str, node_id: str, llm: Optional[Any] = None):
        self._as_of = pd.Timestamp(as_of)
        self._run_id = run_id
        self._node_id = node_id
        self._rng = np.random.default_rng(derive_seed(run_id, node_id, self._as_of))
        self._llm = llm
        self.notes: dict[str, Any] = {}

    @property
    def as_of(self) -> pd.Timestamp:
        return self._as_of

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def node_id(self) -> str:
        return self._node_id

    @property
    def rng(self) -> np.random.Generator:
        return self._rng

    @property
    def llm(self) -> Any:
        if self._llm is None:
            raise RuntimeError(
                "ctx.llm is only available to items with cost='llm', and only when the "
                "platform provides an LLM client for the run"
            )
        return self._llm

    def note(self, key: str, value: Any) -> None:
        """Annotate this node's trace, e.g. ctx.note('nan_tickers', 3)."""
        if not isinstance(key, str) or not key:
            raise ValueError("note key must be a non-empty str")
        if not isinstance(value, (str, int, float, bool, type(None))):
            value = repr(value)
        self.notes[key] = value
