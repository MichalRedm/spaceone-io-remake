"""
Kinematics & Trajectory Utilities for Spaceone.io Analysis.
Legacy linear-drag step is deprecated in favor of `analysis.simulator` and `analysis.bridge`.
"""

from __future__ import annotations

import math
import warnings
from typing import Optional, Tuple

import numpy as np


def wrap_angle(angle: float) -> float:
    """Wraps an angle in radians into `[-pi, pi]`."""
    return (angle + math.pi) % (2.0 * math.pi) - math.pi


def simulate_discrete_step(
    pos: np.ndarray,
    vel: np.ndarray,
    thrust: np.ndarray,
    drag: float,
    dt_ms: float = 40.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    DEPRECATED: Legacy Daud.io linear-drag step.
    Use `analysis.simulator.make_remake_mirror_simulator()` or `analysis.bridge.CSharpPhysicsBridge`.
    """
    warnings.warn(
        "simulate_discrete_step models obsolete Daud.io linear drag; use analysis.simulator or analysis.bridge.",
        DeprecationWarning,
        stacklevel=2,
    )
    new_vel = (vel + thrust) * drag
    new_pos = pos + new_vel * dt_ms
    return new_pos, new_vel


def compute_trajectory_loss(
    sim_positions: np.ndarray,
    true_positions: np.ndarray,
    weights: Optional[np.ndarray] = None,
) -> float:
    """Mean Squared Error across trajectory positions."""
    diffs = sim_positions - true_positions
    squared_errors = np.sum(diffs**2, axis=-1)
    if weights is not None:
        return float(np.average(squared_errors, weights=weights))
    return float(np.mean(squared_errors))


def compute_trajectory_rmse(
    sim_positions: np.ndarray,
    true_positions: np.ndarray,
) -> float:
    """Root Mean Squared Error (RMSE) in caller's unit space."""
    return float(np.sqrt(compute_trajectory_loss(sim_positions, true_positions)))
