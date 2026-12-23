"""Library item base classes: Source, Block, Model.

An item is a black box with typed ports, bounded params and a manifest. Items never
call each other, never fetch data themselves (except Sources), and never read the
clock: the executor hands them everything they see, which is what makes every
connection traceable and every run point-in-time correct.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar, Literal, Mapping

import pandas as pd

from aegis_sdk.context import Context
from aegis_sdk.manifest import Manifest, SourceRequest
from aegis_sdk.params import BlockParams
from aegis_sdk.ports import Port

Trust = Literal["core", "wrapped", "external"]
TRUST_LEVELS = ("core", "wrapped", "external")


class Item:
    """Common metadata. Subclass Block, Model or Source, not Item."""

    kind: ClassVar[str] = "item"
    id: ClassVar[str]
    version: ClassVar[str]
    manifest: ClassVar[Manifest]
    #: core: in-repo and reviewed. wrapped: agent-wrapped pure Python. external: runs in a subprocess.
    trust: ClassVar[str] = "wrapped"
    Params: ClassVar[type[BlockParams]] = BlockParams
    inputs: ClassVar[Mapping[str, Port]] = {}
    outputs: ClassVar[Mapping[str, Port]] = {}

    @classmethod
    def key(cls) -> str:
        return f"{cls.id}@{cls.version}"

    @classmethod
    def describe(cls) -> dict:
        """Everything an agent needs to use this item, as JSON-serializable data."""
        try:
            defaults = cls.Params()
        except Exception:  # invalid Params are reported by the static gate
            defaults = None
        return {
            "key": cls.key(),
            "id": cls.id,
            "version": cls.version,
            "kind": cls.kind,
            "trust": cls.trust,
            **cls.manifest.describe(),
            "inputs": {n: p.describe(defaults) for n, p in cls.inputs.items()},
            "outputs": {n: p.describe(defaults) for n, p in cls.outputs.items()},
            "params": cls.Params.model_json_schema(),
        }


class Block(Item):
    """A stateless transform: input histories -> one output row per evaluation date."""

    kind: ClassVar[str] = "block"

    def compute(self, inputs: Mapping[str, Any], params: BlockParams, ctx: Context) -> dict[str, Any]:
        """Return {output_port_name: row as of ctx.as_of}. Must not mutate inputs."""
        raise NotImplementedError


@dataclass(frozen=True)
class Label:
    """What a Model is trained to predict. Labels are built by the platform, never the Model."""

    #: contract_outcome labels are a DataFrame: contract_id, yes_won, settled_at
    kind: Literal["forward_return", "contract_outcome"] = "forward_return"
    horizon: int = 21


class Model(Item):
    """A transform with learned state. The platform decides when ``fit`` runs."""

    kind: ClassVar[str] = "model"
    label: ClassVar[Label]

    def fit(self, inputs: Mapping[str, Any], labels: pd.DataFrame, params: BlockParams, ctx: Context) -> Any:
        """Learn state from training histories and purged labels. Return a picklable state."""
        raise NotImplementedError

    def compute(self, inputs: Mapping[str, Any], params: BlockParams, ctx: Context, state: Any) -> dict[str, Any]:
        raise NotImplementedError


class Source(Item):
    """Loads external data. The only kind of item allowed to touch the outside world.

    ``load`` returns a long-format DataFrame with an ``available_at`` column. The
    executor slices by ``available_at``; a Source never slices itself. ``outputs`` must
    declare exactly one port.
    """

    kind: ClassVar[str] = "source"

    def load(self, request: SourceRequest, params: BlockParams) -> pd.DataFrame:
        raise NotImplementedError


ITEM_KINDS = (Block, Model, Source)
