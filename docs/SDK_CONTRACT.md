# Aegis Library SDK — Contract (Draft v0.1, 2026-12-02; updated 2026-12-20 to match `aegis_sdk` 0.1.0)

> Companion to [`PIVOT_BLUEPRINT.md`](./PIVOT_BLUEPRINT.md). This document defines what a library item is, how items connect, how a system graph is executed, and what the platform records at every connection. It is the contract a coding agent follows when it wraps new software into the library.

---

## 0. Goals and non-goals

**Goals**
1. Any library item can be connected to any other item whose port types match. Agents assemble by type, not by reading code.
2. An agent understands an item entirely from its manifest: what goes in, what comes out, what the knobs are, how it fails. Internals stay a black box.
3. Every value crossing every edge is recorded by the platform without the item's cooperation.
4. Point-in-time correctness holds by construction: an item cannot see data that was not available at the decision time.
5. Wrapping existing open-source software (a library, an ML model, a regression, an LLM prompt) is mechanical enough for a coding agent to do, with automatic checks that tell it what is wrong.

**Non-goals (for v0.1)**
- Intraday data, short positions, leverage, derivatives.
- Point-in-time universe membership (survivorship). Universes are fixed per system for now.
- Distributed execution. Everything runs in one Python process on a 16 GB computer, except sandboxed items (§7).

---

## 1. Three kinds of library item

| Kind | What it is | Contract | Examples |
| :--- | :--- | :--- | :--- |
| **Source** | Loads external data with availability timestamps | `load(request) → timestamped data` | yfinance prices, FRED macro, SEC filings, news headlines |
| **Block** | Stateless transform from input ports to output ports | `compute(inputs, params, ctx) → outputs` | trailing return, z-score, top-k, equal weight, regime filter, FinBERT scoring |
| **Model** | Block with learned state | `fit(...) → state`, then `compute(..., state)` | gradient boosting ranker, HMM regime model, linear factor regression |

Sources are the only items that touch the outside world. Blocks and Models only ever see what the executor hands them.

There is no role enum. Where an item sits in a system is decided by its port types and by the agent that wires it, not by a fixed pipeline position. (This replaces `ComponentRole` in `engines/components/component.py`.)

---

## 2. Port types (the shared vocabulary)

The type system is deliberately small. Every type is keyed by decision date and, where relevant, by ticker.

| Type | Shape seen by a consumer | Shape a producer emits per decision date | Meaning |
| :--- | :--- | :--- | :--- |
| `PriceFrame` | DataFrame: dates × (field, ticker), fields ⊆ open/high/low/close/adj_close/volume | n/a (Sources only) | OHLCV history |
| `ScoreFrame` | DataFrame: dates × tickers, float | Series: ticker → float | Any per-ticker number (return, z-score, probability, sentiment) |
| `MaskFrame` | DataFrame: dates × tickers, bool | Series: ticker → bool | Per-ticker eligibility / pass-fail |
| `MarketSeries` | Series: dates → float | float | Market-level number (VIX, SPY distance from 200d SMA, yield spread) |
| `RegimeSeries` | Series: dates → category | category (string from a declared set) | Market state label |
| `EventStream` | List of events with `available_at`, `ticker`, `payload` | n/a (Sources only) | Filings, news, insider trades, earnings revisions |
| `Weights` | DataFrame: dates × tickers, float | Series: ticker → weight ≥ 0, finite | Target portfolio. One of the two recommendation types a system can output (§9.3); Blocks may also take it as input (e.g. volatility scaling). The gross limit `max_gross` is checked by the platform at run time, not at registration, so over-allocation shows up in the audit instead of being hidden |

### 2.1 The key rule: produce one row, consume the whole history

On each decision date `t` a Block emits **one row**, its output as of `t`. The executor appends that row to the edge's history. A downstream Block receives **the full history of each input edge up to and including `t`**. So:

- A Block that smooths an upstream score over 20 days just reads the last 20 rows of its input.
- No Block can see row `t+1` because it does not exist yet. Lookahead in the system graph is impossible by construction.
- Every row on every edge is a natural trace record (§5).

### 2.2 Port metadata

Each declared port may carry optional metadata that travels with the edge and appears in traces and agent views:

```python
outputs = {"returns": Port(ScoreFrame, unit="fraction", description="63-day total return")}
```

`RegimeSeries` ports must declare their category set (`categories=["bull", "bear"]`) so consumers can validate.

### 2.3 Warmup

Items declare `min_history` for each input: the number of **rows** of that input they need. It is an int or an arithmetic expression over params, e.g. `"lookback + 1"` or `"max(fast, slow)"` (ints, param names, `+ - * //`, `max()`, `min()`). Rows of Source data are trading days; rows of a Block's output are evaluation dates (see §13.5). The executor starts evaluating the graph early enough that every node has its declared history at the first tradable decision date. Rows produced during warmup are traced but never traded.

---

## 3. Writing a Block

```python
from aegis_sdk import Block, BlockParams, Manifest, Port, ScoreFrame, PriceFrame
from pydantic import Field

class TrailingReturn(Block):
    id = "trailing_return"
    version = "1.0.0"

    manifest = Manifest(
        summary="Total return over the last N trading days, per ticker.",
        explanation=(
            "Computes close[t] / close[t-N] - 1 using adjusted close. "
            "The standard momentum input for cross-sectional ranking. "
            "Short lookbacks (5-20) capture reversal, 63-252 capture momentum."
        ),
        failure_modes=[
            "Ticker with fewer than N+1 bars emits NaN for that ticker.",
            "Uses adj_close if present, else close; mixing them across tickers changes results.",
        ],
        cost="deterministic",           # deterministic | ml | llm
        examples=[...],                 # small input/output pairs, executed at registration
        tags=["momentum", "price"],
    )

    inputs = {"prices": Port(PriceFrame, min_history="lookback + 1")}
    outputs = {"returns": Port(ScoreFrame, unit="fraction")}

    class Params(BlockParams):          # BlockParams sets extra="forbid"
        lookback: int = Field(63, ge=5, le=504, description="Trading days.")

    def compute(self, inputs, params, ctx):
        close = inputs["prices"].xs("adj_close", axis=1, level="field")
        return {"returns": close.iloc[-1] / close.iloc[-1 - params.lookback] - 1}
```

### 3.1 Manifest requirements

Registration fails unless the manifest has all of:

| Field | Requirement |
| :--- | :--- |
| `summary` | One sentence, ≤ 140 chars. Shown in search results. |
| `explanation` | What it does, when it helps, how it behaves. Written for an agent that will never read the code. |
| `failure_modes` | At least one. NaN behavior, degenerate inputs, known biases. |
| `cost` | `deterministic`, `ml`, or `llm`. Drives scheduling, caching and session-quality rules. |
| `examples` | At least one input/output pair, small enough to run in < 1 s. Executed at registration and must match. |
| Param descriptions and bounds | Every param has a `description` and numeric params have `ge`/`le`. The bounds are the space an agent is allowed to search. |

### 3.2 What a Block may not do

Checked statically at registration. The scan covers the item class, every user-defined ancestor class (inherited methods run too), each of their modules' top-level imports, and every module-level helper function the class refers to.

- No imports of connectors, network libraries, the filesystem, subprocesses or `pickle` (`requests`, `socket`, `yfinance`, `os`, `pathlib`, `sqlite3`, `subprocess`, `engines.data_ingestion`, …), and no `open()`. Data comes only from input ports. Items with `trust="external"` are exempt from these import rules only (they will run in a subprocess).
- No reading the clock (`datetime.now`, `date.today`, `pd.Timestamp.now`, `time.time`, …). Applies to every item, Sources included.
- No global random state: no `random` module, no `np.random.*` except an explicitly seeded `np.random.default_rng(seed)`. Use `ctx.rng` (seeded per run, node and date).
- No `eval`, `exec`, `compile`, `__import__`.
- No calling other Blocks. Composition happens in the graph, never inside an item.
- Must be deterministic: the same inputs, params, state and seed give the same outputs.
- Must not modify its inputs. Edge histories are shared by every consumer of that edge.

### 3.3 The context object

`ctx` is the item's only window onto the platform:

| Member | Purpose |
| :--- | :--- |
| `ctx.as_of` | The decision date. Read-only. |
| `ctx.rng` | `numpy.random.Generator` seeded from (run_id, node_id, as_of). |
| `ctx.note(key, value)` | Optional internal annotation, recorded in the node trace (e.g. "3 tickers NaN"). |
| `ctx.llm` | Only for `cost="llm"` items. A routed, cached, rate-limited LLM client (§6). |

---

## 4. Models (items with learned state)

```python
class GBMRanker(Model):
    inputs = {"features": Port(ScoreFrame, multi=True)}
    outputs = {"score": Port(ScoreFrame)}
    label = Label(kind="forward_return", horizon=21)   # what it is trained to predict

    class Params(BlockParams):
        n_estimators: int = Field(200, ge=10, le=2000)
        refit_every: int = Field(63, ge=21, le=252, description="Trading days between refits.")

    def fit(self, inputs, labels, params, ctx) -> State: ...
    def compute(self, inputs, params, ctx, state) -> dict: ...
```

Rules:
- The **platform** decides when to call `fit`: at the start of every walk-forward fold, and every `refit_every` decision dates inside a run. A Model never decides for itself.
- Labels are built by the platform. Training data at `fit` time contains only rows whose label was fully known by `as_of` (purged: a 21-day forward-return label for date `d` is usable only once `d + 21 ≤ as_of`), plus an embargo gap.
- Holdout dates are never in any training window during iteration.
- `State` is serialized and fingerprinted. It is logged as an MLflow artifact so runs can be replayed without refitting.

---

## 5. Sources

```python
class YFinancePrices(Source):
    outputs = {"prices": Port(PriceFrame)}      # exactly one output, no inputs

    def load(self, request: SourceRequest, params) -> pd.DataFrame:
        """Long format: one row per (date, ticker) with an available_at timestamp."""
```

Required long-format columns by type (the executor pivots them into the history shape):

| Provides | Columns |
| :--- | :--- |
| `PriceFrame` | `date`, `ticker`, `available_at`, and at least one of `open/high/low/close/adj_close/volume` |
| `ScoreFrame` | `date`, `ticker`, `available_at`, `value` |
| `MarketSeries` | `date`, `available_at`, `value` |
| `EventStream` | `available_at`, `ticker`, plus any payload columns |

A Source's manifest examples are `SourceExample(request=SourceRequest(...))`. The gates call `load` on them, so they should be small.

- Every row a Source returns carries `available_at`. For daily bars that is the session close. For filings it is the public disclosure timestamp (`public_disclosure_ts`, as in `engines/data_ingestion/`).
- The executor slices by `available_at ≤ decision time`. Sources never slice themselves.
- Sources are cached on disk by request fingerprint, so re-runs are offline and deterministic.
- **Restatement check** (registration gate): loading with `end = t` and keeping rows with `available_at` before the end of day `t` must equal the same slice of a load with `end = t + 30 days`. A Source that fails this leaks later revisions (restated fundamentals, back-adjusted prices) into the past.
- `available_at` must never be earlier than a row's own `date`.

---

## 6. LLM-backed items

Items with `cost="llm"` (e.g. a news classifier, an analyst summary scorer) are allowed in systems, with these rules:
- They call only `ctx.llm`, which routes through `ProviderRouter`, respects per-provider TPM/RPM, and **caches by (prompt fingerprint, model)**. Replays and ablations never spend tokens twice.
- Output must be structured (a Pydantic schema), never free text on an edge.
- The model and provider actually used are recorded per call. If a fallback model served any call, the run's `session_quality` is not `nominal` (existing invariant).
- The manifest must state the expected calls per decision date. The planner refuses graphs whose estimated token use exceeds the session's free-tier budget.

---

## 7. Trust levels and sandboxing

| Trust | Who | How it runs |
| :--- | :--- | :--- |
| `core` | Items written in this repo and reviewed | In-process |
| `wrapped` | Agent-wrapped pure-Python libraries that passed all gates | In-process, import allowlist enforced |
| `external` | Anything with native code, unknown dependencies, or network needs | Subprocess per node, inputs/outputs serialized (Arrow), timeout and memory limit |

The serialization boundary for `external` items doubles as the trace boundary, so tracing is identical at every trust level.

---

## 8. Registration gates

A new item enters the library only if every gate passes. Failures come back as structured messages the coding agent can act on.

1. **Static**: id is snake_case and version is semver; required methods exist; manifest complete (§3.1); ports use known types, outputs are emittable, `RegimeSeries` ports declare categories, `min_history` expressions are valid; Params subclass `BlockParams`, keep `extra="forbid"`, and every param has a default and description, with both bounds for numeric ones; source scan (§3.2). Fatal problems here (e.g. no manifest) skip the remaining gates.
2. **Examples**: every manifest example runs on a copy of its inputs and matches its declared output; Model examples supply labels for `fit`.
3. **Generated contract tests**: the SDK builds synthetic inputs from the declared port types for four cases (normal, NaN holes including a ticker missing at the end, a single ticker, exactly `min_history` rows), and runs them with default params and with every numeric param at its lower and then upper bound. Outputs must have the declared names, types, index and dtype, the item must not raise, and it must not modify its inputs. For Sources: required columns, tickers and dates within the request, no duplicates, `available_at ≥ date`.
4. **Determinism**: two runs with fresh instances and the same seed must give identical outputs (by fingerprint). Catches hidden state, not only randomness.
5. **Leakage**: the restatement check for Sources (§5). Blocks pass by construction. The purged-label check for Models moves to the platform, which builds the labels (Phase 3).
6. **Canary**: the item runs inside a reference graph over one year of cached data, without errors or NaN explosion. *Not yet implemented: needs the graph executor (Phase 2). Reported as skipped.*
7. **Trust classification**: `core` is allowed only for modules under `library/` or `aegis_sdk/`; `external` relaxes the import rules and will run in a subprocess.

These replace the five gates in `engines/components/registry.py`. Today those mostly check that schemas compile.

### 8.1 Versioning

Items are identified as `id@version`. Graphs pin exact versions. Any behavior change is a new version, and old versions stay in the library so any past run can be replayed exactly.

---

## 9. System graphs

A system is a JSON document. Agents create and edit it, and humans can edit it in the manual configuration view.

```json
{
  "system_id": "auto: sha256 of the canonical graph",
  "description": "3-month momentum rotation across SPDR sectors, top 3, equal weight.",
  "universe": ["XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLI", "XLU", "XLB", "XLRE", "XLC"],
  "benchmark": "SPY",
  "schedule": "twice_weekly_mon_thu_close",
  "nodes": {
    "px":   {"item": "yfinance_prices@1.0.0"},
    "ret":  {"item": "trailing_return@1.0.0", "params": {"lookback": 63}},
    "top":  {"item": "top_k@1.0.0",           "params": {"k": 3}},
    "wts":  {"item": "equal_weight@1.0.0",    "params": {"per_position": 0.34}}
  },
  "edges": [
    ["px.prices",  "ret.prices"],
    ["ret.returns", "top.scores"],
    ["top.mask",    "wts.mask"]
  ],
  "output": "wts.weights"
}
```

### 9.1 Validation (instant, deterministic, before any run)

- The graph is acyclic.
- Every edge connects ports of the same type. Every required input is connected.
- There is exactly one output and it is a recommendation type: `Weights`, or `Picks` (§9.3).
- All params validate against each item's `Params`, so out-of-range values are rejected.
- All pinned versions exist.
- The estimated LLM token cost fits the session budget.

An agent gets back the exact violations, so it can fix a graph in one more call instead of a failed backtest.

### 9.2 Timing semantics

On each decision date in `schedule`, the graph is evaluated with data available at that day's close. The resulting `Weights` are handed to the platform, which fills orders at the next session's open (current `SimulationLoop` behavior, see the order execution rules fixed in commit `0a59a1b3`). The schedule is part of the system, so agents can change it.

### 9.3 Recommendation outputs and how they are scored

Systems recommend; nothing is ever ordered. The output type selects the platform scoring engine.

| Output | Status | One recommendation | Scored by |
| :--- | :--- | :--- | :--- |
| `Weights` | In SDK 0.1.0 | Target weight per ticker | Portfolio engine: simulated fills, NAV, Sharpe, drawdown |
| `Picks` | In SDK 0.2.0 | Contract, event, side, estimated probability, whether it is recommended. The platform looks up the quote itself | Settlement engine: entry at bid/ask plus fees, settled at 0 or 1; log loss and calibration against the market price; return with a bootstrap that resamples whole events |

How `Picks` systems differ from `Weights` systems:
- They pass data in `Table` ports: rows about any entity (player, game, contract), with columns declared on the port. An output connects to an input that needs the same or fewer columns. Block outputs accumulate with an `as_of` column.
- `schedule` is `before_event`. `events` names a Source table with `event_id` and `start_at`, and `lead_minutes` sets how early to decide. Only picks for events due at that time count.
- Picks list every priced contract, not only recommended ones, so accuracy has no selection bias.
- Times are naive UTC, and every quote and settlement carries its own timestamp. Settlements go only to the scorer, never into the graph.
- Items with `Table` inputs are contract-tested on their own first example (as given, one row, empty) instead of random data.

---

## 10. The boundary: what the system owns vs. what the platform owns

| System (assembled by agents) | Platform (fixed, never assembled) |
| :--- | :--- |
| Data sources used | PIT slicing by `available_at` |
| Every transform, model, filter, ranking, sizing rule | Order generation from target weights |
| Decision schedule | Simulated fills or settlement, slippage, fees, cash, position accounting, NAV |
| Recommendations (`Weights` or `Picks`) | Holdout split, walk-forward folds, scenario battery |
|  | Metrics, gates, MLflow logging, connection traces |

Execution policy settings live with the platform run configuration, not the graph: `slippage_bps`, `min_hold_days`, `max_gross` (default 1.0), and `rebalance_policy`:
- `enter_exit_only`: open new names, close dropped names, never trim. This matches today's `SimulationLoop` and is needed to reproduce the reference run.
- `full`: trade every position to its target weight.

Stop-losses that act between decision dates are a platform execution setting in v0.1 (`stop_loss_pct`). Graph-level daily risk overlays are an open question (§13).

---

## 11. What is recorded on each connection

Because the executor makes every call, it records everything without the items' involvement.

**Per edge, per decision date**
- `run_id, edge_id, as_of, fingerprint` (hash of the row)
- Summary: count, NaN count, min / mean / max, and for cross-sections the top and bottom 3 tickers by value
- The full row at capture tier `full`. Default tier is `full` for universes ≤ 100 tickers; above that, `summary` plus full rows on dates where any downstream gate changed state.

**Per node, per decision date**
- Wall time, cache hit, `ctx.note` annotations, warnings, exceptions
- For `llm` items: provider, model, tokens, latency, cache hit
- For Models: state fingerprint and fit window

**Per run**
- The graph JSON, item versions, platform execution settings, seed, data source fingerprints
- Trades, cancelled orders with reasons, daily NAV (already logged by `MLflowLogger`)

Storage: `trace/edges.parquet` and `trace/nodes.parquet` logged as MLflow artifacts on the run. At reference scale (11 tickers × ~520 decision dates × ~5 edges) the full trace is a few MB.

### 11.1 Holdout masking

Trace rows for holdout dates are written, but sealed. The agent-facing trace API refuses holdout dates during iteration (`quick_iter`), and the API raises an error rather than returning partial data. They are unsealed only when a candidate enters `full_audit`.

---

## 12. Agent-facing interface

These are exposed as Python functions and as MCP tools. The conversational agent, external agents, and the manual config UI all use the same surface.

| Call | Returns |
| :--- | :--- |
| `library.search(query, input_type=None, output_type=None, cost=None)` | Matching items: id, version, summary, ports |
| `library.describe(item_id)` | Full manifest, port types, param JSON schema with bounds |
| `system.validate(graph)` | `ok`, or the exact violations (§9.1) |
| `system.run(graph, tier="quick_iter")` | `run_id` |
| `trace.edge(run_id, edge_id, dates=None)` | Edge rows or summaries (holdout masked) |
| `trace.node(run_id, node_id)` | Node records |
| `trace.diff(run_a, run_b)` | First edge and date where two runs diverge, and by how much |
| `system.replay(run_id, ablate=[node], override={edge: value_or_fn})` | A new run that reuses cached upstream values and recomputes only what changed |

`trace.diff` and `system.replay` are what make diagnosis cheap. An agent can ask "does removing this filter change the 2022 drawdown?" and get an answer without re-running sources or LLM items.

---

## 13. Open questions

1. **Daily risk overlays inside the graph.** A stop-loss or volatility kill-switch needs evaluation every day, not only on decision dates. Options: let nodes declare a `daily` cadence, or keep all intra-period risk in the platform. v0.1 keeps it in the platform.
2. **Vectorized fast path.** Per-decision-date evaluation is simple and PIT-safe but slower. A later vectorized executor is allowed only if it reproduces per-date outputs exactly on the reference suite.
3. **Multi-asset-class types.** Futures, FX and options need extra port types (contract roll, greeks). Out of scope for v0.1.
4. **Universe selection as a node.** Today the universe is fixed per system. A screening Source with PIT membership would make it a graph decision.
5. **Evaluation cadence.** If the graph is evaluated only on decision dates, a Block's output edge has one row per decision date, so a "20-row" smoothing window means 20 rebalances, and its meaning changes when an agent changes the schedule. The alternative is to evaluate every node on every trading day and use the schedule only to decide when `Weights` are traded. That keeps every lookback in trading days, gives daily connection traces, and resolves question 1, at the cost of more calls for `llm` items (mitigated by caching). Recommended: daily evaluation. To be decided before the Phase 2 executor.

---

## 14. Acceptance test for v0.1

The sector rotation reference must be expressed as the graph in §9 and must reproduce **MLflow run `7247d8b39c15487b8a7333af1b6eeda4`** (twice-weekly, final NAV $108,723, 196 trades) exactly, using platform settings `rebalance_policy = enter_exit_only` and `max_gross = 1.02`.

That `max_gross` value is only for this test. The reference config allocates 3 × 34% = 102%, which is why buys get resized so often. The default stays 1.0, and the first change an agent should find on its own is to fix that over-allocation.

---

## 15. Migration from today's code

| Today | Becomes |
| :--- | :--- |
| `engines/components/component.py` `Component` | `aegis_sdk.Block` / `Model` / `Source` |
| `engines/components/registry.py` (5 gates) | SDK registration gates (§8) |
| `engines/components/wrappers/*` | Re-wrapped as library items; the FinBERT gate splits into a `news_headlines` Source and a `finbert_sentiment` Block |
| Ranking logic hardcoded in `SimulationLoop` / `engines/fundamental/signal_gate.py` | `trailing_return`, `top_k`, `equal_weight` Blocks |
| Order execution and NAV in `SimulationLoop` | Platform portfolio scoring engine, which takes `Weights` |
| `AegisConfig.signal_gate` / `position_sizing` / `agent` | The system graph |
| `AegisConfig.sandbox` | Platform run settings |

---

## 16. Implementation status (`aegis_sdk` 0.1.0)

| Contract section | Module |
| :--- | :--- |
| Port types (§2) | `aegis_sdk/types.py` |
| Ports, `min_history` expressions (§2.2–2.3) | `aegis_sdk/ports.py` |
| `BlockParams` (§3) | `aegis_sdk/params.py` |
| `Manifest`, `Example`, `SourceExample`, `SourceRequest` (§3.1, §5) | `aegis_sdk/manifest.py` |
| `Context` (§3.3) | `aegis_sdk/context.py` |
| `Block`, `Model`, `Label`, `Source` (§1, §4, §5) | `aegis_sdk/items.py` |
| Registration gates (§8) | `aegis_sdk/gates/` (`check(item)` returns a `GateReport`) |
| Library search / describe / catalog (§12, partial) | `aegis_sdk/library.py` (in-memory) |
| Fingerprints (§11) | `aegis_sdk/hashing.py` |

Also built (2026-12-22): on-disk `library/` with generated `catalog.json` (`aegis_sdk/store.py`; extra private roots via `AEGIS_LIBRARY_PATHS`), graph format and validation, daily and event executor with edge and node traces, portfolio and settlement scorers (`aegis_platform/`). Daily systems evaluate every trading day (§13.5). Models run inside graphs when their label is `contract_outcome`: `fit` gets only outcomes settled by the decision time, is repeated weekly, and the final state can be frozen for testing on other data. Studies, the sealed vault and the experiment ledger are in `aegis_platform/study.py` and `vault.py`. `trust="core"` is judged by where the file is on disk, not by module name. Not yet built: `forward_return` labels, `ctx.llm` (§6), subprocess sandbox (§7), canary gate, holdout masking of traces, the `full` rebalance policy. Tests: `tests/unit/sdk/`.

---

## 17. Public and private items

`Manifest.visibility` is `"private"` (default) or `"public"`, and belongs to one version.

| Where | Rule |
| :--- | :--- |
| `library/` in this repo | Public versions only; `aegis_sdk.store` will not write the catalog otherwise |
| Your own library folder | Either. It is loaded through `AEGIS_LIBRARY_PATHS` or an explicit path |
| The same version in both | Must be the identical file |

`aegis_sdk.publish` refuses a version that is private, already published, reads files stored next to it, or contains a secret or a private name. `.githooks/pre-push` applies the same scan to every new commit, and also stops studies, runs, data files, and systems that use items missing from `library/`.
