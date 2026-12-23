"""Hosted models for agents. Only providers listed here are ever contacted.

``ask_private`` is the default and the only route for real studies: its providers say they do not
train on prompts. Models marked ``private=False`` may only be used on made-up practice markets, which
``Improver`` enforces.

Free is the normal way to work. ``ask_background`` is for loops nobody is waiting on: agents take turns,
leave a gap between calls, and wait hours if every free limit is used up. ``ask_fast`` is the only route
that spends money, and must be asked for. It stops spending once the OpenRouter key has used
``OPENROUTER_BUDGET_USD`` (default 2) in total, then carries on with the free models.
"""
from __future__ import annotations

import fcntl
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import requests

logger = logging.getLogger(__name__)

MAX_WAIT = 75  # free limits are per minute; a longer wait means the daily limit is used up

#: messages -> (reply, model used)
Ask = Callable[[list[dict]], tuple[str, str]]


class NoModelAvailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Model:
    provider: str
    id: str
    url: str
    key: str
    private: bool  # the provider says it does not train on prompts
    max_tokens: int = 2500
    timeout: int = 120
    paid: bool = False
    #: Extra fields for the request body
    extra: dict = field(default_factory=dict, hash=False)

    @property
    def name(self) -> str:
        return f"{self.provider}/{self.id}"


def _groq(id_: str) -> Model:
    return Model("groq", id_, "https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", True)


def _nvidia(id_: str) -> Model:
    return Model("nvidia", id_, "https://integrate.api.nvidia.com/v1/chat/completions", "NVIDIA_API_KEY", False, 8000, 240)


def _openrouter(id_: str, private: bool = True, max_price: tuple[float, float] | None = None) -> Model:
    """``max_price`` is dollars per million tokens in and out; giving one marks the model as paid."""
    route = {"data_collection": "deny"} if private else {}  # only providers that do not train on prompts
    if max_price:
        route["max_price"] = {"prompt": max_price[0], "completion": max_price[1]}
    return Model("openrouter", id_, "https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY", private, 12000, 240,
                 bool(max_price), {"provider": route})


#: Tried in this order. Cloudflare serves the same model as Groq, so it comes before a weaker one.
PRIVATE = (
    _groq("openai/gpt-oss-120b"),
    Model("cloudflare", "@cf/openai/gpt-oss-120b", "https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1/chat/completions",
          "CLOUDFLARE_API_TOKEN", True, 4000),
    _groq("qwen/qwen3.8-27b"),
)
#: OpenRouter's free models often answer "busy", so this is not in the default route
FREE_EXTRA = (_openrouter("z-ai/glm-5.3:free"),)
PAID = (_openrouter("deepseek/deepseek-v4.1-flash-1214", max_price=(0.3, 1.0)), _openrouter("z-ai/glm-5.3", max_price=(1.0, 3.0)))
#: NVIDIA's terms on prompts are unconfirmed, and OpenRouter classes its free models as training on them.
PRACTICE_ONLY = (_nvidia("nvidia/nemotron-3-ultra-550b-a55b"), _nvidia("nvidia/nemotron-3.5-lightning-30b-a3b"))
MODELS = {m.name: m for m in (*PRIVATE, *FREE_EXTRA, *PAID, *PRACTICE_ONLY)}


def _json_only(text: str) -> str:
    """Drop a reasoning preamble or code fence around the JSON."""
    text = re.sub(r"(?s)^.*</think>", "", text).strip()
    fenced = re.fullmatch(r"(?s)```(?:json)?\s*(.*?)\s*```", text)
    return fenced.group(1) if fenced else text


def budget() -> float:
    return float(os.getenv("OPENROUTER_BUDGET_USD", "2"))


def openrouter_usage() -> dict:
    """What the key has spent in dollars, and today's free requests."""
    r = requests.get("https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"}, timeout=30)
    r.raise_for_status()
    return r.json()["data"]


def _missing(m: Model) -> list[str]:
    return [n for n in (m.key, *re.findall(r"{(\w+)}", m.url)) if not os.getenv(n)]


def _ask(models: tuple[Model, ...], messages: list[dict], max_wait: float = MAX_WAIT) -> tuple[str, str]:
    """JSON reply from the first model that answers. Waits out per-minute limits."""
    errors = []
    for m in models:
        if missing := _missing(m):
            errors.append(f"{m.name}: {', '.join(missing)} not set")
            continue
        for _ in range(3):
            try:
                if m.paid and openrouter_usage()["usage"] >= budget():
                    errors.append(f"{m.name}: spending cap reached")
                    break
                r = requests.post(m.url.format(**os.environ), timeout=m.timeout,
                                  headers={"Authorization": f"Bearer {os.environ[m.key]}"},
                                  json={"model": m.id, "messages": messages, "temperature": 0.3, "max_tokens": m.max_tokens,
                                        "response_format": {"type": "json_object"}, **m.extra})
            except requests.RequestException as e:
                errors.append(f"{m.name}: {type(e).__name__}")
                break
            if r.ok:
                return _json_only(r.json()["choices"][0]["message"].get("content") or ""), m.name
            errors.append(f"{m.name}: {r.status_code} {r.text[:200]}")
            wait = float(r.headers.get("retry-after", MAX_WAIT + 1)) if r.status_code == 429 else None
            if wait is None or wait > max_wait:
                break
            logger.info("%s is at its per-minute limit; waiting %.0fs", m.name, wait)
            time.sleep(wait + 1)
    raise NoModelAvailable("; ".join(errors))


def ask_private(messages: list[dict]) -> tuple[str, str]:
    """Free models, waiting out per-minute limits only."""
    return _ask(PRIVATE, messages)


def ask_chat(messages: list[dict]) -> tuple[str, str]:
    """Free models, for someone who is waiting: moves on to the next model instead of waiting out a limit."""
    try:
        return _ask(PRIVATE, messages, max_wait=5)
    except NoModelAvailable:
        return ask_private(messages)


def ask_fast(messages: list[dict]) -> tuple[str, str]:
    """Spends money: DeepSeek first, then the free models."""
    return _ask((PAID[0], *PRIVATE), messages)


#: Seconds between two background calls, across every agent on this computer
GAP = 30
#: Waits when all free models are used up, in seconds. The last one repeats.
WAITS = (300, 900, 1800, 3600)
PATIENCE = 26 * 3600  # long enough for any daily limit to reset
TURN = Path(tempfile.gettempdir()) / "aegis-agent-turn"


def _take_turn() -> None:
    """Return once it is this agent's turn, at least GAP seconds after the last background call began."""
    with open(TURN, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        last = float(f.read() or 0)
        time.sleep(min(max(0.0, last + GAP - time.time()), GAP))
        f.seek(0)
        f.truncate()
        f.write(str(time.time()))


def ask_background(messages: list[dict]) -> tuple[str, str]:
    """Free models only, however long it takes (up to PATIENCE)."""
    models = (*PRIVATE, *FREE_EXTRA)
    if all(_missing(m) for m in models):
        return _ask(models, messages)  # nothing to wait for: raises, naming the missing keys
    waited = tries = 0
    while True:
        _take_turn()
        try:
            return _ask(models, messages)
        except NoModelAvailable:
            wait = WAITS[min(tries, len(WAITS) - 1)]
            if waited + wait > PATIENCE:
                raise
            logger.warning("Every free model is used up or down; trying again in %d minutes", wait // 60)
            time.sleep(wait)
            waited, tries = waited + wait, tries + 1


def ask_with(name: str) -> Ask:
    """Use one named model, with no fallback. For comparing models."""
    m = MODELS[name]

    def ask(messages: list[dict]) -> tuple[str, str]:
        return _ask((m,), messages)
    ask.practice_only = not m.private
    return ask
