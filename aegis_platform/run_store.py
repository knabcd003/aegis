"""Reads saved runs so a person or an agent can look inside them. Never runs or changes a system.

A workspace is a folder with any of: ``library/``, ``runs/<id>/`` and ``studies/<name>/runs/<id>/``.
Block outputs are read from the run. Source data is not stored in a run; it is loaded again from the
library, cut to what was available at the chosen moment, and checked against the run's fingerprint.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from aegis_platform.executor import SourceHistory
from aegis_platform.study import Ledger, StudyConfig
from aegis_sdk import Library, SourceRequest, fingerprint
from aegis_sdk.store import CATALOG, DEFAULT_ROOT, REPO_ROOT, load_library

MAX_ROWS = 500


class RunNotFound(LookupError):
    pass


def workspaces() -> list[Path]:
    """This repo, then the folders in AEGIS_WORKSPACES (separated by ':'; relative to this repo)."""
    extra = [p for p in os.getenv("AEGIS_WORKSPACES", "").split(":") if p.strip()]
    return [REPO_ROOT, *((REPO_ROOT / Path(p.strip()).expanduser()).resolve() for p in extra)]


def _json(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records", date_format="iso", date_unit="s", default_handler=str))


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def _kind(column: pd.Series) -> str:
    types = pd.api.types
    return "yes_no" if types.is_bool_dtype(column) else "number" if types.is_numeric_dtype(column) else "time" if types.is_datetime64_any_dtype(column) else "text"


def _profile(column: pd.Series) -> dict:
    """What the values in a column look like, small enough to draw."""
    known, out = column.dropna(), {"missing": int(column.isna().sum()), "distinct": int(column.nunique())}
    if known.empty:
        return out
    if _kind(column) == "number":
        known = known.astype(float)
        known = known[np.isfinite(known)]
        if len(known):
            out |= {"low": float(known.min()), "middle": float(known.median()), "high": float(known.max()), "bars": np.histogram(known, bins=16)[0].tolist()}
    elif _kind(column) == "time":
        out |= {"first": known.min().isoformat(), "last": known.max().isoformat()}
    elif out["distinct"] < len(known):
        out["common"] = [{"value": str(v), "count": int(n)} for v, n in known.astype(str).value_counts().head(4).items()]
    return out


def _only(rows: pd.DataFrame, keys: Optional[list[tuple[str, set[str]]]]) -> pd.DataFrame:
    """The rows about what is being followed, matched on the most specific thing the table and the contracts share."""
    if keys is None or rows.empty:
        return rows
    for i, (name, values) in enumerate(keys):
        columns = [name] if name in rows.columns else [c for c in rows.columns if c.endswith("_id") and name.endswith("_id") and c not in dict(keys) and rows[c].astype(str).isin(values).any()]
        if columns:
            keep = rows[columns[0]].astype(str).isin(values)
            if name == "event_id" and "team" in rows.columns:
                keep &= rows["team"].astype(str).isin(dict(keys).get("team", set(rows["team"].astype(str))))
            return rows[keep]
    return rows.iloc[:0]


@lru_cache(maxsize=4)
def _library(roots: tuple[Path, ...], _stamp: tuple) -> Library:
    return load_library(roots)


@lru_cache(maxsize=16)
def _source(roots: tuple[Path, ...], stamp: tuple, item: str, params: str, universe: tuple[str, ...], start: str, end: str) -> tuple[pd.DataFrame, str]:
    cls = _library(roots, stamp).get(item)
    request = SourceRequest(list(universe), pd.Timestamp(start).date(), pd.Timestamp(end).date())
    frame = cls().load(request, cls.Params(**json.loads(params)))
    return frame.sort_values("available_at", kind="stable").reset_index(drop=True), fingerprint(frame)


def titles(workspace: Path) -> dict[str, str]:
    """Plain names for library items, from the ``titles.json`` beside each library. Wording only: no effect on a run."""
    return {k: v for root in workspace_library(workspace)[0] for k, v in _read_json(root / "titles.json").items()}


def describe_nodes(graph: dict, lib: Optional[Library], names: dict[str, str], trace: Optional[pd.DataFrame] = None) -> list[dict]:
    """Each step of a system: what it is, how it is set and, given a run's trace, how it behaved."""
    nodes = []
    for name, n in graph["nodes"].items():
        t = trace[trace["node"] == name] if trace is not None else None
        ran, waited = (0, 0) if t is None else (int((t["status"] == "ok").sum()), int((t["status"] == "warmup").sum()))
        about = lib.get(n["item"]).describe() if lib and n["item"] in lib else {}
        fed = any(b.split(".")[0] == name for _, b in graph["edges"])
        nodes.append({
            "name": name, "title": names.get(n["item"].split("@")[0]), "item": n["item"], "params": n["params"], "kind": about.get("kind") or ("block" if fed else "source"),
            **{k: about.get(k) for k in ("summary", "explanation", "failure_modes", "inputs", "outputs", "visibility")},
            "param_info": (about.get("params") or {}).get("properties", {}), "ran": ran, "waited": waited,
            "waiting_for": t.loc[t["status"] == "warmup", "detail"].value_counts().head(3).to_dict() if waited else {},
            "seconds": float(t["seconds"].sum()) if ran else 0.0})
    return nodes


def workspace_library(workspace: Path) -> tuple:
    """Arguments for ``_library``: this repo's items, then the workspace's own."""
    roots = tuple(dict.fromkeys(p for p in (DEFAULT_ROOT, workspace / "library") if p.is_dir()))
    return roots, tuple((r / CATALOG).stat().st_mtime if (r / CATALOG).exists() else 0 for r in roots)


class Run:
    def __init__(self, folder: Path, workspace: Path):
        self.folder, self.workspace = folder, workspace
        self.meta = _read_json(folder / "run.json")
        self.graph: dict = self.meta["graph"]
        self.id = hashlib.sha256(str(folder.resolve()).encode()).hexdigest()[:12]
        study = folder.parent.parent
        self.study_dir = study if (study / "study.json").exists() else None

    # ------------------------------------------------------------ what the run was

    def _study(self) -> dict:
        """What the study recorded about this system: the idea, the edit and the verdict."""
        if not self.study_dir:
            return {}
        entries, sid = Ledger(self.study_dir / "ledger.jsonl").entries(), self.meta["system_id"]
        last = lambda kind: next((e for e in reversed(entries) if e["kind"] == kind and e["system_id"] == sid), {})
        registered, result = last("registered"), last("result")
        return {
            "name": _read_json(self.study_dir / "study.json").get("name"),
            **{k: registered.get(k) for k in ("hypothesis", "edit", "parent", "attempt", "pass_mark", "proposer")},
            **{k: result.get(k) for k in ("decision", "reason", "open", "reserve")},
            "lessons": [e["text"] for e in entries if e["kind"] == "lesson" and e["system_id"] == sid]}

    def summary(self) -> dict:
        study = self._study()
        ledger = self.scored()
        return {
            "id": self.id, "system_id": self.meta["system_id"], "description": self.graph.get("description") or self.meta["system_id"],
            "study": study.get("name"), "decision": study.get("decision"), "attempt": study.get("attempt"),
            "workspace": self.workspace.name, "saved_at": pd.Timestamp((self.folder / "run.json").stat().st_mtime, unit="s", tz="UTC").isoformat(timespec="seconds"),
            "nodes": len(self.graph["nodes"]), "priced": int(ledger["contract_id"].nunique()) if len(ledger) else 0,
            "recommended": int(ledger["recommend"].sum()) if len(ledger) else 0}

    def scored(self) -> pd.DataFrame:
        """One row per priced side, with its outcome. Empty for systems without scored picks."""
        path = self.folder / "ledger.parquet"
        return pd.read_parquet(path) if path.exists() else pd.DataFrame()

    def _trace(self, name: str) -> pd.DataFrame:
        df = pd.read_parquet(self.folder / f"{name}.parquet")
        if df.empty:  # a run with no decision times saves no columns either
            return pd.DataFrame(columns=["node", "edge", "day", "status", "detail", "seconds", "count", "nan"])
        return df

    def detail(self) -> dict:
        trace, edges = self._trace("nodes"), self._trace("edges")
        lib, problems = None, []
        try:
            lib = self.library()
        except Exception as e:  # the run itself is still readable
            problems.append(f"The library could not be loaded, so item descriptions and source data are missing: {e}")
        return {**self.summary(), "study_result": self._study(), "graph": {k: v for k, v in self.graph.items() if k != "nodes"}, "nodes": describe_nodes(self.graph, lib, titles(self.workspace), trace),
                "moments": [pd.Timestamp(d).isoformat() for d in sorted(trace["day"].unique())],
                "edge_counts": {ref: {"moments": len(g), "rows": int(g["count"].sum()), "missing": int(g["nan"].sum())} for ref, g in edges.groupby("edge")},
                "metrics": self.metrics(), "problems": problems}

    def metrics(self) -> dict:
        d = self.scored()
        if d.empty:
            return {}
        bets = d[d["recommend"]]
        out = {"priced": int(d["contract_id"].nunique()), "events": int(d["event_id"].nunique()), "recommended": len(bets)}
        if len(bets):
            out |= {"won": int(bets["won"].sum()), "win_rate": float(bets["won"].mean()), "break_even": float((bets["price"] + bets["fee"]).mean()),
                    "roi": float(bets["pnl"].sum() / bets["price"].sum())}
        return out

    # ------------------------------------------------------------ the data on one connection

    def library(self) -> Library:
        return _library(*self._library_key())

    def _library_key(self) -> tuple:
        return workspace_library(self.workspace)

    def _window(self) -> tuple[str, str]:
        if self.meta.get("data_window"):
            return tuple(self.meta["data_window"])
        if self.study_dir:  # saved before runs recorded their window
            w = StudyConfig.model_validate_json((self.study_dir / "study.json").read_text()).open
            return str(w.history_start), str(w.end)
        raise LookupError("this run was saved before runs recorded which data they loaded; run it again to see its sources")

    def _load_source(self, node: str) -> tuple[pd.DataFrame, str]:
        n = self.graph["nodes"][node]
        return _source(*self._library_key(), n["item"], json.dumps(n["params"], sort_keys=True), tuple(self.graph.get("universe", [])), *self._window())

    def _catalog(self) -> Optional[pd.DataFrame]:
        """The source with one row per contract, if the system has one."""
        for name, n in self.graph["nodes"].items():
            cls = self.library().get(n["item"])
            port = next(iter(cls.outputs.values()))
            if cls.kind == "source" and "contract_id" in (port.columns or {}) and not {"yes_bid", "yes_ask"} & set(port.columns):
                f = self._load_source(name)[0]
                if f["contract_id"].is_unique:
                    return f
        return None

    def _labels(self) -> Optional[pd.DataFrame]:
        """Readable facts about each contract."""
        f = self._catalog()
        if f is None:
            return None
        keep = [c for c in f.columns if c == "contract_id" or not (c.endswith("_id") or c.endswith("_at"))]
        return f[keep] if len(keep) > 1 else None

    def _moment(self, trace: pd.DataFrame, at: Optional[str]) -> pd.Timestamp:
        if trace.empty:
            raise LookupError("this run made no decisions, so there is no data to show")
        return pd.Timestamp(at) if at else pd.Timestamp(trace["day"].max())

    def _rows(self, ref: str, t: pd.Timestamp, trace: pd.DataFrame) -> tuple[pd.DataFrame, Optional[str], bool]:
        """What came out of ``node.port`` at one decision time, a note about it, and whether it is source data."""
        node, _, port = ref.partition(".")
        if node not in self.graph["nodes"] or not port.isidentifier():
            raise RunNotFound(f"this run has no connection {ref}")
        path, note = self.folder / f"rows__{ref}.parquet", None
        is_source = not path.exists()
        if is_source:
            if (trace["node"] == node).any():
                rows, note = pd.DataFrame(), "This step never produced anything in this run."
            else:
                cls = self.library().get(self.graph["nodes"][node]["item"])
                if port not in cls.outputs:
                    raise RunNotFound(f"this run has no connection {ref}")
                frame, now = self._load_source(node)
                rows = frame[frame["available_at"] <= t].iloc[::-1]  # newest first
                if now != self.meta["source_fingerprints"].get(node):
                    note = "The source data has changed since this run, so these rows may differ from what the run used."
        else:
            f = pd.read_parquet(path)
            if "as_of" in f.columns:
                rows = f[f["as_of"] == t].drop(columns="as_of")
            else:  # one row per date: turn it on its side
                day = f.index[f.index <= t]
                rows = f.loc[day[-1]].rename("value").rename_axis("name").reset_index() if len(day) else pd.DataFrame()
            if rows.empty:
                w = trace[(trace["node"] == node) & (trace["day"] == t)]
                note = (f"This step was waiting for input at this time ({w.iloc[0]['detail']})." if len(w) and w.iloc[0]["status"] == "warmup"
                        else "This step ran but produced no rows at this time.")
        if "contract_id" in rows.columns and len(rows):
            labels = self._labels_or_none()
            if labels is not None:
                new = [c for c in labels.columns if c == "contract_id" or c not in rows.columns]
                if len(new) > 1:
                    rows = rows.merge(labels[new], on="contract_id", how="left")
                    rows = rows[[*new[1:], *(c for c in rows.columns if c not in new[1:])]]
        return rows, note, is_source

    def connection(self, ref: str, at: Optional[str] = None, search: str = "", offset: int = 0, limit: int = 100, follow: str = "") -> dict:
        """The rows that came out of ``node.port`` at one decision time (the last one by default)."""
        trace = self._trace("nodes")
        t = self._moment(trace, at)
        rows, note, is_source = self._rows(ref, t, trace)
        rows = _only(rows, self._follow(follow, t))
        total = len(rows)
        if search.strip() and total:
            text = rows.astype(str).agg(" ".join, axis=1).str.lower()
            rows = rows[[all(w in x for w in search.lower().split()) for x in text]]
        page = rows.iloc[offset:offset + min(limit, MAX_ROWS)]
        return {"ref": ref, "at": t.isoformat(), "is_source": is_source, "total": total, "matched": len(rows), "offset": offset, "note": note,
                "columns": [{"name": str(c), "type": _kind(rows[c]), "missing": int(rows[c].isna().sum())} for c in rows.columns],
                "rows": _json(page)}

    def _labels_or_none(self) -> Optional[pd.DataFrame]:
        try:
            return self._labels()
        except Exception:  # names are a nicety; the data is still shown
            return None

    # ------------------------------------------------------------ inside every step at one moment

    def _follow(self, text: str, t: pd.Timestamp) -> Optional[list[tuple[str, set[str]]]]:
        """What identifies the contracts that match some words, most specific first. None follows everything."""
        if not text.strip():
            return None
        f = self._catalog()
        if f is None:
            raise LookupError("this system has no list of contracts, so there is nothing to follow")
        f = f[f["available_at"] <= t]
        for path in sorted(self.folder.glob("rows__*.parquet")):  # keep to the contracts being priced at this moment
            now = pd.read_parquet(path)
            if {"as_of", "contract_id"} <= set(now.columns):
                f = f[f["contract_id"].isin(now.loc[now["as_of"] == t, "contract_id"])]
                break
        names = f[[c for c in f.columns if not c.endswith("_at")]].astype(str)
        joined = names.agg(" ".join, axis=1).str.lower() if len(names) else pd.Series(dtype=str)
        hit = names[[all(w in x for w in text.lower().split()) for x in joined]]
        keys = sorted((c for c in names.columns if c.endswith("_id") or c == "team"), key=lambda c: -names[c].nunique())
        return [(c, set(hit[c])) for c in keys]

    def inside(self, at: Optional[str] = None, follow: str = "") -> dict:
        """Every step at one decision time: whether it ran, and a first look at what it sent on."""
        trace = self._trace("nodes")
        t = self._moment(trace, at)
        keys = self._follow(follow, t)
        now = trace[trace["day"] == t].set_index("node")
        steps = {}
        for name in self.graph["nodes"]:
            ran = now.loc[name] if name in now.index else None
            steps[name] = {"status": "data" if ran is None else ran["status"], "detail": None if ran is None else ran["detail"],
                           "seconds": 0.0 if ran is None else float(ran["seconds"] or 0), "outputs": [self._look(ref, t, trace, keys, 3) for ref in self._outputs(name)]}
        return {"at": t.isoformat(), "following": None if keys is None else sum(len(v) for _, v in keys[:1]), "steps": steps}

    def _outputs(self, name: str) -> list[str]:
        refs = [a for a, _ in self.graph["edges"] if a.split(".")[0] == name]
        return list(dict.fromkeys(refs + [self.graph["output"]] * (self.graph["output"].split(".")[0] == name)))

    def _look(self, ref: str, t: pd.Timestamp, trace: pd.DataFrame, keys: Optional[list], limit: int, full: bool = False) -> dict:
        try:
            rows, note, _ = self._rows(ref, t, trace)
        except (LookupError, ValueError, OSError) as e:
            return {"ref": ref, "total": 0, "matched": 0, "note": str(e), "columns": [], "rows": []}
        kept = _only(rows, keys)
        return {"ref": ref, "total": len(rows), "matched": len(kept), "note": note, "columns": [{"name": str(c), "type": _kind(kept[c]), **(_profile(kept[c]) if full else {})} for c in kept.columns],
                "rows": _json(kept.head(limit))}

    def step(self, name: str, at: Optional[str] = None, follow: str = "") -> dict:
        """All there is to know about one step: what came in, what went out, how that changed over the run, and its code."""
        if name not in self.graph["nodes"]:
            raise RunNotFound(f"this run has no step {name}")
        trace, edges = self._trace("nodes"), self._trace("edges")
        t = self._moment(trace, at)
        keys = self._follow(follow, t)
        look = lambda ref: self._look(ref, t, trace, keys, 0, full=True)
        mine = trace[trace["node"] == name].set_index("day")
        times, outputs = sorted(trace["day"].unique()), self._outputs(name)
        if len(mine):
            counts = edges[edges["edge"].isin(outputs)].groupby("day")["count"].sum()
            history = [{"at": pd.Timestamp(d).isoformat(), "rows": int(counts.get(d, 0)), "status": mine["status"].get(d, "ok"), "seconds": float(mine["seconds"].get(d) or 0)} for d in times]
        else:
            try:
                known = self._load_source(name)[0]["available_at"]  # sorted when loaded
                history = [{"at": pd.Timestamp(d).isoformat(), "rows": int(known.searchsorted(d, side="right")), "status": "data", "seconds": 0.0} for d in times]
            except (LookupError, ValueError, OSError):
                history = []
        try:
            code = Path(inspect.getfile(self.library().get(self.graph["nodes"][name]["item"]))).read_text()
        except Exception:  # an item that is no longer in the library
            code = None
        return {"name": name, "at": t.isoformat(), "history": history, "code": code,
                "inputs": [{"port": b.split(".")[1], **look(a)} for a, b in self.graph["edges"] if b.split(".")[0] == name],
                "outputs": [look(ref) for ref in outputs]}

    def picks(self, everything: bool = False, offset: int = 0, limit: int = 100) -> dict:
        """Recommended picks with their outcomes, or with ``everything`` every side that was priced."""
        d = self.scored()
        if d.empty:
            return {"total": 0, "rows": []}
        d = d if everything else d[d["recommend"]]
        d = d.assign(cost=d["price"] + d["fee"], edge=d["claimed_edge"]).sort_values(["as_of", "edge"], ascending=[False, False])
        labels = self._labels_or_none()
        d = d[["as_of", "contract_id", "event_id", "side", "prob", "market_prob", "cost", "edge", "recommend", "won", "pnl"]]
        if labels is not None:
            d = d.merge(labels[[c for c in labels.columns if c == "contract_id" or c not in d.columns]], on="contract_id", how="left")
        return {"total": len(d), "rows": _json(d.iloc[offset:offset + min(limit, MAX_ROWS)])}


class RunStore:
    def __init__(self, folders: Optional[list[Path]] = None):
        self.folders = folders

    def runs(self) -> dict[str, Run]:
        found = [Run(p.parent, w) for w in (self.folders or workspaces())
                 for pattern in ("runs/*/run.json", "studies/*/runs/*/run.json") for p in w.glob(pattern)]
        return {r.id: r for r in found}

    def list(self) -> list[dict]:
        return sorted((r.summary() for r in self.runs().values()), key=lambda r: r["saved_at"], reverse=True)

    def get(self, run_id: str) -> Run:
        """Runs are looked up among those found, so an id can never name another path."""
        try:
            return self.runs()[run_id]
        except KeyError:
            raise RunNotFound(f"no run {run_id}") from None
