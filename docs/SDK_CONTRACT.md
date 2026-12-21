# Aegis Library SDK — Contract (Draft v0.1, 2026-12-02)

> Companion to [`PIVOT_BLUEPRINT.md`](./PIVOT_BLUEPRINT.md). This document defines what a library item is, how items connect, how a system graph is executed, and what the platform records at every connection. It is the contract a coding agent follows when it wraps new software into the library.

---

## 0. Goals and non-goals

**Goals**
1. Any library item can be connected to any other item whose port types match. Agents assemble by type, not by reading code.
2. An agent understands an item entirely from its manifest: what goes in, what comes out, what the knobs are, how it fails. Internals stay a black box.
3. Every value crossing every edge is recorded by the platform without the item's cooperation (the Glass Box).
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

There is no role enum. Where an item sits in a system is decided by its port types and by the agent that wires it, not by a fixed pipeline position. (This replaces `ComponentRole` in `engines/vcl/component.py`.)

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
| `Weights` | n/a (terminal) | Series: ticker → weight ≥ 0, `sum ≤ max_gross` | Target portfolio. The only thing a system hands to the platform |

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

Items declare `min_history` (in trading days) for each input. The executor starts evaluating the graph early enough that every node has its declared history at the first tradable decision date. Rows produced during warmup are traced but never traded.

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

    inputs = {"prices": Port(PriceFrame, min_history="lookback+1")}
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

Checked statically at registration (AST scan) and enforced at runtime:

- No imports of connectors, network libraries, or file I/O. Data comes only from input ports.
- No reading the clock (`datetime.now`, `time.time`, `date.today`).
- No global random state. Use `ctx.rng` (seeded per run, node and date).
- No calling other Blocks. Composition happens in the graph, never inside an item.
- Must be deterministic: the same inputs, params, state and seed give the same outputs.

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
    provides = PriceFrame

    def load(self, request: SourceRequest) -> TimestampedFrame:
        """Return rows with an `available_at` timestamp for each (date, ticker)."""
```

- Every row a Source returns carries `available_at`. For daily bars that is the session close. For filings it is the public disclosure timestamp (`public_disclosure_ts`, as in `engines/data_ingestion/`).
- The executor slices by `available_at ≤ decision time`. Sources never slice themselves.
- Sources are cached on disk by request fingerprint, so re-runs are offline and deterministic.
- **Restatement check** (registration gate): loading with `end = t` and then slicing at `t` must equal loading with `end = t + k` and slicing at `t`. A Source that fails this one leaks future revisions into the past.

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

1. **Static**: manifest complete (§3.1); ports use known types; Params subclass `BlockParams`; AST scan for forbidden imports, clock reads and global RNG (§3.2).
2. **Examples**: every manifest example runs and matches its declared output.
3. **Generated contract tests**: the SDK builds synthetic inputs from the declared port types (random-walk prices, NaN bars, a single ticker, a missing ticker, minimum history) and checks that outputs have the declared type, index and dtype, and that `Weights` stay within `max_gross`.
4. **Determinism**: two runs with the same seed must give byte-identical outputs.
5. **Leakage**: the restatement check for Sources (§5) and the purged-label check for Models (§4).
6. **Canary**: the item runs inside a reference graph over one year of cached data, without errors or NaN explosion.
7. **Trust classification**: assigns `core`, `wrapped` or `external` (§7).

These replace the five gates in `engines/vcl/registry.py`. Today those mostly check that schemas compile.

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
- There is exactly one output and it is `Weights`.
- All params validate against each item's `Params`, so out-of-range values are rejected.
- All pinned versions exist.
- The estimated LLM token cost fits the session budget.

An agent gets back the exact violations, so it can fix a graph in one more call instead of a failed backtest.

### 9.2 Timing semantics

On each decision date in `schedule`, the graph is evaluated with data available at that day's close. The resulting `Weights` are handed to the platform, which fills orders at the next session's open (current `SimulationLoop` behavior, see the order execution rules fixed in commit `0a59a1b3`). The schedule is part of the system, so agents can change it.

---

## 10. The boundary: what the system owns vs. what the platform owns

| System (assembled by agents) | Platform (fixed, never assembled) |
| :--- | :--- |
| Data sources used | PIT slicing by `available_at` |
| Every transform, model, filter, ranking, sizing rule | Order generation from target weights |
| Decision schedule | Fills, slippage, cash, position accounting, NAV |
| Target `Weights` | Holdout split, walk-forward folds, scenario battery |
|  | Metrics, gates, MLflow logging, Glass Box traces |

Execution policy settings live with the platform run configuration, not the graph: `slippage_bps`, `min_hold_days`, `max_gross` (default 1.0), and `rebalance_policy`:
- `enter_exit_only`: open new names, close dropped names, never trim. This matches today's `SimulationLoop` and is needed to reproduce the reference run.
- `full`: trade every position to its target weight.

Stop-losses that act between decision dates are a platform execution setting in v0.1 (`stop_loss_pct`). Graph-level daily risk overlays are an open question (§13).

---

## 11. Glass Box: what is recorded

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

---

## 14. Acceptance test for v0.1

The sector rotation reference must be expressed as the graph in §9 and must reproduce **MLflow run `7247d8b39c15487b8a7333af1b6eeda4`** (twice-weekly, final NAV $108,723, 196 trades) exactly, using platform settings `rebalance_policy = enter_exit_only` and `max_gross = 1.02`.

That `max_gross` value is only for this test. The reference config allocates 3 × 34% = 102%, which is why buys get resized so often. The default stays 1.0, and the first change an agent should find on its own is to fix that over-allocation.

---

## 15. Migration from today's code

| Today | Becomes |
| :--- | :--- |
| `engines/vcl/component.py` `VCLComponent` | `aegis_sdk.Block` / `Model` / `Source` |
| `engines/vcl/registry.py` (5 gates) | SDK registration gates (§8) |
| `engines/vcl/wrappers/*` | Re-wrapped as library items; the FinBERT gate splits into a `news_headlines` Source and a `finbert_sentiment` Block |
| Ranking logic hardcoded in `SimulationLoop` / `engines/fundamental/signal_gate.py` | `trailing_return`, `top_k`, `equal_weight` Blocks |
| Order execution and NAV in `SimulationLoop` | Platform `ExecutionEngine`, which takes `Weights` |
| `AegisConfig.signal_gate` / `position_sizing` / `agent` | The system graph |
| `AegisConfig.sandbox` | Platform run settings |
