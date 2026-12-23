"""Saved conversations. Each is one append-only file in ``data/chats``, which is never committed.

Work happens in the background and is written down as it happens, so a page can be closed and reopened.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from aegis_agents import chat
from aegis_agents.llm import Ask, NoModelAvailable, ask_chat, ask_fast
from aegis_platform.graph import SystemGraph
from aegis_platform.pipelines import PipelineStore
from aegis_platform.run_store import RunNotFound
from aegis_platform.study import Ledger, StudyError
from aegis_sdk.store import REPO_ROOT

logger = logging.getLogger(__name__)


class ChatBusy(RuntimeError):
    pass


class ChatStore:
    def __init__(self, folder: Path = REPO_ROOT / "data" / "chats", pipelines: Optional[PipelineStore] = None,
                 ask: Ask = ask_chat, fast: Ask = ask_fast, start: Optional[Callable[[Callable[[], None]], None]] = None):
        self.folder, self.pipelines, self.ask, self.fast = folder, pipelines or PipelineStore(), ask, fast
        self._start = start or (lambda work: threading.Thread(target=work, daemon=True).start())
        self._lock = threading.RLock()
        self._now: dict[str, str] = {}  # chat -> what it is doing
        self._testing: set[tuple[str, str]] = set()

    # ------------------------------------------------------------ files

    def _path(self, id_: str) -> Path:
        p = self.folder / f"{id_}.jsonl"
        if not re.fullmatch(r"[0-9a-f]{12}", id_) or not p.exists():
            raise RunNotFound(f"no conversation {id_}")
        return p

    def _add(self, id_: str, kind: str, **data) -> dict:
        entry = {"kind": kind, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **data}
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.folder / f"{id_}.jsonl", "a") as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        return entry

    def _entries(self, id_: str) -> list[dict]:
        with self._lock:
            return [json.loads(x) for x in self._path(id_).read_text().splitlines()]

    # ------------------------------------------------------------ reading

    def list(self) -> list[dict]:
        out = []
        for p in self.folder.glob("*.jsonl"):
            e = self._entries(p.stem)
            out.append({"id": p.stem, "title": e[0]["text"][:80], "at": e[-1]["at"]})
        return sorted(out, key=lambda c: c["at"], reverse=True)

    def get(self, id_: str) -> dict:
        """The conversation as messages, with the lookups behind each answer and the state of each draft."""
        messages, lookups, drafts = [], [], {}
        with self._lock:  # together, or an answer saved in between would look like an interruption
            entries, doing, testing = self._entries(id_), self._now.get(id_), {d for c, d in self._testing if c == id_}
        for e in entries:
            if e["kind"] == "message":
                messages.append({"role": "user", "at": e["at"], "text": e["text"]})
                lookups = []
            elif e["kind"] == "lookup":
                lookups.append({k: e[k] for k in ("tool", "args", "ok", "result")})
            elif e["kind"] in ("answer", "problem"):
                messages.append({"role": "assistant", "at": e["at"], "text": e["text"], "failed": e["kind"] == "problem", "model": e.get("model"), "warning": e.get("warning"), "lookups": lookups})
                lookups = []
            elif e["kind"] == "draft":
                drafts[e["id"]] = {**{k: e[k] for k in ("id", "pipeline", "title", "hypothesis", "edit")}, "state": "ready", "result": None}
                messages.append({"role": "draft", "at": e["at"], "draft": drafts[e["id"]]})
            elif e["kind"] == "test_started":
                drafts[e["draft"]]["state"] = "testing"
            elif e["kind"] == "test_finished":
                drafts[e["draft"]] |= {"state": "done", "result": {k: e.get(k) for k in ("decision", "reason", "run_id")}}
        if doing is None and entries[-1]["kind"] in ("message", "lookup", "draft"):
            messages.append({"role": "assistant", "at": entries[-1]["at"], "text": "This was interrupted before it finished. Ask again to continue.", "failed": True, "model": None, "warning": None, "lookups": lookups})
        raw = {e["id"]: e for e in entries if e["kind"] == "draft"}
        for d in drafts.values():
            if d["state"] == "ready":
                d |= self._still_valid(raw[d["id"]])
            elif d["state"] == "testing" and d["id"] not in testing:
                d |= self._after_restart(raw[d["id"]])
        return {"id": id_, "title": entries[0]["text"][:80], "doing": doing, "messages": messages}

    def _still_valid(self, d: dict) -> dict:
        """The bar as it is now, or why this draft can no longer be tested."""
        try:
            p = self.pipelines.get(d["pipeline"])
        except RunNotFound:
            return {"state": "outdated", "note": "This pipeline no longer exists."}
        if any(e["kind"] == "registered" and e["system_id"] == SystemGraph.model_validate(d["system"]).system_id for e in p.entries):
            return {"state": "outdated", "note": "This exact change has been tested since. See the pipeline's page."}
        if p.entries and p._current().system_id != d["baseline"]:
            return {"state": "outdated", "note": "The pipeline has changed since this was drafted. Ask for a new draft."}
        g = p.progress()
        return {"needs": g["next_pass_mark"], "attempt": g["attempts"] + 1}

    def _after_restart(self, d: dict) -> dict:
        """A test the server lost track of: the study's own record says how it ended, if it did."""
        try:
            entries = Ledger(self.pipelines.get(d["pipeline"]).study_dir / "ledger.jsonl").entries()
        except RunNotFound:
            entries = []
        sid = SystemGraph.model_validate(d["system"]).system_id
        r = next((e for e in entries if e["kind"] == "result" and e["system_id"] == sid), None)
        return {"state": "done", "result": {"decision": r["decision"], "reason": r["reason"], "run_id": self._run_of(d["pipeline"], sid)} if r else
                {"decision": "error", "reason": "The server stopped during this test, so it has no result.", "run_id": None}}

    def _run_of(self, pipeline: str, system_id: str) -> Optional[str]:
        return next((r.id for r in self.pipelines.get(pipeline).runs if r.meta["system_id"] == system_id), None)

    # ------------------------------------------------------------ talking

    def send(self, id_: Optional[str], text: str, page: dict, fast: bool = False) -> str:
        """Save a message and answer it in the background. ``fast`` spends money, so only the owner may set it."""
        with self._lock:
            past = self._past(id_) if id_ else []
            if id_ in self._now:
                raise ChatBusy("Still answering your last message.")
            id_ = id_ or uuid.uuid4().hex[:12]
            self._now[id_] = "Thinking"
            self._add(id_, "message", text=text, page=page)
        self._start(lambda: self._answer(id_, past, text, page, self.fast if fast else self.ask))
        return id_

    def _past(self, id_: str) -> list[dict]:
        """Earlier messages, without questions that got no sound answer: the model would try them again."""
        out = []
        for m in self.get(id_)["messages"]:
            if m.get("failed") or m.get("warning"):
                while out and out.pop()["role"] != "user":
                    pass
            else:
                out.append(m)
        return [self._as_text(m) for m in out]

    @staticmethod
    def _as_text(m: dict) -> dict:
        """An earlier message as the model sees it. Drafts become a note on what happened to them."""
        if m["role"] != "draft":
            return {"role": m["role"], "text": m["text"], "lookups": m.get("lookups", [])}
        d = m["draft"]
        end = f"Tested: {d['result']['decision']}, {d['result']['reason']}" if d["result"] else {"testing": "Being tested now.", "outdated": "Out of date, not tested."}.get(d["state"], "Not tested.")
        return {"role": "user", "text": f"(Note from Aegis, not the owner) Draft for {d['pipeline']}: {d['hypothesis']} Change: {'; '.join(d['edit'])}. {end}"}

    def _answer(self, id_: str, past: list[dict], text: str, page: dict, ask: Ask) -> None:
        tools = chat.Tools(self.pipelines, ask, lambda d: self._add(id_, "draft", id=uuid.uuid4().hex[:12], **d))

        def begin(look: chat.Look) -> None:
            self._now[id_] = {"draft_change": "Drafting a change", "accuracy": "Measuring accuracy against the market"}.get(look.tool, "Looking things up")

        def done(found: dict) -> None:
            self._add(id_, "lookup", **found)
            self._now[id_] = "Thinking"
        try:
            reply, model, warning = chat.answer(tools, ask, past, text, page, done, begin)
            self._add(id_, "answer", text=reply, model=model, warning=warning)
        except NoModelAvailable as e:
            logger.warning("chat: %s", e)
            self._add(id_, "problem", text="None of the AI models could answer. The free limits may be used up for now; try again in a few minutes.")
        except StudyError as e:
            self._add(id_, "problem", text=str(e))
        except Exception:
            logger.exception("chat %s failed", id_)
            self._add(id_, "problem", text="Something went wrong while answering. The server's log has the details.")
        finally:
            with self._lock:
                self._now.pop(id_, None)

    # ------------------------------------------------------------ testing a draft, only ever at the owner's request

    def test(self, id_: str, draft_id: str) -> None:
        with self._lock:
            shown = next((m["draft"] for m in self.get(id_)["messages"] if m["role"] == "draft" and m["draft"]["id"] == draft_id), None)
            if shown is None:
                raise RunNotFound(f"no draft {draft_id}")
            if shown["state"] != "ready":
                raise ChatBusy(shown.get("note") or "This draft has already been tested.")
            if any(d == shown["pipeline"] for d in self._pipelines_testing()):
                raise ChatBusy("Another idea for this pipeline is being tested. Wait for it to finish.")
            draft = next(e for e in self._entries(id_) if e["kind"] == "draft" and e["id"] == draft_id)
            self._testing.add((id_, draft_id))
            self._add(id_, "test_started", draft=draft_id)
        self._start(lambda: self._test(id_, draft))

    def _pipelines_testing(self) -> list[str]:
        return [e["pipeline"] for c, d in self._testing for e in self._entries(c) if e["kind"] == "draft" and e["id"] == d]

    def _test(self, id_: str, d: dict) -> None:
        try:
            graph = SystemGraph.model_validate({**d["system"], "description": d["hypothesis"]})
            r = chat.open_study(self.pipelines.get(d["pipeline"])).test(graph, d["hypothesis"], proposer=f"chat ({d['model']})")
            self._add(id_, "test_finished", draft=d["id"], decision=r["decision"], reason=r["reason"], run_id=self._run_of(d["pipeline"], graph.system_id))
        except StudyError as e:
            self._add(id_, "test_finished", draft=d["id"], decision="error", reason=str(e), run_id=None)
        except Exception as e:
            logger.exception("test of draft %s failed", d["id"])
            self._add(id_, "test_finished", draft=d["id"], decision="error", reason=f"{type(e).__name__}: {e}", run_id=None)
        finally:
            with self._lock:
                self._testing.discard((id_, d["id"]))
