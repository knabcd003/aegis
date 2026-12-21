"""Registration gates. ``check(item_cls)`` runs all of them and returns a GateReport."""
from __future__ import annotations

from aegis_sdk.gates import runtime, static
from aegis_sdk.gates.report import GateReport, GateResult, Issue

GATE_ORDER = ("static", "examples", "contract", "determinism", "leakage", "canary", "trust")


def check(cls: type) -> GateReport:
    key = cls.key() if hasattr(cls, "key") and hasattr(cls, "id") and hasattr(cls, "version") else repr(cls)
    report = GateReport(item=key, kind=getattr(cls, "kind", "unknown"))

    static_result, defaults = static.run(cls)
    report.results.append(static_result)
    fatal = [i for i in static_result.issues if i.fatal]

    family = "source" if getattr(cls, "kind", None) == "source" else "transform"
    cache: dict = {}
    for name in GATE_ORDER[1:]:
        if fatal:
            report.results.append(GateResult(name, "skipped", note=f"static gate has fatal issue '{fatal[0].code}'"))
            continue
        try:
            report.results.append(runtime.GATES[family][name](cls, defaults, cache))
        except Exception as e:  # a bug in the item surfaced in an unexpected place
            report.results.append(GateResult(name, "fail", [Issue("gate_error", f"{type(e).__name__}: {e}")]))
    return report


__all__ = ["check", "GateReport", "GateResult", "Issue", "GATE_ORDER"]
