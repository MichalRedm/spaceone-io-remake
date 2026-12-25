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
