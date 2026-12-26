#!/usr/bin/env python3
"""
Unified flocking benchmark comparing:
  1. ContinuousSwarm (live PR 6 Game.Engine default)
  2. PR5VelocityCoupledPBD (FlockContinuousSolver=False, D=18, mc=0.08)
  3. LegacyPositionPBD (coupling=0, unscaled legacy radii)
  4. ExperimentalSpringDamper (legacy un-tuned prototype)
using the layered scorecard (Wasserstein RDF, NN, aspect ratio, drift, overlap rate,
speed CV, heading dispersion, centroid H10, and angular chatter) across clean
zero-`isSplitting` multi-ship slices.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import numpy as np

from analysis.bridge.csharp_runner import CSharpPhysicsBridge
from analysis.core.session_loader import get_playback_files, load_world_update_stream
from analysis.lag.clock_reconstructor import reconstruct_server_clock
from analysis.metrics.scorecard import evaluate_scorecard
from analysis.recorder_bridge.digital_twin import DEFAULT_AIM_TARGET_DIST_ORIG_PX
from analysis.simulator.components import (
    ContinuousSpringDamperFlocking,
    RemakePositionPBDFlocking,
)
from analysis.simulator.engine import make_remake_mirror_simulator
from analysis.simulator.state import FleetState, HookConfig, ShipState, TickControl
from analysis.telemetry.regime_slicer import extract_regime_slices
from analysis.units.coordinate_scaler import CoordinateScaler, UnitSpace


def _finite_or_none(val: float, ndigits: int = 4) -> float | None:
    return round(float(val), ndigits) if math.isfinite(val) else None


def _rollout_model(sl, hook: HookConfig, scaler: CoordinateScaler, flocking_obj) -> tuple[np.ndarray, np.ndarray]:
    sim = make_remake_mirror_simulator(flocking=flocking_obj)
    n = sl.fleet_size
    step_ms = float(hook.step_time)
    world_scale = scaler.orig_to_remake_velocity_scale()
    cx0 = float(np.mean([p[0] for p in sl.positions[0]]))
    cy0 = float(np.mean([p[1] for p in sl.positions[0]]))

    # Smooth t=0 initial velocity over first 2 ticks so original's period-2 wire ripple isn't injected at t=0.
    v0 = (
        0.5 * (np.asarray(sl.velocities[0], dtype=np.float64) + np.asarray(sl.velocities[1], dtype=np.float64))
        if len(sl.velocities) >= 2
        else np.asarray(sl.velocities[0], dtype=np.float64)
    )

    ships = []
    for i in range(n):
        vx_ms = float(v0[i, 0]) * world_scale / step_ms
        vy_ms = float(v0[i, 1]) * world_scale / step_ms
        ang = math.atan2(vy_ms, vx_ms) if math.hypot(vx_ms, vy_ms) > 1e-6 else 0.0
        px = (sl.positions[0][i][0] - cx0) * world_scale
        py = (sl.positions[0][i][1] - cy0) * world_scale
        ships.append(
            ShipState(
                ship_id=i + 1,
                x=px,
                y=py,
                orig_x=px,
                orig_y=py,
                vx=vx_ms,
                vy=vy_ms,
                angle=ang,
                orig_angle=ang,
                angle_movement=ang,
                def_time_ms=1000,
            )
        )
    state = FleetState(time_ms=1000, ships=ships, fleet_angle=math.atan2(sl.dbf[0][1], sl.dbf[0][0]))

    sim_p = [np.array([[s.x / world_scale + cx0, s.y / world_scale + cy0] for s in state.ships])]
    sim_v = [np.array([[s.vx * step_ms / world_scale, s.vy * step_ms / world_scale] for s in state.ships])]
    for t in range(1, len(sl.positions)):
        dx, dy = float(sl.dbf[t][0]), float(sl.dbf[t][1])
        dlen = math.hypot(dx, dy)
        if dlen > 1e-6:
            ux, uy = dx / dlen, dy / dlen
        else:
            ux, uy = math.cos(state.fleet_angle), math.sin(state.fleet_angle)
        ctrl = TickControl(
            aim_target_x=ux * DEFAULT_AIM_TARGET_DIST_ORIG_PX * world_scale,
            aim_target_y=uy * DEFAULT_AIM_TARGET_DIST_ORIG_PX * world_scale,
        )
        state = sim.step(state, ctrl, hook)
        sim_p.append(np.array([[s.x / world_scale + cx0, s.y / world_scale + cy0] for s in state.ships]))
        sim_v.append(np.array([[s.vx * step_ms / world_scale, s.vy * step_ms / world_scale] for s in state.ships]))
    return np.stack(sim_p, axis=0), np.stack(sim_v, axis=0)


def run_benchmark(max_files: int = 8, max_slices: int = 48) -> dict[str, Any]:
    default_hook = CSharpPhysicsBridge().dump_default_hook()
    hook = HookConfig.from_csharp_hook(default_hook)
    scaler = CoordinateScaler.from_hook_dict(default_hook)

    slices = []
    for fp in get_playback_files(max_files=max_files):
        pkts = load_world_update_stream(fp, max_packets=12000)
        if not pkts:
            continue
        s = reconstruct_server_clock(pkts, source_path=Path(fp).name)
        by_r = extract_regime_slices(
            s,
            recording_id=Path(fp).name,
            regimes=["multi_small_cruise", "multi_large_cruise", "multi_hard_uturn"],
            min_length=20,
            max_per_regime=4,
        )
        for key in ("multi_large_cruise", "multi_small_cruise", "multi_hard_uturn"):
            slices.extend(by_r[key])
        if len(slices) >= max_slices:
            break
    slices = slices[:max_slices]

    pr5_pbd_hook = HookConfig(
        **{
            **hook.__dict__,
            "flock_continuous_solver": False,
            "flock_solid_diameter": 18.0,
            "flock_push_stiffness": 0.50,
            "flock_cohesion_distance": 60.0,
            "flock_cohesion_weight": 0.003,
            "flock_velocity_damping": 0.30,
            "flock_max_convergence_angle": 0.08,
        }
    )

    legacy_hook = HookConfig(
        **{
            **pr5_pbd_hook.__dict__,
            "flock_velocity_coupling": 0.0,
            "flock_cursor_compaction_radius": 60.0,
            "flock_cursor_pull_strength": 0.40,
            "flock_steering_fade_radius": 100.0,
        }
    )

    models = {
        "ContinuousSwarm (live PR 6)": (RemakePositionPBDFlocking(), hook),
        "PR5VelocityCoupledPBD": (RemakePositionPBDFlocking(), pr5_pbd_hook),
        "LegacyPositionPBD (coupling=0)": (RemakePositionPBDFlocking(), legacy_hook),
        "ExperimentalSpringDamper": (ContinuousSpringDamperFlocking(), hook),
    }

    report: dict[str, dict[str, Any]] = {}
    for name, (flock, model_hook) in models.items():
        rdf_w1, nn_w1, ar_w1, drift_err, ov_rate = [], [], [], [], []
        cv_sim, cv_orig_2t, cv_err_2t = [], [], []
        hd_sim, hd_orig_2t, hd_err_2t, c_h10, chatter = [], [], [], [], []
        for sl in slices:
            op = np.asarray(sl.positions, dtype=np.float64)
            ov = np.asarray(sl.velocities, dtype=np.float64)
            sp, sv = _rollout_model(sl, model_hook, scaler, flock)
            aim_angs = np.array([math.atan2(d[1], d[0]) for d in sl.dbf], dtype=np.float64)
            sc = evaluate_scorecard(
                op,
                ov,
                sp,
                sv,
                aim_angles=aim_angs,
                tick_ms=float(hook.step_time),
                scaler=scaler,
                space=UnitSpace.ORIGINAL_PX,
            )
            if not sc["valid"]:
                continue
            rdf_w1.append(sc["structure"]["rdf_wasserstein"])
            nn_w1.append(sc["structure"]["nn_dist_wasserstein"])
            ar_w1.append(sc["structure"]["aspect_ratio_wasserstein"])
            ov_rate.append(sc["structure"]["overlap_violation_rate"])
            cv_sim.append(sc["dynamics"]["speed_cv_sim"])
            cv_orig_2t.append(sc["dynamics"]["speed_cv_orig_2tick"])
            cv_err_2t.append(sc["dynamics"]["speed_cv_abs_error_2tick"])
            hd_sim.append(sc["dynamics"]["heading_std_sim_deg"])
            hd_orig_2t.append(sc["dynamics"]["heading_std_orig_2tick_deg"])
            hd_err_2t.append(sc["dynamics"]["heading_std_abs_error_2tick_deg"])
            c_h10.append(sc["rollout"]["centroid_rmse_h10"])
            chatter.append(sc["game_feel"]["angular_chatter_sim"])
            if len(op) > 10 and len(sp) > 10:
                oc = np.mean(op, axis=1)
                sc_c = np.mean(sp, axis=1)
                do = float(np.mean(np.linalg.norm((op[10] - oc[10]) - (op[0] - oc[0]), axis=1)))
                ds = float(np.mean(np.linalg.norm((sp[10] - sc_c[10]) - (sp[0] - sc_c[0]), axis=1)))
                drift_err.append(abs(ds - do))

        report[name] = {
            "slices": len(rdf_w1),
            "rdf_wasserstein_mean": _finite_or_none(float(np.nanmean(rdf_w1)), 3) if rdf_w1 else None,
            "nn_dist_wasserstein_mean": _finite_or_none(float(np.nanmean(nn_w1)), 3) if nn_w1 else None,
            "aspect_ratio_wasserstein_mean": _finite_or_none(float(np.nanmean(ar_w1)), 3) if ar_w1 else None,
            "drift_10t_abs_error_mean": _finite_or_none(float(np.nanmean(drift_err)), 3) if drift_err else None,
            "overlap_violation_rate_mean": _finite_or_none(float(np.nanmean(ov_rate)), 4) if ov_rate else None,
            "speed_cv_sim_mean": _finite_or_none(float(np.nanmean(cv_sim)), 4) if cv_sim else None,
            "speed_cv_orig_2tick_mean": _finite_or_none(float(np.nanmean(cv_orig_2t)), 4) if cv_orig_2t else None,
            "speed_cv_abs_error_2tick_mean": _finite_or_none(float(np.nanmean(cv_err_2t)), 4) if cv_err_2t else None,
            "heading_std_sim_deg_mean": _finite_or_none(float(np.nanmean(hd_sim)), 3) if hd_sim else None,
            "heading_std_orig_2tick_deg_mean": _finite_or_none(float(np.nanmean(hd_orig_2t)), 3) if hd_orig_2t else None,
            "heading_std_abs_error_2tick_deg_mean": _finite_or_none(float(np.nanmean(hd_err_2t)), 3) if hd_err_2t else None,
            "centroid_rmse_h10_orig_px": _finite_or_none(float(np.nanmean(c_h10)), 3) if c_h10 else None,
            "angular_chatter_sim_mean": _finite_or_none(float(np.nanmean(chatter)), 5) if chatter else None,
        }
    return {"evaluated_slices": len(slices), "models": report}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run layered flocking model benchmark.")
    parser.add_argument("--max-files", type=int, default=8)
    parser.add_argument("--max-slices", type=int, default=48)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    res = run_benchmark(args.max_files, args.max_slices)
    text = json.dumps(res, indent=2, allow_nan=False)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
