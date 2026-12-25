"""
Layered evaluation scorecard replacing naive index-paired L2 loss:
  1. 1-step teacher-forced velocity innovations & valid whitened AIC/BIC
  2. Multi-horizon open-loop centroid rollouts (H = 1, 5, 10, 25 ticks)
  3. Permutation-invariant collective structure (Wasserstein-1 on RDF g(r), NN dist, aspect ratio)
  4. Internal swarm liveliness (speed CV & heading dispersion)
  5. Smoothness & game-feel responsiveness (angular chatter rate, turn phase lag, 60 FPS rendered RMSE)
  6. Spawn shootback longitudinal offset & velocity-ratio curve error (k = 0..8)
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.stats import wasserstein_distance

from analysis.lag.observation_operator import ForwardObservationOperator
from analysis.units.coordinate_scaler import CoordinateScaler, UnitSpace


def _wrap_array(angles: np.ndarray) -> np.ndarray:
    return (angles + np.pi) % (2.0 * np.pi) - np.pi


def _pairwise_distances_and_nn(positions: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Extracts all upper-triangle pairwise distances and per-ship nearest-neighbor distances."""
    all_dists: list[np.ndarray] = []
    nn_dists: list[np.ndarray] = []
    if positions.ndim != 3 or positions.shape[1] < 2:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64)
    n = positions.shape[1]
    tri_i, tri_j = np.triu_indices(n, k=1)
    for t in range(positions.shape[0]):
        p = positions[t]
        diff = p[:, None, :] - p[None, :, :]
        dmat = np.sqrt(np.sum(diff * diff, axis=-1))
        all_dists.append(dmat[tri_i, tri_j])
        np.fill_diagonal(dmat, np.inf)
        nn_dists.append(np.min(dmat, axis=1))
    return (
        np.concatenate(all_dists) if all_dists else np.array([], dtype=np.float64),
        np.concatenate(nn_dists) if nn_dists else np.array([], dtype=np.float64),
    )


def _aspect_ratios(positions: np.ndarray, velocities: np.ndarray | None = None) -> np.ndarray:
    if positions.ndim != 3 or positions.shape[1] < 3:
        return np.array([], dtype=np.float64)
    ratios: list[float] = []
    for t in range(positions.shape[0]):
        p = positions[t]
        c = np.mean(p, axis=0)
        rel = p - c
        if velocities is not None and velocities.shape == positions.shape:
            mv = np.mean(velocities[t], axis=0)
            spd = float(np.linalg.norm(mv))
            if spd > 1e-4:
                fwd = mv / spd
            else:
                fwd = np.array([1.0, 0.0])
        else:
            fwd = np.array([1.0, 0.0])
        perp = np.array([-fwd[1], fwd[0]])
        s_par = float(np.std(rel @ fwd))
        s_perp = float(np.std(rel @ perp))
        if s_perp > 1e-3:
            ratios.append(s_par / s_perp)
    return np.asarray(ratios, dtype=np.float64)


def compute_swarm_structure_metrics(
    orig_positions: np.ndarray,
    sim_positions: np.ndarray,
    collision_threshold: float = 20.0,
    orig_velocities: np.ndarray | None = None,
    sim_velocities: np.ndarray | None = None,
) -> dict[str, float]:
    """Computes permutation-invariant Wasserstein-1 distances on RDF, NN spacing, and aspect ratio."""
    o_pair, o_nn = _pairwise_distances_and_nn(np.asarray(orig_positions, dtype=np.float64))
    s_pair, s_nn = _pairwise_distances_and_nn(np.asarray(sim_positions, dtype=np.float64))

    rdf_w1 = float(wasserstein_distance(o_pair, s_pair)) if (len(o_pair) > 0 and len(s_pair) > 0) else math.nan
    nn_w1 = float(wasserstein_distance(o_nn, s_nn)) if (len(o_nn) > 0 and len(s_nn) > 0) else math.nan
    overlap_rate = float(np.mean(s_nn < collision_threshold)) if len(s_nn) > 0 else math.nan
    orig_overlap_rate = float(np.mean(o_nn < collision_threshold)) if len(o_nn) > 0 else math.nan

    o_ar = _aspect_ratios(np.asarray(orig_positions, dtype=np.float64), orig_velocities)
    s_ar = _aspect_ratios(np.asarray(sim_positions, dtype=np.float64), sim_velocities)
    ar_w1 = float(wasserstein_distance(o_ar, s_ar)) if (len(o_ar) > 0 and len(s_ar) > 0) else math.nan

    return {
        "rdf_wasserstein": rdf_w1,
        "nn_dist_wasserstein": nn_w1,
        "aspect_ratio_wasserstein": ar_w1,
        "overlap_violation_rate": overlap_rate,
        "orig_overlap_violation_rate": orig_overlap_rate,
    }


def compute_swarm_dynamics_metrics(
    orig_velocities: np.ndarray,
    sim_velocities: np.ndarray,
) -> dict[str, float]:
    """Measures internal speed coefficient of variation (CV) and heading dispersion (deg)."""

    def _stats(vels: np.ndarray) -> tuple[float, float]:
        if vels.ndim != 3 or vels.shape[0] == 0 or vels.shape[1] < 2:
            return math.nan, math.nan
        cvs: list[float] = []
        hstds: list[float] = []
        for t in range(vels.shape[0]):
            v = vels[t]
            spds = np.hypot(v[:, 0], v[:, 1])
            mean_spd = float(np.mean(spds))
            if mean_spd > 1e-4:
                cvs.append(float(np.std(spds) / mean_spd))
            valid = spds > 1e-3
            if np.sum(valid) >= 2:
                angs = np.arctan2(v[valid, 1], v[valid, 0])
                mean_ang = float(np.arctan2(np.mean(np.sin(angs)), np.mean(np.cos(angs))))
                diffs = _wrap_array(angs - mean_ang)
                hstds.append(float(np.degrees(np.std(diffs))))
        return (
            float(np.mean(cvs)) if cvs else math.nan,
            float(np.mean(hstds)) if hstds else math.nan,
        )

    o_cv, o_hstd = _stats(np.asarray(orig_velocities, dtype=np.float64))
    s_cv, s_hstd = _stats(np.asarray(sim_velocities, dtype=np.float64))
    return {
        "speed_cv_orig": o_cv,
        "speed_cv_sim": s_cv,
        "speed_cv_abs_error": abs(s_cv - o_cv) if (math.isfinite(o_cv) and math.isfinite(s_cv)) else math.nan,
        "heading_std_orig_deg": o_hstd,
        "heading_std_sim_deg": s_hstd,
        "heading_std_abs_error": abs(s_hstd - o_hstd)
        if (math.isfinite(o_hstd) and math.isfinite(s_hstd))
        else math.nan,
    }


def compute_angular_chatter_rate(headings_rad: np.ndarray) -> float:
    """
    Quantifies high-frequency steering chatter: mean magnitude of second angular difference
    weighted by sign-flip reversal indicator `1[dtheta_t * dtheta_{t-1} < 0]`.
    """
    ang = np.asarray(headings_rad, dtype=np.float64)
    if ang.size < 3:
        return math.nan
    d1 = _wrap_array(np.diff(ang))
    d2 = np.abs(_wrap_array(np.diff(d1)))
    flips = (d1[1:] * d1[:-1]) < 0.0
    return float(np.mean(d2 * flips.astype(np.float64)))


def compute_turn_phase_lag_ms(
    input_angles_rad: np.ndarray,
    velocity_angles_rad: np.ndarray,
    tick_ms: float = 40.0,
    max_lag_ticks: int = 12,
) -> float:
    """Estimates cross-correlation lag (ms) between input turn rate and realized velocity turn rate."""
    u = _wrap_array(np.diff(np.asarray(input_angles_rad, dtype=np.float64)))
    v = _wrap_array(np.diff(np.asarray(velocity_angles_rad, dtype=np.float64)))
    if len(u) < 4 or len(v) < 4 or np.std(u) < 1e-6 or np.std(v) < 1e-6:
        return math.nan
    u_n = (u - np.mean(u)) / (np.std(u) + 1e-12)
    v_n = (v - np.mean(v)) / (np.std(v) + 1e-12)
    n = min(len(u_n), len(v_n))
    u_n = u_n[:n]
    v_n = v_n[:n]
    best_lag = 0
    best_corr = -1e18
    for lag in range(0, min(max_lag_ticks, n - 2) + 1):
        corr = float(np.mean(u_n[: n - lag] * v_n[lag:]))
        if corr > best_corr:
            best_corr = corr
            best_lag = lag
    return float(best_lag * tick_ms)


def compute_innovation_aic_bic(
    innovations_1step: np.ndarray,
    k_params: int,
) -> tuple[float, float]:
    """
    Valid Ljung PEM AIC/BIC computed strictly on whitened 1-step prediction innovations
    (never on autocorrelated open-loop integrated positions).
    """
    err = np.asarray(innovations_1step, dtype=np.float64).ravel()
    err = err[np.isfinite(err)]
    n = err.size
    if n == 0:
        return math.nan, math.nan
    mse = max(float(np.mean(err * err)), 1e-9)
    aic = 2.0 * k_params + n * math.log(mse)
    bic = k_params * math.log(max(n, 2)) + n * math.log(mse)
    return float(aic), float(bic)


def compute_spawn_shootback_curve_error(
    orig_long_offset: np.ndarray,
    orig_v_ratio: np.ndarray,
    sim_long_offset: np.ndarray,
    sim_v_ratio: np.ndarray,
) -> dict[str, float]:
    """Compares tick-aligned newborn longitudinal offset & velocity ratio curves (k = 0..8)."""
    ol = np.asarray(orig_long_offset, dtype=np.float64)
    sl = np.asarray(sim_long_offset, dtype=np.float64)
    ov = np.asarray(orig_v_ratio, dtype=np.float64)
    sv = np.asarray(sim_v_ratio, dtype=np.float64)
    m_l = min(len(ol), len(sl))
    m_v = min(len(ov), len(sv))
    return {
        "spawn_long_offset_rmse": float(np.sqrt(np.mean((sl[:m_l] - ol[:m_l]) ** 2))) if m_l > 0 else math.nan,
        "spawn_v_ratio_rmse": float(np.sqrt(np.mean((sv[:m_v] - ov[:m_v]) ** 2))) if m_v > 0 else math.nan,
    }


def compute_rendered_60fps_rmse_mvw(
    orig_positions: np.ndarray,
    orig_arrival_ms: np.ndarray,
    sim_positions: np.ndarray,
    sim_velocities_per_tick: np.ndarray,
    sim_arrival_ms: np.ndarray,
    tick_ms: float = 40.0,
    fps: float = 60.0,
    interp_ms: float = 100.0,
    scaler: CoordinateScaler | None = None,
    space: UnitSpace = UnitSpace.ORIGINAL_PX,
    fleet_size: int = 1,
) -> float:
    """
    Computes perceptual 60 FPS centroid trajectory RMSE in milliviewport-widths (mVW) after
    passing original through WASM backward interpolation (`interp_ms`) and remake through
    forward dead-reckoning (`interpolator.ts`).
    """
    op = np.asarray(orig_positions, dtype=np.float64)
    sp = np.asarray(sim_positions, dtype=np.float64)
    sv = np.asarray(sim_velocities_per_tick, dtype=np.float64)
    oa = np.asarray(orig_arrival_ms, dtype=np.float64)
    sa = np.asarray(sim_arrival_ms, dtype=np.float64)

    if op.ndim < 2 or sp.ndim < 2 or op.shape[0] < 2 or sp.shape[0] < 2:
        return math.nan
    o_cent = np.mean(op, axis=1) if op.ndim == 3 else op
    s_cent = np.mean(sp, axis=1) if sp.ndim == 3 else sp
    sv_cent = (np.mean(sv, axis=1) if sv.ndim == 3 else sv) / max(1e-6, tick_ms)

    t_start = max(float(oa[0]), float(sa[0]))
    t_end = min(float(oa[-1]), float(sa[-1]))
    if t_end <= t_start:
        return math.nan
    dt_frame = 1000.0 / max(1.0, fps)
    sample_times = np.arange(t_start, t_end, dt_frame, dtype=np.float64)
    if sample_times.size < 2:
        return math.nan

    o_rendered = ForwardObservationOperator.render_original_client_timeline(
        o_cent, oa, sample_times, interp_ms=interp_ms
    )
    s_rendered = ForwardObservationOperator.render_remake_client_timeline(
        s_cent, sv_cent, sa, sa, sample_times
    )
    diff = s_rendered - o_rendered
    rmse = float(np.sqrt(np.mean(np.sum(diff * diff, axis=-1))))
    conv = scaler or CoordinateScaler()
    return conv.to_mvw(rmse, space, fleet_size=fleet_size)


def evaluate_scorecard(
    orig_positions: np.ndarray,
    orig_velocities: np.ndarray,
    sim_positions: np.ndarray,
    sim_velocities: np.ndarray,
    bft_angles: np.ndarray | None = None,
    valid_step_mask: np.ndarray | None = None,
    k_params: int = 0,
    collision_threshold: float = 20.0,
    tick_ms: float = 40.0,
    orig_arrival_ms: np.ndarray | None = None,
    sim_arrival_ms: np.ndarray | None = None,
    scaler: CoordinateScaler | None = None,
    space: UnitSpace = UnitSpace.ORIGINAL_PX,
) -> dict[str, Any]:
    """Computes the complete layered physics fidelity scorecard safely (NaN-tolerant)."""
    op = np.asarray(orig_positions, dtype=np.float64)
    ov = np.asarray(orig_velocities, dtype=np.float64)
    sp = np.asarray(sim_positions, dtype=np.float64)
    sv = np.asarray(sim_velocities, dtype=np.float64)

    t_len = min(op.shape[0], sp.shape[0]) if (op.ndim == 3 and sp.ndim == 3) else 0
    if t_len < 2 or op.shape[1] == 0 or sp.shape[1] == 0:
        return {"valid": False, "reason": "Insufficient frames or ships for evaluation."}

    op = op[:t_len]
    ov = ov[:t_len]
    sp = sp[:t_len]
    sv = sv[:t_len]

    # 1. Centroid rollout RMSE at canonical horizons
    o_cent = np.mean(op, axis=1)
    s_cent = np.mean(sp, axis=1)
    horizons: dict[str, float] = {}
    for h in (1, 5, 10, 25):
        if t_len > h:
            err = s_cent[: h + 1] - o_cent[: h + 1]
            horizons[f"centroid_rmse_h{h}"] = float(np.sqrt(np.mean(np.sum(err * err, axis=-1))))
        else:
            horizons[f"centroid_rmse_h{h}"] = math.nan

    # 2. 1-step centroid velocity innovations & AIC/BIC
    o_cv = np.mean(ov, axis=1)
    s_cv = np.mean(sv, axis=1)
    if valid_step_mask is not None and len(valid_step_mask) >= t_len:
        mask = np.asarray(valid_step_mask[:t_len], dtype=bool)
    else:
        mask = np.ones(t_len, dtype=bool)
    vel_diff = s_cv[mask] - o_cv[mask]
    vel_1step_rmse = float(np.sqrt(np.mean(np.sum(vel_diff * vel_diff, axis=-1)))) if len(vel_diff) > 0 else math.nan
    aic, bic = compute_innovation_aic_bic(vel_diff, k_params=k_params)

    # 3. Collective structure (permutation-invariant Wasserstein-1)
    structure = compute_swarm_structure_metrics(
        op, sp, collision_threshold=collision_threshold, orig_velocities=ov, sim_velocities=sv
    )

    # 4. Internal swarm dynamics
    dynamics = compute_swarm_dynamics_metrics(ov, sv)

    # 5. Smoothness & responsiveness
    o_ang = np.arctan2(o_cv[:, 1], o_cv[:, 0])
    s_ang = np.arctan2(s_cv[:, 1], s_cv[:, 0])
    chatter_orig = compute_angular_chatter_rate(o_ang)
    chatter_sim = compute_angular_chatter_rate(s_ang)
    phase_lag_orig = (
        compute_turn_phase_lag_ms(bft_angles[:t_len], o_ang, tick_ms=tick_ms)
        if bft_angles is not None and len(bft_angles) >= t_len
        else math.nan
    )
    phase_lag_sim = (
        compute_turn_phase_lag_ms(bft_angles[:t_len], s_ang, tick_ms=tick_ms)
        if bft_angles is not None and len(bft_angles) >= t_len
        else math.nan
    )

    rendered_60fps_mvw = math.nan
    if orig_arrival_ms is not None:
        sa = sim_arrival_ms if sim_arrival_ms is not None else np.arange(t_len, dtype=np.float64) * tick_ms
        rendered_60fps_mvw = compute_rendered_60fps_rmse_mvw(
            op,
            orig_arrival_ms[:t_len],
            sp,
            sv,
            sa[:t_len],
            tick_ms=tick_ms,
            scaler=scaler,
            space=space,
            fleet_size=int(op.shape[1]),
        )

    return {
        "valid": True,
        "frames": int(t_len),
        "innovations": {
            "vel_1step_rmse": vel_1step_rmse,
            "innovation_aic": aic,
            "innovation_bic": bic,
        },
        "rollout": horizons,
        "structure": structure,
        "dynamics": dynamics,
        "game_feel": {
            "angular_chatter_orig": chatter_orig,
            "angular_chatter_sim": chatter_sim,
            "turn_phase_lag_orig_ms": phase_lag_orig,
            "turn_phase_lag_sim_ms": phase_lag_sim,
            "rendered_60fps_rmse_mvw": rendered_60fps_mvw,
        },
    }
