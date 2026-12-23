"""Conversations with the chat agent. The only part of the server that writes anything."""
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from aegis_agents.chat_store import ChatBusy, ChatStore
from aegis_platform.run_store import RunNotFound

PAGES = ("http://localhost:5173",)


def from_our_page(origin: str | None = Header(None)) -> None:
    """Browsers say which site a request comes from. Any other website open on this computer is refused."""
    if origin not in PAGES:
        raise HTTPException(403, "Only the Aegis page can do this.")


router = APIRouter()
store = ChatStore()


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pipeline: str = Field("", max_length=200)
    run: str = Field("", max_length=200)
    step: str = Field("", max_length=200)
    decision_time: str = Field("", max_length=40)
    following: str = Field("", max_length=200)


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    page: Page = Page()
    fast: bool = False


def _do(work) -> Any:
    try:
        return work()
    except RunNotFound as e:
        raise HTTPException(404, str(e)) from e
    except ChatBusy as e:
        raise HTTPException(409, str(e)) from e


@router.get("")
def list_chats() -> list[dict[str, Any]]:
    return store.list()


@router.get("/{chat_id}")
def get_chat(chat_id: str) -> dict[str, Any]:
    return _do(lambda: store.get(chat_id))


@router.post("", dependencies=[Depends(from_our_page)])
def start_chat(m: Message) -> dict[str, Any]:
    return _do(lambda: store.get(store.send(None, m.text.strip(), m.page.model_dump(), m.fast)))


@router.post("/{chat_id}/messages", dependencies=[Depends(from_our_page)])
def send_message(chat_id: str, m: Message) -> dict[str, Any]:
    return _do(lambda: store.get(store.send(chat_id, m.text.strip(), m.page.model_dump(), m.fast)))


@router.post("/{chat_id}/drafts/{draft_id}/test", dependencies=[Depends(from_our_page)])
def test_draft(chat_id: str, draft_id: str) -> dict[str, Any]:
    _do(lambda: store.test(chat_id, draft_id))
    return store.get(chat_id)
