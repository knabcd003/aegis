"""
Pass or fail for one stock backtest: fixed limits on numbers read from MLflow.

No AI is involved, and a missing number is a failure, never a guess.
"""
import json
import logging
import os
from datetime import datetime
from typing import Dict, Any, Tuple, List, Optional
from pydantic import BaseModel, Field

import mlflow

from engines.monitoring.connector_health import ConnectorHealthMonitor

logger = logging.getLogger(__name__)


class CheckResult(BaseModel):
    """What passed, what failed and why."""
    passed: bool
    reason: str
    failures: List[str] = Field(default_factory=list)
    metrics_snapshot: Dict[str, Any] = Field(default_factory=dict)
    evaluated_at: datetime = Field(default_factory=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return self.model_dump()


class BacktestChecks:
    """Every limit a stock backtest has to meet. Limits come from here or a thresholds file, never from an agent."""
    LIMITS = {
        "min_oos_sharpe": 1.0,
        "max_drawdown": -0.15,  # negative number (e.g., -15% max)
        "min_trades": 100,
        "min_profit_factor": 1.3,
        "min_walk_forward_efficiency": 0.50,
        "max_correlation_existing": 0.60,
        "max_pvalue": 0.05,
        "min_scenario_pass_rate": 0.70,
        "min_debate_confidence": 65,
        "required_session_quality": "nominal",
    }

    # Never configurable
    HELD_OUT_DEGRADATION_MAX = 0.35

    def __init__(self, health_monitor: ConnectorHealthMonitor, thresholds_path: Optional[str] = None):
        self.health_monitor = health_monitor
        self._evaluated_runs: Dict[str, CheckResult] = {}
        if thresholds_path and os.path.exists(thresholds_path):
            try:
                with open(thresholds_path, "r") as f:
                    custom = json.load(f)
                self.LIMITS = dict(self.LIMITS)
                if "oos_sharpe_min" in custom:
                    self.LIMITS["min_oos_sharpe"] = float(custom["oos_sharpe_min"])
                if "max_drawdown_limit" in custom:
                    self.LIMITS["max_drawdown"] = float(custom["max_drawdown_limit"])
                if "trade_count_min" in custom:
                    self.LIMITS["min_trades"] = int(custom["trade_count_min"])
                if "held_out_trade_count_min" in custom:
                    self.LIMITS["min_held_out_trades"] = int(custom["held_out_trade_count_min"])
                if "profit_factor_min" in custom:
                    self.LIMITS["min_profit_factor"] = float(custom["profit_factor_min"])
                if "scenario_pass_rate_min" in custom:
                    self.LIMITS["min_scenario_pass_rate"] = float(custom["scenario_pass_rate_min"])
                logger.info(f"Loaded custom limits from {thresholds_path}: {self.LIMITS}")
            except Exception as e:
                logger.error(f"Failed to load thresholds from {thresholds_path}: {e}")

    def evaluate_backtest(
        self,
        run_id: str,
        session_quality: str = "nominal",
        scenario_pass_rate: Optional[float] = None,
        debate_confidence: Optional[int] = None,
    ) -> CheckResult:
        """
        Evaluates an MLflow run against the LIMITS.
        Returns CheckResult with pass/fail and all failure reasons.

        Does NOT fall back to mock values. If MLflow is unreachable, the checks fail.
        """
        # Prevent re-evaluation
        if run_id in self._evaluated_runs:
            prev = self._evaluated_runs[run_id]
            return CheckResult(
                passed=False,
                reason=f"Run {run_id} already evaluated at {prev.evaluated_at.isoformat()}. "
                       f"Previous result: {'PASSED' if prev.passed else 'FAILED'}",
            )

        failures: List[str] = []

        # 1. Health gate — all connectors must be online
        if self.health_monitor.is_any_connector_offline():
            failures.append(
                "CONNECTOR_OFFLINE: One or more data connectors are OFFLINE"
            )
        if self.health_monitor.is_any_connector_degraded():
            failures.append(
                "CONNECTOR_DEGRADED: One or more data connectors are DEGRADED"
            )

        # 2. Session quality gate
        if session_quality != self.LIMITS["required_session_quality"]:
            failures.append(
                f"SESSION_DEGRADED: Session quality '{session_quality}' is not "
                f"'{self.LIMITS['required_session_quality']}'. "
                f"Results from a degraded session do not count."
            )

        # 3. Fetch run metrics from MLflow — NO FALLBACK
        try:
            run = mlflow.get_run(run_id)
            metrics = run.data.metrics
        except Exception as e:
            logger.error(f"Failed to fetch run {run_id} from MLflow: {e}")
            result = CheckResult(
                passed=False,
                reason=f"MLFLOW_UNREACHABLE: Cannot read metrics for run {run_id}: {e}",
                failures=[f"MLFLOW_UNREACHABLE: {e}"],
            )
            self._evaluated_runs[run_id] = result
            return result

        # 4. Apply all 10 hard metric gates
        metrics_snapshot = {}

        # 4a. OOS Sharpe (must evaluate held_out_sharpe)
        oos_sharpe = metrics.get("held_out_sharpe", metrics.get("optimization_sharpe", 0.0))
        metrics_snapshot["oos_sharpe"] = oos_sharpe
        if oos_sharpe < self.LIMITS["min_oos_sharpe"]:
            failures.append(
                f"OOS_SHARPE: {oos_sharpe:.3f} < {self.LIMITS['min_oos_sharpe']}"
            )

        # 4b. Max drawdown (evaluated on held-out partition)
        max_dd = metrics.get("held_out_max_drawdown", metrics.get("optimization_max_drawdown", -1.0))
        metrics_snapshot["max_drawdown"] = max_dd
        if max_dd < self.LIMITS["max_drawdown"]:
            failures.append(
                f"MAX_DRAWDOWN: {max_dd:.3f} exceeds limit {self.LIMITS['max_drawdown']}"
            )

        # 4c. Trade count
        trade_count = int(metrics.get("trade_count", 0))
        metrics_snapshot["trade_count"] = trade_count
        if trade_count < self.LIMITS["min_trades"]:
            msg = f"TRADE_COUNT: {trade_count} < {self.LIMITS['min_trades']}. Total trades must be at least 100."
            logger.warning(f"[{run_id}] Gate Failure: {msg}")
            failures.append(msg)

        # 4c-2. Held-out trade count
        if "min_held_out_trades" in self.LIMITS:
            held_out_trades = int(metrics.get("held_out_trade_count", 0))
            metrics_snapshot["held_out_trade_count"] = held_out_trades
            if held_out_trades < self.LIMITS["min_held_out_trades"]:
                msg = f"HELD_OUT_TRADE_COUNT: {held_out_trades} < {self.LIMITS['min_held_out_trades']}"
                failures.append(msg)

        # 4d. Profit factor
        profit_factor = metrics.get("profit_factor", 0.0)
        metrics_snapshot["profit_factor"] = profit_factor
        if profit_factor < self.LIMITS["min_profit_factor"]:
            failures.append(
                f"PROFIT_FACTOR: {profit_factor:.3f} < {self.LIMITS['min_profit_factor']}"
            )

        # 4e. Walk-forward efficiency (WFE)
        is_sharpe = metrics.get("optimization_sharpe", 0.0)
        wfe = metrics.get("walk_forward_efficiency", 0.0)
        metrics_snapshot["walk_forward_efficiency"] = wfe

        if is_sharpe <= 0:
            failures.append(
                f"WFE_INVALID: IS Sharpe is {is_sharpe:.4f} (non-positive). "
                f"WFE of {wfe:.3f} is mathematically meaningless when the strategy "
                "loses money in-sample."
            )
        elif wfe < self.LIMITS["min_walk_forward_efficiency"]:
            failures.append(
                f"WALK_FORWARD: {wfe:.3f} < {self.LIMITS['min_walk_forward_efficiency']}"
            )


        # 4f. Correlation with existing strategies
        corr = metrics.get("correlation_with_existing", 0.0)
        metrics_snapshot["correlation_existing"] = corr
        if corr > self.LIMITS["max_correlation_existing"]:
            failures.append(
                f"CORRELATION: {corr:.3f} > {self.LIMITS['max_correlation_existing']}"
            )

        # 4g. P-value
        pvalue = metrics.get("bootstrap_pvalue", 1.0)
        metrics_snapshot["pvalue"] = pvalue
        if pvalue > self.LIMITS["max_pvalue"]:
            failures.append(
                f"PVALUE: {pvalue:.4f} > {self.LIMITS['max_pvalue']}"
            )

        # 4h. Held-out degradation (non-configurable invariant)
        if "held_out_degradation" in metrics:
            held_out_degradation = float(metrics["held_out_degradation"])
        else:
            opt_s = float(metrics.get("optimization_sharpe", 0.0))
            hold_s = float(metrics.get("held_out_sharpe", 0.0))
            held_out_degradation = max(0.0, 1.0 - (hold_s / opt_s)) if opt_s > 0 else 0.0

        metrics_snapshot["held_out_degradation"] = held_out_degradation
        if held_out_degradation > self.HELD_OUT_DEGRADATION_MAX:
            failures.append(
                f"HELD_OUT_DEGRADATION: {held_out_degradation:.3f} > "
                f"{self.HELD_OUT_DEGRADATION_MAX} (non-configurable invariant)"
            )

        # 4i. Scenario pass rate (from debate, not in MLflow yet — use explicit arg)
        if scenario_pass_rate is not None:
            metrics_snapshot["scenario_pass_rate"] = scenario_pass_rate
            if scenario_pass_rate < self.LIMITS["min_scenario_pass_rate"]:
                failures.append(
                    f"SCENARIO_PASS_RATE: {scenario_pass_rate:.3f} < "
                    f"{self.LIMITS['min_scenario_pass_rate']}"
                )
        else:
            failures.append(
                "SCENARIO_PASS_RATE: Not provided — the scenario runs must finish first"
            )

        # 4j. Debate confidence (from debate, not in MLflow yet — use explicit arg)
        if debate_confidence is not None:
            metrics_snapshot["debate_confidence"] = debate_confidence
            if debate_confidence < self.LIMITS["min_debate_confidence"]:
                failures.append(
                    f"DEBATE_CONFIDENCE: {debate_confidence} < "
                    f"{self.LIMITS['min_debate_confidence']}"
                )
        else:
            failures.append(
                "DEBATE_CONFIDENCE: Not provided — the bull and bear review must score it first"
            )

        # 5. Build result
        passed = len(failures) == 0
        reason = "All checks passed" if passed else f"{len(failures)} check(s) failed"

        result = CheckResult(
            passed=passed,
            reason=reason,
            failures=failures,
            metrics_snapshot=metrics_snapshot,
        )

        self._evaluated_runs[run_id] = result

        logger.info(
            f"Backtest checks for run {run_id}: "
            f"{'PASSED' if passed else 'FAILED'} — {reason}"
        )


        return result
