"""Structured gate results, written to be read by the coding agent wrapping an item."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

Status = Literal["pass", "fail", "skipped"]


@dataclass
class Issue:
    code: str
    message: str
    hint: str = ""
    #: A fatal issue stops later gates from running (they would only add noise).
    fatal: bool = False


@dataclass
class GateResult:
    gate: str
    status: Status
    issues: list[Issue] = field(default_factory=list)
    note: str = ""


@dataclass
class GateReport:
    item: str
    kind: str
    results: list[GateResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(r.status != "fail" for r in self.results)

    def result(self, gate: str) -> GateResult:
        for r in self.results:
            if r.gate == gate:
                return r
        raise KeyError(gate)

    def issue_codes(self) -> set[str]:
        return {i.code for r in self.results for i in r.issues}

    def to_dict(self) -> dict:
        return {"item": self.item, "kind": self.kind, "passed": self.passed, "results": [asdict(r) for r in self.results]}

    def format(self) -> str:
        lines = [f"{self.item} ({self.kind}): {'PASSED' if self.passed else 'FAILED'}"]
        for r in self.results:
            lines.append(f"  [{r.status.upper():7}] {r.gate}" + (f" — {r.note}" if r.note else ""))
            for i in r.issues:
                lines.append(f"      {i.code}: {i.message}")
                if i.hint:
                    lines.append(f"        fix: {i.hint}")
        return "\n".join(lines)

    def __str__(self) -> str:
        return self.format()
