# Aegis AI — Codebase Transition Map

> **Updated 2026-12-20** for the four-layer architecture in [`PIVOT_BLUEPRINT.md`](./PIVOT_BLUEPRINT.md): library + SDK → agent-assembled graphs → fixed audit platform → agents. Item and graph contract: [`SDK_CONTRACT.md`](./SDK_CONTRACT.md).
>
> Every existing module is placed in the layer it ends up in, with what has to change. "Phase" refers to the build order in the blueprint (§7).

---

## Summary

| Status | Modules |
| :--- | :--- |
| **NEW** | `aegis_sdk/` (SDK core, built), `library/` (items), graph executor, execution engine, trace store, diagnostician / improver / assembler agents, MCP server, run pages |
| **MOVES INTO THE AUDIT PLATFORM** | `engines/simulation/` (execution, metrics, walk-forward, MLflow logging), `engines/system/scenario/`, `engines/simulation/backtest_checks.py`, `engines/sandbox/` |
| **BECOMES LIBRARY ITEMS** | `engines/data_ingestion/connectors/` (Sources), `engines/fundamental/`, `engines/quant/`, `engines/nli/`, `engines/components/wrappers/` (Blocks / Models) |
| **BECOMES AGENT INFRASTRUCTURE** | `engines/system/llm_router/`, `engines/system/llm_adapter.py`, `engines/debate/` (on-demand review) |
| **REPLACED** | `engines/components/component.py` and `registry.py` (by `aegis_sdk`), `AegisConfig` strategy sections (by graph JSON), `SignalGate` ranking logic (by Blocks) |
| **RETIRE** | Done 2026-12-23 (see §5) |

---

## 1. Layer 1 — Library + SDK

| Today | Status | Target |
| :--- | :--- | :--- |
| [`engines/components/component.py`](../engines/components/component.py) `Component`, `ComponentRole` | **Replaced** (Phase 1) | `aegis_sdk.Block` / `Model` / `Source` with shared port types and manifests. `ComponentRole` is dropped: position in a system comes from port types. |
| [`engines/components/registry.py`](../engines/components/registry.py) (5 gates) | **Replaced** (Phase 1) | SDK registration gates: static, examples, generated contract tests, determinism, leakage, canary, trust. |
| [`engines/components/wrappers/`](../engines/components/wrappers/) | **Re-wrap** (Phase 4) | `finbert_sentiment_gate.py` splits into a news Source + a FinBERT Block. `nli_wrapper.py` → Block. `scenario_generator_wrapper.py` and `promotion_gate_wrapper.py` are audit platform code, not items. `close_signal_wrapper.py`, `mirror_portfolio_wrapper.py`, `connector_health_wrapper.py` → retire. |
| [`engines/data_ingestion/connectors/`](../engines/data_ingestion/) (yfinance, FRED, SEC EDGAR, Finnhub, FinBERT, Alpaca, congressional) | **Re-wrap as Sources** (Phase 4) | Each connector becomes a Source that stamps `available_at` and passes the restatement check. `ledger.py` and `semantic_cache.py` back the Source cache. |
| [`engines/fundamental/`](../engines/fundamental/) (`earnings_revision_tracker`, `insider_activity_monitor`, `macro_overlay`, `segment_anchor`) | **Re-wrap as Blocks** (Phase 4) | Each becomes a Block over an `EventStream` / `MarketSeries` input. |
| [`engines/fundamental/signal_gate.py`](../engines/fundamental/signal_gate.py) | **Replaced** (Phase 2) | Trailing-return ranking becomes `trailing_return` + `top_k` Blocks; SMA crossover becomes an `sma_cross` Block. |
| [`engines/quant/`](../engines/quant/) (`hmm_model`, `chronos_forecaster`, `vpin_calculator`, `portfolio_optimizer`) | **Re-wrap** (Phase 4) | HMM → regime Model (`RegimeSeries` out). Chronos → forecast Model (`llm`-free, `ml` cost). VPIN → Block. Portfolio optimizer → sizing Block (`Weights` out). |
| [`engines/nli/segment_classifier.py`](../engines/nli/segment_classifier.py) | **Re-wrap** (Phase 4) | DeBERTa classifier as an `ml` Block over filings. |
| [`aegis_sdk/`](../aegis_sdk/) | **Built** (Phase 1, 0.1.0) | Types, item base classes, `BlockParams`, `Manifest`, `Context`, registration gates, in-memory `Library`. Status per contract section: [`SDK_CONTRACT.md`](./SDK_CONTRACT.md) §16. |
| — | **New** (Phase 2–4) | `library/`: registered items, one folder each, plus a generated `catalog.json` for agent search. |

## 2. Layer 2 — Systems (graphs)

| Today | Status | Target |
| :--- | :--- | :--- |
| [`config/schema.py`](../config/schema.py) `AegisConfig` | **Split** (Phase 2) | `asset_universe`, `signal_gate`, `fundamental_engine`, `position_sizing`, `agent` → the system graph JSON. `sandbox` → platform run settings. `routing` → agent infrastructure. |
| [`config/saved_strategies/`](../config/saved_strategies/), [`config/templates/`](../config/templates/) | **Convert** (Phase 2) | Rewritten as graph JSON. `sector_rotation.json` is the first, and must reproduce MLflow run `7247d8b39c15487b8a7333af1b6eeda4`. |
| — | **New** (Phase 2) | Graph validator and canonical hashing (`system_id`), `derived_from` lineage. |

## 3. Layer 3 — Audit platform (fixed)

| Today | Status | Target |
| :--- | :--- | :--- |
| [`engines/simulation/loop.py`](../engines/simulation/loop.py) | **Split** (Phase 2) | Order execution, fills, slippage, cash, NAV and cancelled orders (`_execute_pending_orders`, fixed in `f13bc123`) → **portfolio scoring engine** that consumes `Weights`. Signal and ranking logic → library Blocks. Hardcoded VCL gate inputs and the `agent.enabled` path → removed. |
| — | **New** (Phase 2) | Graph executor: per-decision-date evaluation, PIT slicing, warmup, edge and node tracing, LLM / Source caching. |
| [`engines/simulation/walk_forward.py`](../engines/simulation/walk_forward.py) | **Extend** (Phase 3) | Runs graphs, calls Model `fit` per fold on purged windows. WFE needs a guard when IS Sharpe is near zero. |
| [`engines/simulation/metrics.py`](../engines/simulation/metrics.py) | **Fix + keep** (Phase 3) | Review `compute_bootstrap_pvalue` (p-value rose as Sharpe improved) and `held_out_degradation = 1.0` when IS Sharpe ≤ 0. |
| [`engines/simulation/mlflow_logger.py`](../engines/simulation/mlflow_logger.py) | **Extend** (Phase 3) | Log graph JSON, item versions, `trace/edges.parquet`, `trace/nodes.parquet`, lineage, holdout seal. |
| [`engines/system/scenario/generator.py`](../engines/system/scenario/generator.py) | **Keep** | 50-run block bootstrap, unchanged. |
| [`engines/simulation/backtest_checks.py`](../engines/simulation/backtest_checks.py) | **Move** (Phase 3) | To `engines/audit/promotion_gate.py`. Drop Sentinel stage names; tiers are `quick_iter`, `full_audit`, `paper_verify`. Replace the `correlation_with_existing: 0.0` stub in `scripts/run_e2e_evidence.py`. |
| [`scripts/run_e2e_evidence.py`](../scripts/run_e2e_evidence.py) | **Replace** (Phase 3) | By a platform `run(graph, tier)` entry point. Its holdout split uses `pd.date_range(freq="B")` rather than the trading calendar, and hardcodes `session_quality = "nominal"`. |
| [`engines/monitoring/connector_health.py`](../engines/monitoring/connector_health.py) | **Keep** | Source health for the executor. |

## 4. Layer 4 — Agents and interface

| Today | Status | Target |
| :--- | :--- | :--- |
| [`engines/system/llm_router/`](../engines/system/llm_router/), [`engines/system/llm_adapter.py`](../engines/system/llm_adapter.py) | **Fix** (Phase 5) | TPM-aware scheduling, response caching, real `session_quality` wiring. Provider catalog per [`MODELS_AND_AGENTS_2026.md`](./MODELS_AND_AGENTS_2026.md). `test_fallback_on_429` makes a live Groq call and should be mocked. |
| [`engines/debate/`](../engines/debate/) | **Keep as on-demand review** (Phase 5) | The bull and bear review runs only when an agent or user requests it on a run. Reads metrics + traces; never a mandatory stage, never decides the gate. |
| [`engines/system/token_messenger/`](../engines/system/token_messenger/), [`engines/system/node_ids.py`](../engines/system/node_ids.py) | **Review** (Phase 5) | Stages still model `SENTINEL_DEPLOY` / `SIGNAL_CARD`. Keep only if the agent layer needs a message bus. |
| — | **Partly done** (Phase 5) | Improver (`aegis_agents/improver.py`) and chat agent (`aegis_agents/chat.py`) are built. Still to come: diagnostician, assembler; MCP server exposing the SDK contract §12 calls. |

## 5. Retired

Removed on 2026-12-23 and kept in git history: the intake forms and their server code, live tracking and signal cards, account and key storage, the old server routes, the strategy pool, and the one-off scripts that checked them. The server now has only `runs` and `pipelines`, both read-only.
