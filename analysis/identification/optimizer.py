"""
Two-stage lag-aware parameter optimizer:
  Stage 1: 1-step teacher-forced L-BFGS-B pre-conditioning
  Stage 2: Multi-horizon rollout & distributional refinement evaluated through wire quantization
"""

from __future__ import annotations

from typing import Callable, Sequence

import numpy as np
from scipy.optimize import differential_evolution, minimize


class ParameterOptimizer:
    """Optimizes candidate simulation parameters against clean + forward-quantized objectives."""

    def __init__(
        self,
        bounds: Sequence[tuple[float, float]],
    ) -> None:
        self.bounds = list(bounds)

    def fit_two_stage(
        self,
        stage1_loss: Callable[[np.ndarray], float],
        stage2_loss: Callable[[np.ndarray], float],
        x0: Sequence[float] | None = None,
        use_global_stage1: bool = False,
        seed: int = 42,
    ) -> dict[str, object]:
        """Runs Stage 1 (local or global) followed by Stage 2 L-BFGS-B polish."""
        if use_global_stage1 or x0 is None:
            res1 = differential_evolution(stage1_loss, bounds=self.bounds, seed=seed, maxiter=25, tol=1e-4)
            x_mid = np.asarray(res1.x, dtype=np.float64)
            loss1 = float(res1.fun)
        else:
            res1 = minimize(
                stage1_loss,
                x0=np.asarray(x0, dtype=np.float64),
                bounds=self.bounds,
                method="L-BFGS-B",
                options={"maxiter": 80, "ftol": 1e-6},
            )
            x_mid = np.asarray(res1.x, dtype=np.float64)
            loss1 = float(res1.fun)

        res2 = minimize(
            stage2_loss,
            x0=x_mid,
            bounds=self.bounds,
            method="L-BFGS-B",
            options={"maxiter": 80, "ftol": 1e-6},
        )
        return {
            "params": [float(v) for v in res2.x],
            "stage1_loss": loss1,
            "stage2_loss": float(res2.fun),
            "stage2_success": bool(res2.success),
            "stage2_nit": int(res2.nit),
        }
