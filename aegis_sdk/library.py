"""The content library: registered items, search and agent-facing descriptions."""
from __future__ import annotations

import re
from typing import Optional

from aegis_sdk.gates import GateReport, GateResult, Issue, check
from aegis_sdk.items import Item


class LibraryError(KeyError):
    pass


def _version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split("."))


class Library:
    """In-memory registry of items that passed every gate, keyed by ``id@version``."""

    def __init__(self) -> None:
        self._items: dict[str, type[Item]] = {}

    def register(self, cls: type[Item]) -> GateReport:
        """Run all gates; on success add the item. Always returns the report."""
        report = check(cls)
        if not report.passed:
            return report
        key = cls.key()
        existing = self._items.get(key)
        if existing is not None and existing is not cls:
            report.results.append(GateResult("versioning", "fail", [Issue(
                "version_taken", f"{key} is already registered by {existing.__module__}.{existing.__qualname__}",
                "Any behavior change needs a new version; bump it.")]))
            return report
        self._items[key] = cls
        return report

    def add_verified(self, cls: type[Item]) -> None:
        """Add an item whose gates already passed for this exact source (see aegis_sdk.store)."""
        existing = self._items.setdefault(cls.key(), cls)
        if existing is not cls:
            raise LibraryError(f"{cls.key()} is already registered by {existing.__module__}")

    def __contains__(self, key: str) -> bool:
        try:
            self.get(key)
            return True
        except LibraryError:
            return False

    def __len__(self) -> int:
        return len(self._items)

    def get(self, key: str) -> type[Item]:
        """``id@version`` for an exact version, or bare ``id`` for the latest."""
        if "@" in key:
            if key not in self._items:
                raise LibraryError(f"no item {key}")
            return self._items[key]
        versions = [c for c in self._items.values() if c.id == key]
        if not versions:
            raise LibraryError(f"no item {key}")
        return max(versions, key=lambda c: _version_tuple(c.version))

    def describe(self, key: str) -> dict:
        return self.get(key).describe()

    def search(
        self,
        query: str = "",
        input_type: Optional[str] = None,
        output_type: Optional[str] = None,
        cost: Optional[str] = None,
        kind: Optional[str] = None,
        limit: int = 20,
    ) -> list[dict]:
        """Rank latest versions by query-term matches; filter by port type, cost and kind."""
        terms = [t for t in re.split(r"\W+", query.lower()) if t]
        hits = []
        for item_id in sorted({c.id for c in self._items.values()}):
            cls = self.get(item_id)
            if kind and cls.kind != kind:
                continue
            if cost and cls.manifest.cost != cost:
                continue
            if input_type and input_type not in {p.type.name for p in cls.inputs.values()}:
                continue
            if output_type and output_type not in {p.type.name for p in cls.outputs.values()}:
                continue
            text = " ".join([cls.id, cls.manifest.summary, cls.manifest.explanation, " ".join(cls.manifest.tags)]).lower()
            score = sum(text.count(t) + (3 if t in cls.id or t in cls.manifest.tags else 0) for t in terms)
            if terms and score == 0:
                continue
            hits.append((score, cls))
        hits.sort(key=lambda h: (-h[0], h[1].id))
        return [self._summary(c) for _, c in hits[:limit]]

    def catalog(self) -> list[dict]:
        return [self._summary(c) for c in sorted(self._items.values(), key=lambda c: (c.id, _version_tuple(c.version)))]

    @staticmethod
    def _summary(cls: type[Item]) -> dict:
        return {
            "key": cls.key(),
            "kind": cls.kind,
            "summary": cls.manifest.summary,
            "cost": cls.manifest.cost,
            "inputs": {n: p.type.name for n, p in cls.inputs.items()},
            "outputs": {n: p.type.name for n, p in cls.outputs.items()},
        }
