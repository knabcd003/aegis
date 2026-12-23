"""The improver: reads a study, proposes one edit to the baseline, and submits it for judging.

    python -m aegis_agents.improver STUDY.json --dry-run     # show the proposal, test nothing
    python -m aegis_agents.improver STUDY.json --steps 3
    python -m aegis_agents.improver STUDY.json --fast        # spends OpenRouter credit

By default it runs in the background on free models: it takes turns with other agents and waits for
free limits to reset, which can take hours.

The model only ever returns one edit as JSON. It runs no code, sees no single contract or outcome,
and has no way to reach the reserve or sealed data. ``Study.test`` makes every decision. The model
may also stop and say what data it would need, because each attempt makes the next one harder.
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from typing import Any, Literal, Optional

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from aegis_agents.llm import Ask, NoModelAvailable, ask_background, ask_fast, ask_private
from aegis_platform.graph import BEFORE_EVENT, GraphError, Node, SystemGraph, compile_graph
from aegis_platform.study import Study, StudyError, graph_diff
from aegis_sdk import Library, LibraryError

MAX_REPAIRS = 3
MAX_TRIES_PER_DESIGN = 2  # retuning a failed idea until it passes is how luck gets mistaken for skill


class Edit(BaseModel):
    """Exactly one change."""
    model_config = ConfigDict(extra="forbid")
    op: Literal["set_param", "swap_item", "add_node", "remove_node", "rewire"]
    node: str = ""
    item: Optional[str] = None
    params: dict[str, Any] = Field(default_factory=dict)
    #: add_node: its input port -> "node.port" that feeds it
    inputs: dict[str, str] = Field(default_factory=dict)
    #: input to re-feed, "node.port" -> new "node.port" feeding it
    connect: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _complete(self):
        need = {"set_param": ["node", "params"], "swap_item": ["node", "item"], "add_node": ["node", "item", "connect"],
                "remove_node": ["node"], "rewire": ["connect"]}[self.op]
        missing = [f for f in need if not getattr(self, f)]
        if missing:
            hint = ('. "connect" puts the new node into use by re-feeding an input that already exists, e.g. {"some_node.its_input": "'
                    + (self.node or "new_node") + '.its_output"}. It replaces what fed that input; keep the old value by listing it in "inputs"'
                    if self.op == "add_node" and "connect" in missing else "")
            raise ValueError(f"op '{self.op}' needs {missing}{hint}")
        if self.op == "set_param" and len(self.params) != 1:
            raise ValueError("set_param changes exactly one param")
        if self.op == "rewire" and len(self.connect) != 1:
            raise ValueError("rewire changes exactly one connection")
        return self


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["propose", "stop"]
    diagnosis: str = Field(min_length=20, max_length=1500)
    hypothesis: str = Field("", max_length=600)
    edit: Optional[Edit] = None
    needs: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def _complete(self):
        if self.action == "propose" and (self.edit is None or len(self.hypothesis) < 20):
            raise ValueError("a proposal needs an edit and a hypothesis")
        if self.action == "stop" and not self.needs:
            raise ValueError("to stop, list in 'needs' the data or library items that would help")
        return self


def apply_edit(graph: SystemGraph, edit: Edit) -> SystemGraph:
    """Return the edited system, without nodes that no longer lead to the output."""
    nodes = {k: v.model_copy(deep=True) for k, v in graph.nodes.items()}
    feeds = {dst: src for src, dst in graph.edges}
    if edit.op in ("set_param", "swap_item", "remove_node") and edit.node not in nodes:
        raise GraphError([f"no node '{edit.node}' (has {sorted(nodes)})"])
    if edit.op == "set_param":
        nodes[edit.node].params |= edit.params
    elif edit.op == "swap_item":
        nodes[edit.node] = Node(item=edit.item, params=edit.params)
    elif edit.op == "add_node":
        if edit.node in nodes:
            raise GraphError([f"node '{edit.node}' already exists; pick another name"])
        nodes[edit.node] = Node(item=edit.item, params=edit.params)
        feeds |= {f"{edit.node}.{port}": src for port, src in edit.inputs.items()}
    elif edit.op == "remove_node":
        del nodes[edit.node]
        feeds = {d: s for d, s in feeds.items() if d.split(".")[0] != edit.node}
    unknown = sorted(d for d in edit.connect if d.split(".")[0] not in nodes)
    if unknown:
        raise GraphError([f"connect: {unknown} are not inputs in this system"])
    feeds |= edit.connect
    keep, todo = set(), [graph.output.split(".")[0], *([graph.events.split(".")[0]] if graph.events else [])]
    while todo:
        n = todo.pop()
        if n in keep:
            continue
        keep.add(n)
        todo += [s.split(".")[0] for d, s in feeds.items() if d.split(".")[0] == n]
    d = graph.model_dump()
    d |= {"nodes": {k: v for k, v in nodes.items() if k in keep}, "derived_from": None,
          "edges": [(s, t) for t, s in feeds.items() if t.split(".")[0] in keep]}
    if missing := sorted(keep - set(nodes)):
        raise GraphError([f"something still reads from {missing}, which the edited system does not have; re-feed it with 'connect'"])
    return SystemGraph.model_validate({**d, "nodes": {k: v.model_dump() for k, v in d["nodes"].items()}})


# ---------------------------------------------------------------- what the model reads

def _ports(ports: dict) -> str:
    return ", ".join(f"{n}({' '.join(p.columns) if p.columns else p.type.name})" for n, p in ports.items()) or "none"


def _param(name: str, p: dict) -> str:
    lo, hi = p.get("minimum", p.get("exclusiveMinimum")), p.get("maximum", p.get("exclusiveMaximum"))
    return f"{name}={p.get('default')}" + (f" [{lo}..{hi}]" if lo is not None or hi is not None else "")


def catalog_text(library: Library, graph: SystemGraph) -> str:
    """Items that can appear in this kind of system, compactly."""
    lines = []
    for s in library.catalog():
        c = library.get(s["key"])
        types = {p.type.name for p in [*c.inputs.values(), *c.outputs.values()]}
        if (graph.schedule == BEFORE_EVENT) != types.issubset({"Table", "Picks"}):
            continue
        params = ", ".join(_param(n, p) for n, p in c.describe()["params"].get("properties", {}).items())
        lines.append(f"- {c.key()} [{c.kind}] {c.manifest.summary}\n  in: {_ports(c.inputs)}\n  out: {_ports(c.outputs)}"
                     + (f"\n  params: {params}" if params else ""))
    return "\n".join(lines)


def unused_sources(library: Library, graph: SystemGraph) -> dict[str, str]:
    """New information can only come from data the system does not read yet. Item key -> summary."""
    used = {n.item.split("@")[0] for n in graph.nodes.values()}
    return {s["key"]: s["summary"] for s in library.catalog() if s["kind"] == "source" and s["key"].split("@")[0] not in used
            and (graph.schedule != BEFORE_EVENT or set(s["outputs"].values()) <= {"Table"})}


def unused_text(sources: dict[str, str]) -> str:
    return "\n".join(f"- {k}: {v}" for k, v in sources.items()) or "None. Every source in the library is already in the system, so an edit can only reuse data it has."


def graph_text(g: SystemGraph) -> str:
    nodes = [f"- {n}: {v.item}{' ' + json.dumps({k: round(x, 4) if isinstance(x, float) else x for k, x in v.params.items()}) if v.params else ''}"
             for n, v in g.nodes.items()]
    return "\n".join([*nodes, "Connections (input <- what feeds it):", *(f"- {d} <- {s}" for s, d in g.edges), f"Output: {g.output}"])


def diagnose(study: Study) -> str:
    """Plain numbers about the baseline on open data. Totals only, never a single contract."""
    _, s = study._run(study.system(study.state()["baseline"]), study.config.open, study._outcomes())
    d = study._accuracy(s)
    if d.empty:
        return "The baseline priced no contracts."
    m, clip = s.metrics, lambda p: np.clip(p.astype(float), 1e-3, 1 - 1e-3)
    loss = lambda p: -(d.won * np.log(clip(p)) + (1 - d.won) * np.log(1 - clip(p)))
    d = d.assign(gain=1000 * (loss(d.mkt) - loss(d.p)), gap=(d.p - d.mkt).abs(),
                 bucket=pd.cut(d.mkt.astype(float), [0, .1, .2, .35, .5, .65, .8, 1]))
    t = d.groupby("bucket", observed=True).agg(n=("won", "size"), market=("mkt", "mean"), system=("p", "mean"), actual=("won", "mean"), gain=("gain", "mean"))
    rows = [f"- market {b.left:.2f}-{b.right:.2f}: n={int(r.n)}, market says {r.market:.3f}, system says {r.system:.3f}, came true {r.actual:.3f}, gain {r.gain:+.2f}"
            for b, r in t.iterrows()]
    return "\n".join([
        f"{len(d)} contracts, {d.event_id.nunique()} events. Log loss: system {m['log_loss']:.5f}, market {m['market_log_loss']:.5f} (lower is better).",
        f"The system differs from the market's price by {d.gap.mean():.4f} on average. It recommended {m['recommended']} contract sides.",
        "By market price (gain = accuracy over the market x1000, positive is good):", *rows])


SYSTEM = """You improve a prediction system by proposing ONE edit at a time. A separate program tests your edit and decides; you cannot argue with it.

What counts: the system must beat the MARKET'S OWN PRICE, not just the current baseline. An edit helps only if it adds information the price lacks. Every attempt raises the pass mark for all later ones, so a weak idea costs something. Read what was already tried and do not repeat it in another form. Tuning a number in a component that already failed to add information is a weak idea.

If no item in the library plausibly adds information, use "stop" and list in "needs" the specific new data or components worth getting, most useful first. Stopping is a good answer.

Reply with one JSON object:
{"action": "propose" or "stop",
 "diagnosis": "what the numbers and past results say, citing them",
 "hypothesis": "what you expect to happen and why (propose only)",
 "edit": one of (propose only)
   {"op": "set_param", "node": "x", "params": {"name": value}}
   {"op": "swap_item", "node": "x", "item": "id@version", "params": {}}
   {"op": "add_node", "node": "new_name", "item": "id@version", "params": {}, "inputs": {"its_input": "node.output"}, "connect": {"existing_node.input": "new_name.output"}}
   {"op": "remove_node", "node": "x", "connect": {"node.input": "node.output"}}
   {"op": "rewire", "connect": {"node.input": "node.output"}},
 "needs": ["..."] (stop only)}
"inputs" must feed every input of the new node. "connect" puts it into use: each entry re-feeds an existing input. To feed it from a source that is not in the system yet, write "source:id@version.output" as the input's value and the source is added for you. Nodes that no longer lead to the output are removed for you.

Example: "a.out" feeds "c.x", and you want block "mix" (inputs: x, extra) in between, using an unused source:
{"op": "add_node", "node": "mix", "item": "mix@1.0.0", "params": {}, "inputs": {"x": "a.out", "extra": "source:some_source@1.0.0.rows"}, "connect": {"c.x": "mix.out"}}"""


def _add_sources(graph: SystemGraph, edit: Edit, library: Library) -> tuple[SystemGraph, Edit]:
    """Add library sources the edit reads from: "source:id@version.port", or just "id.port".
    A source changes nothing until a node reads it."""
    nodes = dict(graph.nodes)

    def resolve(ref: str) -> str:
        key, _, out = ref.removeprefix("source:").rpartition(".")
        if key in nodes or key == edit.node:
            return ref
        try:
            cls = library.get(key)
        except LibraryError as e:
            raise GraphError([f"'{ref}': {e.args[0]}, and the system has no node '{key}'"]) from None
        if cls.kind != "source":
            raise GraphError([f"'{ref}': only sources can be added this way; {cls.key()} is a {cls.kind}"])
        name = next((n for n, v in nodes.items() if v.item == cls.key() and not v.params), None)
        if name is None:
            name = cls.id if cls.id not in nodes else f"{cls.id}_2"
            nodes[name] = Node(item=cls.key())
        return f"{name}.{out}"

    fixed = {f: {k: resolve(v) for k, v in getattr(edit, f).items()} for f in ("inputs", "connect")}
    return graph.model_copy(update={"nodes": nodes}), edit.model_copy(update=fixed)


def design(graph: SystemGraph) -> str:
    """The system's structure, ignoring settings and node names."""
    feeds: dict[str, dict[str, str]] = {}
    for src, dst in graph.edges:
        n, p = dst.split(".")
        feeds.setdefault(n, {})[p] = src

    def show(ref: str) -> str:
        n, out = ref.split(".")
        return f"{graph.nodes[n].item}.{out}({','.join(f'{p}={show(s)}' for p, s in sorted(feeds.get(n, {}).items()))})"
    return show(graph.output)


class Improver:
    def __init__(self, study: Study, ask: Ask = ask_private, practice: bool = False):
        if getattr(ask, "practice_only", False) and not practice:
            raise StudyError("this model may train on prompts, so it can only be used on practice markets")
        self.study, self.ask = study, ask
        self._diagnosis: dict[str, str] = {}
        self.log = study.dir / "agent" / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}.jsonl"

    def prompt(self, idea: str = "") -> list[dict]:
        base = self.study.state()["baseline"]
        if base not in self._diagnosis:
            self._diagnosis[base] = diagnose(self.study)
        g = self.study.system(base)
        return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "\n\n".join([
            self.study.brief(), "# Baseline system\n" + graph_text(g), "# How the baseline does on open data\n" + self._diagnosis[base],
            "# Sources the baseline does not use\nWeigh each one: could the market's price lack it?\n" + unused_text(unused_sources(self.study.library, g)),
            "# Library\n" + catalog_text(self.study.library, g),
            *([f"# The owner's idea\n{idea.strip()}\n\nPropose the one edit that tests this idea, even if you doubt it; say so in the diagnosis. "
               "If the library cannot express it, stop and list in 'needs' what is missing. Do not swap in a different idea."] if idea.strip() else [])])}]

    def _record(self, **data) -> None:
        self.log.parent.mkdir(exist_ok=True)
        with open(self.log, "a") as fh:
            fh.write(json.dumps(data, default=str) + "\n")

    def _untried_sources(self) -> dict[str, str]:
        e = self.study.ledger.entries()
        tried = {n.item for x in e if x["kind"] == "registered" for n in self.study.system(x["system_id"]).nodes.values()}
        base = self.study.system(self.study.state()["baseline"])
        return {k: v for k, v in unused_sources(self.study.library, base).items() if k not in tried}

    def _build(self, reply: Reply) -> SystemGraph:
        base, edit = self.study.system(self.study.state()["baseline"]), reply.edit
        g = apply_edit(*_add_sources(base, edit, self.study.library))
        compile_graph(g, self.study.library)
        if not graph_diff(base, g):
            raise GraphError(["this edit changes nothing"])
        self.study.check_new(g)
        failed = [x["system_id"] for x in self.study.ledger.entries() if x["kind"] == "result" and x["decision"] in ("rejected", "failed_retest")]
        if sum(design(self.study.system(i)) == design(g) for i in failed) >= MAX_TRIES_PER_DESIGN:
            raise GraphError([f"this design already failed {MAX_TRIES_PER_DESIGN} times with other settings; propose a different idea or stop"])
        return g

    def propose(self, idea: str = "") -> tuple[Reply, Optional[SystemGraph], str]:
        """One valid proposal, or a stop. Mistakes go back to the model and cost no attempt. ``idea`` is what the owner wants tried."""
        messages = self.prompt(idea)
        self._record(messages=messages)
        problem, asked = "", bool(idea.strip())
        for _ in range(MAX_REPAIRS + 1):
            text, model = self.ask(messages if not problem else [
                *messages, {"role": "assistant", "content": text},
                {"role": "user", "content": f"That was not accepted, and nothing was tested:\n{problem}\nSend a corrected JSON object, or stop."}])
            try:
                reply = Reply.model_validate_json(text)
                graph = self._build(reply) if reply.action == "propose" else None
                if graph is None and not asked and (untried := self._untried_sources()):
                    asked = True
                    raise GraphError([f"before stopping: {k} ({v}) has never been tried. If any component in the library can use it and the "
                                      "market's price could lack it, propose that; otherwise stop again" for k, v in untried.items()])
            except ValidationError as e:
                problem = "\n".join(f"- {'.'.join(map(str, x['loc'])) or 'reply'}: {x['msg']}" for x in e.errors()[:8]) + (
                    '\nThe whole reply must look like {"action": "propose", "diagnosis": "...", "hypothesis": "...", "edit": {"op": "...", ...}} '
                    'or {"action": "stop", "diagnosis": "...", "needs": ["..."]}')
            except (GraphError, StudyError) as e:
                problem = str(e)
            else:
                self._record(model=model, reply=text)
                return reply, graph, model
            self._record(model=model, reply=text, problem=problem)
        raise StudyError(f"the model could not produce a valid edit in {MAX_REPAIRS + 1} tries. Last problem: {problem}")

    def step(self, dry_run: bool = False) -> dict:
        reply, graph, model = self.propose()
        out = {"action": reply.action, "model": model, "diagnosis": reply.diagnosis}
        if graph is None:
            if not dry_run:
                self.study.record_stop(reply.diagnosis, reply.needs, f"improver ({model})")
            return {**out, "needs": reply.needs}
        base = self.study.system(self.study.state()["baseline"])
        out |= {"hypothesis": reply.hypothesis, "edit": graph_diff(base, graph), "system_id": graph.system_id}
        if not dry_run:
            graph = graph.model_copy(update={"description": reply.hypothesis})
            r = self.study.test(graph, reply.hypothesis, proposer=f"improver ({model})")
            out |= {"decision": r["decision"], "reason": r["reason"]}
        self._record(outcome=out)
        return out

    def run(self, steps: int = 1, dry_run: bool = False) -> list[dict]:
        """Up to ``steps`` attempts. Ends early on a stop or a confirmed system, which is the owner's call."""
        done = []
        for _ in range(1 if dry_run else steps):
            done.append(self.step(dry_run))
            if done[-1]["action"] == "stop" or done[-1].get("decision") == "confirmed":
                break
        return done


if __name__ == "__main__":
    from dotenv import load_dotenv

    from aegis_sdk.store import REPO_ROOT

    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("study")
    a.add_argument("--steps", type=int, default=1)
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--fast", action="store_true", help="use the paid model, within OPENROUTER_BUDGET_USD")
    args = a.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_dotenv(REPO_ROOT / ".env")
    try:
        agent = Improver(Study(args.study, mlflow_uri=f"sqlite:///{REPO_ROOT / 'mlflow.db'}"), ask_fast if args.fast else ask_background)
        for r in agent.run(args.steps, args.dry_run):
            print(json.dumps(r, indent=2, ensure_ascii=False))
    except (StudyError, NoModelAvailable) as e:
        raise SystemExit(f"error: {e}")
