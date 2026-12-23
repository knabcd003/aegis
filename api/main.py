import logging
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from typing import Dict, Any, Optional

# Load environment variables from .env
from fastapi.staticfiles import StaticFiles
load_dotenv()

from engines.data_ingestion.data_engine import DataEngine
from engines.data_ingestion.connectors.yfinance_connector import YFinanceConnector
from engines.monitoring.connector_health import ConnectorHealthMonitor
from engines.sentinel.state_manager import SentinelStateManager

from engines.sentinel.promotion_gate import PromotionGate

# Setup standard logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("aegis.api")

class AppState:
    """Singleton container holding instances of engine components so they don't reload on every request."""
    data_engine: Optional[DataEngine] = None
    health_monitor: Optional[ConnectorHealthMonitor] = None
    sentinel_mgr: Optional[SentinelStateManager] = None
    promotion_gate: Optional[PromotionGate] = None

state = AppState()

from api.services.user_profile import create_default_user

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI Lifespan hook.
    Initializes heavyweight AI engines when the server boots up,
    and cleanly tears them down when the server shuts down.
    """
    logger.info("Initializing Aegis AI Engines...")
    
    # Initialize DB and seed default user profile from .env
    logger.info("Initializing User Profiles and Secrets...")
    create_default_user()
    
    # Initialize Data Engine
    state.data_engine = DataEngine(data_dir="./data")
    state.data_engine.register(YFinanceConnector(), priority=1)
    
    # Initialize Health Monitor
    state.health_monitor = ConnectorHealthMonitor(state.data_engine)
    
    # Initialize Sentinel State Manager
    state.sentinel_mgr = SentinelStateManager(
        data_engine=state.data_engine,
        health_monitor=state.health_monitor
    )
    
    # Initialize Promotion Gate
    state.promotion_gate = PromotionGate(health_monitor=state.health_monitor)
    
    logger.info("Aegis AI Engines are online and ready to accept requests.")
    yield # The server is now running and accepting connections
    
    logger.info("Shutting down Aegis AI. Cleaning up connections...")
    # Any teardown logic goes here


# Initialize the main FastAPI application
app = FastAPI(
    title="Aegis AI API",
    description="The core API Layer governing the multi-agent AI quantitative framework.",
    version="2.0.0",
    lifespan=lifespan
)

# Mount static files
app.mount("/static", StaticFiles(directory="api/static"), name="static")

# Configure CORS so the React frontend can talk to this API from a different port
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000", "http://localhost:5173", "http://localhost:5174",
        "http://localhost:5175", "http://localhost:5176", "http://localhost:5177",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/health")
async def health_check() -> Dict[str, Any]:
    """Sanity check endpoint to verify the API is running."""
    return {
        "status": "online",
        "engines": {
            "data": "healthy" if state.data_engine else "offline",
            "sentinel_mgr": "healthy" if state.sentinel_mgr else "offline"
        }
    }

from api.routers import quant, analyst, mlops, stream, systems, audit, health, improvements, portfolio, openclaw, pipeline_events, intake, intake_validate, intake_confirm, budget, setup, aria, runs, pipelines

# ============================================================
# API Routers
# ============================================================
app.include_router(runs.router, prefix="/api/runs", tags=["Runs"])
app.include_router(pipelines.router, prefix="/api/pipelines", tags=["Pipelines"])
app.include_router(quant.router, prefix="/api/quant", tags=["Quant"])
app.include_router(analyst.router, prefix="/api/analyst", tags=["Analyst"])
app.include_router(stream.router, prefix="/api/ws", tags=["Streaming"])
app.include_router(mlops.router, prefix="/api/mlops", tags=["MLOps"])
app.include_router(systems.router, prefix="/api/systems", tags=["Systems"])
app.include_router(audit.router, prefix="/api/audit", tags=["Audit"])
app.include_router(health.router, prefix="/api/system-health", tags=["Health"])
app.include_router(improvements.router, prefix="/api/improvements", tags=["Improvements"])
app.include_router(portfolio.router, prefix="/api/portfolio", tags=["Portfolio"])
app.include_router(openclaw.router, prefix="/api/openclaw", tags=["OpenClaw"])
app.include_router(intake.router, prefix="/api/intake", tags=["Intake"])
app.include_router(aria.router, prefix="/api/aria", tags=["Aria"])
app.include_router(intake_validate.router, prefix="/api/intake/validate", tags=["Intake Validate"])
app.include_router(intake_confirm.router, prefix="/api/intake/confirm", tags=["Intake Confirm"])
app.include_router(budget.router, prefix="/api/budget", tags=["Budget"])
app.include_router(pipeline_events.router, prefix="/ws", tags=["Pipeline Events"])
app.include_router(setup.router, prefix="/api/setup", tags=["Setup"])
