"""Free hosted models for agents. Only providers listed here are ever contacted.

Groq is the only one listed: it does not train on prompts, and studies can describe private
projects. There is deliberately no fallback to a paid provider or to one that trains on prompts.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Callable

import requests

logger = logging.getLogger(__name__)

URL = "https://api.groq.com/openai/v1/chat/completions"
KEY = "GROQ_API_KEY"
MODELS = ("openai/gpt-oss-120b", "qwen/qwen3.8-27b")
MAX_WAIT = 75  # free limits are per minute; a longer wait means the daily limit is used up

#: messages -> (reply, model used)
Ask = Callable[[list[dict]], tuple[str, str]]


class NoModelAvailable(RuntimeError):
    pass


def ask_groq(messages: list[dict], max_tokens: int = 2500) -> tuple[str, str]:
    """JSON reply from the first model that answers. Waits out per-minute limits."""
    key = os.getenv(KEY)
    if not key:
        raise NoModelAvailable(f"{KEY} is not set")
    errors = []
    for model in MODELS:
        for _ in range(3):
            try:
                r = requests.post(URL, headers={"Authorization": f"Bearer {key}"}, timeout=120, json={
                    "model": model, "messages": messages, "temperature": 0.3, "max_completion_tokens": max_tokens,
                    "response_format": {"type": "json_object"}})
            except requests.RequestException as e:
                errors.append(f"{model}: {type(e).__name__}")
                break
            if r.ok:
                return r.json()["choices"][0]["message"]["content"] or "", model
            errors.append(f"{model}: {r.status_code} {r.text[:200]}")
            wait = float(r.headers.get("retry-after", MAX_WAIT + 1)) if r.status_code == 429 else None
            if wait is None or wait > MAX_WAIT:
                break
            logger.info("%s is at its per-minute limit; waiting %.0fs", model, wait)
            time.sleep(wait + 1)
    raise NoModelAvailable("; ".join(errors))
