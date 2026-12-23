"""The Aegis server: pages about pipelines and runs, and the chat. It has no login, so keep it on your own computer."""
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

load_dotenv()  # before the routers, which read their folders and keys from it

from api.routers import chats, pipelines, runs  # noqa: E402

app = FastAPI(title="Aegis AI")
app.add_middleware(CORSMiddleware, allow_origins=list(chats.PAGES), allow_methods=["GET", "POST"], allow_headers=["*"])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])  # refuse other names pointed at this computer


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "online"}


app.include_router(runs.router, prefix="/api/runs", tags=["Runs"])
app.include_router(pipelines.router, prefix="/api/pipelines", tags=["Pipelines"])
app.include_router(chats.router, prefix="/api/chats", tags=["Chat"])
