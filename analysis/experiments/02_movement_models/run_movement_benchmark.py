#!/usr/bin/env python3
"""
Movement & cruise-curve benchmark comparing live C# `Game.Engine --physics-sim`
against pre-PR-5 legacy Hook overrides on archived Spaceone.io recordings:
  1. Unbiased `|dx|/5` straight-cruise equilibrium speed across fleet sizes N=1..30+
  2. Out-of-sample (split by recording) 15-tick turning rollout error (H15)
     across N=1, N=2..4, N=5..10, and N=11+ buckets.
     Note: turning rollouts scale world coordinates using each config's own
     `btc * mmc * step_ms` (matching `digital_twin.py`), isolating turn-rate and
     speed-dip curve shape from the legacy 1.198x viewport velocity inflation.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import numpy as np

from analysis.bridge.csharp_runner import CSharpPhysicsBridge
from analysis.core.session_loader import get_playback_files, load_world_update_stream
from analysis.lag.clock_reconstructor import reconstruct_server_clock
from analysis.recorder_bridge.digital_twin import DEFAULT_AIM_TARGET_DIST_ORIG_PX
from analysis.units.coordinate_scaler import CoordinateScaler, UnitSpace


LEGACY_PRE_PR5_BASE_THRUST: list[float] = [
    0.000,
    13.600, 11.799, 10.857, 10.236, 9.778, 9.419, 9.126, 8.880, 8.668, 8.483,
    8.319, 8.172, 8.038, 7.917, 7.806, 7.704, 7.608, 7.520, 7.437, 7.359,
    7.285, 7.217, 7.151, 7.089, 7.030, 6.974, 6.920, 6.869, 6.819, 6.772,
    6.727, 6.683, 6.641, 6.601, 6.562, 6.524, 6.487, 6.452, 6.418, 6.384,
    6.352, 6.321, 6.290, 6.261, 6.232, 6.204, 6.177, 6.150, 6.124, 6.099,
    6.074, 6.050, 6.026, 6.003, 5.981, 5.959, 5.937, 5.916, 5.895, 5.875,
    5.855, 5.836, 5.817, 5.798, 5.780, 5.761, 5.744, 5.726, 5.709, 5.692,
    5.676, 5.660, 5.644, 5.628, 5.612, 5.597, 5.582, 5.567, 5.553, 5.539,
    5.525, 5.511, 5.497, 5.484, 5.470, 5.457, 5.444, 5.432, 5.419, 5.407,
    5.394, 5.382, 5.370, 5.359, 5.347, 5.335, 5.324, 5.312, 5.300, 5.289,
]

LEGACY_PRE_PR5_OVERRIDES: dict[str, Any] = {
    "BaseThrust": LEGACY_PRE_PR5_BASE_THRUST,
    "BaseThrustConverter": 0.0024,
    "TurnRate": 0.1393,
    "TurnRateMulti": 0.0,
    "SpeedDip": 0.4036,
    "BoostPeakBase": 40.12,
    "BoostPeakSlope": 5.00,
    "ShotThrustConverter": 0.00156,
}


def _finite_or_none(val: float, ndigits: int = 4) -> float | None:
    return round(float(val), ndigits) if math.isfinite(val) else None


def _bucket_for_n(n: int) -> str:
    if n == 1:
        return "N=1"
    if n <= 4:
        return "N=2..4"
    if n <= 10:
        return "N=5..10"
    return "N=11+"


def _wrap_angle(diff: float) -> float:
    return (diff + math.pi) % (2.0 * math.pi) - math.pi


def _collect_fleet_timelines(session) -> dict[int, list[dict[str, Any]]]:
    """Extracts per-fleet contiguous ship timelines keyed by reconstructed server tick."""
    timelines: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for rec in session.packets:
        wu = rec.world_update
        fleets = wu.get("fleets", []) if isinstance(wu, dict) else []
        for fl in fleets:
            fid = int(fl["id"])
            ships = [
                c
                for c in fl.get("cells", [])
                if not c.get("isBullet", False)
                and not c.get("isFood", False)
                and not c.get("isSplitting", False)
                and not c.get("isInDecay", False)
            ]
            if not ships:
                continue
            ships.sort(key=lambda c: int(c["id"]))
            n = len(ships)
            srv_n = int(fl.get("fleetSizeOnServer", n) or n)
            if srv_n != n:
                continue
            positions = np.array([[float(c["x"]), float(c["y"])] for c in ships], dtype=np.float64)
            velocities = np.array([[float(c["velX"]), float(c["velY"])] for c in ships], dtype=np.float64)
            mean_v = np.mean(velocities, axis=0)
            cx, cy = float(np.mean(positions[:, 0])), float(np.mean(positions[:, 1]))
            dbf_x = float(fl.get("dbfx", 0.0))
            dbf_y = float(fl.get("dbfy", 0.0))
            dlen = math.hypot(dbf_x, dbf_y)
            if dlen < 1e-6:
                vlen = float(np.linalg.norm(mean_v))
                if vlen > 1e-6:
                    dbf_x, dbf_y = float(mean_v[0] / vlen), float(mean_v[1] / vlen)
                else:
                    dbf_x, dbf_y = 1.0, 0.0
            else:
                dbf_x /= dlen
                dbf_y /= dlen
            timelines[fid].append(
                {
                    "tick": int(rec.tick_index),
                    "fid": fid,
                    "n": n,
                    "cell_ids": [int(c["id"]) for c in ships],
                    "is_dashing": bool(fl.get("isDashing", False)),
                    "cx": cx,
                    "cy": cy,
                    "positions": positions,
                    "velocities": velocities,
                    "mean_v": mean_v,
                    "dbf": (dbf_x, dbf_y),
                }
            )
    return timelines


def _extract_cruise_and_turn_windows(
    max_files: int,
    max_packets: int,
    max_turn_per_bucket: int,
) -> tuple[dict[int, list[float]], list[dict[str, Any]]]:
    cruise_by_n: dict[int, list[float]] = defaultdict(list)
    turn_windows_by_split_bucket: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    files = get_playback_files(max_files=max_files)
    horizon = 15

    for f_idx, fp in enumerate(files):
        pkts = load_world_update_stream(fp, max_packets=max_packets)
        if not pkts:
            continue
        session = reconstruct_server_clock(pkts, source_path=Path(fp).name)
        timelines = _collect_fleet_timelines(session)
        split = "train" if (f_idx % 2 == 0) else "test"

        for frames in timelines.values():
            if len(frames) < 40:
                continue

            dash_ticks = [fr["tick"] for fr in frames if fr["is_dashing"]]
            near_dash = set()
            for dt in dash_ticks:
                for k in range(-35, 36):
                    near_dash.add(dt + k)

            # 1. Unbiased |dx|/5 straight cruise speeds
            for i in range(len(frames) - 5):
                f0 = frames[i]
                f5 = frames[i + 5]
                if f5["tick"] - f0["tick"] != 5 or f0["n"] != f5["n"]:
                    continue
                if any(frames[i + k]["tick"] in near_dash for k in range(6)):
                    continue
                if any(frames[i + k + 1]["tick"] - frames[i + k]["tick"] != 1 for k in range(5)):
                    continue
                if f0["cell_ids"] != f5["cell_ids"]:
                    continue
                a0 = math.atan2(f0["dbf"][1], f0["dbf"][0])
                a5 = math.atan2(f5["dbf"][1], f5["dbf"][0])
                if abs(_wrap_angle(a5 - a0)) > 0.06:
                    continue
                disp = math.hypot(f5["cx"] - f0["cx"], f5["cy"] - f0["cy"])
                spd = disp / 5.0
                if 3.0 <= spd <= 25.0:
                    cruise_by_n[f0["n"]].append(spd)

            # 2. 15-tick turning rollout windows (split by recording index: even=train, odd=test)
            i = 0
            while i < len(frames) - horizon - 1:
                f0 = frames[i]
                n = f0["n"]
                bucket = _bucket_for_n(n)
                key = (split, bucket)
                if len(turn_windows_by_split_bucket[key]) >= max_turn_per_bucket:
                    i += 5
                    continue
                ok = True
                for k in range(horizon + 1):
                    fk = frames[i + k]
                    if (
                        fk["tick"] - f0["tick"] != k
                        or fk["n"] != n
                        or fk["cell_ids"] != f0["cell_ids"]
                        or fk["is_dashing"]
                    ):
                        ok = False
                        break
                if not ok:
                    i += 1
                    continue
                a_prev = math.atan2(f0["dbf"][1], f0["dbf"][0])
                ang_sum = 0.0
                ang_max = 0.0
                for k in range(1, horizon + 1):
                    ak = math.atan2(frames[i + k]["dbf"][1], frames[i + k]["dbf"][0])
                    da = abs(_wrap_angle(ak - a_prev))
                    ang_sum += da
                    if da > ang_max:
                        ang_max = da
                    a_prev = ak
                if ang_sum < 0.45 and ang_max < 0.25:
                    i += 3
                    continue
                if f0["tick"] in near_dash:
                    i += 5
                    continue
                if float(np.linalg.norm(f0["mean_v"])) < 3.0:
                    i += 3
                    continue
                turn_windows_by_split_bucket[key].append(
                    {
                        "recording": Path(fp).name,
                        "split": split,
                        "bucket": bucket,
                        "n": n,
                        "frames": frames[i : i + horizon + 1],
                    }
                )
                i += horizon  # non-overlapping windows

    windows: list[dict[str, Any]] = []
    for key in sorted(turn_windows_by_split_bucket.keys()):
        windows.extend(turn_windows_by_split_bucket[key])
    return cruise_by_n, windows


def _build_turn_request(win: dict[str, Any], hook: dict[str, Any], overrides: dict[str, Any], name: str) -> dict[str, Any]:
    merged_btc = float(overrides.get("BaseThrustConverter", hook["BaseThrustConverter"]))
    mmc = float(overrides.get("MaxMomentumCoefficient", hook["MaxMomentumCoefficient"]))
    step_ms = float(overrides.get("StepTime", hook["StepTime"]))
    world_scale = merged_btc * mmc * step_ms

    frames = win["frames"]
    f0 = frames[0]
    cx0, cy0 = f0["cx"], f0["cy"]
    init_ships = []
    for i in range(win["n"]):
        px = (float(f0["positions"][i, 0]) - cx0) * world_scale
        py = (float(f0["positions"][i, 1]) - cy0) * world_scale
        vx = float(f0["velocities"][i, 0]) * world_scale / step_ms
        vy = float(f0["velocities"][i, 1]) * world_scale / step_ms
        ang = math.atan2(vy, vx) if math.hypot(vx, vy) > 1e-6 else 0.0
        init_ships.append(
            {
                "X": px,
                "Y": py,
                "MomentumX": vx,
                "MomentumY": vy,
                "Angle": ang,
                "AngleMovement": ang,
            }
        )

    fleet_angle = math.atan2(f0["dbf"][1], f0["dbf"][0])
    aim_dist = DEFAULT_AIM_TARGET_DIST_ORIG_PX * world_scale
    inputs = []
    for t in range(len(frames) - 1):
        ux, uy = frames[t + 1]["dbf"]
        inputs.append({"Tick": t, "AimTargetX": ux * aim_dist, "AimTargetY": uy * aim_dist})

    hook_ov = {"WorldSize": 16000, "OutOfBoundsDeathLine": 0}
    hook_ov.update(overrides)
    return {
        "Name": name,
        "HookOverrides": hook_ov,
        "TotalTicks": len(frames) - 1,
        "FleetAngle": fleet_angle,
        "FleetTurnSign": 1.0,
        "InitialShips": init_ships,
        "Inputs": inputs,
    }


def _eval_turn_batch(
    bridge: CSharpPhysicsBridge,
    windows: list[dict[str, Any]],
    default_hook: dict[str, Any],
    overrides: dict[str, Any],
    label: str,
) -> dict[str, dict[str, float]]:
    if not windows:
        return {}
    merged_btc = float(overrides.get("BaseThrustConverter", default_hook["BaseThrustConverter"]))
    mmc = float(overrides.get("MaxMomentumCoefficient", default_hook["MaxMomentumCoefficient"]))
    step_ms = float(overrides.get("StepTime", default_hook["StepTime"]))
    world_scale = merged_btc * mmc * step_ms
    scaler = CoordinateScaler(
        base_thrust_converter=merged_btc,
        max_momentum_coeff=mmc,
        tick_ms=step_ms,
    )

    reqs = [_build_turn_request(w, default_hook, overrides, f"{label}_{idx}") for idx, w in enumerate(windows)]
    cs_batch = bridge.run_batch(reqs)

    errs_orig_by_bucket: dict[str, list[float]] = defaultdict(list)
    errs_mvw_by_bucket: dict[str, list[float]] = defaultdict(list)
    for w, cs_res in zip(windows, cs_batch["Results"]):
        if w["split"] != "test":
            continue
        f0 = w["frames"][0]
        f_end = w["frames"][-1]
        t_end = cs_res["Ticks"][-1]["Ships"]
        if not t_end:
            continue
        sim_cx = float(np.mean([s["X"] for s in t_end])) / world_scale + f0["cx"]
        sim_cy = float(np.mean([s["Y"] for s in t_end])) / world_scale + f0["cy"]
        err_orig = math.hypot(sim_cx - f_end["cx"], sim_cy - f_end["cy"])
        err_mvw = scaler.to_mvw(err_orig, UnitSpace.ORIGINAL_PX)
        errs_orig_by_bucket[w["bucket"]].append(err_orig)
        errs_mvw_by_bucket[w["bucket"]].append(err_mvw)

    out: dict[str, dict[str, float]] = {}
    all_orig: list[float] = []
    all_mvw: list[float] = []
    for bucket in ("N=1", "N=2..4", "N=5..10", "N=11+"):
        eo = errs_orig_by_bucket.get(bucket, [])
        em = errs_mvw_by_bucket.get(bucket, [])
        if eo:
            all_orig.extend(eo)
            all_mvw.extend(em)
            out[bucket] = {
                "count": len(eo),
                "h15_orig_px_mean": round(float(np.mean(eo)), 3),
                "h15_mvw_mean": round(float(np.mean(em)), 3),
            }
    if all_orig:
        out["ALL_TEST"] = {
            "count": len(all_orig),
            "h15_orig_px_mean": round(float(np.mean(all_orig)), 3),
            "h15_mvw_mean": round(float(np.mean(all_mvw)), 3),
        }
    return out


def run_benchmark(
    max_files: int = 17,
    max_packets: int = 15000,
    max_turn_per_bucket: int = 35,
    output_path: Path | None = None,
) -> dict[str, Any]:
    bridge = CSharpPhysicsBridge()
    default_hook = bridge.dump_default_hook()
    live_scaler = CoordinateScaler.from_hook_dict(default_hook)
    legacy_scaler = CoordinateScaler(
        base_thrust_converter=LEGACY_PRE_PR5_OVERRIDES["BaseThrustConverter"],
        max_momentum_coeff=float(default_hook["MaxMomentumCoefficient"]),
        tick_ms=float(default_hook["StepTime"]),
    )

    cruise_by_n, windows = _extract_cruise_and_turn_windows(
        max_files=max_files,
        max_packets=max_packets,
        max_turn_per_bucket=max_turn_per_bucket,
    )

    # 1. Straight-cruise comparison using live C# Hook values
    step_ms = float(default_hook["StepTime"])
    ticks_per_s = 1000.0 / step_ms
    cruise_rows: list[dict[str, Any]] = []
    live_sq_errs_orig: list[float] = []
    leg_sq_errs_orig: list[float] = []
    live_sq_errs_mvw: list[float] = []
    leg_sq_errs_mvw: list[float] = []

    for n in sorted(cruise_by_n.keys()):
        samples = cruise_by_n[n]
        if len(samples) < 15 or n <= 0 or n >= len(default_hook["BaseThrust"]):
            continue
        orig_med = float(np.median(samples))
        orig_mvw_s = live_scaler.to_mvw(orig_med * ticks_per_s, UnitSpace.ORIGINAL_PX)

        live_tick_remake = float(default_hook["BaseThrust"][n]) * float(default_hook["BaseThrustConverter"]) * float(default_hook["MaxMomentumCoefficient"]) * step_ms
        live_mvw_s = live_scaler.to_mvw(live_tick_remake * ticks_per_s, UnitSpace.REMAKE_UNITS)
        live_orig_equiv = live_tick_remake / live_scaler.orig_to_remake_spatial_scale(n)

        leg_tick_remake = float(LEGACY_PRE_PR5_BASE_THRUST[n]) * LEGACY_PRE_PR5_OVERRIDES["BaseThrustConverter"] * float(default_hook["MaxMomentumCoefficient"]) * step_ms
        leg_mvw_s = legacy_scaler.to_mvw(leg_tick_remake * ticks_per_s, UnitSpace.REMAKE_UNITS)
        leg_orig_equiv = leg_tick_remake / legacy_scaler.orig_to_remake_spatial_scale(n)

        live_sq_errs_orig.append((live_orig_equiv - orig_med) ** 2)
        leg_sq_errs_orig.append((leg_orig_equiv - orig_med) ** 2)
        live_sq_errs_mvw.append((live_mvw_s - orig_mvw_s) ** 2)
        leg_sq_errs_mvw.append((leg_mvw_s - orig_mvw_s) ** 2)

        cruise_rows.append(
            {
                "n": n,
                "samples": len(samples),
                "orig_px_per_tick": round(orig_med, 3),
                "orig_mvw_s": round(orig_mvw_s, 2),
                "live_mvw_s": round(live_mvw_s, 2),
                "live_err_pct": round(100.0 * (live_mvw_s - orig_mvw_s) / orig_mvw_s, 2),
                "legacy_mvw_s": round(leg_mvw_s, 2),
                "legacy_err_pct": round(100.0 * (leg_mvw_s - orig_mvw_s) / orig_mvw_s, 2),
            }
        )

    # 2. Out-of-sample 15-tick turning rollout via C# Game.Engine --physics-sim
    live_turn = _eval_turn_batch(bridge, windows, default_hook, {}, "live")
    legacy_turn = _eval_turn_batch(bridge, windows, default_hook, LEGACY_PRE_PR5_OVERRIDES, "legacy")

    report: dict[str, Any] = {
        "files_scanned": max_files,
        "turn_windows_total": len(windows),
        "turn_windows_test": sum(1 for w in windows if w["split"] == "test"),
        "unity_scale_check": {
            "spatial_scale_1000_over_1920": round(live_scaler.orig_to_remake_spatial_scale(1), 6),
            "velocity_scale": round(live_scaler.orig_to_remake_velocity_scale(), 6),
            "bullet_velocity_scale": round(live_scaler.orig_to_remake_bullet_velocity_scale(), 6),
            "velocity_over_spatial_ratio": round(
                live_scaler.orig_to_remake_velocity_scale() / live_scaler.orig_to_remake_spatial_scale(1), 6
            ),
        },
        "cruise_summary": {
            "num_fleet_sizes": len(cruise_rows),
            "live_rmse_orig_px_per_tick": _finite_or_none(math.sqrt(float(np.mean(live_sq_errs_orig))), 4) if live_sq_errs_orig else None,
            "legacy_rmse_orig_px_per_tick": _finite_or_none(math.sqrt(float(np.mean(leg_sq_errs_orig))), 4) if leg_sq_errs_orig else None,
            "live_rmse_mvw_s": _finite_or_none(math.sqrt(float(np.mean(live_sq_errs_mvw))), 3) if live_sq_errs_mvw else None,
            "legacy_rmse_mvw_s": _finite_or_none(math.sqrt(float(np.mean(leg_sq_errs_mvw))), 3) if leg_sq_errs_mvw else None,
        },
        "cruise_by_n": cruise_rows,
        "turning_h15_test": {
            "live": live_turn,
            "legacy_pre_pr5": legacy_turn,
        },
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark movement & cruise curve vs pre-PR-5 legacy Hook.")
    parser.add_argument("--max-files", type=int, default=17)
    parser.add_argument("--max-packets", type=int, default=15000)
    parser.add_argument("--max-turn-per-bucket", type=int, default=35)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("analysis/datasets/movement_benchmark_results.json"),
    )
    args = parser.parse_args()

    report = run_benchmark(
        max_files=args.max_files,
        max_packets=args.max_packets,
        max_turn_per_bucket=args.max_turn_per_bucket,
        output_path=args.output,
    )
    print("=== Movement & Cruise Curve Benchmark ===")
    sc = report["unity_scale_check"]
    print(
        f"Unity scale check: spatial={sc['spatial_scale_1000_over_1920']:.6f}, "
        f"vel={sc['velocity_scale']:.6f}, bullet={sc['bullet_velocity_scale']:.6f}, "
        f"ratio={sc['velocity_over_spatial_ratio']:.6f}"
    )
    cs = report["cruise_summary"]
    print(
        f"Cruise RMSE ({cs['num_fleet_sizes']} N values): "
        f"orig px/tick {cs['legacy_rmse_orig_px_per_tick']} -> {cs['live_rmse_orig_px_per_tick']} | "
        f"mVW/s {cs['legacy_rmse_mvw_s']} -> {cs['live_rmse_mvw_s']}"
    )
    print("Cruise sample (selected N):")
    for row in report["cruise_by_n"]:
        if row["n"] in (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30):
            print(
                f"  N={row['n']:2d} (n={row['samples']:4d}): orig={row['orig_px_per_tick']:5.2f} px/t ({row['orig_mvw_s']:6.2f} mVW/s) | "
                f"legacy={row['legacy_mvw_s']:6.2f} ({row['legacy_err_pct']:+5.2f}%) | "
                f"live={row['live_mvw_s']:6.2f} ({row['live_err_pct']:+5.2f}%)"
            )
    print(f"Out-of-sample turning H15 (test windows={report['turn_windows_test']}):")
    for bucket in ("N=1", "N=2..4", "N=5..10", "N=11+", "ALL_TEST"):
        lv = report["turning_h15_test"]["live"].get(bucket)
        lg = report["turning_h15_test"]["legacy_pre_pr5"].get(bucket)
        if lv and lg:
            print(
                f"  {bucket:8s} (n={lv['count']:2d}): "
                f"orig_px {lg['h15_orig_px_mean']:6.2f} -> {lv['h15_orig_px_mean']:6.2f} | "
                f"mVW {lg['h15_mvw_mean']:6.2f} -> {lv['h15_mvw_mean']:6.2f}"
            )
    print(f"Saved: {args.output}")


if __name__ == "__main__":
    main()
