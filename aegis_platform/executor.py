"""Graph executor: evaluates a system date by date and records what passes along every connection.

Daily systems evaluate every node on every trading day; the schedule only decides which days'
recommendations are acted on. Event systems evaluate once per decision time, ``lead_minutes``
before each group of events starts (naive UTC). Items receive histories that stop at the evaluation time, so
a graph cannot see the future.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from aegis_platform.graph import BEFORE_EVENT, DAILY_SCHEDULES, CompiledNode, SystemGraph, compile_graph
from aegis_sdk import (
    Context, Library, MarketSeries, MaskFrame, PriceFrame, RegimeSeries, ScoreFrame, SourceRequest, Table, Weights,
    fingerprint, resolve_min_history,
)
from aegis_sdk.types import PRICE_FIELDS

CLOSE = pd.Timedelta(hours=16)


class ExecutionError(RuntimeError):
    pass


class SourceHistory:
    """A Source's long frame, served as of any time using only rows with available_at <= that time."""

    def __init__(self, ptype, frame: pd.DataFrame, universe: list[str]):
        self.ptype, self.universe = ptype, universe
        self.frame = frame.sort_values("available_at", kind="stable").reset_index(drop=True)
        self._available = self.frame["available_at"].to_numpy()
        self._wide = self._dates_available = None
        keys = [k for k in ("date", "ticker") if k in frame.columns]
        if "date" in frame.columns and not frame.duplicated(keys).any():
            per_date = self.frame.groupby("date")["available_at"].agg(["min", "max"])
            # Fast path: no restatements, and each date becomes available at once and in order.
            if (per_date["min"] == per_date["max"]).all() and per_date["max"].is_monotonic_increasing:
                self._wide = self._pivot(self.frame)
                self._dates_available = per_date["max"].to_numpy()

    def _pivot(self, df: pd.DataFrame):
        if self.ptype is PriceFrame:
            fields = [f for f in PRICE_FIELDS if f in df.columns]
            wide = df.pivot(index="date", columns="ticker", values=fields)
            wide.columns = wide.columns.set_names(["field", "ticker"])
            return wide.sort_index()
        if self.ptype is ScoreFrame:
            return df.pivot(index="date", columns="ticker", values="value").sort_index()
        if self.ptype is MarketSeries:
            return df.set_index("date")["value"].sort_index()
        raise ExecutionError(f"cannot pivot {self.ptype.name}")

    def as_of(self, t: pd.Timestamp):
        if self._wide is not None:
            return self._wide.iloc[: np.searchsorted(self._dates_available, t.to_datetime64(), side="right")]
        seen = self.frame.iloc[: np.searchsorted(self._available, t.to_datetime64(), side="right")]
        if "date" not in seen.columns:
            return seen
        keys = [k for k in ("date", "ticker") if k in seen.columns]
        return self._pivot(seen.drop_duplicates(keys, keep="last"))


class EdgeHistory:
    """Rows a Block has emitted so far, one per evaluation date."""

    def __init__(self, ptype, universe: list[str], capacity: int):
        self.ptype, self.universe, self.n = ptype, universe, 0
        self.dates = np.empty(capacity, dtype="datetime64[ns]")
        if ptype in (ScoreFrame, MaskFrame, Weights):
            fill, dtype = (False, bool) if ptype is MaskFrame else (0.0 if ptype is Weights else np.nan, float)
            self.fill, self.data = fill, np.full((capacity, len(universe)), fill, dtype=dtype)
        elif ptype is MarketSeries:
            self.data = np.full(capacity, np.nan)
        elif ptype is RegimeSeries:
            self.data = np.empty(capacity, dtype=object)
        elif issubclass(ptype, Table):
            self.data = []
        else:
            raise ExecutionError(f"{ptype.name} cannot be emitted")

    def append(self, day: pd.Timestamp, row: Any) -> None:
        if isinstance(self.data, list):
            self.data.append(row.assign(as_of=day))
            self.n += 1
            return
        self.dates[self.n] = day.to_datetime64()
        self.data[self.n] = row.reindex(self.universe, fill_value=self.fill).to_numpy() if self.data.ndim == 2 else row
        self.n += 1

    def history(self):
        if isinstance(self.data, list):
            return pd.concat(self.data, ignore_index=True) if self.data else pd.DataFrame()
        index, data = pd.DatetimeIndex(self.dates[: self.n]), self.data[: self.n].copy()
        return pd.DataFrame(data, index=index, columns=self.universe) if data.ndim == 2 else pd.Series(data, index=index)


@dataclass
class RunResult:
    system_id: str
    run_id: str
    graph: dict
    days: list[pd.Timestamp]
    #: day -> recommendation row, only on scheduled days
    recommendations: dict[pd.Timestamp, Any]
    edges: dict[str, Any]
    edge_trace: pd.DataFrame
    node_trace: pd.DataFrame
    source_fingerprints: dict[str, str]
    #: Raw Source frames, for the scoring engine
    sources: dict[str, pd.DataFrame] = field(repr=False, default_factory=dict)
    #: Model node -> state fitted on the whole run
    states: dict[str, Any] = field(repr=False, default_factory=dict)
    #: First and last day of the data that was loaded, so it can be loaded again to look at
    data_window: tuple[str, str] | None = None

    def save(self, folder: Path | str) -> Path:
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        self.edge_trace.to_parquet(out / "edges.parquet", index=False)
        self.node_trace.to_parquet(out / "nodes.parquet", index=False)
        for name, h in self.edges.items():
            (h.to_frame("value") if isinstance(h, pd.Series) else h).to_parquet(out / f"rows__{name}.parquet")
        (out / "run.json").write_text(json.dumps({
            "system_id": self.system_id, "run_id": self.run_id, "graph": self.graph,
            "source_fingerprints": self.source_fingerprints, "data_window": self.data_window}, indent=2))
        return out


def _summary(row: Any) -> dict:
    if isinstance(row, pd.DataFrame):
        return {"count": len(row), "nan": int(row.isna().sum().sum())}
    if isinstance(row, pd.Series):
        v = row.astype(float)
        return {"count": int(v.size), "nan": int(v.isna().sum()), "min": v.min(), "mean": v.mean(), "max": v.max(), "sum": v.sum()}
    if isinstance(row, str):
        return {"count": 1, "nan": 0, "label": row}
    return {"count": 1, "nan": int(pd.isna(row)), "min": row, "mean": row, "max": row, "sum": row}


def load_sources(nodes: list[CompiledNode], universe: list[str], start: date, end: date) -> dict[str, pd.DataFrame]:
    frames = {}
    for n in nodes:
        if n.cls.kind != "source":
            continue
        port = next(iter(n.cls.outputs.values()))
        df = n.cls().load(SourceRequest(tickers=list(universe), start=start, end=end), n.params)
        errors = port.type.check_source_frame(df, port)
        if "available_at" not in getattr(df, "columns", ()):
            errors.append("Source frame needs an 'available_at' column")
        if errors:
            raise ExecutionError(f"source '{n.name}': " + "; ".join(errors))
        frames[n.name] = df
    return frames


def run_graph(graph: SystemGraph, library: Library, start: date, end: date, *, history_start: Optional[date] = None,
              run_id: Optional[str] = None, sources: Optional[dict[str, pd.DataFrame]] = None,
              outcomes: Optional[pd.DataFrame] = None, refit_days: int = 7,
              states: Optional[dict[str, Any]] = None) -> RunResult:
    """Run a system over [start, end]. Data from ``history_start`` on is available for warmup.

    Models learn from ``outcomes`` (contract_id, yes_won, settled_at) and are refitted every
    ``refit_days`` using only outcomes settled by then. Passing ``states`` from an earlier run
    freezes them instead, which is how a finished system is tested on other data.
    """
    nodes = compile_graph(graph, library)
    models = [n for n in nodes if n.cls.kind == "model"]
    for n in models:
        if n.cls.label.kind != "contract_outcome":
            raise ExecutionError(f"model '{n.name}': {n.cls.label.kind} labels are not built by the platform yet")
        if outcomes is None and n.name not in (states or {}):
            raise ExecutionError(f"model '{n.name}' needs outcomes to learn from, or a frozen state")
    if outcomes is not None:
        outcomes = outcomes[["contract_id", "yes_won", "settled_at"]]
    fitted: dict[str, Any] = dict(states or {})
    fitted_on: dict[str, pd.Timestamp] = {}
    run_id = run_id or graph.system_id
    history_start = history_start or start
    frames = sources if sources is not None else load_sources(nodes, graph.universe, history_start, end)
    served = {n.name: SourceHistory(next(iter(n.cls.outputs.values())).type, frames[n.name], graph.universe)
              for n in nodes if n.cls.kind == "source"}
    first = pd.Timestamp(start)
    if graph.schedule == BEFORE_EVENT:
        ev = frames[graph.events.split(".")[0]].drop_duplicates("event_id", keep="last")
        due = ev["start_at"] - pd.Timedelta(minutes=graph.lead_minutes)
        due_events = ev.assign(due=due)[(due >= first) & (due < pd.Timestamp(end) + pd.Timedelta(days=1))].groupby("due")["event_id"].agg(set)
        all_days, offset = list(due_events.index), pd.Timedelta(0)
    else:
        price_nodes = [n.name for n in nodes if n.name in served and served[n.name].ptype is PriceFrame]
        if not price_nodes:
            raise ExecutionError("a daily system needs a PriceFrame source to define its trading days")
        all_days = sorted(set().union(*(pd.to_datetime(frames[p]["date"]).unique() for p in price_nodes)))
        all_days, offset = [pd.Timestamp(d) for d in all_days if pd.Timestamp(d) <= pd.Timestamp(end)], CLOSE

    edges: dict[str, EdgeHistory] = {
        f"{n.name}.{p}": EdgeHistory(port.type, graph.universe, len(all_days))
        for n in nodes if n.name not in served for p, port in n.cls.outputs.items()}
    trade_weekdays = DAILY_SCHEDULES.get(graph.schedule, set())
    edge_rows, node_rows, recs = [], [], {}
    items = {n.name: n.cls() for n in nodes if n.name not in served}
    needs = {n.name: {p: resolve_min_history(port.min_history, n.params) for p, port in n.cls.inputs.items()} for n in nodes}

    for day in all_days:
        as_of = day + offset
        emitted: dict[str, Any] = {}
        for n in nodes:
            if n.name in served:
                continue
            inputs, short = {}, None
            for port, ref in n.feeds.items():
                src = ref.split(".")[0]
                h = served[src].as_of(as_of) if src in served else edges[ref].history()
                if len(h) < needs[n.name][port] or (src not in served and ref not in emitted):
                    short = f"{port}: {len(h)} of {needs[n.name][port]} rows"
                    break
                inputs[port] = h.copy() if src in served else h
            if short:
                node_rows.append({"node": n.name, "day": day, "status": "warmup", "detail": short})
                continue
            ctx, t0 = Context(as_of, run_id=run_id, node_id=n.name), time.perf_counter()
            try:
                if n.cls.kind == "model":
                    if n.name not in (states or {}) and (
                            n.name not in fitted_on or as_of - fitted_on[n.name] >= pd.Timedelta(days=refit_days)):
                        known = outcomes[outcomes["settled_at"] <= as_of]
                        if known.empty:
                            node_rows.append({"node": n.name, "day": day, "status": "warmup", "detail": "no settled outcomes yet"})
                            continue
                        fitted[n.name] = items[n.name].fit(inputs, known.copy(), n.params, Context(as_of, run_id=run_id, node_id=f"{n.name}.fit"))
                        fitted_on[n.name] = as_of
                    out = items[n.name].compute(inputs, n.params, ctx, fitted[n.name])
                else:
                    out = items[n.name].compute(inputs, n.params, ctx)
            except Exception as e:
                raise ExecutionError(f"node '{n.name}' ({n.cls.key()}) failed on {day.date()}: {type(e).__name__}: {e}") from e
            node_rows.append({"node": n.name, "day": day, "status": "ok", "seconds": time.perf_counter() - t0,
                              "detail": json.dumps(ctx.notes, default=str) if ctx.notes else None})
            if set(out) != set(n.cls.outputs):
                raise ExecutionError(f"node '{n.name}' returned {sorted(out)}, declared {sorted(n.cls.outputs)}")
            for port, row in out.items():
                errors = n.cls.outputs[port].type.check_row(row, graph.universe, n.cls.outputs[port])
                if errors:
                    raise ExecutionError(f"node '{n.name}' output '{port}' on {day.date()}: " + "; ".join(errors))
                ref = f"{n.name}.{port}"
                edges[ref].append(day, row)
                emitted[ref] = row
                edge_rows.append({"edge": ref, "day": day, "fingerprint": fingerprint(row), **_summary(row)})
        if graph.output not in emitted:
            continue
        if graph.schedule == BEFORE_EVENT:
            picks = emitted[graph.output]
            recs[day] = picks[picks["event_id"].isin(due_events[day])]  # only events being decided now
        elif day >= first and day.weekday() in trade_weekdays:
            recs[day] = emitted[graph.output]

    # A last fit on everything, for testing the finished system on other data
    final = dict(states or {})
    for n in models:
        if n.name in final or not all(r.split(".")[0] in served or edges[r].n for r in n.feeds.values()):
            continue
        done = pd.Timestamp(end) + pd.Timedelta(days=1)
        inputs = {p: served[r.split(".")[0]].as_of(done).copy() if r.split(".")[0] in served else edges[r].history() for p, r in n.feeds.items()}
        final[n.name] = items[n.name].fit(inputs, outcomes.copy(), n.params, Context(done, run_id=run_id, node_id=f"{n.name}.fit"))

    return RunResult(
        states=final,
        system_id=graph.system_id, run_id=run_id, graph=graph.model_dump(mode="json"),
        days=[d for d in all_days if d >= first], recommendations=recs,
        edges={k: e.history() for k, e in edges.items()}, edge_trace=pd.DataFrame(edge_rows),
        node_trace=pd.DataFrame(node_rows),
        source_fingerprints={k: fingerprint(f) for k, f in frames.items()}, sources=frames,
        data_window=(str(history_start), str(end)))
