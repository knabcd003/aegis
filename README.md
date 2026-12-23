# Aegis AI

Build prediction and investing pipelines out of reusable pieces, test them honestly, and let AI agents improve them. Aegis only makes recommendations. It never places a trade or a bet.

---

## Documentation Map

| Document | Purpose |
| :--- | :--- |
| **[`docs/PIVOT_BLUEPRINT.md`](./docs/PIVOT_BLUEPRINT.md)** | The full design and build order. Start here. |
| **[`docs/SDK_CONTRACT.md`](./docs/SDK_CONTRACT.md)** | How to write a library item and connect items into a pipeline. |
| **[`docs/MODELS_AND_AGENTS_2026.md`](./docs/MODELS_AND_AGENTS_2026.md)** | The AI models used, their free limits and test results. |
| **[`docs/CODEBASE_TRANSITION_MAP.md`](./docs/CODEBASE_TRANSITION_MAP.md)** | What happens to the older code still in this repo. |
| **[`docs/CHANGELOG.md`](./docs/CHANGELOG.md)** | What changed and when. |

---

## How It Works

1. **Library.** Data sources, calculations and models are wrapped as items with typed inputs and outputs and a plain explanation (`library/`, `aegis_sdk/`).
2. **Pipelines.** You or an agent connect items into a graph that ends in recommendations. Aegis runs it on past data, and no step can see anything that was not yet known at that moment.
3. **Studies.** Each idea is written down before it is tested. It must beat the market's own price on a first test, then again on unused data, then on a final test that can only be used once. The bar rises with every attempt, so luck cannot pass for skill.
4. **Agents.** An agent reads the results, suggests one change, tests it and records what was learned. Agents use free models by default.
5. **Dashboard.** See every pipeline, how far it has got, and the data that passed between any two steps.
6. **Ask.** On any page, ask what happened or describe an idea. It shows what it looked at, and drafts changes that only you can test.

**Words used here**

| Word | Meaning |
| :--- | :--- |
| Item | One reusable piece: a data source, a calculation or a model |
| Pipeline | Items connected together, plus everything learned about them |
| Run | One saved test of a pipeline |
| Study | The record of every idea tried on a pipeline, with its rules |
| First test, retest, final test | The three checks an idea must pass (`open`, `reserve` and `exam` in the code) |

---

## Public Framework, Private Pipelines

This repo holds the platform and general-purpose library items. What you build with it can stay in your own folder.

- **Your own library:** make a folder with the same layout as `library/`, then set `AEGIS_LIBRARY_PATHS` to it. Aegis loads both.
- **Private by default:** each item version is private unless its Manifest says `visibility="public"`. Version 1.0.0 can be public while 1.1.0 stays private.
- **Publishing:** `python -m aegis_sdk.publish ../my-library my_item@1.0.0` checks one version, shows it to you, asks, and copies it into `library/`.
- **Push check:** run `git config core.hooksPath .githooks` once per clone. Pushes are then stopped if any new commit contains a private item, a study, results, a data file, a secret, or a word listed in your untracked `.aegis-private` file. It catches mistakes, but it can't recognise private ideas written in new words.

Licensed under [MIT](./LICENSE).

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
- `GROQ_API_KEY` (main provider for the improver and the chat)
- `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` (Workers AI, the backup)
- `OPENROUTER_API_KEY` (optional, paid; only used with `--fast` or the paid checkbox in the chat, up to `OPENROUTER_BUDGET_USD`, default 2)
- `NVIDIA_API_KEY` (optional; the improver only allows it on practice markets)
- Legacy path only: `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `CEREBRAS_API_KEY` (no longer free)

### 2. Run the older stock backtest

```bash
./venv/bin/python scripts/run_full_backtest.py \
  config/saved_strategies/sector_rotation.json \
  config/gate_thresholds/sector_rotation_v1.json
```

### 3. Open the dashboard

In one terminal:
```bash
./venv/bin/uvicorn api.main:app --port 8000
```

In another:
```bash
cd frontend
npm install
npm run dev
```

Then open `http://localhost:5173`. Both only answer on your own computer. Keep it that way: there is no login, and the dashboard shows your private pipelines.

Pipelines kept outside this repo appear once you add their folder to `AEGIS_WORKSPACES` in `.env`. To give your own library items plain names on screen, add a `titles.json` beside them, like [`library/titles.json`](./library/titles.json).

### 4. Run Tests

```bash
./venv/bin/pytest tests/ -v
```
