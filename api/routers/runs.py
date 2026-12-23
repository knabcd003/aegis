"""Saved runs: the list, one run's graph and result, and the data on each connection. Read-only."""
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from aegis_platform.run_store import Run, RunNotFound, RunStore

router = APIRouter()
store = RunStore()


def _run(run_id: str) -> Run:
    try:
        return store.get(run_id)
    except RunNotFound as e:
        raise HTTPException(404, str(e)) from e


@router.get("")
def list_runs() -> list[dict[str, Any]]:
    return store.list()


@router.get("/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    return _run(run_id).detail()


def _answer(ask: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return ask()
    except RunNotFound as e:
        raise HTTPException(404, str(e)) from e
    except (LookupError, ValueError, OSError) as e:
        raise HTTPException(422, str(e)) from e


@router.get("/{run_id}/connections/{ref}")
def get_connection(run_id: str, ref: str, at: str | None = None, search: str = "", follow: str = "",
                   offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    run = _run(run_id)
    return _answer(lambda: run.connection(ref, at, search, offset, limit, follow))


@router.get("/{run_id}/inside")
def get_inside(run_id: str, at: str | None = None, follow: str = "") -> dict[str, Any]:
    run = _run(run_id)
    return _answer(lambda: run.inside(at, follow))


@router.get("/{run_id}/inside/{step}")
def get_step(run_id: str, step: str, at: str | None = None, follow: str = "") -> dict[str, Any]:
    run = _run(run_id)
    return _answer(lambda: run.step(step, at, follow))


@router.get("/{run_id}/picks")
def get_picks(run_id: str, everything: bool = False, offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    return _run(run_id).picks(everything, offset, limit)
