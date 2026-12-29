"""
Katz et al. (2011) / Lukeman et al. (2010) anisotropic moving-frame force maps.

Projects each ship's 1-tick velocity change `(dv_par, dv_perp)` into its own moving frame
binned by neighbor relative coordinates `(dx_par, dx_perp)` to separate front/back speed
modulation (critical for spawn shootback) from lateral repulsion.
"""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np


def compute_anisotropic_force_maps(
    slices: Sequence[dict[str, Any]],
    grid_bins: int = 12,
    max_range: float = 80.0,
) -> dict[str, Any]:
    """
    Aggregates moving-frame pairwise interaction force maps across contiguous 1-tick frames.
    Each slice dict provides `positions` `(T, N, 2)`, `velocities` `(T, N, 2)`, and optional `delta_ticks`.
    """
    counts = np.zeros((grid_bins, grid_bins), dtype=np.int64)
    sum_par = np.zeros((grid_bins, grid_bins), dtype=np.float64)
    sum_perp = np.zeros((grid_bins, grid_bins), dtype=np.float64)
    edges = np.linspace(-max_range, max_range, grid_bins + 1)
    bin_w = (2.0 * max_range) / grid_bins
    total_samples = 0

    for sl in slices:
        pos = np.asarray(sl["positions"], dtype=np.float64)
        vel = np.asarray(sl["velocities"], dtype=np.float64)
        dtks = sl.get("delta_ticks")
        if pos.ndim != 3 or pos.shape[0] < 2 or pos.shape[1] < 2:
            continue
        t_len, n_ships, _ = pos.shape
        for t in range(t_len - 1):
            if dtks is not None and int(dtks[t + 1]) != 1:
                continue
            p0 = pos[t]
            v0 = vel[t]
            dv = vel[t + 1] - v0
            for i in range(n_ships):
                spd = float(np.hypot(v0[i, 0], v0[i, 1]))
                if spd < 1e-3:
                    continue
                fwd = v0[i] / spd
                perp = np.array([-fwd[1], fwd[0]])
                dv_par = float(np.dot(dv[i], fwd))
                dv_perp = float(np.dot(dv[i], perp))
                for j in range(n_ships):
                    if i == j:
                        continue
                    rel = p0[j] - p0[i]
                    dx_par = float(np.dot(rel, fwd))
                    dx_perp = float(np.dot(rel, perp))
                    if abs(dx_par) >= max_range or abs(dx_perp) >= max_range:
                        continue
                    bi = int((dx_par + max_range) / bin_w)
                    bj = int((dx_perp + max_range) / bin_w)
                    if 0 <= bi < grid_bins and 0 <= bj < grid_bins:
                        counts[bi, bj] += 1
                        sum_par[bi, bj] += dv_par
                        sum_perp[bi, bj] += dv_perp
                        total_samples += 1

    dv_par_map = np.divide(sum_par, counts, out=np.full_like(sum_par, np.nan), where=counts > 0)
    dv_perp_map = np.divide(sum_perp, counts, out=np.full_like(sum_perp, np.nan), where=counts > 0)

    return {
        "sample_count": total_samples,
        "edges": edges,
        "counts": counts,
        "dv_parallel": dv_par_map,
        "dv_perp": dv_perp_map,
    }
