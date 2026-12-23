# Aegis AI — Autonomous Strategy Synthesis, Auditing & Recursive Self-Improvement Lab

> **[STRATEGY LAB — 2026-12-01, revised 2026-12-02]**  
> Aegis is a lab where agents assemble trading systems from a library of black-box components, a fixed audit platform measures every system and traces every connection, and agents use those traces to improve the systems. The retail "Sentinel" / Signal Card / intake-form product is retired.  
> **Start here:** [`docs/PIVOT_BLUEPRINT.md`](./docs/PIVOT_BLUEPRINT.md) *(canonical source of truth)*

---

## Documentation Map

| Document | Purpose |
| :--- | :--- |
| **[`docs/PIVOT_BLUEPRINT.md`](./docs/PIVOT_BLUEPRINT.md)** | Canonical architecture: library + SDK, agent-assembled graphs, fixed audit platform, agent self-improvement, interface, build order, reference result. |
| **[`docs/SDK_CONTRACT.md`](./docs/SDK_CONTRACT.md)** | The contract for library items and system graphs: port types, manifests, PIT context, Models, tracing, registration gates. |
| **[`docs/CODEBASE_TRANSITION_MAP.md`](./docs/CODEBASE_TRANSITION_MAP.md)** | Where every existing module ends up, layer by layer, and what has to change. |
| **[`docs/MODELS_AND_AGENTS_2026.md`](./docs/MODELS_AND_AGENTS_2026.md)** | Free-tier and local LLM providers, and the agent roles. |
| **[`docs/CHANGELOG.md`](./docs/CHANGELOG.md)** | Architectural changelog. |
| **[`docs/archive/legacy_v7_v10/`](./docs/archive/legacy_v7_v10/README_ARCHIVED.md)** | Archived v7–v10 Sentinel / Signal Card / intake specs and design references (reference only). |

---

## How It Works

1. **Library + SDK.** Data sources, transforms, ML models and regressions are wrapped as typed black boxes with agent-facing manifests (`aegis_sdk/`, in progress). A coding agent can wrap new open-source software into the library.
2. **Systems are graphs.** Agents (or you, by hand) connect library items into a system graph that outputs recommendations, such as target portfolio weights. Aegis scores them in simulation and never places trades. There is no fixed pipeline.
3. **Fixed audit platform.** Every system gets the same point-in-time backtest, sealed 20% holdout, walk-forward, 50-run scenario battery, metrics, deterministic gate and MLflow ledger, plus a Glass Box trace of every value crossing every connection.
4. **Self-improvement.** Agents read in-sample traces, find the node or connection causing a problem, make one change, re-run, and keep it only if it helps.
5. **Interface.** A conversational agent is the main way in; every run has its own audit page; manual configuration is always available; MCP exposes the same tools to external agents.

**Current state:** the simulation, metrics, walk-forward, scenario battery and MLflow logging work on the legacy `AegisConfig` path. The SDK core (`aegis_sdk/` 0.1.0) is built; the graph runner and both scorers (`aegis_platform/`) reproduce the reference run; studies (`aegis_platform/study.py`) enforce the improvement rules for systems that make recommendations on contracts. The improver agent (`aegis_agents/`) proposes edits to them. Next is the same for portfolio systems (Phase 3b) and the remaining agents.

---

## Running Locally (Current State)

### 1. Environment Setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Configure free-tier / local keys in `.env` (see [`docs/MODELS_AND_AGENTS_2026.md`](./docs/MODELS_AND_AGENTS_2026.md) for current provider guidance):
- `GROQ_API_KEY` (main provider for the improver agent)
- `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` (Workers AI, the improver's backup)
- `NVIDIA_API_KEY` (optional; the improver only allows it on practice markets)
- Legacy path only: `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `CEREBRAS_API_KEY` (no longer free)

### 2. Run End-to-End Verification Pipeline

```bash
./venv/bin/python scripts/run_e2e_evidence.py \
  config/saved_strategies/sector_rotation.json \
  config/gate_thresholds/sector_rotation_v1.json
```

### 3. Run API & Glass Box Audit Console

**Terminal 1 — FastAPI Backend (`http://localhost:8000`):**
```bash
./venv/bin/uvicorn api.main:app --host 0.0.0.0 --port 8000
```

**Terminal 2 — React Frontend (`http://localhost:5173/glass-box`):**
```bash
cd frontend
npm install
npm run dev -- --host 0.0.0.0 --port 5173
```

### 4. Run Tests

```bash
./venv/bin/pytest tests/ -v
```
