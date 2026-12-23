# Aegis AI — Models, Free-Tier Providers & Agent Architecture (Late 2026 Audit)

> **Audit Date:** 2026-12-01 · **Roles updated:** 2026-12-20 for the four-layer architecture in [`PIVOT_BLUEPRINT.md`](./PIVOT_BLUEPRINT.md)  
> **Replaces:** Early-2026 "Six-Provider Pool & 21-Role Static Table" in `docs/archive/legacy_v7_v10/aegis_v7_final_blueprint.md`

---

## 1. Problems Found in the Current Config (`config/llm_providers.yaml`)

Inspecting [`config/llm_providers.yaml`](../config/llm_providers.yaml) and actual run logs (`task-1013.log`) reveals three immediate issues that must be fixed:

1. **Stale & Misleading Provider Aliases:**
   - `groq/llama-4-scout-17b-16e-instruct`, `groq/qwen3-32b`, and `groq/kimi-k2-instruct` are all aliased underneath to `model: qwen/qwen3.8-27b`. That silently collapses Bull/Bear/Builder/Moderator model diversity into the same underlying weights while pretending to route across distinct tiers.
   - `openrouter/qwen3-235b:free` points to `nvidia/nemotron-3.5-lightning:free`, and `openrouter/llama-4-maverick:free` points to `meta-llama/llama-3.3-70b-instruct:free`.
   - `anthropic/claude-sonnet-4-6` actually routes to `claude-3-5-sonnet-20241022`.
2. **Groq 8K TPM Throttling During Multi-Round Audits:**
   - In live verification runs, Groq's free-tier **~8,000 TPM (Tokens Per Minute)** cap on `openai/gpt-oss-120b` and `qwen/qwen3.8-27b` caused repeated `RateLimitError` 10-second sleeps and mid-debate fallbacks during `FinDebate`.
   - Using Groq as the sole high-volume workhorse for multi-round debates + strategy building bottlenecks the self-improvement loop.
3. **21-Role Sprawl Around Retired Features:**
   - Roles like `intake_advisor`, `plain_verdict`, `nli_prefilter` (DeBERTa already runs locally without an LLM!), and `connector_health` (pure Python!) bloat the config while missing the agent roles the Strategy Lab actually needs (§3.1).

---

## 2. Late-2026 Free-Tier Provider Landscape (as recorded 2026-12-01)

> **Partly out of date.** See "Checked 2026-12-23" below. Free-tier limits and model IDs change often. Check each provider's current limits before editing `config/llm_providers.yaml`.

To run an autonomous strategy-testing and self-improvement loop at near-zero cost without stalling on one provider's TPM wall, distribute roles across **five active zero/low-cost tiers + local fallback**:

| Provider | Free Tier Structure (Dec 2026) | Best-Fit Roles in Aegis | Key Catch / Constraint |
| :--- | :--- | :--- | :--- |
| **1. Google AI Studio (Gemini API)** | Permanent free tier; **500 RPD / ~15 RPM** on core Flash models (`gemini-2.5-flash`, Flash / Flash-Lite variants); **~1,500 RPD** on Gemma; **1M token context**. | Long-context 10-K/filing analysis, full MLflow trace synthesis, FinDebate Moderator backup. | Free-tier prompts may be used by Google for product training; never send proprietary keys/PII. |
| **2. NVIDIA NIM (`build.nvidia.com`)** | Generous prototyping free tier (**~1,000 RPD** model-dependent, **no credit card required**, OpenAI-compatible). Hosts Nemotron, Qwen, Llama, Mistral variants. | Primary high-throughput workhorse for the **diagnostician**, **assembler** and on-demand **FinDebate** review without Groq's 8K TPM wall. | Strictly for research/dev/prototyping (not commercial prod); prompts logged for security/improvement. |
| **3. Cerebras Cloud** | Ultra-fast wafer-scale inference; **~1,000,000 tokens/day** free tier allocation (Active Qwen / Llama models). | High-throughput graph assembly, item wrapping and the **improver** in recursive loops. | Tight concurrency/RPM caps; free model catalog rotates periodically. |
| **4. GroqCloud** | Free tier (no CC), ultra-fast LPUs (~300+ tok/s). Strong on `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, prompt guard. | **Short, crisp high-reasoning calls** (`improver`, `review_moderator`, fast JSON schema validation). | **Strict ~8K TPM / ~200K TPD caps** on large models — keep prompts compact (<2.5K tokens) or reserve for Moderator/Judge turns. |
| **5. OpenRouter (`:free`)** | Base: 20 RPM / **50 RPD**. **One-time $10 credit top-up unlocks 1,000 RPD** across `:free` models (credit balance stays intact). | Unified multi-model overflow pool when Cerebras/NIM/Groq hit limits. | Free model IDs rotate based on subsidies; always keep fallbacks. |
| **6. Mistral (`La Plateforme`)** | Recurring **~$10/month developer credits** without upfront credit card (`Mistral Small`, `Devstral` for code, `Magistral` for reasoning). | Dedicated backup for **Strategy System Synthesis (`Devstral`)** and reasoning (`Magistral`). | Watch monthly credit balance in `BudgetTracker`. |
| **7. Cloudflare Workers AI** | **~10,000 free neurons/day** serverless inference. | Optional ultra-cheap classifier / embedding overflow. | Best for small classification tasks, not multi-step quant reasoning. |
| **8. Local Ollama (Tier 0)** | **Unlimited, $0, zero network latency, full privacy**. (`qwen3:8b` / `qwen3:14b` / `qwen3.5` on 16GB–32GB Mac). | Terminal offline fallback + lightweight structured JSON repair/compression. | Marked `severely_degraded` if used for critical synthesis/judging roles. |

### Explicitly Retired / Excluded Providers
- **GitHub Models:** **Discontinued** (retired by GitHub; remove from any roadmap or docs).
- **DeepSeek Direct API:** **No standing permanent free API tier** (prepaid balance required), plus remains excluded by policy for financial privacy/data residency unless explicitly overridden locally.
- **Anthropic (`Claude Sonnet`):** Optional emergency tie-breaker only (`claude_budget_limit = $20`), **not** required for the core strategy lab loop, and model ID must be updated to a valid current identifier if enabled.

---

### Checked 2026-12-23 (replaces the table above where they differ)

| Provider | Free limit | Trains on prompts? | Use in Aegis |
| :--- | :--- | :--- | :--- |
| Groq | 8,000 tokens/minute on `openai/gpt-oss-120b` and `qwen/qwen3.8-27b` | No, per its docs | Real studies, first choice |
| Cloudflare Workers AI | 10,000 neurons/day, roughly 45 agent calls on `gpt-oss-120b` | No, and standard prompts are not kept, per its docs | Real studies, backup |
| NVIDIA (`build.nvidia.com`) | Not published | Terms unconfirmed; OpenRouter's no-training filter excludes its free models | Practice markets only |
| OpenRouter `:free` | 50 requests/day, 1,000 after buying $10 of credit | Depends on the model; `provider.data_collection: "deny"` blocks those that do | `glm-5.3:free` connected, but busy on all 18 tries |
| OpenRouter paid | Pay per use, capped in code at `OPENROUTER_BUDGET_USD` (default $2 in total) | No: calls are sent with `data_collection: "deny"` | DeepSeek V4.1 Flash, only with `--fast` |
| Cerebras | None: answers 402 payment required | | Not usable |
| Mistral | Unclear: its site lists free access, one tester reports payment is now required | Opt-out available | Not connected |

The allowed models are listed in `aegis_agents/llm.py`. The improver runs in the background on free models by default: agents take turns, leave 30 seconds between calls, and wait up to 26 hours for limits to reset. `--fast` uses DeepSeek until the spending cap, then the free models. It refuses practice-only models on real studies. It does not use `config/llm_providers.yaml`.

**Practice market results** (`python -m aegis_agents.evals.hidden_signal 3 --model NAME`, up to three signal and three no-signal trials per model; a small sample):

| Model | Passed | Notes |
| :--- | :--- | :--- |
| DeepSeek V4.1 Flash (OpenRouter, paid) | 6 of 6 | About 20 seconds per trial |
| GLM 5.3 (OpenRouter, paid) | 6 of 6 | 20 seconds to nearly 5 minutes per trial |
| Groq `gpt-oss-120b` | 5 of 6 | Failed once by running out of retries on unusable replies |
| Cloudflare `gpt-oss-120b` | 5 of 6 | Same kind of failure |
| NVIDIA Nemotron 3 Ultra (550B) | 3 of 3 answered | Found the signal on its first attempt each time, no malformed replies. All three no-signal trials timed out after 240 seconds, so it is untested there |
| NVIDIA Nemotron 3.5 Lightning (30B) | 2 of 6 | Often malformed replies |

No model claimed an edge that was not there. Every failure was a run of unusable replies or a timeout, not a wrong conclusion.

---

## 3. Agent Architecture

Agents live in layer 4 of the blueprint. They assemble and edit system graphs, diagnose runs from connection traces, and talk to the user. They never execute strategies, compute metrics or decide gates: the fixed audit platform does that in deterministic Python.

### 3.1 Roles

| Role ID | Critical? | Purpose | Recommended Routing (Primary $\to$ Fallbacks) |
| :--- | :---: | :--- | :--- |
| `conversational` | No | The user's single point of contact. Turns intent into tasks for the other roles and explains results from run pages. | **Gemini Flash** (long context) $\to$ **Groq `gpt-oss-120b`** $\to$ **NVIDIA NIM** $\to$ **Local Ollama** |
| `assembler` | **Yes** | Builds a system graph from a hypothesis using `library.search` / `describe`, then fixes it against `system.validate` errors. | **Cerebras** (Qwen/Llama large) $\to$ **Mistral Devstral** $\to$ **NVIDIA NIM** $\to$ **Groq `gpt-oss-120b`** |
| `diagnostician` | **Yes** | Reads deterministic trace summaries, trace diffs and IS metrics (holdout masked); names the node / edge / dates responsible for a failure. | **NVIDIA NIM** (Nemotron/Qwen) $\to$ **Groq `qwen3.8-27b`** $\to$ **Gemini Flash** |
| `improver` | **Yes** | Proposes exactly one graph edit (`GraphEdit` schema: param change, node add / remove / swap, rewire) grounded in a diagnosis. | **Groq `gpt-oss-120b`** $\to$ **Cerebras** $\to$ **Mistral Magistral** $\to$ **OpenRouter `:free`** |
| `library_wrapper` | No | Coding agent that wraps open-source software into SDK items, iterating on registration-gate feedback. Gates, not the model, decide acceptance. | **Mistral Devstral** $\to$ **Cerebras** (coder) $\to$ user's own coding agent over MCP |
| `item_llm` | Per item | LLM calls made inside `cost="llm"` library items via `ctx.llm` (e.g. headline classification). Cached by prompt fingerprint. | Declared per item; default **Local Ollama (`qwen3:8b`)** $\to$ **Groq `gpt-oss-20b`** |
| `context_compressor` | No | Compacts traces, logs and transcripts into small structured summaries (<1.5K tokens) before other roles read them. | **Local Ollama (`qwen3:8b`)** $\to$ **Groq `gpt-oss-20b`** |
| `review_bull` / `review_bear` / `review_moderator` | No | Bull and bear review, **on demand only**: an evidentiary review of a run requested by an agent or the user. Never a mandatory stage, never decides the gate. | Bull: **NVIDIA NIM** $\to$ **Groq**. Bear: **Cerebras** $\to$ **NIM**. Moderator: **Groq `gpt-oss-120b`** $\to$ **Gemini Flash** |
| `long_context_research` | No | SEC filings, multi-quarter earnings / macro text (>50K tokens). | **Gemini Flash** (1M context) $\to$ **OpenRouter `:free` (large ctx)** |

Legacy role IDs in `config/llm_providers.yaml` (`strategy_generation`, `improvement_analyzer`, `auditor_agent`, `intake_advisor`, `plain_verdict`, `nli_prefilter`, `connector_health`, …) map onto these or are dropped when the YAML is rewritten.

### 3.2 Key Design Upgrades in Agent Usage

1. **Strict Structured Outputs + Deterministic Execution:**
   Every critical role (`assembler`, `diagnostician`, `improver`) returns a **Pydantic-validated JSON contract**. Agents never compute Sharpe, drawdown, or gate math — deterministic Python engines do.
2. **No Persona Bloat Where Deterministic Math Works:**
   Tasks like `connector_health`, `nli_prefilter` (DeBERTa), `schema_routing`, and regime slicing (`SPY > 200 SMA`) run in pure Python / local PyTorch — zero LLM tokens wasted.
3. **TPM-Aware Routing & Context Budgets:**
   `ProviderRouter` (`engines/system/llm_router/router.py`) should enforce token-per-minute (TPM) awareness alongside RPD so Groq isn't hammered with back-to-back 4K-token prompts; `context_compressor` runs locally on Ollama or `gpt-oss-20b` to keep prompts compact.
4. **Degraded Session Guard Remains Active:**
   If any `[Critical]` role falls back to a local 8B model or fails schema validation, `session_quality` is marked `degraded` / `severely_degraded`, blocking promotion and flagging the child MLflow run.
5. **MCP Tool-First Integration:**
   Instead of wrapping Aegis agents inside bespoke UI chatboxes, expose the lab's capabilities directly as **MCP Tools** so modern reasoning models (Claude, Gemini, Cursor, Codex, Antigravity) can orchestrate Aegis as an external quantitative backtesting & auditing harness.
