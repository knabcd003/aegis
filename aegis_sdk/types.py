"""Port types: the shared vocabulary library items use to connect.

Two items can be wired together whenever an output port and an input port have the
same type. Each type defines two shapes:

* the **row** a Block or Model emits for one evaluation date, and
* the **history** a consumer receives: every row of that edge up to and including
  the evaluation date.

Sources do not emit rows. They return a long-format frame (see ``check_source_frame``)
that the executor slices by ``available_at`` and turns into the history shape.
"""
from __future__ import annotations

import numbers
from typing import TYPE_CHECKING, Any, ClassVar, Sequence

import numpy as np
import pandas as pd

if TYPE_CHECKING:  # pragma: no cover
    from aegis_sdk.ports import Port

PRICE_FIELDS = ("open", "high", "low", "close", "adj_close", "volume")


def _is_real(x: Any) -> bool:
    return isinstance(x, numbers.Real) and not isinstance(x, (bool, np.bool_))


def _check_ticker_series(value: Any, universe: Sequence[str], what: str) -> list[str]:
    if not isinstance(value, pd.Series):
        return [f"{what} must be a pandas Series indexed by ticker, got {type(value).__name__}"]
    errors = []
    if not value.index.is_unique:
        errors.append(f"{what} has duplicate tickers in its index")
    extra = sorted(set(map(str, value.index)) - set(universe))
    if extra:
        errors.append(f"{what} has tickers outside the universe: {extra[:5]}")
    return errors


def _check_date_index(index: pd.Index, what: str) -> list[str]:
    if not isinstance(index, pd.DatetimeIndex):
        return [f"{what} must have a DatetimeIndex, got {type(index).__name__}"]
    errors = []
    if not index.is_monotonic_increasing:
        errors.append(f"{what} dates must be sorted ascending")
    if not index.is_unique:
        errors.append(f"{what} has duplicate dates")
    return errors


class PortType:
    """Base class. Subclasses are used as markers, never instantiated."""

    name: ClassVar[str]
    summary: ClassVar[str]
    row_shape: ClassVar[str]
    history_shape: ClassVar[str]
    #: Blocks and Models may emit rows of this type.
    emittable: ClassVar[bool] = True
    #: Sources may provide this type.
    source_providable: ClassVar[bool] = False
    #: Columns a Source's long-format frame must have.
    source_columns: ClassVar[tuple[str, ...]] = ()

    def __init__(self) -> None:  # pragma: no cover
        raise TypeError("Port types are markers; use the class itself, e.g. Port(ScoreFrame)")

    @classmethod
    def check_row(cls, value: Any, universe: Sequence[str], port: "Port | None" = None) -> list[str]:
        return [f"{cls.name} cannot be emitted by a Block or Model"]

    @classmethod
    def check_history(cls, value: Any, universe: Sequence[str], port: "Port | None" = None) -> list[str]:
        raise NotImplementedError

    @classmethod
    def check_source_frame(cls, df: Any, port: "Port | None" = None) -> list[str]:
        if not cls.source_providable:
            return [f"{cls.name} cannot be provided by a Source"]
        if not isinstance(df, pd.DataFrame):
            return [f"Source must return a pandas DataFrame, got {type(df).__name__}"]
        errors = [f"Source frame is missing column '{c}'" for c in cls.source_columns if c not in df.columns]
        if "available_at" in df.columns and not pd.api.types.is_datetime64_any_dtype(df["available_at"]):
            errors.append("Source column 'available_at' must be datetime64")
        if "date" in df.columns and not pd.api.types.is_datetime64_any_dtype(df["date"]):
            errors.append("Source column 'date' must be datetime64")
        return errors

    @classmethod
    def describe(cls) -> dict:
        return {
            "name": cls.name,
            "summary": cls.summary,
            "row": cls.row_shape,
            "history": cls.history_shape,
            "emittable": cls.emittable,
            "source_providable": cls.source_providable,
        }


class _TickerFrame(PortType):
    """Shared history check for date x ticker frames."""

    @classmethod
    def check_history(cls, value, universe, port=None):
        if not isinstance(value, pd.DataFrame):
            return [f"{cls.name} history must be a DataFrame (dates x tickers), got {type(value).__name__}"]
        errors = _check_date_index(value.index, f"{cls.name} history")
        extra = sorted(set(map(str, value.columns)) - set(universe))
        if extra:
            errors.append(f"{cls.name} history has tickers outside the universe: {extra[:5]}")
        return errors


class ScoreFrame(_TickerFrame):
    name = "ScoreFrame"
    summary = "A number per ticker per date: return, z-score, probability, sentiment, rank."
    row_shape = "Series ticker -> float (NaN allowed, inf not)"
    history_shape = "DataFrame dates x tickers, float"
    source_providable = True
    source_columns = ("date", "ticker", "available_at", "value")

    @classmethod
    def check_row(cls, value, universe, port=None):
        errors = _check_ticker_series(value, universe, "ScoreFrame row")
        if errors or value.empty:
            return errors
        if not (pd.api.types.is_numeric_dtype(value) and not pd.api.types.is_bool_dtype(value)):
            return [f"ScoreFrame row must be numeric, got dtype {value.dtype}"]
        if np.isinf(value.to_numpy(dtype=float)).any():
            errors.append("ScoreFrame row contains inf; use NaN for undefined values")
        return errors


class MaskFrame(_TickerFrame):
    name = "MaskFrame"
    summary = "True/False per ticker per date: eligibility, selection, pass/fail."
    row_shape = "Series ticker -> bool (no NaN)"
    history_shape = "DataFrame dates x tickers, bool"

    @classmethod
    def check_row(cls, value, universe, port=None):
        errors = _check_ticker_series(value, universe, "MaskFrame row")
        if errors or value.empty:
            return errors
        if not pd.api.types.is_bool_dtype(value):
            errors.append(f"MaskFrame row must have bool dtype, got {value.dtype}")
        return errors


class Weights(_TickerFrame):
    name = "Weights"
    summary = (
        "Target portfolio: fraction of NAV per ticker. One of the two outputs a system can have (see Picks). "
        "Cash is 1 - sum. The gross limit (max_gross) is enforced by the platform at run time."
    )
    row_shape = "Series ticker -> float >= 0, finite"
    history_shape = "DataFrame dates x tickers, float"

    @classmethod
    def check_row(cls, value, universe, port=None):
        errors = _check_ticker_series(value, universe, "Weights row")
        if errors or value.empty:
            return errors
        if not (pd.api.types.is_numeric_dtype(value) and not pd.api.types.is_bool_dtype(value)):
            return [f"Weights row must be numeric, got dtype {value.dtype}"]
        arr = value.to_numpy(dtype=float)
        if not np.isfinite(arr).all():
            errors.append("Weights row contains NaN or inf; use 0.0 for 'no position'")
        elif (arr < -1e-12).any():
            errors.append("Weights row has negative weights; short positions are not supported in v0.1")
        return errors


class MarketSeries(PortType):
    name = "MarketSeries"
    summary = "One market-level number per date: VIX, SPY distance from its 200d SMA, a yield spread."
    row_shape = "float (NaN allowed, inf not)"
    history_shape = "Series dates -> float"
    source_providable = True
    source_columns = ("date", "available_at", "value")

    @classmethod
    def check_row(cls, value, universe, port=None):
        if not _is_real(value):
            return [f"MarketSeries row must be a real number, got {type(value).__name__}"]
        if np.isinf(float(value)):
            return ["MarketSeries row is inf; use NaN for undefined values"]
        return []

    @classmethod
    def check_history(cls, value, universe, port=None):
        if not isinstance(value, pd.Series):
            return [f"MarketSeries history must be a Series indexed by date, got {type(value).__name__}"]
        return _check_date_index(value.index, "MarketSeries history")


class RegimeSeries(PortType):
    name = "RegimeSeries"
    summary = "A market state label per date, from a set declared on the port (e.g. bull / bear)."
    row_shape = "str, one of the port's categories"
    history_shape = "Series dates -> str"

    @classmethod
    def check_row(cls, value, universe, port=None):
        if not isinstance(value, str):
            return [f"RegimeSeries row must be a str, got {type(value).__name__}"]
        cats = getattr(port, "categories", None)
        if cats and value not in cats:
            return [f"RegimeSeries row '{value}' is not one of the declared categories {list(cats)}"]
        return []

    @classmethod
    def check_history(cls, value, universe, port=None):
        if not isinstance(value, pd.Series):
            return [f"RegimeSeries history must be a Series indexed by date, got {type(value).__name__}"]
        return _check_date_index(value.index, "RegimeSeries history")


class PriceFrame(PortType):
    name = "PriceFrame"
    summary = "Daily OHLCV bars. Provided by Sources; Blocks consume it but cannot emit it."
    row_shape = "n/a (Sources only)"
    history_shape = "DataFrame dates x MultiIndex(field, ticker); fields from open/high/low/close/adj_close/volume"
    emittable = False
    source_providable = True
    source_columns = ("date", "ticker", "available_at")

    @classmethod
    def check_history(cls, value, universe, port=None):
        if not isinstance(value, pd.DataFrame):
            return [f"PriceFrame history must be a DataFrame, got {type(value).__name__}"]
        errors = _check_date_index(value.index, "PriceFrame history")
        cols = value.columns
        if not isinstance(cols, pd.MultiIndex) or list(cols.names) != ["field", "ticker"]:
            return errors + ["PriceFrame columns must be a MultiIndex named ['field', 'ticker']"]
        bad = sorted(set(cols.get_level_values("field")) - set(PRICE_FIELDS))
        if bad:
            errors.append(f"PriceFrame has unknown fields {bad}; allowed: {list(PRICE_FIELDS)}")
        extra = sorted(set(map(str, cols.get_level_values("ticker"))) - set(universe))
        if extra:
            errors.append(f"PriceFrame has tickers outside the universe: {extra[:5]}")
        return errors

    @classmethod
    def check_source_frame(cls, df, port=None):
        errors = super().check_source_frame(df, port)
        if isinstance(df, pd.DataFrame) and not any(f in df.columns for f in PRICE_FIELDS):
            errors.append(f"PriceFrame Source frame has no price columns; expected some of {list(PRICE_FIELDS)}")
        return errors


class EventStream(PortType):
    name = "EventStream"
    summary = "Timestamped events per ticker: filings, news, insider trades, earnings revisions."
    row_shape = "n/a (Sources only)"
    history_shape = "DataFrame with columns available_at, ticker, plus payload columns; rows with available_at <= decision time"
    emittable = False
    source_providable = True
    source_columns = ("available_at", "ticker")

    @classmethod
    def check_history(cls, value, universe, port=None):
        if not isinstance(value, pd.DataFrame):
            return [f"EventStream history must be a DataFrame, got {type(value).__name__}"]
        errors = [f"EventStream history is missing column '{c}'" for c in ("available_at", "ticker") if c not in value.columns]
        if not errors:
            extra = sorted(set(map(str, value["ticker"])) - set(universe))
            if extra:
                errors.append(f"EventStream history has tickers outside the universe: {extra[:5]}")
        return errors


COLUMN_KINDS = {
    "str": lambda s: pd.api.types.is_string_dtype(s) or pd.api.types.is_object_dtype(s),
    "float": lambda s: pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s),
    "int": pd.api.types.is_integer_dtype,
    "bool": pd.api.types.is_bool_dtype,
    "time": lambda s: pd.api.types.is_datetime64_dtype(s),
}


def _check_columns(df: pd.DataFrame, columns: Any, what: str) -> list[str]:
    errors = []
    for name, kind in (columns or {}).items():
        if name not in df.columns:
            errors.append(f"{what} is missing column '{name}'")
        elif len(df) and not COLUMN_KINDS[kind](df[name]):
            errors.append(f"{what} column '{name}' must be {kind}, got dtype {df[name].dtype}")
    return errors


class Table(PortType):
    """Rows keyed by something other than ticker. The port declares the columns."""

    name = "Table"
    summary = (
        "Rows about any entity: players, games, contracts, quotes. The port declares its columns; an output can "
        "feed an input that needs the same or fewer columns. Times are naive UTC."
    )
    row_shape = "DataFrame with the port's columns, any number of rows"
    history_shape = (
        "DataFrame with the port's columns. From a Source: every row with available_at <= decision time. "
        "From a Block: every row emitted so far, plus an as_of column"
    )
    source_providable = True
    source_columns = ("available_at",)

    @classmethod
    def _columns(cls, port):
        return getattr(port, "columns", None)

    @classmethod
    def check_row(cls, value, universe, port=None):
        if not isinstance(value, pd.DataFrame):
            return [f"{cls.name} row must be a DataFrame, got {type(value).__name__}"]
        return _check_columns(value, cls._columns(port), f"{cls.name} row")

    @classmethod
    def check_history(cls, value, universe, port=None):
        if not isinstance(value, pd.DataFrame):
            return [f"{cls.name} history must be a DataFrame, got {type(value).__name__}"]
        return _check_columns(value, cls._columns(port), f"{cls.name} history")

    @classmethod
    def check_source_frame(cls, df, port=None):
        errors = super().check_source_frame(df, port)
        return errors or _check_columns(df, cls._columns(port), "Source frame")


class Picks(Table):
    name = "Picks"
    summary = (
        "Recommendations on contracts that settle at $0 or $1. Include every contract the system priced, not only the "
        "recommended ones, so accuracy is measured without selection bias. The platform looks up the entry price itself."
    )
    row_shape = "DataFrame: contract_id, event_id, side (YES/NO), prob (chance that side wins), recommend (bool)"
    source_providable = False
    COLUMNS: ClassVar[dict[str, str]] = {
        "contract_id": "str", "event_id": "str", "side": "str", "prob": "float", "recommend": "bool"}

    @classmethod
    def _columns(cls, port):
        return cls.COLUMNS

    @classmethod
    def check_row(cls, value, universe, port=None):
        errors = super().check_row(value, universe, port)
        if errors or value.empty:
            return errors
        if not value["side"].isin(["YES", "NO"]).all():
            errors.append("Picks side must be YES or NO")
        if not value["prob"].between(0, 1).all():
            errors.append("Picks prob must be between 0 and 1, with no NaN")
        if value.duplicated(["contract_id", "side"]).any():
            errors.append("Picks has the same contract and side twice")
        return errors


ALL_TYPES: tuple[type[PortType], ...] = (
    PriceFrame, ScoreFrame, MaskFrame, MarketSeries, RegimeSeries, EventStream, Weights, Table, Picks,
)
TYPES_BY_NAME = {t.name: t for t in ALL_TYPES}


def describe_types() -> list[dict]:
    """Agent-facing description of the whole type vocabulary."""
    return [t.describe() for t in ALL_TYPES]
