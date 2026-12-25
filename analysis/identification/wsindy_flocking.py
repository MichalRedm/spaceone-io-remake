"""
Weak-Form Sparse Identification of Nonlinear Dynamics for Interacting Particle Systems (WSINDy).

Uses compactly supported smooth temporal weighting phi(t) = (u * (1 - u))^2 over short windows
to suppress `int32` wire truncation noise, and solves STRidge over symmetry-preserving pairwise
repulsion, relative-velocity damping/alignment, cohesion, and target-direction relaxation basis terms.
Uses true unit aim vector `dbf` (`dbfx, dbfy`); `bft` is the perpendicular front bar and is NOT mouse position.
"""

from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np


BASIS_NAMES: tuple[str, ...] = (
    "target_vel_relax",
    "repulse_lin_22",
    "repulse_lin_30",
    "repulse_lin_38",
    "repulse_inv_r2",
    "vel_align_45",
    "centroid_cohesion_60",
)


def _compute_ship_features(
    p: np.ndarray,
    v: np.ndarray,
    dbf_vec: np.ndarray,
    v_cruise: float,
) -> np.ndarray:
    """Computes `(N, 2, K)` vector-valued basis features for one tick."""
    n = p.shape[0]
    k = len(BASIS_NAMES)
    feats = np.zeros((n, 2, k), dtype=np.float64)

    centroid = np.mean(p, axis=0)
    dbf_len = float(np.hypot(dbf_vec[0], dbf_vec[1]))
    u_target = dbf_vec / dbf_len if dbf_len > 1e-3 else np.array([1.0, 0.0])

    for i in range(n):
        # 0: target velocity relaxation (V_cruise * u_target - v_i)
        feats[i, :, 0] = v_cruise * u_target - v[i]

        for j in range(n):
            if i == j:
                continue
            r = p[i] - p[j]
            d = float(np.hypot(r[0], r[1]))
            if d < 1e-3:
                continue
            r_hat = r / d
            if d < 22.0:
                feats[i, :, 1] += (22.0 - d) * r_hat
            if d < 30.0:
                feats[i, :, 2] += (30.0 - d) * r_hat
            if d < 38.0:
                feats[i, :, 3] += (38.0 - d) * r_hat
            if 10.0 < d < 45.0:
                feats[i, :, 4] += r_hat / (d * d)
            if d < 45.0:
                feats[i, :, 5] += v[j] - v[i]

        if n >= 3:
            tc = centroid - p[i]
            dc = float(np.hypot(tc[0], tc[1]))
            if dc > 60.0:
                feats[i, :, 6] = (tc / dc) * (dc - 60.0)

    return feats


class WSINDyFlockingIdentifier:
    """Identifies parsimonious pairwise flocking laws from quantized multi-ship trajectories."""

    def __init__(
        self,
        window_len: int = 5,
        threshold: float = 0.02,
        ridge_alpha: float = 1e-4,
        max_iter: int = 10,
        mask_zoh: bool = False,
    ) -> None:
        self.window_len = max(2, int(window_len))
        self.threshold = float(threshold)
        self.ridge_alpha = float(ridge_alpha)
        self.max_iter = max(1, int(max_iter))
        self.mask_zoh = bool(mask_zoh)

    def _build_weak_system(self, slices: Sequence[dict[str, Any]]) -> tuple[np.ndarray, np.ndarray]:
        w = self.window_len
        u = (np.arange(w, dtype=np.float64) + 0.5) / float(w)
        phi = (u * (1.0 - u)) ** 2
        phi /= np.sum(phi)

        rows_theta: list[np.ndarray] = []
        rows_y: list[float] = []

        for sl in slices:
            pos = np.asarray(sl["positions"], dtype=np.float64)
            vel = np.asarray(sl["velocities"], dtype=np.float64)
            dbf = np.asarray(sl["dbf"], dtype=np.float64)
            if pos.ndim != 3 or pos.shape[0] <= w or pos.shape[1] < 2:
                continue
            t_len, n_ships, _ = pos.shape
            v_cruise = float(sl.get("v_cruise", np.median(np.hypot(vel[..., 0], vel[..., 1]))))

            # Precompute per-tick basis features and 1-tick dv.
            # Per protocol semantics, packet k's `dbf` is the server-latched unit aim direction
            # that drove transition (k-1) -> k, so `dv_all[t] = vel[t+1] - vel[t]` pairs with `dbf[t+1]`.
            dv_all = vel[1:] - vel[:-1]
            feat_all = np.stack(
                [_compute_ship_features(pos[t], vel[t], dbf[t + 1], v_cruise) for t in range(t_len - 1)],
                axis=0,
            )  # shape (T-1, N, 2, K)

            dtks = sl.get("delta_ticks")
            zoh = sl.get("is_dbf_zoh_repeat") if self.mask_zoh else None
            for t0 in range(0, (t_len - 1) - w + 1):
                if dtks is not None and any(int(dtks[t0 + m + 1]) != 1 for m in range(w)):
                    continue
                if zoh is not None and any(bool(zoh[t0 + m + 1]) for m in range(w)):
                    continue
                dv_win = np.tensordot(phi, dv_all[t0 : t0 + w], axes=([0], [0]))  # (N, 2)
                th_win = np.tensordot(phi, feat_all[t0 : t0 + w], axes=([0], [0]))  # (N, 2, K)
                for i in range(n_ships):
                    for dim in (0, 1):
                        rows_theta.append(th_win[i, dim])
                        rows_y.append(float(dv_win[i, dim]))

        if not rows_theta:
            return np.zeros((0, len(BASIS_NAMES)), dtype=np.float64), np.zeros((0,), dtype=np.float64)
        return np.vstack(rows_theta), np.asarray(rows_y, dtype=np.float64)

    def fit(self, slices: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Runs STRidge sparse regression and returns active terms, coefficients, and R^2."""
        theta, y = self._build_weak_system(slices)
        k = len(BASIS_NAMES)
        if theta.shape[0] < k:
            return {
                "samples": int(theta.shape[0]),
                "coefficients": {name: 0.0 for name in BASIS_NAMES},
                "active_terms": [],
                "r2": math.nan,
            }

        # Normalize columns before thresholding so heterogeneous scales compare fairly.
        col_norms = np.linalg.norm(theta, axis=0)
        col_norms = np.where(col_norms > 1e-9, col_norms, 1.0)
        theta_n = theta / col_norms

        def _ridge(mat: np.ndarray, rhs: np.ndarray) -> np.ndarray:
            gram = mat.T @ mat + self.ridge_alpha * np.eye(mat.shape[1])
            return np.linalg.solve(gram, mat.T @ rhs)

        xi_n = _ridge(theta_n, y)
        active = np.ones(k, dtype=bool)
        for _ in range(self.max_iter):
            # Scale-free pruning on unit-norm feature weights.
            peak = float(np.max(np.abs(xi_n))) + 1e-12
            small = np.abs(xi_n) < (self.threshold * peak)
            new_active = ~small
            if np.array_equal(new_active, active) or not np.any(new_active):
                break
            active = new_active
            xi_n = np.zeros(k, dtype=np.float64)
            xi_n[active] = _ridge(theta_n[:, active], y)

        xi = xi_n / col_norms
        # Prune near-zero unnormalized coefficients
        y_hat = theta @ xi
        ss_res = float(np.sum((y - y_hat) ** 2))
        ss_tot = float(np.sum((y - np.mean(y)) ** 2)) + 1e-12
        r2 = 1.0 - (ss_res / ss_tot)

        coeffs = {name: float(xi[idx]) for idx, name in enumerate(BASIS_NAMES)}
        active_terms = [name for name, val in coeffs.items() if abs(val) > 1e-6]
        return {
            "samples": int(theta.shape[0]),
            "coefficients": coeffs,
            "active_terms": active_terms,
            "r2": float(r2),
        }
