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

    o_arr = np.asarray(orig_velocities, dtype=np.float64)
    s_arr = np.asarray(sim_velocities, dtype=np.float64)
    o_cv, o_hstd = _stats(o_arr)
    s_cv, s_hstd = _stats(s_arr)
    # 2-tick moving average filters original Spaceone.io's +-2 px/tick period-2 ripple smoothed by client INTERP_TIME=100ms.
    o_arr_2t = 0.5 * (o_arr[:-1] + o_arr[1:]) if (o_arr.ndim == 3 and o_arr.shape[0] >= 2) else np.zeros((0, 0, 2))
    s_arr_2t = 0.5 * (s_arr[:-1] + s_arr[1:]) if (s_arr.ndim == 3 and s_arr.shape[0] >= 2) else np.zeros((0, 0, 2))
    o_cv2, o_hstd2 = _stats(o_arr_2t)
    s_cv2, s_hstd2 = _stats(s_arr_2t)
    return {
        "speed_cv_orig": o_cv,
        "speed_cv_sim": s_cv,
        "speed_cv_abs_error": abs(s_cv - o_cv) if (math.isfinite(o_cv) and math.isfinite(s_cv)) else math.nan,
        "heading_std_orig_deg": o_hstd,
        "heading_std_sim_deg": s_hstd,
        "heading_std_abs_error": abs(s_hstd - o_hstd)
        if (math.isfinite(o_hstd) and math.isfinite(s_hstd))
        else math.nan,
        "speed_cv_orig_2tick": o_cv2,
        "speed_cv_sim_2tick": s_cv2,
        "speed_cv_abs_error_2tick": abs(s_cv2 - o_cv2) if (math.isfinite(o_cv2) and math.isfinite(s_cv2)) else math.nan,
        "heading_std_orig_2tick_deg": o_hstd2,
        "heading_std_sim_2tick_deg": s_hstd2,
        "heading_std_abs_error_2tick_deg": abs(s_hstd2 - o_hstd2)
        if (math.isfinite(o_hstd2) and math.isfinite(s_hstd2))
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
    aim_angles: np.ndarray | None = None,
    valid_step_mask: np.ndarray | None = None,
    k_params: int = 0,
    collision_threshold: float = 20.0,
    tick_ms: float = 40.0,
    orig_arrival_ms: np.ndarray | None = None,
    sim_arrival_ms: np.ndarray | None = None,
    scaler: CoordinateScaler | None = None,
    space: UnitSpace = UnitSpace.ORIGINAL_PX,
    one_step_vel_innovations: np.ndarray | None = None,
) -> dict[str, Any]:
    """
    Computes the complete layered physics fidelity scorecard safely (NaN-tolerant).
    Ljung PEM `innovation_aic`/`innovation_bic` are computed STRICTLY from explicit
    `one_step_vel_innovations` (never from autocorrelated open-loop rollout errors).
    """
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

    # 1. Centroid rollout RMSE at canonical horizons + open-loop velocity rollout RMSE
    o_cent = np.mean(op, axis=1)
    s_cent = np.mean(sp, axis=1)
    horizons: dict[str, float] = {}
    for h in (1, 5, 10, 25):
        if t_len > h:
            err = s_cent[: h + 1] - o_cent[: h + 1]
            horizons[f"centroid_rmse_h{h}"] = float(np.sqrt(np.mean(np.sum(err * err, axis=-1))))
        else:
            horizons[f"centroid_rmse_h{h}"] = math.nan

    o_cv = np.mean(ov, axis=1)
    s_cv = np.mean(sv, axis=1)
    if valid_step_mask is not None and len(valid_step_mask) >= t_len:
        mask = np.asarray(valid_step_mask[:t_len], dtype=bool)
    else:
        mask = np.ones(t_len, dtype=bool)
    open_loop_vel_diff = s_cv[mask] - o_cv[mask]
    horizons["vel_rmse_open_loop"] = (
        float(np.sqrt(np.mean(np.sum(open_loop_vel_diff * open_loop_vel_diff, axis=-1))))
        if len(open_loop_vel_diff) > 0
        else math.nan
    )

    # 2. Strict 1-step teacher-forced velocity innovations & valid AIC/BIC
    if one_step_vel_innovations is not None and np.asarray(one_step_vel_innovations).size > 0:
        innov = np.asarray(one_step_vel_innovations, dtype=np.float64)
        vel_1step_rmse = float(np.sqrt(np.mean(np.sum(innov * innov, axis=-1)))) if innov.ndim >= 2 else float(np.sqrt(np.mean(innov * innov)))
        aic, bic = compute_innovation_aic_bic(innov, k_params=k_params)
    else:
        vel_1step_rmse = math.nan
        aic, bic = math.nan, math.nan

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
        compute_turn_phase_lag_ms(aim_angles[:t_len], o_ang, tick_ms=tick_ms)
        if aim_angles is not None and len(aim_angles) >= t_len
        else math.nan
    )
    phase_lag_sim = (
        compute_turn_phase_lag_ms(aim_angles[:t_len], s_ang, tick_ms=tick_ms)
        if aim_angles is not None and len(aim_angles) >= t_len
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


def evaluate_scorecard_variable_n(
    orig_pos_frames: list[np.ndarray],
    orig_vel_frames: list[np.ndarray],
    sim_pos_frames: list[np.ndarray],
    sim_vel_frames: list[np.ndarray],
    aim_angles: np.ndarray | None = None,
    valid_step_mask: np.ndarray | None = None,
    k_params: int = 0,
    collision_threshold: float = 20.0,
    tick_ms: float = 40.0,
    orig_arrival_ms: np.ndarray | None = None,
    sim_arrival_ms: np.ndarray | None = None,
    scaler: CoordinateScaler | None = None,
    space: UnitSpace = UnitSpace.ORIGINAL_PX,
    one_step_vel_innovations: np.ndarray | None = None,
) -> dict[str, Any]:
    """
    Variable-`N` scorecard computing centroid, RDF, NN spacing, aspect ratio, speed CV,
    and heading dispersion over ALL active ships on every frame (no `min_n` truncation).
    """
    t_raw = min(len(orig_pos_frames), len(sim_pos_frames), len(orig_vel_frames), len(sim_vel_frames))
    valid_indices = [
        i
        for i in range(t_raw)
        if np.asarray(orig_pos_frames[i]).ndim == 2
        and np.asarray(orig_pos_frames[i]).shape[0] >= 1
        and np.asarray(sim_pos_frames[i]).ndim == 2
        and np.asarray(sim_pos_frames[i]).shape[0] >= 1
        and np.asarray(orig_vel_frames[i]).ndim == 2
        and np.asarray(orig_vel_frames[i]).shape[0] >= 1
        and np.asarray(sim_vel_frames[i]).ndim == 2
        and np.asarray(sim_vel_frames[i]).shape[0] >= 1
    ]
    t_len = len(valid_indices)
    if t_len < 2:
        return {"valid": False, "reason": "Insufficient non-empty frames for evaluation."}

    orig_p = [np.asarray(orig_pos_frames[i], dtype=np.float64) for i in valid_indices]
    sim_p = [np.asarray(sim_pos_frames[i], dtype=np.float64) for i in valid_indices]
    orig_v = [np.asarray(orig_vel_frames[i], dtype=np.float64) for i in valid_indices]
    sim_v = [np.asarray(sim_vel_frames[i], dtype=np.float64) for i in valid_indices]

    o_cent = np.array([np.mean(p, axis=0) for p in orig_p], dtype=np.float64)
    s_cent = np.array([np.mean(p, axis=0) for p in sim_p], dtype=np.float64)
    o_cv = np.array([np.mean(v, axis=0) for v in orig_v], dtype=np.float64)
    s_cv = np.array([np.mean(v, axis=0) for v in sim_v], dtype=np.float64)

    def _collect_dists(pos_list: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
        pairs, nns = [], []
        for p in pos_list:
            if p.ndim != 2 or p.shape[0] < 2:
                continue
            n = p.shape[0]
            ti, tj = np.triu_indices(n, k=1)
            diff = p[:, None, :] - p[None, :, :]
            dmat = np.sqrt(np.sum(diff * diff, axis=-1))
            pairs.append(dmat[ti, tj])
            np.fill_diagonal(dmat, np.inf)
            nns.append(np.min(dmat, axis=1))
        return (
            np.concatenate(pairs) if pairs else np.array([], dtype=np.float64),
            np.concatenate(nns) if nns else np.array([], dtype=np.float64),
        )

    def _collect_dyn(vel_list: list[np.ndarray]) -> tuple[float, float]:
        cvs, hstds = [], []
        for v in vel_list:
            if v.ndim != 2 or v.shape[0] < 2:
                continue
            spds = np.hypot(v[:, 0], v[:, 1])
            m = float(np.mean(spds))
            if m > 1e-4:
                cvs.append(float(np.std(spds) / m))
            valid = spds > 1e-3
            if np.sum(valid) >= 2:
                angs = np.arctan2(v[valid, 1], v[valid, 0])
                mean_a = float(np.arctan2(np.mean(np.sin(angs)), np.mean(np.cos(angs))))
                hstds.append(float(np.degrees(np.std(_wrap_array(angs - mean_a)))))
        return (float(np.mean(cvs)) if cvs else math.nan, float(np.mean(hstds)) if hstds else math.nan)

    horizons: dict[str, float] = {}
    for h in (1, 5, 10, 25):
        if t_len > h:
            err = s_cent[: h + 1] - o_cent[: h + 1]
            horizons[f"centroid_rmse_h{h}"] = float(np.sqrt(np.mean(np.sum(err * err, axis=-1))))
        else:
            horizons[f"centroid_rmse_h{h}"] = math.nan

    mask = (
        np.asarray([bool(valid_step_mask[i]) for i in valid_indices], dtype=bool)
        if valid_step_mask is not None and len(valid_step_mask) >= t_raw
        else np.ones(t_len, dtype=bool)
    )
    ol_v = s_cv[mask] - o_cv[mask]
    horizons["vel_rmse_open_loop"] = float(np.sqrt(np.mean(np.sum(ol_v * ol_v, axis=-1)))) if len(ol_v) > 0 else math.nan

    if one_step_vel_innovations is not None and np.asarray(one_step_vel_innovations).size > 0:
        innov = np.asarray(one_step_vel_innovations, dtype=np.float64)
        v1 = float(np.sqrt(np.mean(np.sum(innov * innov, axis=-1)))) if innov.ndim >= 2 else float(np.sqrt(np.mean(innov * innov)))
        aic, bic = compute_innovation_aic_bic(innov, k_params=k_params)
    else:
        v1, aic, bic = math.nan, math.nan, math.nan

    def _collect_dyn_2tick(vel_list: list[np.ndarray]) -> tuple[float, float]:
        pairs = [
            0.5 * (vel_list[i] + vel_list[i + 1])
            for i in range(len(vel_list) - 1)
            if vel_list[i].shape == vel_list[i + 1].shape and vel_list[i].shape[0] >= 2
        ]
        return _collect_dyn(pairs)

    op_d, onn = _collect_dists(orig_p)
    sp_d, snn = _collect_dists(sim_p)
    o_cv_s, o_hs = _collect_dyn(orig_v)
    s_cv_s, s_hs = _collect_dyn(sim_v)
    o_cv_2t, o_hs_2t = _collect_dyn_2tick(orig_v)
    s_cv_2t, s_hs_2t = _collect_dyn_2tick(sim_v)
    o_ang = np.arctan2(o_cv[:, 1], o_cv[:, 0])
    s_ang = np.arctan2(s_cv[:, 1], s_cv[:, 0])

    aim_aligned = (
        np.asarray([aim_angles[i] for i in valid_indices], dtype=np.float64)
        if aim_angles is not None and len(aim_angles) >= t_raw
        else None
    )

    rendered_mvw = math.nan
    if orig_arrival_ms is not None and len(orig_arrival_ms) >= t_raw:
        oa_aligned = np.asarray([orig_arrival_ms[i] for i in valid_indices], dtype=np.float64)
        sa_aligned = (
            np.asarray([sim_arrival_ms[i] for i in valid_indices], dtype=np.float64)
            if sim_arrival_ms is not None and len(sim_arrival_ms) >= t_raw
            else np.arange(t_len, dtype=np.float64) * tick_ms
        )
        rendered_mvw = compute_rendered_60fps_rmse_mvw(
            o_cent,
            oa_aligned,
            s_cent,
            s_cv,
            sa_aligned,
            tick_ms=tick_ms,
            scaler=scaler,
            space=space,
            fleet_size=int(np.median([p.shape[0] for p in orig_p])),
        )

    return {
        "valid": True,
        "frames": int(t_len),
        "innovations": {
            "vel_1step_rmse": v1,
            "innovation_aic": aic,
            "innovation_bic": bic,
        },
        "rollout": horizons,
        "structure": {
            "rdf_wasserstein": float(wasserstein_distance(op_d, sp_d)) if len(op_d) and len(sp_d) else math.nan,
            "nn_dist_wasserstein": float(wasserstein_distance(onn, snn)) if len(onn) and len(snn) else math.nan,
            "overlap_violation_rate": float(np.mean(snn < collision_threshold)) if len(snn) else math.nan,
            "orig_overlap_violation_rate": float(np.mean(onn < collision_threshold)) if len(onn) else math.nan,
        },
        "dynamics": {
            "speed_cv_orig": o_cv_s,
            "speed_cv_sim": s_cv_s,
            "speed_cv_abs_error": abs(s_cv_s - o_cv_s) if math.isfinite(o_cv_s) and math.isfinite(s_cv_s) else math.nan,
            "heading_std_orig_deg": o_hs,
            "heading_std_sim_deg": s_hs,
            "heading_std_abs_error": abs(s_hs - o_hs) if math.isfinite(o_hs) and math.isfinite(s_hs) else math.nan,
            "speed_cv_orig_2tick": o_cv_2t,
            "speed_cv_sim_2tick": s_cv_2t,
            "speed_cv_abs_error_2tick": abs(s_cv_2t - o_cv_2t)
            if math.isfinite(o_cv_2t) and math.isfinite(s_cv_2t)
            else math.nan,
            "heading_std_orig_2tick_deg": o_hs_2t,
            "heading_std_sim_2tick_deg": s_hs_2t,
            "heading_std_abs_error_2tick_deg": abs(s_hs_2t - o_hs_2t)
            if math.isfinite(o_hs_2t) and math.isfinite(s_hs_2t)
            else math.nan,
        },
        "game_feel": {
            "angular_chatter_orig": compute_angular_chatter_rate(o_ang),
            "angular_chatter_sim": compute_angular_chatter_rate(s_ang),
            "turn_phase_lag_orig_ms": compute_turn_phase_lag_ms(aim_aligned, o_ang, tick_ms=tick_ms)
            if aim_aligned is not None
            else math.nan,
            "turn_phase_lag_sim_ms": compute_turn_phase_lag_ms(aim_aligned, s_ang, tick_ms=tick_ms)
            if aim_aligned is not None
            else math.nan,
            "rendered_60fps_rmse_mvw": rendered_mvw,
        },
    }
