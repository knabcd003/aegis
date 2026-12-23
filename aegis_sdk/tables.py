"""Helpers for items that read ``Table`` ports."""
from __future__ import annotations

import pandas as pd

from aegis_sdk.context import Context


def current_rows(table: pd.DataFrame, ctx: Context) -> pd.DataFrame:
    """The rows a Block upstream emitted for this decision (Block tables keep every earlier decision too)."""
    return table[table["as_of"] == ctx.as_of] if "as_of" in table.columns else table
