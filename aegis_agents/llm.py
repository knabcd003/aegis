"""Free hosted models for agents. Only providers listed here are ever contacted.

``ask_private`` is the default and the only route for real studies: its providers say they do not
train on prompts. Models marked ``private=False`` may only be used on made-up practice markets, which
``Improver`` enforces. There is deliberately no fallback to a paid provider.
"""
from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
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

    @property
    def name(self) -> str:
        return f"{self.provider}/{self.id}"


def _groq(id_: str) -> Model:
    return Model("groq", id_, "https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", True)


def _nvidia(id_: str) -> Model:
    return Model("nvidia", id_, "https://integrate.api.nvidia.com/v1/chat/completions", "NVIDIA_API_KEY", False, 8000, 240)


#: Tried in this order. Cloudflare serves the same model as Groq, so it comes before a weaker one.
PRIVATE = (
    _groq("openai/gpt-oss-120b"),
    Model("cloudflare", "@cf/openai/gpt-oss-120b", "https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1/chat/completions",
          "CLOUDFLARE_API_TOKEN", True, 4000),
    _groq("qwen/qwen3.8-27b"),
)
#: NVIDIA's terms on prompts are unconfirmed, and OpenRouter classes its free models as training on them.
PRACTICE_ONLY = (_nvidia("nvidia/nemotron-3-ultra-550b-a55b"), _nvidia("nvidia/nemotron-3.5-lightning-30b-a3b"))
MODELS = {m.name: m for m in (*PRIVATE, *PRACTICE_ONLY)}


def _json_only(text: str) -> str:
    """Drop a reasoning preamble or code fence around the JSON."""
    text = re.sub(r"(?s)^.*</think>", "", text).strip()
    fenced = re.fullmatch(r"(?s)```(?:json)?\s*(.*?)\s*```", text)
    return fenced.group(1) if fenced else text


def _ask(models: tuple[Model, ...], messages: list[dict]) -> tuple[str, str]:
    """JSON reply from the first model that answers. Waits out per-minute limits."""
    errors = []
    for m in models:
        names = [m.key, *re.findall(r"{(\w+)}", m.url)]
        if missing := [n for n in names if not os.getenv(n)]:
            errors.append(f"{m.name}: {', '.join(missing)} not set")
            continue
        for _ in range(3):
            try:
                r = requests.post(m.url.format(**{n: os.environ[n] for n in names}), timeout=m.timeout,
                                  headers={"Authorization": f"Bearer {os.environ[m.key]}"},
                                  json={"model": m.id, "messages": messages, "temperature": 0.3, "max_tokens": m.max_tokens,
                                        "response_format": {"type": "json_object"}})
            except requests.RequestException as e:
                errors.append(f"{m.name}: {type(e).__name__}")
                break
            if r.ok:
                return _json_only(r.json()["choices"][0]["message"].get("content") or ""), m.name
            errors.append(f"{m.name}: {r.status_code} {r.text[:200]}")
            wait = float(r.headers.get("retry-after", MAX_WAIT + 1)) if r.status_code == 429 else None
            if wait is None or wait > MAX_WAIT:
                break
            logger.info("%s is at its per-minute limit; waiting %.0fs", m.name, wait)
            time.sleep(wait + 1)
    raise NoModelAvailable("; ".join(errors))


def ask_private(messages: list[dict]) -> tuple[str, str]:
    return _ask(PRIVATE, messages)


def ask_with(name: str) -> Ask:
    """Use one named model, with no fallback. For comparing models."""
    m = MODELS[name]

    def ask(messages: list[dict]) -> tuple[str, str]:
        return _ask((m,), messages)
    ask.practice_only = not m.private
    return ask
