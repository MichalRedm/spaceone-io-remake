#!/usr/bin/env python3
"""
Spawn shootback ringdown analysis comparing original Spaceone.io newborn ship trajectories
against headless C# `Game.Engine --physics-sim` on matching N=5->6 cruising births.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from analysis.bridge.csharp_runner import CSharpPhysicsBridge
from analysis.core.session_loader import get_playback_files, load_world_update_stream
from analysis.lag.clock_reconstructor import reconstruct_server_clock
from analysis.metrics.scorecard import compute_spawn_shootback_curve_error
from analysis.telemetry.regime_slicer import extract_regime_slices
from analysis.units.coordinate_scaler import CoordinateScaler


def analyze_spawn_shootback(max_files: int = 6, max_packets: int = 5000) -> dict:
    files = get_playback_files(max_files=max_files)
    v_ratios: list[list[float]] = []
    long_offsets: list[list[float]] = []

    for fp in files:
        pkts = load_world_update_stream(fp, max_packets=max_packets)
        session = reconstruct_server_clock(pkts, source_path=Path(fp).name)
        births = extract_regime_slices(
            session,
            recording_id=Path(fp).name,
            regimes=["spawn_shootback_births"],
            max_per_regime=30,
        )["spawn_shootback_births"]

        for sl in births:
            bidx = int(sl.metadata["birth_frame_idx"])
            nid = int(sl.metadata["newborn_id"])
            vr_row, lo_row = [], []
            ok = True
            for k in range(6):
                idx = bidx + k
                if idx >= len(sl.cell_ids) or nid not in sl.cell_ids[idx]:
                    ok = False
                    break
                ni = sl.cell_ids[idx].index(nid)
                settled_idx = [i for i, cid in enumerate(sl.cell_ids[idx]) if cid != nid]
                if not settled_idx:
                    ok = False
                    break
                sv = np.mean([sl.velocities[idx][i] for i in settled_idx], axis=0)
                sspd = float(np.linalg.norm(sv))
                if sspd < 3.0:
                    ok = False
                    break
                fwd = sv / sspd
                sc = np.mean([sl.positions[idx][i] for i in settled_idx], axis=0)
                nv = np.asarray(sl.velocities[idx][ni], dtype=np.float64)
                np_ = np.asarray(sl.positions[idx][ni], dtype=np.float64)
                vr_row.append(float(np.dot(nv, fwd) / sspd))
                lo_row.append(float(np.dot(np_ - sc, fwd)))
            if ok:
                v_ratios.append(vr_row)
                long_offsets.append(lo_row)

    orig_vr_med = np.median(np.asarray(v_ratios), axis=0) if v_ratios else np.zeros(6)
    orig_lo_med = np.median(np.asarray(long_offsets), axis=0) if long_offsets else np.zeros(6)

    # Compare against headless C# Game.Engine N=5->6 cruising birth
    bridge = CSharpPhysicsBridge()
    hook = bridge.dump_default_hook()
    scaler = CoordinateScaler.from_hook_dict(hook)
    step_ms = float(hook["StepTime"])
    v5 = float(hook["BaseThrust"][5]) * float(hook["BaseThrustConverter"]) * float(hook["MaxMomentumCoefficient"])
    sc_req = {
        "Name": "spawn_n5_to_n6",
        "HookOverrides": {"WorldSize": 8000, "OutOfBoundsDeathLine": 0},
        "TotalTicks": 10,
        "FleetAngle": 0.0,
        "FleetTurnSign": 1.0,
        "InitialShips": [
            {"X": -20.0, "Y": -18.0, "MomentumX": v5, "MomentumY": 0.0, "Angle": 0.0, "AngleMovement": 0.0},
            {"X": -20.0, "Y": 18.0, "MomentumX": v5, "MomentumY": 0.0, "Angle": 0.0, "AngleMovement": 0.0},
            {"X": 0.0, "Y": -18.0, "MomentumX": v5, "MomentumY": 0.0, "Angle": 0.0, "AngleMovement": 0.0},
            {"X": 0.0, "Y": 18.0, "MomentumX": v5, "MomentumY": 0.0, "Angle": 0.0, "AngleMovement": 0.0},
            {"X": 20.0, "Y": 0.0, "MomentumX": v5, "MomentumY": 0.0, "Angle": 0.0, "AngleMovement": 0.0},
        ],
        "Inputs": [
            {"Tick": t, "AimTargetX": 400.0, "AimTargetY": 0.0, "AddShips": 1 if t == 1 else 0}
            for t in range(10)
        ],
    }
    ticks = bridge.run_batch([sc_req])["Results"][0]["Ticks"]
    remake_vr, remake_lo = [], []
    # Newborn spawns on tick 2 (input tick=1)
    birth_tick = next(i for i, tk in enumerate(ticks) if len(tk["Ships"]) == 6)
    known_ids = {s["Id"] for s in ticks[birth_tick - 1]["Ships"]}
    newborn_id = next(s["Id"] for s in ticks[birth_tick]["Ships"] if s["Id"] not in known_ids)
    v_scale = scaler.orig_to_remake_velocity_scale()
    for k in range(6):
        tk = ticks[birth_tick + k]
        settled = [s for s in tk["Ships"] if s["Id"] != newborn_id]
        nb = next(s for s in tk["Ships"] if s["Id"] == newborn_id)
        sc_x = sum(s["X"] for s in settled) / len(settled)
        sv_x = sum(s["MomentumX"] for s in settled) / len(settled)
        remake_vr.append(round(nb["MomentumX"] / sv_x, 3))
        # Convert remake units back to orig px equivalent for comparison
        remake_lo.append(round(((nb["X"] - sc_x) / v_scale), 2))

    curve_err = compute_spawn_shootback_curve_error(
        orig_lo_med, orig_vr_med, np.asarray(remake_lo), np.asarray(remake_vr)
    )
    return {
        "original_births_analyzed": len(v_ratios),
        "orig_median_v_ratio_k0_5": [round(float(x), 3) for x in orig_vr_med],
        "orig_median_long_offset_orig_px_k0_5": [round(float(x), 2) for x in orig_lo_med],
        "remake_csharp_v_ratio_k0_5": remake_vr,
        "remake_csharp_long_offset_orig_eq_k0_5": remake_lo,
        "curve_error": {k: round(float(v), 3) for k, v in curve_err.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze spawn shootback ringdown vs C# Game.Engine.")
    parser.add_argument("--max-files", type=int, default=6)
    parser.add_argument("--max-packets", type=int, default=5000)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    res = analyze_spawn_shootback(args.max_files, args.max_packets)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
