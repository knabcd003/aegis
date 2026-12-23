# Aegis AI Global Changelog

This document tracks major architectural shifts across the Aegis AI platform. Legacy v7–v10 records are preserved in [`docs/archive/legacy_v7_v10/CHANGELOG.md`](./archive/legacy_v7_v10/CHANGELOG.md).

---

## 2026-12-23: Chat agent

- **Ask** (on every page): ask about a pipeline, run, step or pick, or describe an idea to try. It knows which page you are on, and conversations are saved in `data/chats` on your computer.
- **It looks things up and drafts; it cannot test.** A draft is one change, checked against the library. A test starts only when the owner presses the button on the draft, because each attempt raises the bar for later ones.
- **Answers are checked in code.** An answer that rests on no lookup is withheld. Numbers and names that are in none of its lookups are sent back once, then shown with a warning. "What it looked at" shows the exact data behind each answer.
- **Held-back results stay hidden** from the model: runs that go past a study's open dates are shown without outcomes.
- Free models by default. A checkbox uses the paid model, within `OPENROUTER_BUDGET_USD`.
- Server: `/api/chats` is the only part that writes, and it refuses requests from any page other than Aegis. Code: `aegis_agents/chat.py`, `aegis_agents/chat_store.py`, `api/routers/chats.py`.

## 2026-12-23: Look inside a run

- **Look inside** (`/runs/ID/inside`): the whole screen for one run. Every step shows its live data at the chosen decision time. Pick a step for what it does, what came in, what came out, how that changed over time, and its code.
- **Follow a player or team** through every step at once. Tables that share no contract id are matched on the most specific id they do share.
- Server: `GET /api/runs/ID/inside` and `/inside/STEP`, both read-only.

## 2026-12-23: Old backend removed

- **Removed** what only served the retired product: 17 server routes, intake, live tracking, signal cards, account and key storage, and their scripts and tests. The server is now read-only.
- **Renamed** what stays: the pass/fail limits are `engines/simulation/backtest_checks.py`, the component registry is `engines/components/`, and `scripts/run_e2e_evidence.py` is `scripts/run_full_backtest.py`. Saved configs that say `vcl_pipeline` still load.
- A sector rotation backtest gives exactly the same result before and after.

## 2026-12-23: Pipeline dashboard, plain names

- **Dashboard** (`/`): every pipeline, how far it has got, what needs the owner, agent spending and recent activity. **Pipeline page** (`/pipelines/NAME`): progress, current version, ideas tried, data freshness, test dates, runs and history. Backend: `aegis_platform/pipelines.py`.
- **Plain names on screen** from `titles.json` beside each library, and `title` and `goal` in `study.json`. Wording can change at any time without affecting results.
- **Removed the retired screens**: intake forms, provider setup, account menu and the empty placeholder pages. `/connections` shows the models the agents really use.
- README rewritten in plain words, and no longer suggests opening the server to the network.

## 2026-12-23: Run page, free background agents

- **Run page** (`/runs`): open a saved run, see its pipeline, and click a connection to read the data that passed along it at any decision time. Backend: `aegis_platform/run_store.py` and `api/routers/runs.py`, read-only.
- **`AEGIS_WORKSPACES`** in `.env` adds folders outside this repo, so private pipelines show up without being copied here.
- **Agents run free by default** (`ask_background`): they take turns, leave a gap between calls, and wait for free limits to reset. `--fast` uses a paid model within a spending cap.
- **Studies** can set `fee_rate`, for venues whose margin is already in the price.

## 2026-12-23: Public framework, private pipelines

- **Visibility per item version**: `Manifest.visibility` is `private` unless set to `public`. This repo's library refuses private versions.
- **`aegis_sdk/publish.py`**: publishes one version from your own library, and checks every new commit before a push (`.githooks/pre-push`).
- **Loading several libraries**: an identical published copy is loaded once; a different file under the same version is an error.
- **`kalshi_quotes` and `kalshi_contracts`**: live and historical Kalshi market data for any series, no key needed.
- The project is now under the MIT license.

## 2026-12-23: More free models for agents

- **`aegis_agents/llm.py`**: Cloudflare Workers AI backs up Groq. NVIDIA models are available for practice markets only, and `Improver` refuses them on real studies.
- **`aegis_agents/evals/hidden_signal.py`**: `--model` compares one model at a time and `--workers` runs trials in parallel. A provider outage is reported as "NO ANSWER", not as a pass.
- Model comparison and current provider limits are in `MODELS_AND_AGENTS_2026.md` §2.

## 2026-12-22: Improver agent (Phase 5a)

- **`aegis_agents/improver.py`**: one edit per attempt, submitted to a study. Mistakes go back to the model and cost no attempt. It may stop and list the data it needs, and a design that failed twice cannot be retuned.
- **`aegis_agents/llm.py`**: free Groq models only.
- **`aegis_agents/evals/hidden_signal.py`**: a practice market with a known answer, for testing an agent or a new model without looking at real data.
- Studies record who proposed each system, and what agents asked for.

## 2026-12-22: Studies (Phase 3a)

- **`aegis_platform/study.py`**: fixed rules, hypothesis recorded before each run, a pass mark that rises with attempts, automatic retest on reserve data, one sealed exam, tamper-evident ledger, MLflow logging, and a brief that tells agents what was already tried.
- **`aegis_platform/vault.py`**: encrypts sealed outcomes. Only the owner's passphrase opens them. Results that are public or stored elsewhere stay readable there.
- **Models run in graphs** with `contract_outcome` labels: weekly refits on settled outcomes only, and frozen states for testing elsewhere.
- **Library loading is by file path**, so a second project with its own `library/` folder no longer breaks it. `trust="core"` is now judged by file location; before, any folder named `library` qualified.

## [Graph runner, stored library, settlement scoring — aegis_sdk 0.2.0] - 2026-12-22

* `library/`: items stored on disk, one file per version, with a generated `catalog.json`. Rebuild with `python -m aegis_sdk.store`. First four items: `yfinance_prices`, `trailing_return`, `top_k`, `equal_weight`.
* `aegis_platform/`: graph validation, executor with a full trace of every connection, portfolio scorer, settlement scorer.
* `systems/sector_rotation.json` reproduces MLflow run `7247d8b…`: same NAV every day, 196 trades.
* New port types `Table` and `Picks`, and the `before_event` schedule.
* Decided: daily systems evaluate every trading day.
* `Context` seeds now include the time of day, so several decisions on one date get different random streams.

---

## [Docs — Recommendation outputs] - 2026-12-22

* Systems output **recommendations**; Aegis places no trades or bets. Fills and settlements are simulated for scoring only.
* Stated the platform goal: give agents enough data and auditing to recursively improve a system.
* Added a planned second output type, `Picks` (contracts settled on an outcome), with its own settlement scoring engine (`SDK_CONTRACT.md` §9.3). Implemented the same day, see above.
* Phase 2 executor must not assume stocks or a daily trading calendar.

---

## [SDK Core — aegis_sdk 0.1.0] - 2026-12-20

* New `aegis_sdk/` package (Phase 1 of the build order):
  * Port types `PriceFrame`, `ScoreFrame`, `MaskFrame`, `MarketSeries`, `RegimeSeries`, `EventStream`, `Weights`, each with row / history / Source-frame checks.
  * `Block`, `Model` (+ `Label`), `Source` base classes; `Port` with `min_history` expressions; `BlockParams` (`extra="forbid"`, frozen); `Manifest`, `Example`, `SourceExample`; `Context` with a per-(run, node, date) seeded RNG.
  * Registration gates (`aegis_sdk.check`): static (structure, params, ports, manifest, source scan for data access / clock / global RNG / dynamic code), examples, generated contract tests (4 synthetic cases × default and bound params, input-mutation check), determinism, leakage (Source restatement check), canary (skipped until Phase 2), trust.
  * In-memory `Library` with search, describe and catalog.
* 54 tests in `tests/unit/sdk/`, with fixtures for 7 good items and 20 bad items that each break one rule.
* Seeded `tests/unit/system/test_scenario_generator.py::test_block_bootstrap_generator_passing`, which depended on numpy's global RNG state and failed depending on test order.
* `SDK_CONTRACT.md` updated to match the implementation (source scan scope, Source long format, Weights gross limit checked by the platform at run time, gate details, implementation status §16) and adds open question §13.5 on evaluation cadence.

---

## [Architecture Revision — Library, Graphs, Fixed Audit] - 2026-12-02

### Simulation fix (commit `f13bc123`, branch `fix/order-execution`)
* `rebalance_schedule` was missing from `SignalGateConfig` and silently dropped, so every run rebalanced on Fridays only.
* BUY orders queued ahead of same-day SELLs failed the cash check and filled days later at stale prices. Order execution now lives in one helper shared by `run()` and `run_fold()`: SELLs before BUYs, oversized BUYs resized to cash, unfillable BUYs cancelled with a recorded reason.
* New reference: sector rotation twice-weekly, MLflow run `7247d8b39c15487b8a7333af1b6eeda4`. All earlier sector rotation baselines are invalid.

### Docs
* Rewrote [`PIVOT_BLUEPRINT.md`](./PIVOT_BLUEPRINT.md): content library + SDK, agent-assembled graph systems, fixed audit platform with Glass Box edge tracing, agent self-improvement. The fixed pipeline and `v1 → v2` upgrades are removed.
* Added [`SDK_CONTRACT.md`](./SDK_CONTRACT.md) (draft v0.1): item kinds, port types, manifests, PIT context, Models and refits, tracing, registration gates, graph format, acceptance test.
* 2026-12-20: rewrote [`CODEBASE_TRANSITION_MAP.md`](./CODEBASE_TRANSITION_MAP.md) layer by layer; updated agent roles in [`MODELS_AND_AGENTS_2026.md`](./MODELS_AND_AGENTS_2026.md) (assembler, diagnostician, improver, library wrapper; FinDebate on demand only) and marked its free-tier numbers as not re-verified; refreshed the README.

---

## [Pivot — Strategy Lab Architecture] - 2026-12-01

### Strategic Pivot: From Retail "Sentinels" to Recursive Strategy Lab
Retired the outdated retail-facing product paradigm (Sentinels, 15-minute Signal Cards, 10-stage financial advisor intake, and OpenClaw sidecar monitoring) in favor of a **pure technical playground for strategy synthesis, auditing, and recursive self-improvement**, designed for MCP-native integration.

**What Changed:**
* **Terminology & Product Focus:** Replaced "Sentinels" and "Signal Cards" with **Strategy Systems**, **MLflow Experiment Lineage**, **Quantitative Failure Autopsies**, and an automated **Recursive Self-Improvement Loop**.
* **Docs Overhaul:**
  * Archived all v7–v10 retail/intake/design docs to [`docs/archive/legacy_v7_v10/`](./archive/legacy_v7_v10/README_ARCHIVED.md).
  * Published [`docs/PIVOT_BLUEPRINT.md`](./PIVOT_BLUEPRINT.md) as the new canonical source of truth.
  * Published [`docs/CODEBASE_TRANSITION_MAP.md`](./CODEBASE_TRANSITION_MAP.md) detailing exact Keep / Refactor / Rebuild / Retire status for every module.
  * Published [`docs/MODELS_AND_AGENTS_2026.md`](./MODELS_AND_AGENTS_2026.md) auditing stale `config/llm_providers.yaml` aliases, late-2026 free-tier providers (Google AI Studio, NVIDIA NIM, Cerebras, GroqCloud, OpenRouter `:free`, Mistral dev credits, Ollama), and an 8-role MCP-ready agent topology.

---

## [Pre-Pivot Verification & Simulation Fixes] - 2026-08 to 2026-11

### Simulation Spine Hardening
* Fixed market holiday zero-price artifact in `engines/simulation/loop.py` (filtered to actual NYSE trading dates).
* Fixed live equity position sizing (`max_position_pct * daily_nav`) and reordered `daily_nav` snapshots strictly post-fill, eliminating synthetic sell-day collapses and buy-side spikes; added $\pm 15\%$ daily NAV return sanity check in `scripts/run_e2e_evidence.py`.
* Replaced SMA crossover stub in `engines/fundamental/signal_gate.py` with real 63-bar 3-month trailing return rank-based rotation wired to `rebalance_schedule`.
* Verified `sector_rotation_v1` baseline (`run_e2e_f04da20e`: 117 trades, 26 OOS, OOS Sharpe `0.4610`, FinDebate `REJECT` at 95% confidence) and diagnosed the root cause empirically (2022 bear-market wipeout: `+55.09%` in bull regimes vs `-32.74%` in bear regimes).
* Implemented initial live `GlassBoxPage` (`frontend/src/pages/GlassBoxPage.tsx`) backed by `GET /api/audit/glass-box/latest`.

---

## [Legacy v7.0 – v10.0] - 2026-04 to 2026-05 (Archived)
See [`docs/archive/legacy_v7_v10/CHANGELOG.md`](./archive/legacy_v7_v10/CHANGELOG.md) for historical intake and v6$\to$v7 transition notes.
