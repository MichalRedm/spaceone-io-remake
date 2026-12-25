"""Layered game-feel, collective-motion, and innovation-based evaluation scorecard."""

from .scorecard import (
    compute_angular_chatter_rate,
    compute_innovation_aic_bic,
    compute_rendered_60fps_rmse_mvw,
    compute_spawn_shootback_curve_error,
    compute_swarm_dynamics_metrics,
    compute_swarm_structure_metrics,
    compute_turn_phase_lag_ms,
    evaluate_scorecard,
    evaluate_scorecard_variable_n,
)

__all__ = [
    "compute_angular_chatter_rate",
    "compute_innovation_aic_bic",
    "compute_rendered_60fps_rmse_mvw",
    "compute_spawn_shootback_curve_error",
    "compute_swarm_dynamics_metrics",
    "compute_swarm_structure_metrics",
    "compute_turn_phase_lag_ms",
    "evaluate_scorecard",
    "evaluate_scorecard_variable_n",
]
