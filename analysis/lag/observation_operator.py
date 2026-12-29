"""
Forward observation channel mapping clean server physics states through:
  1. Original `0x10` wire `int32` truncation quantization.
  2. Original WASM client backward interpolation (`INTERP_TIME = 100 ms`) under variable arrival jitter.
  3. Remake client forward dead-reckoning (`interpolator.ts`) under variable arrival jitter.
"""

from __future__ import annotations

import numpy as np


class ForwardObservationOperator:
    """Projects clean fixed-tick server states into packet-space or 60 FPS rendered space."""

    @staticmethod
    def quantize_wire_state(
        positions: np.ndarray,
        velocities: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Applies exact C++/int32 truncation semantics matching original `0x10` wire format."""
        return np.trunc(np.asarray(positions, dtype=np.float64)), np.trunc(
            np.asarray(velocities, dtype=np.float64)
        )

    @staticmethod
    def render_original_client_timeline(
        positions: np.ndarray,
        arrival_times_ms: np.ndarray,
        sample_times_ms: np.ndarray,
        interp_ms: float = 100.0,
    ) -> np.ndarray:
        """
        Models original Spaceone.io WASM ship rendering: linear interpolation between bracketed
        received snapshots evaluated at `t_render = sample_time - interp_ms`.

        Args:
            positions: shape `(T, ...)` server entity positions.
            arrival_times_ms: shape `(T,)` monotonic client arrival times in ms.
            sample_times_ms: shape `(M,)` render frame timestamps (e.g. 60 Hz).
        """
        pos = np.asarray(positions, dtype=np.float64)
        arr = np.asarray(arrival_times_ms, dtype=np.float64)
        samples = np.asarray(sample_times_ms, dtype=np.float64)

        if pos.shape[0] == 0 or samples.shape[0] == 0:
            return np.zeros((samples.shape[0],) + pos.shape[1:], dtype=np.float64)
        if pos.shape[0] == 1:
            return np.repeat(pos[:1], samples.shape[0], axis=0)

        out = np.empty((samples.shape[0],) + pos.shape[1:], dtype=np.float64)
        for m, t in enumerate(samples):
            t_eval = t - interp_ms
            idx = int(np.searchsorted(arr, t_eval, side="right")) - 1
            if idx < 0:
                out[m] = pos[0]
            elif idx >= len(arr) - 1:
                out[m] = pos[-1]
            else:
                dt = arr[idx + 1] - arr[idx]
                alpha = 0.0 if dt <= 1e-9 else float(np.clip((t_eval - arr[idx]) / dt, 0.0, 1.0))
                out[m] = pos[idx] * (1.0 - alpha) + pos[idx + 1] * alpha
        return out

    @staticmethod
    def render_original_cell_cpp_timeline(
        positions: np.ndarray,
        arrival_times_ms: np.ndarray,
        sample_times_ms: np.ndarray,
        interp_ms: float = 100.0,
    ) -> np.ndarray:
        """
        Exact mirror of `Cell.cpp` (`UpdatePos`, `Update`, constructor) recursive EMA interpolation:
          - On cell birth (`arr[0]`), `m_fOld = m_fNew = pos[0]`, `m_fUpdateTime = 0.0`.
          - On each subsequent arrival `arr[k]`, `UpdatePos()` blends `alpha = clip((arr[k] - upd_t) / interp_ms, 0, 1)`,
            sets `m_fOld = m_fPos`, `m_fNew = pos[k]`, `upd_t = arr[k]`.
          - At sample time `t >= arr[0]`, evaluates `alpha = clip((t - upd_t) / interp_ms, 0, 1)`.
          - Samples strictly before `arr[0]` emit `NaN` (entity does not yet exist).
        """
        pos = np.asarray(positions, dtype=np.float64)
        arr = np.asarray(arrival_times_ms, dtype=np.float64)
        samples = np.asarray(sample_times_ms, dtype=np.float64)

        out = np.full((samples.shape[0],) + pos.shape[1:], np.nan, dtype=np.float64)
        if pos.shape[0] == 0 or arr.shape[0] == 0 or samples.shape[0] == 0:
            return out

        inv_interp = 1.0 / max(1e-9, float(interp_ms))
        n_pkts = min(pos.shape[0], arr.shape[0])
        old_p: np.ndarray | None = None
        new_p: np.ndarray | None = None
        upd_t = 0.0
        k = 0

        for m, t in enumerate(samples):
            t_f = float(t)
            while k < n_pkts and float(arr[k]) <= t_f + 1e-9:
                arr_t = float(arr[k])
                if old_p is None:
                    old_p = pos[k].copy()
                    new_p = pos[k].copy()
                    upd_t = 0.0
                else:
                    alpha_u = float(np.clip((arr_t - upd_t) * inv_interp, 0.0, 1.0))
                    cur_p = alpha_u * (new_p - old_p) + old_p
                    old_p = cur_p
                    new_p = pos[k].copy()
                    upd_t = arr_t
                k += 1
            if old_p is not None and new_p is not None:
                alpha = float(np.clip((t_f - upd_t) * inv_interp, 0.0, 1.0))
                out[m] = alpha * (new_p - old_p) + old_p
        return out

    @staticmethod
    def render_remake_client_timeline(
        orig_positions: np.ndarray,
        momentums_per_ms: np.ndarray,
        def_times_ms: np.ndarray,
        arrival_times_ms: np.ndarray,
        sample_times_ms: np.ndarray,
    ) -> np.ndarray:
        """
        Models Remake `interpolator.ts`: forward dead-reckoning using the latest snapshot
        received on or before `sample_time` (`pos = orig_pos + (t - def_time) * momentum`).
        """
        orig = np.asarray(orig_positions, dtype=np.float64)
        mom = np.asarray(momentums_per_ms, dtype=np.float64)
        defs = np.asarray(def_times_ms, dtype=np.float64)
        arr = np.asarray(arrival_times_ms, dtype=np.float64)
        samples = np.asarray(sample_times_ms, dtype=np.float64)

        if orig.shape[0] == 0 or samples.shape[0] == 0:
            return np.zeros((samples.shape[0],) + orig.shape[1:], dtype=np.float64)

        out = np.empty((samples.shape[0],) + orig.shape[1:], dtype=np.float64)
        for m, t in enumerate(samples):
            idx = int(np.searchsorted(arr, t, side="right")) - 1
            idx = max(0, min(idx, orig.shape[0] - 1))
            dt = max(0.0, float(t - defs[idx]))
            out[m] = orig[idx] + mom[idx] * dt
        return out
