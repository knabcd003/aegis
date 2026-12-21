"""Base class for item parameters: the knobs an agent is allowed to turn."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class BlockParams(BaseModel):
    """Parameters for a library item.

    Every field needs a default and a ``description``; numeric fields need both bounds
    (``ge``/``gt`` and ``le``/``lt``). The bounds are the search space an agent may
    explore. Unknown keys are rejected, so a typo in a graph is an error, not a no-op.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
