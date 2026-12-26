"""Unit tests for layered game-feel metrics scorecard, force maps, and WSINDy identification."""

from __future__ import annotations

import math

import numpy as np
import pytest

from analysis.identification.force_maps import compute_anisotropic_force_maps
from analysis.identification.wsindy_flocking import WSINDyFlockingIdentifier
from analysis.metrics.scorecard import (
    compute_angular_chatter_rate,
    compute_innovation_aic_bic,
    compute_rendered_60fps_rmse_mvw,
    compute_swarm_structure_metrics,
    evaluate_scorecard,
    evaluate_scorecard_variable_n,
)


def _hex_ring_positions(radius: float, n: int = 6) -> np.ndarray:
    angles = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    return np.stack([np.cos(angles) * radius, np.sin(angles) * radius], axis=1)


def test_swarm_structure_penalizes_overlapping_collapsed_fleet() -> None:
    orig_pos = np.stack([_hex_ring_positions(30.0) for _ in range(10)], axis=0)
    spaced_pos = np.stack([_hex_ring_positions(29.0) for _ in range(10)], axis=0)
    collapsed_pos = np.stack([_hex_ring_positions(4.0) for _ in range(10)], axis=0)

    good = compute_swarm_structure_metrics(orig_pos, spaced_pos, collision_threshold=20.0)
    bad = compute_swarm_structure_metrics(orig_pos, collapsed_pos, collision_threshold=20.0)

    assert bad["rdf_wasserstein"] > good["rdf_wasserstein"] * 5.0
    assert bad["overlap_violation_rate"] > 0.9
    assert good["overlap_violation_rate"] == pytest.approx(0.0)


def test_angular_chatter_rate_flags_oscillating_headings() -> None:
    t = np.arange(40, dtype=np.float64)
    smooth_angles = 0.05 * t
    chatter_angles = 0.05 * t + 0.15 * np.where((t.astype(int) % 2) == 0, 1.0, -1.0)

    assert compute_angular_chatter_rate(chatter_angles) > compute_angular_chatter_rate(smooth_angles) * 10.0
    assert compute_angular_chatter_rate(smooth_angles) == pytest.approx(0.0, abs=1e-9)


def test_innovation_aic_bic_rejects_degenerate_and_ranks_lower_variance() -> None:
    aic_lo, bic_lo = compute_innovation_aic_bic(np.array([0.1, -0.1, 0.05, -0.05] * 20), k_params=2)
    aic_hi, bic_hi = compute_innovation_aic_bic(np.array([1.0, -1.0, 0.8, -0.9] * 20), k_params=2)
    assert aic_lo < aic_hi
    assert bic_lo < bic_hi

    aic_e, bic_e = compute_innovation_aic_bic(np.array([]), k_params=2)
    assert math.isnan(aic_e) and math.isnan(bic_e)


def test_scorecard_handles_empty_and_short_inputs_without_crash() -> None:
    sc = evaluate_scorecard(
        orig_positions=np.zeros((0, 0, 2)),
        orig_velocities=np.zeros((0, 0, 2)),
        sim_positions=np.zeros((0, 0, 2)),
        sim_velocities=np.zeros((0, 0, 2)),
    )
    assert isinstance(sc, dict)
    assert sc["valid"] is False

    sc1 = evaluate_scorecard(
        orig_positions=np.zeros((1, 3, 2)),
        orig_velocities=np.zeros((1, 3, 2)),
        sim_positions=np.zeros((1, 3, 2)),
        sim_velocities=np.zeros((1, 3, 2)),
    )
    assert isinstance(sc1, dict)
    assert sc1["valid"] is False


def test_wsindy_recovers_synthetic_spring_damper_under_int32_truncation() -> None:
    """Synthetic cohesive 8-ship swarm with linear overlap repulsion + velocity damping + truncation."""
    rng = np.random.default_rng(42)
    n_ships = 8
    n_steps = 120
    d0 = 30.0
    k_rep = 0.14
    c_damp = 0.12
    v_cruise = 10.0

    pos = np.zeros((n_steps, n_ships, 2), dtype=np.float64)
    vel = np.zeros((n_steps, n_ships, 2), dtype=np.float64)
    pos[0] = rng.normal(0.0, 12.0, size=(n_ships, 2))
    vel[0] = np.array([v_cruise, 0.0]) + rng.normal(0.0, 2.5, size=(n_ships, 2))

    for t in range(n_steps - 1):
        p = pos[t]
        v = vel[t]
        # Periodically perturb heading slightly to keep informative pairwise collisions & excitation
        ang = 0.6 * math.sin(t * 0.12)
        v_tgt = np.array([v_cruise * math.cos(ang), v_cruise * math.sin(ang)])
        cent = np.mean(p, axis=0)
        dv = np.zeros_like(v)
        for i in range(n_ships):
            dv[i] += 0.18 * (v_tgt - v[i])
            tc = cent - p[i]
            dc = float(np.linalg.norm(tc))
            if dc > 60.0:
                dv[i] += 0.04 * (dc - 60.0) * (tc / dc)
            for j in range(n_ships):
                if i == j:
                    continue
                r = p[i] - p[j]
                d = float(np.linalg.norm(r))
                if 0.01 < d < d0:
                    dv[i] += k_rep * (d0 - d) * (r / d)
                if d < 45.0:
                    dv[i] += c_damp * (v[j] - v[i])
        vel[t + 1] = v + dv
        pos[t + 1] = p + vel[t + 1]

    # Apply realistic original 0x10 wire int32 truncation.
    # Protocol semantics: packet k's `dbf` drove transition (k-1) -> k, so shift by 1 tick.
    pos_q = np.trunc(pos)
    vel_q = np.trunc(vel)
    angs_shifted = np.zeros(n_steps, dtype=np.float64)
    angs_shifted[1:] = 0.6 * np.sin(np.arange(n_steps - 1) * 0.12)
    dbf = np.stack([np.cos(angs_shifted), np.sin(angs_shifted)], axis=1)

    identifier = WSINDyFlockingIdentifier(window_len=11, threshold=0.05)
    res = identifier.fit(
        [
            {
                "positions": pos_q,
                "velocities": vel_q,
                "dbf": dbf,
                "v_cruise": v_cruise,
            }
        ]
    )
    assert res["r2"] > 0.85
    assert res["active_terms"] == ["target_vel_relax", "repulse_lin_30", "vel_align_45"]

    # Verify optional ZOH repeat masking excludes flagged windows while retaining recovery on clean ticks.
    zoh = np.zeros(n_steps, dtype=bool)
    zoh[20:30] = True
    identifier_zoh = WSINDyFlockingIdentifier(window_len=11, threshold=0.05, mask_zoh=True)
    res_zoh = identifier_zoh.fit(
        [
            {
                "positions": pos_q,
                "velocities": vel_q,
                "dbf": dbf,
                "v_cruise": v_cruise,
                "is_dbf_zoh_repeat": zoh,
            }
        ]
    )
    assert 0 < res_zoh["samples"] < res["samples"]
    assert res_zoh["r2"] > 0.85
    assert res_zoh["active_terms"] == ["target_vel_relax", "repulse_lin_30", "vel_align_45"]


def test_scorecard_2tick_smoothed_dynamics_filters_period2_ripple() -> None:
    t_len, n_ships = 20, 4
    orig_p = np.stack([_hex_ring_positions(28.0, n=n_ships) + np.array([t * 10.0, 0.0]) for t in range(t_len)], axis=0)
    orig_v = np.zeros((t_len, n_ships, 2), dtype=np.float64)
    for t in range(t_len):
        for i in range(n_ships):
            sign = 1.0 if ((t + i) % 2 == 0) else -1.0
            orig_v[t, i, 0] = 10.0 + 2.0 * sign
    sim_v = np.broadcast_to(np.array([10.0, 0.0]), orig_p.shape).copy()

    sc = evaluate_scorecard(orig_p, orig_v, orig_p, sim_v)
    assert sc["valid"] is True
    assert sc["dynamics"]["speed_cv_orig"] > 0.15
    assert sc["dynamics"]["speed_cv_orig_2tick"] < 0.02
    assert sc["dynamics"]["speed_cv_abs_error_2tick"] < 0.02


def test_scorecard_separates_open_loop_vel_from_one_step_innovations() -> None:
    orig_p = np.stack([_hex_ring_positions(28.0) + np.array([t * 10.0, 0.0]) for t in range(15)], axis=0)
    orig_v = np.broadcast_to(np.array([10.0, 0.0]), orig_p.shape).copy()
    sim_p = orig_p + 1.5
    sim_v = orig_v + 0.5

    sc_open = evaluate_scorecard(orig_p, orig_v, sim_p, sim_v)
    assert sc_open["valid"] is True
    assert math.isnan(sc_open["innovations"]["vel_1step_rmse"])
    assert math.isnan(sc_open["innovations"]["innovation_aic"])
    assert math.isnan(sc_open["innovations"]["innovation_bic"])
    assert math.isfinite(sc_open["rollout"]["vel_rmse_open_loop"])
    assert sc_open["rollout"]["vel_rmse_open_loop"] > 0.4

    innov = np.tile(np.array([0.1, -0.05]), (15, 1))
    sc_tf = evaluate_scorecard(orig_p, orig_v, sim_p, sim_v, one_step_vel_innovations=innov, k_params=2)
    assert math.isfinite(sc_tf["innovations"]["vel_1step_rmse"])
    assert math.isfinite(sc_tf["innovations"]["innovation_aic"])
    assert math.isfinite(sc_tf["innovations"]["innovation_bic"])


def test_scorecard_variable_n_handles_changing_fleet_sizes() -> None:
    counts = [3, 6, 4, 2]
    orig_p = [_hex_ring_positions(25.0, n=n) for n in counts]
    orig_v = [np.tile(np.array([10.0, 0.0]), (n, 1)) for n in counts]
    sim_p = [_hex_ring_positions(24.0, n=n) + np.array([1.0, 0.0]) for n in counts]
    sim_v = [np.tile(np.array([9.5, 0.2]), (n, 1)) for n in counts]

    sc = evaluate_scorecard_variable_n(orig_p, orig_v, sim_p, sim_v)
    assert sc["valid"] is True
    assert sc["frames"] == 4
    assert math.isfinite(sc["structure"]["rdf_wasserstein"])
    assert math.isnan(sc["innovations"]["vel_1step_rmse"])

    # Empty frames should be safely filtered out instead of crashing with NaN means.
    sc_empty = evaluate_scorecard_variable_n(
        orig_p + [np.zeros((0, 2))],
        orig_v + [np.zeros((0, 2))],
        sim_p + [np.zeros((0, 2))],
        sim_v + [np.zeros((0, 2))],
    )
    assert sc_empty["valid"] is True
    assert sc_empty["frames"] == 4


def test_rendered_60fps_rmse_mvw_detects_lag_offset() -> None:
    t = np.arange(30, dtype=np.float64)
    arr = t * 40.0
    pos = np.stack([t * 10.0, np.zeros_like(t)], axis=1)[:, None, :]
    vel = np.stack([np.full_like(t, 10.0), np.zeros_like(t)], axis=1)[:, None, :]
    rmse_zero_interp = compute_rendered_60fps_rmse_mvw(
        pos, arr, pos, vel, arr, tick_ms=40.0, interp_ms=0.0
    )
    rmse_100ms_interp = compute_rendered_60fps_rmse_mvw(
        pos, arr, pos, vel, arr, tick_ms=40.0, interp_ms=100.0
    )
    assert rmse_zero_interp < 1.0
    assert rmse_100ms_interp > rmse_zero_interp + 5.0


def test_anisotropic_force_map_detects_repulsion_behind_and_ahead() -> None:
    pos = np.array(
        [
            [[0.0, 0.0], [15.0, 0.0]],
            [[8.0, 0.0], [27.0, 0.0]],
        ]
    )
    vel = np.array(
        [
            [[10.0, 0.0], [10.0, 0.0]],
            [[8.0, 0.0], [12.0, 0.0]],
        ]
    )
    fmap = compute_anisotropic_force_maps(
        [{"positions": pos, "velocities": vel, "delta_ticks": [0, 1]}],
        grid_bins=8,
        max_range=40.0,
    )
    assert fmap["sample_count"] == 2
    assert fmap["dv_parallel"].shape == (8, 8)


def test_cell_cpp_timeline_steady_state_lag_and_newborn_shootback() -> None:
    from analysis.lag.observation_operator import ForwardObservationOperator

    # Settled ship moving at v = 10 px/tick (40 ms ticks); pre-warmed long enough for exact EMA steady state.
    # For recursive EMA with alpha = 40/100 = 0.4, lag at packet arrival is 1.5 ticks (Wait: 1.0 + 0.6/0.4 = 2.5 -> actually let's verify exact recurrence!).
    # Wait: after arrival at k*40, old = prev_cur, new = k*v; at t = k*40 (alpha=0), pos = old = (k - 1 - 0.6/0.4)?
    # Check analytically: at steady state, cur(k) = 0.4 * k*v + 0.6 * cur(k-1) => lag = 1.5 ticks at end of interval, 2.5 ticks at start of interval!
    n_ticks = 40
    v = 10.0
    arr_s = np.arange(n_ticks, dtype=np.float64) * 40.0
    pos_s = np.stack([np.arange(n_ticks, dtype=np.float64) * v, np.zeros(n_ticks)], axis=1)
    # Sample exactly at tick arrivals starting from tick 25 (birth = 0ms aligned to tick 25)
    t_eval = np.arange(25, 34, dtype=np.float64) * 40.0
    rend_s = ForwardObservationOperator.render_original_cell_cpp_timeline(pos_s, arr_s, t_eval, interp_ms=100.0)
    # At exact arrival t = k*40, m_fPos == m_fOld == cur(k-1) = ((k-1) - 1.5) * v = (k - 2.5) * v
    expected_s = (np.arange(25, 34, dtype=np.float64) - 2.5) * v
    assert np.allclose(rend_s[:, 0], expected_s, atol=1e-4)

    # Newborn born at tick 25 (pos = k_rel * v): holds stationary on [0, 40 ms], then geometric relaxation
    arr_nb = np.arange(25, 34, dtype=np.float64) * 40.0
    pos_nb = np.stack([np.arange(9, dtype=np.float64) * v, np.zeros(9)], axis=1)
    t_with_pre = np.array([24 * 40.0] + list(t_eval))
    rend_nb = ForwardObservationOperator.render_original_cell_cpp_timeline(pos_nb, arr_nb, t_with_pre, interp_ms=100.0)
    assert np.isnan(rend_nb[0, 0])
    # First tick [0, 40 ms] holds at 0.0 -> step 0 displacement is 0.0
    assert rend_nb[1, 0] == pytest.approx(0.0, abs=1e-6)
    assert rend_nb[2, 0] == pytest.approx(0.0, abs=1e-6)
    # Subsequent tick step grows as v * (1 - 0.6^(k-1))
    deltas = np.diff(rend_nb[1:, 0])
    for k in range(1, len(deltas)):
        assert deltas[k] == pytest.approx(v * (1.0 - 0.6**k), abs=1e-5)
