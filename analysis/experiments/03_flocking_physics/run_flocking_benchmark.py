#!/usr/bin/env python3
"""
Unified flocking benchmark comparing:
  1. RemakePositionPBD (exact mirror of live Game.Engine)
  2. VelocityCoupledXPBD (experimental velocity-coupled PBD)
  3. ContinuousSpringDamper (experimental spring-damper swarm)
using the layered scorecard (Wasserstein RDF, overlap rate, speed CV, heading dispersion, chatter).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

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
    VelocityCoupledXPBDFlocking,
)
from analysis.simulator.engine import make_remake_mirror_simulator
from analysis.simulator.state import FleetState, HookConfig, ShipState, TickControl
from analysis.telemetry.regime_slicer import extract_regime_slices
from analysis.units.coordinate_scaler import CoordinateScaler, UnitSpace


def _rollout_model(sl, hook: HookConfig, scaler: CoordinateScaler, flocking_obj) -> tuple[np.ndarray, np.ndarray]:
    sim = make_remake_mirror_simulator(flocking=flocking_obj)
    n = sl.fleet_size
    step_ms = float(hook.step_time)
    # Use consistent engine world scale across positions, bft, and velocities.
    world_scale = scaler.orig_to_remake_velocity_scale()
    cx0 = float(np.mean([p[0] for p in sl.positions[0]]))
    cy0 = float(np.mean([p[1] for p in sl.positions[0]]))

    ships = []
    for i in range(n):
        vx_ms = sl.velocities[0][i][0] * world_scale / step_ms
        vy_ms = sl.velocities[0][i][1] * world_scale / step_ms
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


def run_benchmark(max_files: int = 4, max_slices: int = 18) -> dict:
    default_hook = CSharpPhysicsBridge().dump_default_hook()
    hook = HookConfig.from_csharp_hook(default_hook)
    scaler = CoordinateScaler.from_hook_dict(default_hook)

    slices = []
    for fp in get_playback_files(max_files=max_files):
        pkts = load_world_update_stream(fp, max_packets=12000)
        s = reconstruct_server_clock(pkts, source_path=Path(fp).name)
        by_r = extract_regime_slices(
            s,
            recording_id=Path(fp).name,
            regimes=["multi_small_cruise", "multi_large_cruise", "multi_hard_uturn"],
            min_length=20,
            max_per_regime=6,
        )
        for key in ("multi_large_cruise", "multi_small_cruise", "multi_hard_uturn"):
            slices.extend(by_r[key])
        if len(slices) >= max_slices:
            break
    slices = slices[:max_slices]

    legacy_hook = HookConfig(**hook.__dict__)
    legacy_hook.flock_velocity_coupling = 0.0
    legacy_hook.flock_cursor_compaction_radius = 60.0
    legacy_hook.flock_cursor_pull_strength = 0.40
    legacy_hook.flock_steering_fade_radius = 100.0

    models = {
        "RemakeVelocityCoupled (live)": (RemakePositionPBDFlocking(), hook),
        "LegacyPositionPBD (coupling=0)": (RemakePositionPBDFlocking(), legacy_hook),
        "ContinuousSpringDamper": (ContinuousSpringDamperFlocking(), hook),
    }

    report: dict[str, dict] = {}
    for name, (flock, model_hook) in models.items():
        rdf_w1, nn_w1, ov_rate, cv_sim, cv_orig_2t, cv_err_2t = [], [], [], [], [], []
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
            ov_rate.append(sc["structure"]["overlap_violation_rate"])
            cv_sim.append(sc["dynamics"]["speed_cv_sim"])
            cv_orig_2t.append(sc["dynamics"]["speed_cv_orig_2tick"])
            cv_err_2t.append(sc["dynamics"]["speed_cv_abs_error_2tick"])
            hd_sim.append(sc["dynamics"]["heading_std_sim_deg"])
            hd_orig_2t.append(sc["dynamics"]["heading_std_orig_2tick_deg"])
            hd_err_2t.append(sc["dynamics"]["heading_std_abs_error_2tick_deg"])
            c_h10.append(sc["rollout"]["centroid_rmse_h10"])
            chatter.append(sc["game_feel"]["angular_chatter_sim"])
        report[name] = {
            "slices": len(rdf_w1),
            "rdf_wasserstein_mean": round(float(np.nanmean(rdf_w1)), 3) if rdf_w1 else None,
            "nn_dist_wasserstein_mean": round(float(np.nanmean(nn_w1)), 3) if nn_w1 else None,
            "overlap_violation_rate_mean": round(float(np.nanmean(ov_rate)), 4) if ov_rate else None,
            "speed_cv_sim_mean": round(float(np.nanmean(cv_sim)), 4) if cv_sim else None,
            "speed_cv_orig_2tick_mean": round(float(np.nanmean(cv_orig_2t)), 4) if cv_orig_2t else None,
            "speed_cv_abs_error_2tick_mean": round(float(np.nanmean(cv_err_2t)), 4) if cv_err_2t else None,
            "heading_std_sim_deg_mean": round(float(np.nanmean(hd_sim)), 3) if hd_sim else None,
            "heading_std_orig_2tick_deg_mean": round(float(np.nanmean(hd_orig_2t)), 3) if hd_orig_2t else None,
            "heading_std_abs_error_2tick_deg_mean": round(float(np.nanmean(hd_err_2t)), 3) if hd_err_2t else None,
            "centroid_rmse_h10_orig_px": round(float(np.nanmean(c_h10)), 3) if c_h10 else None,
            "angular_chatter_sim_mean": round(float(np.nanmean(chatter)), 5) if chatter else None,
        }
    return {"evaluated_slices": len(slices), "models": report}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run layered flocking model benchmark.")
    parser.add_argument("--max-files", type=int, default=4)
    parser.add_argument("--max-slices", type=int, default=18)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    res = run_benchmark(args.max_files, args.max_slices)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
