# AEGIS AI — STRATEGY LAB (CANONICAL ARCHITECTURE)

> **Canonical source of truth.** Effective 2026-12-01, revised 2026-12-02.
>
> Supersedes the legacy v7–v10 retail / Sentinel specifications archived in [`docs/archive/legacy_v7_v10/`](./archive/legacy_v7_v10/README_ARCHIVED.md).
> The item and graph contract lives in [`SDK_CONTRACT.md`](./SDK_CONTRACT.md).
>
> **What the 2026-12-02 revision changed:** the 2026-12-01 version described one fixed pipeline (builder → simulation → autopsy → FinDebate → gate → improve) that every strategy passed through, with systems "upgraded" from v1 to v2. That is gone. Aegis is now a **content library of black-box items**, systems that **agents assemble freely as graphs**, and a **fixed audit platform** around every system that drives agent self-improvement.

---

## 1. Thesis

The open-source world already has the models, regressions, indicators, data connectors and ML tooling needed to build trading strategies. What it lacks is something that can **assemble those pieces into working systems, measure them honestly, see exactly where they fail, and fix them**.

Aegis does that:

1. **Library + SDK.** Every piece of software, model or data source is wrapped as a typed black box with a thorough agent-facing explanation. Agents see everything going in and coming out and never need the internals. New items are added by a coding agent wrapping them in the SDK format.
2. **Systems are graphs that agents assemble.** No fixed pipeline, no mandatory stages. Every system is its own thing, generated and refactored by agents.
3. **A fixed audit platform runs around every system.** PIT backtest, holdout, walk-forward, scenario battery, metrics, MLflow, and a Glass Box trace of every value crossing every connection. It is never part of what gets assembled.
4. **Agents use the audit to improve systems.** They read traces, find the node or connection that causes a problem, make one change, re-run, and keep it only if it helps.

**The goal is recursive self-improvement.** The platform exists to give agents enough data and auditing of a system to keep improving it toward its best version. Every platform feature is judged by whether it helps an agent diagnose or improve a system. "This system has no edge" is a valid result.

**Systems produce recommendations.** Aegis does not place trades or bets. Fills and settlements are simulated only to score what a system recommended.

The experience is meant to feel like **Databricks for strategy research**: every run has its own page with the full audit, you talk to an agent the whole time instead of filling in forms, and manual configuration is always available.

---

## 2. The four layers

```mermaid
flowchart TB
    subgraph L1["1. Library + SDK"]
        SRC["Sources<br/>(prices, macro, filings, news)"]
        BLK["Blocks<br/>(transforms, filters, ranking, sizing)"]
        MDL["Models<br/>(ML / regressions with fit)"]
        WRAP["Coding agent wraps new items<br/>→ registration gates"]
        WRAP --> SRC & BLK & MDL
    end

    subgraph L2["2. Systems (agent-assembled graphs)"]
        G["System graph JSON<br/>nodes + typed edges → Recommendations"]
    end

    subgraph L3["3. Audit platform (fixed, always on)"]
        EX["Graph executor<br/>(PIT slicing, edge + node tracing)"]
        EXE["Execution engine<br/>(orders, fills, slippage, NAV)"]
        EV["Evaluation<br/>(holdout, walk-forward, scenarios, metrics, gate)"]
        LED["MLflow ledger + connection traces"]
        EX --> EXE --> EV --> LED
    end

    subgraph L4["4. Agents"]
        CONV["Conversational agent<br/>(user talks to it throughout)"]
        ASM["Assembler"]
        DIAG["Diagnostician"]
        IMP["Improver"]
    end

    L1 -- "search / describe" --> ASM
    ASM -- "write / edit" --> G
    G --> EX
    LED -- "traces, metrics (holdout masked)" --> DIAG
    DIAG --> IMP
    IMP -- "one graph edit" --> G
    CONV <--> ASM & DIAG & IMP
    MAN["Manual config UI"] --> G
```

### 2.1 Layer 1: Library + SDK

Three kinds of item (details in [`SDK_CONTRACT.md`](./SDK_CONTRACT.md)):

- **Sources** load external data and stamp every row with `available_at`. They are the only items that touch the outside world.
- **Blocks** are stateless transforms from typed input ports to typed output ports.
- **Models** are Blocks with learned state. The platform calls `fit` per walk-forward fold, on purged training windows only.

Items connect through a small shared type system: `PriceFrame`, `ScoreFrame`, `MaskFrame`, `MarketSeries`, `RegimeSeries`, `EventStream`, `Weights`. Two items connect whenever their port types match, so agents assemble by type, not by reading code.

Each item has a manifest: summary, full explanation, failure modes, parameter bounds, cost class (`deterministic` / `ml` / `llm`) and runnable examples. **The manifest is all the agent ever needs to know about an item.**

New items enter through registration gates: static checks, examples, generated contract tests, determinism, leakage checks, canary run and trust classification. The gate output is structured feedback to the coding agent doing the wrapping.

### 2.2 Layer 2: Systems

A system is a JSON graph of pinned item versions, params, typed edges, a universe and a decision schedule. Its one required output is a set of **recommendations**: target `Weights` for portfolios, or `Picks` for contracts that settle on an outcome (SDK contract §9.3).

- **There is no fixed shape.** A system can be three nodes (momentum → top-k → equal weight) or thirty (news sentiment, regime model, factor regression, volatility sizing). FinBERT, an HMM regime model or any other item is used only if an agent decides it belongs.
- **There is no "upgrading a system".** A system's id is the hash of its graph. When an agent changes a graph, the result is a different system with a `derived_from` link to its parent, the edit made, and the hypothesis behind it. Lineage is recorded; version numbers are not.
- Graph validation is instant and deterministic: type mismatches, missing inputs, cycles, out-of-range params and over-budget LLM use are all rejected before anything runs.

### 2.3 Layer 3: Audit platform (fixed)

Every system gets exactly the same treatment, no matter who built it or what it contains. None of this is assembled, and agents cannot change it.

| Component | What it does | Today's code |
| :--- | :--- | :--- |
| Graph executor | Evaluates the graph on each decision date with data sliced to `available_at ≤ t`; records every edge and node | New |
| Scoring engine | Chosen by output type. **Portfolio** (`Weights`): simulated orders filled at next open, slippage, cash, positions, NAV, cancelled orders. **Settlement** (`Picks`): simulated entry at the quoted bid/ask plus fees, settled on the real outcome, compared with the market's own price | Execution half of `engines/simulation/loop.py` |
| Holdout | Sealed contiguous final 20%, hashed and logged before any optimization | `scripts/run_e2e_evidence.py`, `MLflowLogger` |
| Walk-forward | Anchored folds, WFE, Model refits per fold | `engines/simulation/walk_forward.py` |
| Scenario battery | 50-run block bootstrap against the drawdown mandate | `engines/system/scenario/generator.py` |
| Metrics | Partitioned IS / OOS / combined Sharpe, drawdown, p-value, profit factor, etc. | `engines/simulation/metrics.py` |
| Gate | Deterministic pass/fail from metrics + `session_quality`; no LLM override | `engines/simulation/backtest_checks.py` (to be moved) |
| Ledger | Parent/child MLflow runs, graph JSON, traces, trades, NAV | `engines/simulation/mlflow_logger.py` + new trace artifacts |

**The connection trace** is the heart of this layer. Items never call each other, so the executor sees every value crossing every connection and records it: a fingerprint, summary statistics and, at reference scale, the full row for every edge on every decision date. Agents and humans can then ask *which node, on which date, produced the value that caused this loss*, and use replay with ablation or overrides to test the answer without re-running the whole system.

### 2.4 Layer 4: Agents

| Agent | Job | Reads | Writes |
| :--- | :--- | :--- | :--- |
| Conversational agent | The user's single point of contact. Turns intent into tasks, explains results, asks only what it must | Everything the user can see | Tasks for the other agents |
| Assembler | Builds a first system from a hypothesis | Library search / describe | A graph |
| Diagnostician | Finds the node or edge responsible for a failure | Metrics, traces, trace diffs, replays (IS only) | A structured diagnosis citing run, edge and dates |
| Improver | Proposes one graph edit that tests the diagnosis | Diagnosis, library, lineage | One edit: param change, node swap / add / remove, or rewire |
| Library wrapper (coding agent) | Wraps new open-source software into items | Source code, docs, gate feedback | Library items |

**The bull and bear review** (Bull / Bear / Moderator, `engines/debate/`) is an on-demand review that an agent or the user can request on any run. It reads the run's metrics and traces and produces a cited verdict for the run page. It is not a stage every system passes through, and it never decides the gate.

Agents are optional: anything they do can be done by a human in the manual config UI or by an external agent over MCP. Model and provider choices are in [`MODELS_AND_AGENTS_2026.md`](./MODELS_AND_AGENTS_2026.md).

---

## 3. Recursive self-improvement

```mermaid
flowchart LR
    R["Run system S"] --> D["Diagnose from IS traces<br/>+ metrics + scenarios"]
    D --> H["One hypothesis,<br/>one graph edit → S'"]
    H --> V["Validate graph"]
    V --> R2["Run S' as child run"]
    R2 --> C{"IS / WF / scenario<br/>better, constraints met?"}
    C -- yes --> K["S' becomes the baseline"]
    C -- no --> X["Keep S, log why the hypothesis failed"]
    K --> D
    X --> D
```

For settlement systems these rules are enforced by `aegis_platform/study.py`. Agents read `Study.brief()`, propose a graph and a hypothesis, and call `Study.test()`; the code decides. A system is `confirmed` only if it beats the market's own price on open data and again on reserve data. The pass mark on attempt *k* is `1 - 0.20 / k`, and reserve data has its own count.

Rules:
1. **The holdout is sealed during iteration.** The diagnostician and improver see in-sample metrics, walk-forward variance, scenario failures and IS-dated traces only. The trace API refuses holdout dates. Holdout is evaluated once, when a candidate enters `full_audit`.
2. **One edit per child run.** Every child run tests one hypothesis grounded in a specific diagnosis (e.g. *"edge `wts.weights` sums to 1.02 whenever three names are held, and 133 buys were resized for cash. Set `per_position` to 0.33"*). No multi-knob shotgun edits.
3. **Ratchet.** An edit is kept only if it improves the in-sample / walk-forward composite without breaking trade-count floors or constraints.
4. **Stop conditions.** Max iterations, diminishing returns, gate passed, budget exhausted, or `session_quality != "nominal"`.
5. **No re-testing.** Graph hashes plus `StrategyArchetypePool` similarity checks prevent re-running the same or near-identical systems.
6. **Cheap by design.** Diagnosis is mostly deterministic Python over traces. The LLM reads structured summaries, not raw data, and replays reuse cached upstream values and cached LLM outputs.

---

## 4. Interface

### 4.1 Run pages (the Databricks part)
Every run has a page backed only by MLflow and trace artifacts:
- the system graph, drawn, with each edge clickable to its trace over time
- NAV vs benchmark, drawdown, IS / holdout split marked
- metrics, gate result and exact gap on every failing gate
- trades and cancelled orders with reasons
- walk-forward folds and scenario battery
- lineage: parent system, the edit made, the hypothesis, and whether it was kept
- agent transcript for the run

Runs are grouped into experiments, and any two runs can be compared side by side, including `trace.diff` to show the first edge where they diverge.

### 4.2 Conversation first, manual always available
- There are no intake forms. The user describes what they want to test and the conversational agent handles assembly, runs, and explanation, asking only what it cannot infer.
- Every agent action produces an artifact the user can open and edit by hand: the graph JSON, params, platform run settings.
- MCP exposes the same calls (§12 of the SDK contract), so Claude, Cursor or any other agent can drive Aegis directly.

---

## 5. Zero-budget AI

Hard constraint: only free-tier providers and local models that fit a 16 GB computer.

How the design keeps that workable:
- **Deterministic Python does the heavy lifting.** Execution, metrics, scenarios, trace summaries and most of the diagnosis are code, not LLM calls.
- **Few LLM calls per loop.** Roughly 20–30 per improvement iteration, all structured outputs over compact summaries.
- **Tokens per minute is the real limit,** so a TPM-aware scheduler spreads calls across providers.
- **Local models for light work.** Ollama `qwen3:8b` handles classification, summarization and validation retries.
- **Caching everywhere.** LLM outputs are cached by prompt fingerprint; Sources by request; replays reuse upstream values.
- **Graceful degradation.** If no provider is available, the improver falls back to rule-based edits from the diagnosis (e.g. parameter sweeps within manifest bounds), and the run is tagged non-nominal.
- **Bring your own agent.** Through MCP, a user's own Claude or other agent can do the assembly and diagnosis with Aegis supplying only tools.

Provider details and limits: [`MODELS_AND_AGENTS_2026.md`](./MODELS_AND_AGENTS_2026.md). Free-tier numbers there must be re-verified before `config/llm_providers.yaml` is updated.

---

## 6. Reference result

The sector rotation system (`config/saved_strategies/sector_rotation.json`) is the reference every new layer must reproduce. Numbers below are after the order-execution fix (commit `f13bc123`). **Earlier baselines, including the "117 trades / OOS Sharpe 0.461" run and the bull/bear P&L split quoted in the 2026-12-01 version of this doc, came from a simulation that filled orders days late and only ever rebalanced on Fridays. Treat them as invalid.**

| | Weekly (Fri) | **Twice-weekly (Mon/Thu) — reference** |
| :--- | ---: | ---: |
| MLflow run | `d749324bf8fa40368cc6223b211d969e` | **`7247d8b39c15487b8a7333af1b6eeda4`** |
| Final NAV (from $100k) | $138,584 | $108,723 |
| Trades (held-out) | 136 (24) | 196 (34) |
| IS / held-out Sharpe | 0.348 / 0.942 | 0.141 / 0.493 |
| IS / held-out max drawdown | −30.5% / −13.9% | −32.3% / −11.9% |
| p-value | 0.336 | 0.259 |
| WFE | 1.64 | 2.10 |
| Scenario pass rate | 0.46 | 0.28 |

Known issues surfaced by these runs, which are good first targets for the diagnostician:
- **Over-allocation.** 3 × 34% = 102%, so 94 / 133 buys are resized and 19 / 29 cancelled for lack of cash.
- **WFE and held-out degradation are unstable** when IS Sharpe is near zero (`metrics.py` sets degradation to 1.0 when IS Sharpe ≤ 0).
- **The p-value worsened as Sharpe improved.** `compute_bootstrap_pvalue` needs review before agents rely on it.

---

## 7. Build order

| Phase | Deliverable | Done when |
| :--- | :--- | :--- |
| **0. Clean reference** ✅ | Order execution fix, `rebalance_schedule` honored, reference runs logged | Commit `f13bc123` |
| **1. SDK core** ✅ | `aegis_sdk` 0.1.0: port types, `Block` / `Model` / `Source`, manifest, `BlockParams`, registration gates, in-memory library | Done 2026-12-20: good items pass every gate; 20 bad fixtures each fail their specific rule (`tests/unit/sdk/`). Canary gate waits for the Phase 2 executor |
| **2. Executor + scoring engines** ✅ | Graph validation and executor with edge / node tracing, not tied to stocks or a daily calendar; execution half of `SimulationLoop` extracted into the portfolio engine. The settlement engine follows once the reference run reproduces | Sector rotation as a graph reproduces run `7247d8b…` exactly (SDK contract §14) |
| **3a. Studies (settlement systems)** ✅ | `aegis_platform/study.py`: rules fixed up front, hypothesis recorded before the run, pass mark that rises with attempts, automatic retest on reserve data, one-time sealed exam behind the owner's passphrase (`vault.py`), tamper-evident ledger, MLflow, weekly Model refits | Done 2026-12-22: with no record of earlier work, it rejected a false lead that had passed on open data (`tests/unit/platform/test_study.py` covers the same on a synthetic market) |
| **3b. Audit for portfolio systems** | The same study rules for `Weights` systems; scenarios; purged return labels for Models; holdout masking in a trace API; replay and trace diff | Reference run page data available via API; metric issues in §6 resolved |
| **4. Library seed** | Port existing logic into items: prices / macro / filings / news Sources; momentum, ranking, sizing, regime filter, FinBERT Blocks; at least one Model | 15–20 registered items; at least one item wrapped end to end by a coding agent |
| **5a. Improver** ✅ | `aegis_agents/improver.py`: reads the study brief and totals on open data, proposes one edit or stops and says what data it needs; `Study.test` decides. Practice market with a known answer in `aegis_agents/evals/` | Done 2026-12-22: found the hidden signal in 3 of 3 live trials and claimed no edge in 3 of 3 without one |
| **5b. Other agents** | Diagnostician over traces, assembler, library wrapper, conversational agent; MCP server | Agents find and fix the over-allocation on the reference system without being told |
| **6. Run pages + conversation UI** | Run, experiment and compare pages; graph view with clickable edges; chat as the main interface; manual config editor | Every number on screen traces to MLflow or a trace artifact |

File-by-file keep / refactor / rebuild / retire status: [`CODEBASE_TRANSITION_MAP.md`](./CODEBASE_TRANSITION_MAP.md).

---

## 8. Invariants

1. **Point-in-time only.** Items get data only through the executor, sliced by `available_at`. Sources must pass the restatement check.
2. **Sealed holdout.** Never visible to agents, Models or trace queries during iteration.
3. **Audit is fixed.** Execution, evaluation, metrics, gates and tracing are platform code, identical for every system, and never part of a graph.
4. **Deterministic gate authority.** LLMs propose and explain; only deterministic code over MLflow metrics decides pass / fail.
5. **Every connection is traced.** Items cannot call each other or skip the executor.
6. **Reproducible.** Pinned item versions, seeded RNG, cached Sources and LLM outputs: any run can be replayed exactly.
7. **Degraded sessions are marked.** Any fallback off a primary provider for an agent role or `llm` item sets `session_quality != "nominal"` and blocks promotion.
8. **No mock data.** Every UI number traces to MLflow artifacts or live connector calls.

---

## 9. Terminology

| Retired (v7–v10 and 2026-12-01) | Use instead |
| :--- | :--- |
| Sentinel, Strategy Artifact | **System**: an agent-assembled graph |
| Signal Card | *Retired.* Execution goes to downstream adapters or MCP clients |
| Aria intake, 10-stage intake, StrategyBrief form | **Conversation** with the agent, or manual graph editing |
| VCL component | **Library item** (Source / Block / Model) |
| Pipeline stage, role (`gate_condition`, `auditor`, …) | Item's **port types**; position is decided by the graph |
| `v1 → v2` system upgrade | A new system with a **`derived_from`** lineage link |
| Glass Box (retail view) | **Connection trace**: what passed between the steps of a run |
| Proving Ground / Live Small / Live Full | **Evaluation tiers**: `quick_iter`, `full_audit`, `paper_verify` |
