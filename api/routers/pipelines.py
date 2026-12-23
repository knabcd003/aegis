"""Pipelines and their dashboards, and what the agents have used. Read-only."""
import time
from typing import Any

import requests
from fastapi import APIRouter, HTTPException

from aegis_agents import llm
from aegis_platform.pipelines import Pipeline, PipelineStore
from aegis_platform.run_store import RunNotFound

router = APIRouter()
store = PipelineStore()
_agents: tuple[float, dict[str, Any]] = (0.0, {})


def _pipeline(name: str) -> Pipeline:
    try:
        return store.get(name)
    except RunNotFound as e:
        raise HTTPException(404, str(e)) from e


@router.get("")
def overview() -> dict[str, Any]:
    return {"pipelines": store.list(), "activity": store.activity()}


@router.get("/-/agents")
def agents() -> dict[str, Any]:
    """Models in use and money spent. Asks OpenRouter at most once a minute."""
    global _agents
    if time.time() - _agents[0] > 60:
        ready = lambda models: [m.name for m in models if not llm._missing(m)]
        out: dict[str, Any] = {"free_models": ready(llm.PRIVATE), "paid_model": next(iter(ready(llm.PAID)), None), "budget": llm.budget(), "spent": None}
        if out["paid_model"]:
            try:
                out["spent"] = llm.openrouter_usage()["usage"]
            except (requests.RequestException, KeyError):
                pass  # shown as unknown
        _agents = (time.time(), out)
    return _agents[1]


@router.get("/-/connections")
def connections() -> list[dict[str, Any]]:
    """Every AI model the agents may use, and whether its key is set. Never returns a key."""
    use = [*((m, "Default, free") for m in llm.PRIVATE), *((m, "Backup, free") for m in llm.FREE_EXTRA), *((m, "Only when you ask for speed, paid") for m in llm.PAID),
           *((m, "Practice only, free") for m in llm.PRACTICE_ONLY)]
    return [{"provider": m.provider, "model": m.id.split("/")[-1], "use": text, "missing": llm._missing(m)} for m, text in use]


@router.get("/{name}")
def get_pipeline(name: str) -> dict[str, Any]:
    return _pipeline(name).detail()


@router.get("/{name}/data")
def get_data(name: str) -> list[dict[str, Any]]:
    return _pipeline(name).data()
