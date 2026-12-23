"""The Aegis server: read-only pages about pipelines and runs. It has no login, so keep it on your own computer."""
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()  # before the routers, which read their folders and keys from it

from api.routers import pipelines, runs  # noqa: E402

app = FastAPI(title="Aegis AI")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["GET"], allow_headers=["*"])


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "online"}


app.include_router(runs.router, prefix="/api/runs", tags=["Runs"])
app.include_router(pipelines.router, prefix="/api/pipelines", tags=["Pipelines"])
