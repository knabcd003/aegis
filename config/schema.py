from typing import List, Optional, Literal, Dict, Any
from pydantic import AliasChoices, BaseModel, Field

# ---------------------------------------------------------
# Sub-Schemas
# ---------------------------------------------------------

class AssetUniverse(BaseModel):
    tickers: List[str]
    benchmark: str = "SPY"


class SignalGateConfig(BaseModel):
    type: Optional[Literal["fundamental", "technical"]] = "fundamental"
    entry: Optional[str] = None
    exit: Optional[str] = None
    fast_sma_days: int = 20
    slow_sma_days: int = 50
    earnings_revision_direction: Optional[Literal["up", "down", "flat"]] = None
    rebalance_schedule: Literal["weekly_friday_close", "twice_weekly_mon_thu_close"] = "weekly_friday_close"
    component_pipeline: List[str] = Field(default_factory=list, validation_alias=AliasChoices("component_pipeline", "vcl_pipeline"))  # second name: older saved files




class EarningsRevisionConfig(BaseModel):
    enabled: bool = False
    warn_threshold: float = 0.02


class InsiderMonitorConfig(BaseModel):
    enabled: bool = False
    cluster_window_days: int = 45


class FundamentalEngineConfig(BaseModel):
    earnings_revision: EarningsRevisionConfig
    insider_monitor: InsiderMonitorConfig


class PositionSizingConfig(BaseModel):
    capital: float
    max_position_pct: float
    method: Literal["equal_weight", "conviction_weight"] = "equal_weight"


class PromotionCriteriaConfig(BaseModel):
    held_out_sharpe_min: float = 0.85
    held_out_degradation_max: float = 0.35


class SandboxConfig(BaseModel):
    slippage_bps: int = 15
    min_hold_days: int = 5
    max_hold_days: Optional[int] = None
    stop_loss_pct: Optional[float] = None
    promotion_criteria: PromotionCriteriaConfig


class LoggingConfig(BaseModel):
    depth: Literal["minimal", "production", "debug"] = "production"


class RoutingConfig(BaseModel):
    mode: Literal["build", "eval", "live"] = "build"
    logging: LoggingConfig


class AgentConfig(BaseModel):
    enabled: bool = False
    provider: Literal["ollama", "openai", "anthropic"] = "ollama"
    model: str = "qwen3:8b"
    pipeline: List[str] = Field(default_factory=lambda: ["analyst", "risk_manager"])
    edges: Optional[Dict[str, Dict[str, str]]] = None

# ---------------------------------------------------------
# Main Schema
# ---------------------------------------------------------

class AegisConfig(BaseModel):
    config_id: str
    version: str
    asset_universe: AssetUniverse
    signal_gate: SignalGateConfig
    fundamental_engine: FundamentalEngineConfig
    agent: AgentConfig
    position_sizing: PositionSizingConfig
    sandbox: SandboxConfig
    routing: RoutingConfig
    
    # These fields are populated by ConfigManager, not the JSON
    fingerprint: Optional[str] = Field(default=None, exclude=True)
    run_id: Optional[str] = Field(default=None, exclude=True)
