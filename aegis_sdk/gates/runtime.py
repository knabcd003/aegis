"""Gates 2-7: examples, generated contract tests, determinism, leakage, canary, trust."""
from __future__ import annotations

import math
import numbers
import sys
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd
from pydantic import ValidationError

from aegis_sdk.context import Context
from aegis_sdk.gates.report import GateResult, Issue
from aegis_sdk.hashing import fingerprint
from aegis_sdk.items import Item
from aegis_sdk.manifest import Example, SourceExample
from aegis_sdk.ports import resolve_min_history
from aegis_sdk.synth import CASES, SYNTH_AS_OF, SYNTH_TICKERS, synth_dates, synth_history, synth_labels
from aegis_sdk.types import PriceFrame, Table

MAX_ISSUES = 8
RESTATEMENT_LOOKAHEAD = timedelta(days=30)


# ---------------------------------------------------------------- helpers

def _result(gate: str, issues: list[Issue], note: str = "") -> GateResult:
    deduped, seen = [], set()
    for i in issues:
        if (i.code, i.message) not in seen:
            seen.add((i.code, i.message))
            deduped.append(i)
    extra = len(deduped) - MAX_ISSUES
    deduped = deduped[:MAX_ISSUES]
    if extra > 0:
        note = (note + "; " if note else "") + f"{extra} more issue(s) not shown"
    return GateResult(gate, "fail" if deduped else "pass", deduped, note)


def _call(cls: type[Item], inputs: dict, params, as_of, labels=None, run_id: str = "registration") -> Any:
    item = cls()
    ctx = Context(as_of, run_id=run_id, node_id=cls.id)
    if cls.kind == "model":
        state = item.fit(inputs, labels, params, Context(as_of, run_id=run_id, node_id=f"{cls.id}.fit"))
        return item.compute(inputs, params, ctx, state)
    return item.compute(inputs, params, ctx)


def _check_outputs(cls: type[Item], out: Any, universe, where: str) -> list[Issue]:
    if not isinstance(out, dict):
        return [Issue("output_not_dict", f"{where}: compute returned {type(out).__name__}, expected a dict of port -> row",
                      "return {'" + next(iter(cls.outputs), "out") + "': row}")]
    issues = []
    missing, extra = set(cls.outputs) - set(out), set(out) - set(cls.outputs)
    if missing:
        issues.append(Issue("output_missing", f"{where}: outputs {sorted(missing)} not returned"))
    if extra:
        issues.append(Issue("output_undeclared", f"{where}: returned undeclared outputs {sorted(extra)}"))
    for name, port in cls.outputs.items():
        if name in out:
            for err in port.type.check_row(out[name], universe, port):
                issues.append(Issue("output_invalid", f"{where}: output '{name}': {err}"))
    return issues


def _copy(v: Any) -> Any:
    return v.copy(deep=True) if isinstance(v, (pd.DataFrame, pd.Series)) else v


def _infer_universe(inputs: dict) -> list[str]:
    tickers: set[str] = set()
    for v in inputs.values():
        if isinstance(v, pd.DataFrame):
            if isinstance(v.columns, pd.MultiIndex) and "ticker" in v.columns.names:
                tickers |= set(map(str, v.columns.get_level_values("ticker")))
            elif "ticker" in v.columns:
                tickers |= set(map(str, v["ticker"]))
            else:
                tickers |= set(map(str, v.columns))
    return sorted(tickers)


def _default_as_of(inputs: dict):
    stamps = []
    for v in inputs.values():
        if isinstance(v, (pd.DataFrame, pd.Series)) and isinstance(v.index, pd.DatetimeIndex) and len(v.index):
            stamps.append(v.index.max())
        elif isinstance(v, pd.DataFrame) and "available_at" in v.columns and len(v):
            stamps.append(pd.Timestamp(v["available_at"].max()).normalize())
    return max(stamps) if stamps else SYNTH_AS_OF


def _mismatch(actual: Any, expected: Any, atol: float) -> str | None:
    if isinstance(expected, pd.DataFrame):
        if not isinstance(actual, pd.DataFrame):
            return f"got {type(actual).__name__}, expected a DataFrame"
        if len(actual) != len(expected):
            return f"got {len(actual)} rows, expected {len(expected)}"
        for col in expected.columns:
            if col not in actual.columns:
                return f"column '{col}' is missing"
            for i, (a, e) in enumerate(zip(actual[col], expected[col])):
                number = isinstance(e, numbers.Real) and not isinstance(e, (bool, np.bool_))
                if not (math.isclose(a, e, abs_tol=atol, rel_tol=0.0) if number and not pd.isna(e) and not pd.isna(a)
                        else (pd.isna(a) and pd.isna(e)) or a == e):
                    return f"row {i}, column '{col}': got {a!r}, expected {e!r}"
        return None
    if isinstance(expected, pd.Series):
        if not isinstance(actual, pd.Series):
            return f"got {type(actual).__name__}, expected a Series"
        a, e = actual.sort_index(), expected.sort_index()
        if list(map(str, a.index)) != list(map(str, e.index)):
            return f"tickers differ: got {list(a.index)}, expected {list(e.index)}"
        if pd.api.types.is_bool_dtype(e):
            bad = [t for t in e.index if bool(a[t]) != bool(e[t])]
        else:
            av, ev = a.to_numpy(dtype=float), e.to_numpy(dtype=float)
            close = np.isclose(av, ev, atol=atol, rtol=0.0, equal_nan=True)
            bad = [t for t, ok in zip(e.index, close) if not ok]
        if bad:
            t = bad[0]
            return f"{len(bad)} ticker(s) differ, e.g. {t}: got {a[t]!r}, expected {e[t]!r}"
        return None
    if isinstance(expected, numbers.Real) and not isinstance(expected, bool):
        if not isinstance(actual, numbers.Real):
            return f"got {actual!r}, expected {expected!r}"
        if math.isnan(expected) and math.isnan(actual):
            return None
        return None if math.isclose(actual, expected, abs_tol=atol, rel_tol=0.0) else f"got {actual!r}, expected {expected!r}"
    return None if actual == expected else f"got {actual!r}, expected {expected!r}"


def _bounded_params(cls: type[Item], defaults) -> list[tuple[str, Any]]:
    """Defaults plus every numeric param at its lower, then upper, bound (when constructible)."""
    sets = [("default", defaults)]
    props = cls.Params.model_json_schema().get("properties", {})
    lows, highs = {}, {}
    for name, prop in props.items():
        cands = [prop] + list(prop.get("anyOf", []))
        num = next((c for c in cands if c.get("type") in ("integer", "number")), None)
        if num is None:
            continue
        is_int = num["type"] == "integer"
        step = 1 if is_int else 1e-6
        if "minimum" in num:
            lows[name] = num["minimum"]
        elif "exclusiveMinimum" in num:
            lows[name] = num["exclusiveMinimum"] + step
        if "maximum" in num:
            highs[name] = num["maximum"]
        elif "exclusiveMaximum" in num:
            highs[name] = num["exclusiveMaximum"] - step
        if is_int:
            for d in (lows, highs):
                if name in d:
                    d[name] = int(d[name])
    for label, override in (("lower-bound", lows), ("upper-bound", highs)):
        if not override:
            continue
        try:
            sets.append((label, cls.Params(**{**defaults.model_dump(), **override})))
        except ValidationError:
            pass  # bounds combination violates a cross-field validator; not the item's fault
    return sets


def _has_tables(cls: type[Item]) -> bool:
    return any(issubclass(p.type, Table) for p in cls.inputs.values())


def _example_inputs(cls: type[Item], rows: int | None = None):
    """Table items are tested on their own first example: random tables would be meaningless."""
    ex = cls.manifest.examples[0]
    inputs = {n: _copy(v if rows is None or not issubclass(cls.inputs[n].type, Table) else v.iloc[:rows])
              for n, v in ex.inputs.items()}
    return inputs, _copy(ex.labels), ex.universe or _infer_universe(ex.inputs), ex.as_of or _default_as_of(ex.inputs)


def _synth_inputs(cls: type[Item], params, case: str, seed: int):
    rng = np.random.default_rng(seed)
    tickers = SYNTH_TICKERS[:1] if case == "single_ticker" else SYNTH_TICKERS
    inputs, longest = {}, None
    for name, port in cls.inputs.items():
        need = resolve_min_history(port.min_history, params)
        dates = synth_dates(need if case == "min_history" else need + 60)
        inputs[name] = synth_history(port.type, dates, tickers, rng, case, port.categories)
        if longest is None or len(dates) > len(longest):
            longest = dates
    labels = synth_labels(longest, tickers, rng) if cls.kind == "model" else None
    return inputs, labels, tickers


# ---------------------------------------------------------------- transforms (Block / Model)

def examples_transform(cls, defaults, cache) -> GateResult:
    issues = []
    for i, ex in enumerate(cls.manifest.examples):
        where = f"example {i} ({ex.description[:40]!r})"
        try:
            params = cls.Params(**ex.params)
        except ValidationError as e:
            issues.append(Issue("example_params", f"{where}: params invalid: {e.errors()[0]['msg']}"))
            continue
        universe = ex.universe or _infer_universe(ex.inputs)
        missing = set(cls.inputs) - set(ex.inputs)
        if missing:
            issues.append(Issue("example_inputs", f"{where}: missing inputs {sorted(missing)}"))
            continue
        for name, port in cls.inputs.items():
            for err in port.type.check_history(ex.inputs[name], universe, port):
                issues.append(Issue("example_input_invalid", f"{where}: input '{name}': {err}"))
        if cls.kind == "model" and ex.labels is None:
            issues.append(Issue("example_labels", f"{where}: Model examples need labels for fit()"))
            continue
        # Items get copies, so a mutating item cannot corrupt the manifest's own data.
        inputs = {n: _copy(v) for n, v in ex.inputs.items()}
        before = {n: fingerprint(v) for n, v in inputs.items()}
        try:
            out = _call(cls, inputs, params, ex.as_of or _default_as_of(ex.inputs), _copy(ex.labels))
        except Exception as e:
            issues.append(Issue("example_raised", f"{where}: {type(e).__name__}: {e}"))
            continue
        for n, v in inputs.items():
            if fingerprint(v) != before[n]:
                issues.append(Issue("input_mutated", f"{where}: compute modified its input '{n}'",
                                    "Inputs are shared with other nodes; copy before modifying."))
        out_issues = _check_outputs(cls, out, universe, where)
        issues += out_issues
        if out_issues:
            continue
        for name, exp in ex.expected.items():
            if name not in cls.outputs:
                issues.append(Issue("example_expected_unknown", f"{where}: expected output '{name}' is not declared"))
                continue
            diff = _mismatch(out[name], exp, ex.atol)
            if diff:
                issues.append(Issue("example_mismatch", f"{where}: output '{name}': {diff}",
                                    "Either the item or the example's expected value is wrong."))
    return _result("examples", issues)


def contract_transform(cls, defaults, cache) -> GateResult:
    issues = []
    param_sets = _bounded_params(cls, defaults)
    tables = {"example": None, "one_row": 1, "empty": 0} if _has_tables(cls) else None
    for label, params in param_sets:
        for c, case in enumerate(tables or CASES):
            if tables:
                inputs, labels, tickers, as_of = _example_inputs(cls, tables[case])
            else:
                (inputs, labels, tickers), as_of = _synth_inputs(cls, params, case, seed=1000 + c), SYNTH_AS_OF
            where = f"case '{case}', {label} params"
            before = {n: fingerprint(v) for n, v in inputs.items()}
            try:
                out = _call(cls, inputs, params, as_of, labels)
            except Exception as e:
                issues.append(Issue("raised", f"{where}: {type(e).__name__}: {e}",
                                    "Degenerate inputs should give NaN (ScoreFrame / MarketSeries) or an empty "
                                    "selection, not an exception. Document the behavior in failure_modes."))
                continue
            issues += _check_outputs(cls, out, list(tickers), where)
            for n, v in inputs.items():
                if fingerprint(v) != before[n]:
                    issues.append(Issue("input_mutated", f"{where}: compute modified its input '{n}'",
                                        "Inputs are shared with other nodes; copy before modifying."))
    note = f"{len(param_sets)} param set(s) x {len(tables or CASES)} cases"
    return _result("contract", issues, note)


def determinism_transform(cls, defaults, cache) -> GateResult:
    if _has_tables(cls):
        inputs, labels, _, as_of = _example_inputs(cls)
    else:
        (inputs, labels, _), as_of = _synth_inputs(cls, defaults, "normal", seed=7), SYNTH_AS_OF
    try:
        a = fingerprint(_call(cls, inputs, defaults, as_of, labels))
        b = fingerprint(_call(cls, inputs, defaults, as_of, labels))
    except Exception as e:
        return _result("determinism", [Issue("raised", f"{type(e).__name__}: {e}")])
    if a != b:
        return _result("determinism", [Issue("nondeterministic", "two runs with the same inputs, params and seed gave different outputs",
                                             "Use ctx.rng for randomness; avoid set iteration order, caches and hidden state.")])
    return _result("determinism", [])


def leakage_transform(cls, defaults, cache) -> GateResult:
    if cls.kind == "model":
        return GateResult("leakage", "skipped", note="purged-label check runs on the platform once labels are built there (Phase 3)")
    return GateResult("leakage", "pass", note="PIT by construction: Blocks only receive history up to as_of")


# ---------------------------------------------------------------- sources

def _load(cls, ex: SourceExample, cache, key) -> Any:
    if key not in cache:
        cache[key] = cls().load(ex.request, cls.Params(**ex.params))
    return cache[key]


def examples_source(cls, defaults, cache) -> GateResult:
    issues = []
    for i, ex in enumerate(cls.manifest.examples):
        where = f"example {i} ({ex.description[:40]!r})"
        try:
            df = _load(cls, ex, cache, ("ex", i))
        except Exception as e:
            issues.append(Issue("example_raised", f"{where}: load raised {type(e).__name__}: {e}"))
            continue
        if isinstance(df, pd.DataFrame) and df.empty:
            issues.append(Issue("example_empty", f"{where}: load returned no rows"))
    return _result("examples", issues)


def contract_source(cls, defaults, cache) -> GateResult:
    port = next(iter(cls.outputs.values()))
    ptype = port.type
    issues = []
    for i, ex in enumerate(cls.manifest.examples):
        where = f"example {i}"
        try:
            df = _load(cls, ex, cache, ("ex", i))
        except Exception:
            continue  # already reported by the examples gate
        errs = ptype.check_source_frame(df, port)
        issues += [Issue("source_frame", f"{where}: {e}") for e in errs]
        if errs or df.empty:
            continue
        req = ex.request
        if "ticker" in df.columns:
            extra = sorted(set(map(str, df["ticker"])) - set(req.tickers))
            if extra:
                issues.append(Issue("source_tickers", f"{where}: returned tickers not requested: {extra[:5]}"))
        if "date" in df.columns:
            lo, hi = pd.Timestamp(req.start), pd.Timestamp(req.end)
            if ((df["date"] < lo) | (df["date"] > hi)).any():
                issues.append(Issue("source_dates", f"{where}: rows outside the requested {req.start}..{req.end}"))
            if (df["available_at"] < df["date"]).any():
                issues.append(Issue("available_before_date", f"{where}: some rows are available before their own date",
                                    "available_at must be when the value became public, never earlier than its date."))
            keys = [c for c in ("date", "ticker") if c in df.columns]
            if df.duplicated(keys).any():
                issues.append(Issue("source_duplicates", f"{where}: duplicate rows for {keys}"))
        if ptype is PriceFrame and "close" in df.columns and (df["close"] <= 0).any():
            issues.append(Issue("source_prices", f"{where}: non-positive close prices"))
    return _result("contract", issues)


def _canonical(df: pd.DataFrame) -> pd.DataFrame:
    keys = [c for c in ("date", "ticker", "available_at") if c in df.columns]
    return df.sort_values(keys, kind="stable").reset_index(drop=True)[sorted(df.columns)]


def determinism_source(cls, defaults, cache) -> GateResult:
    ex = cls.manifest.examples[0]
    try:
        a = fingerprint(_canonical(_load(cls, ex, cache, ("ex", 0))))
        b = fingerprint(_canonical(cls().load(ex.request, cls.Params(**ex.params))))
    except Exception as e:
        return _result("determinism", [Issue("raised", f"{type(e).__name__}: {e}")])
    if a != b:
        return _result("determinism", [Issue("nondeterministic", "two loads of the same request returned different data",
                                             "Cache raw responses by request so re-runs are identical.")])
    return _result("determinism", [])


def leakage_source(cls, defaults, cache) -> GateResult:
    """Restatement check: data knowable by `end` must not change when you ask for more."""
    ex = cls.manifest.examples[0]
    later = replace(ex.request, end=ex.request.end + RESTATEMENT_LOOKAHEAD)
    try:
        short = _load(cls, ex, cache, ("ex", 0))
        long = cls().load(later, cls.Params(**ex.params))
    except Exception as e:
        return _result("leakage", [Issue("raised", f"{type(e).__name__}: {e}")])
    if not (isinstance(short, pd.DataFrame) and isinstance(long, pd.DataFrame)) or "available_at" not in long.columns:
        return GateResult("leakage", "skipped", note="source frame invalid; see contract gate")
    cutoff = pd.Timestamp(ex.request.end) + pd.Timedelta(days=1)
    a = _canonical(short[short["available_at"] < cutoff])
    b = _canonical(long[long["available_at"] < cutoff])
    if fingerprint(a) != fingerprint(b):
        merged = a.merge(b, how="outer", indicator=True)
        n = int((merged["_merge"] != "both").sum())
        return _result("leakage", [Issue(
            "restatement", f"{n} row(s) available by {ex.request.end} differ when the request ends {later.end}",
            "Later data is leaking into the past (e.g. revised values, back-adjusted prices). Stamp each value "
            "with when it was published, and return the as-published value.")])
    return GateResult("leakage", "pass", note=f"restatement check vs request ending {later.end}")


# ---------------------------------------------------------------- shared

def canary(cls, defaults, cache) -> GateResult:
    return GateResult("canary", "skipped", note="needs the graph executor (Phase 2)")


def _in_aegis(cls) -> bool:
    """Judged by where the code is on disk: any project can have a folder called library."""
    repo = Path(__file__).resolve().parents[2]
    file = getattr(sys.modules.get(cls.__module__), "__file__", None)
    return bool(file) and any(Path(file).resolve().is_relative_to(repo / d) for d in ("library", "aegis_sdk"))


def trust(cls, defaults, cache) -> GateResult:
    if cls.trust == "core" and not _in_aegis(cls):
        return _result("trust", [Issue("core_outside_repo", f"trust='core' is only for items under library/ (module is {cls.__module__})",
                                       "Use trust='wrapped' for agent-wrapped items.")])
    if cls.trust == "external":
        note = "will run in a subprocess once the executor exists (Phase 2)"
    elif cls.kind == "source":
        note = "in-process; Sources may use network and files"
    else:
        note = "in-process" + ("" if cls.trust == "core" else ", import rules enforced")
    return GateResult("trust", "pass", note=note)


GATES: dict[str, dict[str, Callable]] = {
    "transform": {
        "examples": examples_transform, "contract": contract_transform, "determinism": determinism_transform,
        "leakage": leakage_transform, "canary": canary, "trust": trust,
    },
    "source": {
        "examples": examples_source, "contract": contract_source, "determinism": determinism_source,
        "leakage": leakage_source, "canary": canary, "trust": trust,
    },
}
