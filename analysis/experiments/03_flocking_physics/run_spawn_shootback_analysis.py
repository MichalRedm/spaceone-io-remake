#!/usr/bin/env python3
"""
Spawn shootback ringdown analysis comparing original Spaceone.io newborn ship trajectories
(both exact `Cell.cpp` 60 FPS rendered on-screen curves in mVW across N=2, 3..5, 6..10, 11+
and legacy raw server-wire curves) against headless C# `Game.Engine --physics-sim` for both
live defaults and pre-PR-4 legacy Hook overrides.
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
from analysis.lag.observation_operator import ForwardObservationOperator
from analysis.metrics.scorecard import compute_spawn_shootback_curve_error
from analysis.units.coordinate_scaler import CoordinateScaler, UnitSpace


LEGACY_PRE_PR4_OVERRIDES: dict[str, Any] = {
    "ShipSpawnForwardLead": 0.50,
    "ShipAddMomentumMultiplier": 0.20,
    "ShipSpawnRampTicks": 3,
    "ShipSpawnCatchupMultiplier": 1.15,
    "ShipSpawnRampDecay": 0.0,
}


def _finite_or_none(val: float, ndigits: int = 3) -> float | None:
    return round(float(val), ndigits) if math.isfinite(val) else None


def _round_list(vals: np.ndarray | list[float], ndigits: int = 3) -> list[float | None]:
    return [_finite_or_none(float(x), ndigits) for x in vals]


def _build_remake_birth_request(
    name: str,
    n_init: int,
    hook: dict[str, Any],
    extra_overrides: dict[str, Any] | None = None,
    settle_ticks: int = 15,
    post_ticks: int = 12,
) -> dict[str, Any]:
    vn = float(hook["BaseThrust"][n_init]) * float(hook["BaseThrustConverter"]) * float(hook["MaxMomentumCoefficient"])
    cols = max(1, int(math.ceil(math.sqrt(n_init))))
    rows = max(1, int(math.ceil(n_init / cols)))
    init_ships = []
    for idx in range(n_init):
        r, c = idx // cols, idx % cols
        init_ships.append(
            {
                "X": (c - (cols - 1) / 2.0) * 19.0,
                "Y": (r - (rows - 1) / 2.0) * 19.0,
                "MomentumX": vn,
                "MomentumY": 0.0,
                "Angle": 0.0,
                "AngleMovement": 0.0,
            }
        )
    overrides: dict[str, Any] = {"WorldSize": 8000, "OutOfBoundsDeathLine": 0}
    if extra_overrides:
        overrides.update(extra_overrides)
    total_ticks = settle_ticks + 1 + post_ticks
    return {
        "Name": name,
        "HookOverrides": overrides,
        "TotalTicks": total_ticks,
        "FleetAngle": 0.0,
        "FleetTurnSign": 1.0,
        "InitialShips": init_ships,
        "Inputs": [
            {"Tick": t, "AimTargetX": 400.0, "AimTargetY": 0.0, "AddShips": 1 if t == settle_ticks else 0}
            for t in range(total_ticks)
        ],
    }


def _extract_remake_birth_curve(
    ticks: list[dict[str, Any]],
    n_init: int,
    scaler: CoordinateScaler,
    v_scale: float,
) -> dict[str, Any]:
    n_after = n_init + 1
    birth_tick = next(i for i, tk in enumerate(ticks) if len(tk["Ships"]) == n_after)
    known_ids = {s["Id"] for s in ticks[birth_tick - 1]["Ships"]}
    newborn_id = next(s["Id"] for s in ticks[birth_tick]["Ships"] if s["Id"] not in known_ids)

    rend_lo_mvw: list[float] = []
    wire_lo_orig_eq: list[float] = []
    v_ratios: list[float] = []

    for k in range(9):
        tk = ticks[birth_tick + k]
        nb = next(s for s in tk["Ships"] if s["Id"] == newborn_id)
        settled = [s for s in tk["Ships"] if s["Id"] != newborn_id]
        sc_x = sum(s["X"] for s in settled) / len(settled)
        sc_y = sum(s["Y"] for s in settled) / len(settled)
        sv_x = sum(s["MomentumX"] for s in settled) / len(settled)
        sv_y = sum(s["MomentumY"] for s in settled) / len(settled)
        sspd = math.hypot(sv_x, sv_y)
        fx, fy = (sv_x / sspd, sv_y / sspd) if sspd > 1e-9 else (1.0, 0.0)
        dx, dy = nb["X"] - sc_x, nb["Y"] - sc_y
        proj_remake = dx * fx + dy * fy
        rend_lo_mvw.append(scaler.to_mvw(proj_remake, UnitSpace.REMAKE_UNITS, fleet_size=n_after))
        wire_lo_orig_eq.append(proj_remake / v_scale)
        vr = (nb["MomentumX"] * fx + nb["MomentumY"] * fy) / sspd if sspd > 1e-9 else 0.0
        v_ratios.append(vr)

    def _is_backmost(k: int) -> bool:
        tk = ticks[birth_tick + k]
        nb = next(s for s in tk["Ships"] if s["Id"] == newborn_id)
        settled = [s for s in tk["Ships"] if s["Id"] != newborn_id]
        sc_x = sum(s["X"] for s in settled) / len(settled)
        sc_y = sum(s["Y"] for s in settled) / len(settled)
        sv_x = sum(s["MomentumX"] for s in settled) / len(settled)
        sv_y = sum(s["MomentumY"] for s in settled) / len(settled)
        sspd = math.hypot(sv_x, sv_y)
        fx, fy = (sv_x / sspd, sv_y / sspd) if sspd > 1e-9 else (1.0, 0.0)
        nb_p = (nb["X"] - sc_x) * fx + (nb["Y"] - sc_y) * fy
        s_ps = [(s["X"] - sc_x) * fx + (s["Y"] - sc_y) * fy for s in settled]
        return nb_p < min(s_ps)

    return {
        "rend_lo_mvw_0_320ms": rend_lo_mvw,
        "wire_lo_orig_eq_k0_5": wire_lo_orig_eq[:6],
        "v_ratio_k0_7": v_ratios[:8],
        "v_ratio_k0_5": v_ratios[:6],
        "settled_320ms_mvw": rend_lo_mvw[8],
        "backmost_k5": _is_backmost(5),
        "backmost_k8": _is_backmost(8),
    }


def analyze_spawn_shootback(max_files: int = 10, max_packets: int = 15000) -> dict[str, Any]:
    files = get_playback_files(max_files=max_files)
    t_samples = np.arange(0.0, 320.0 + 1e-6, 40.0, dtype=np.float64)
    arr_clean_s = np.array([(j - 13) * 40.0 for j in range(22)], dtype=np.float64)
    arr_clean_nb = np.array([k * 40.0 for k in range(9)], dtype=np.float64)

    bridge = CSharpPhysicsBridge()
    hook = bridge.dump_default_hook()
    scaler = CoordinateScaler.from_hook_dict(hook)
    v_scale = scaler.orig_to_remake_velocity_scale()

    buckets: dict[str, list[dict[str, Any]]] = {
        "N=2": [],
        "N=3..5": [],
        "N=6..10": [],
        "N=11+": [],
    }
    wire_v_ratios_n3p: list[list[float]] = []
    wire_long_offsets_n3p: list[list[float]] = []

    for fp in files:
        pkts = load_world_update_stream(fp, max_packets=max_packets)
        session = reconstruct_server_clock(pkts, source_path=Path(fp).name)
        timelines: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for rec in session.packets:
            for fl in rec.world_update.get("fleets", []):
                fid = int(fl["id"])
                cells = [
                    c
                    for c in fl.get("cells", [])
                    if not c.get("isFood")
                    and not c.get("isBullet")
                    and not c.get("isSplitting")
                    and not c.get("isInDecay")
                ]
                if not cells:
                    continue
                cells.sort(key=lambda c: int(c["id"]))
                timelines[fid].append(
                    {
                        "tick_index": rec.tick_index,
                        "is_dashing": bool(fl.get("isDashing", False)),
                        "cell_ids": [int(c["id"]) for c in cells],
                        "positions": [[float(c["x"]), float(c["y"])] for c in cells],
                        "velocities": [[float(c["velX"]), float(c["velY"])] for c in cells],
                    }
                )

        for frames in timelines.values():
            for i in range(4, len(frames) - 10):
                if any(frames[j]["is_dashing"] for j in range(i - 3, i + 9)):
                    continue
                if any(frames[j]["tick_index"] != frames[j - 1]["tick_index"] + 1 for j in range(i - 2, i + 9)):
                    continue
                prev_ids = set(frames[i - 1]["cell_ids"])
                cur_ids = set(frames[i]["cell_ids"])
                added = cur_ids - prev_ids
                if len(added) != 1 or len(prev_ids - cur_ids) != 0 or len(prev_ids) < 1:
                    continue
                nid = next(iter(added))
                if any(nid not in frames[j]["cell_ids"] or len(frames[j]["cell_ids"]) != len(cur_ids) for j in range(i, i + 9)):
                    continue
                common = sorted(prev_ids)
                if any(any(c not in frames[j]["cell_ids"] for c in common) for j in range(i - 3, i + 9)):
                    continue

                s0 = [frames[i]["cell_ids"].index(c) for c in common]
                sv0 = np.mean([frames[i]["velocities"][x] for x in s0], axis=0)
                spd0 = float(np.linalg.norm(sv0))
                if spd0 < 5.0:
                    continue
                s5 = [frames[i + 5]["cell_ids"].index(c) for c in common]
                sv5 = np.mean([frames[i + 5]["velocities"][x] for x in s5], axis=0)
                spd5 = float(np.linalg.norm(sv5))
                if spd5 < 5.0 or float(np.dot(sv0 / spd0, sv5 / spd5)) < 0.96:
                    continue

                n_after = len(common) + 1
                settled_rendered = []
                for cid in common:
                    p_real = np.array(
                        [frames[j]["positions"][frames[j]["cell_ids"].index(cid)] for j in range(i - 3, i + 9)],
                        dtype=np.float64,
                    )
                    v0 = p_real[1] - p_real[0]
                    p_pre = np.array([p_real[0] - (10 - r) * v0 for r in range(10)], dtype=np.float64)
                    settled_rendered.append(
                        ForwardObservationOperator.render_original_cell_cpp_timeline(
                            np.vstack([p_pre, p_real]), arr_clean_s, t_samples
                        )
                    )
                s_rmean = np.mean(settled_rendered, axis=0)
                nb_pos = np.array(
                    [frames[j]["positions"][frames[j]["cell_ids"].index(nid)] for j in range(i, i + 9)],
                    dtype=np.float64,
                )
                nb_r = ForwardObservationOperator.render_original_cell_cpp_timeline(nb_pos, arr_clean_nb, t_samples)

                rlo_mvw: list[float] = []
                v_rend: list[float] = []
                rlo_ok = True
                for k in range(9):
                    f = frames[i + k]
                    si = [f["cell_ids"].index(c) for c in common]
                    sv = np.mean([f["velocities"][x] for x in si], axis=0)
                    sv_norm = float(np.linalg.norm(sv))
                    if sv_norm < 1e-9:
                        rlo_ok = False
                        break
                    fwd = sv / sv_norm
                    rlo_mvw.append(scaler.to_mvw(float(np.dot(nb_r[k] - s_rmean[k], fwd)), UnitSpace.ORIGINAL_PX))
                    if k < 8:
                        ds_s = float(np.dot(s_rmean[k + 1] - s_rmean[k], fwd))
                        ds_n = float(np.dot(nb_r[k + 1] - nb_r[k], fwd))
                        if abs(ds_s) > 1.0:
                            v_rend.append(ds_n / ds_s)
                if not rlo_ok or len(rlo_mvw) != 9:
                    continue

                if n_after >= 4:
                    vr_row, lo_row = [], []
                    ok = True
                    for k in range(6):
                        f = frames[i + k]
                        ni = f["cell_ids"].index(nid)
                        si = [f["cell_ids"].index(c) for c in common]
                        sv = np.mean([f["velocities"][x] for x in si], axis=0)
                        sspd = float(np.linalg.norm(sv))
                        if sspd < 3.0:
                            ok = False
                            break
                        fwd = sv / sspd
                        sc = np.mean([f["positions"][x] for x in si], axis=0)
                        nv = np.asarray(f["velocities"][ni], dtype=np.float64)
                        np_ = np.asarray(f["positions"][ni], dtype=np.float64)
                        vr_row.append(float(np.dot(nv, fwd) / sspd))
                        lo_row.append(float(np.dot(np_ - sc, fwd)))
                    if ok:
                        wire_v_ratios_n3p.append(vr_row)
                        wire_long_offsets_n3p.append(lo_row)

                rec_entry = {"rlo_mvw": rlo_mvw, "v_rend": v_rend}
                if n_after == 2:
                    buckets["N=2"].append(rec_entry)
                elif n_after <= 5:
                    buckets["N=3..5"].append(rec_entry)
                elif n_after <= 10:
                    buckets["N=6..10"].append(rec_entry)
                else:
                    buckets["N=11+"].append(rec_entry)

    total_births = sum(len(v) for v in buckets.values())
    if total_births == 0 or not wire_v_ratios_n3p:
        return {"valid": False, "original_births_analyzed": total_births}

    bucket_specs = [("N=2", 1), ("N=3..5", 3), ("N=6..10", 5), ("N=11+", 12)]
    requests = []
    for label, n_init in bucket_specs:
        requests.append(_build_remake_birth_request(f"live_{label}", n_init, hook))
        requests.append(_build_remake_birth_request(f"legacy_{label}", n_init, hook, LEGACY_PRE_PR4_OVERRIDES))
    batch_results = bridge.run_batch(requests)["Results"]

    rendered_buckets: dict[str, Any] = {}
    live_rmses_n4p: list[float] = []
    legacy_rmses_n4p: list[float] = []
    live_rmses_all: list[float] = []
    legacy_rmses_all: list[float] = []
    live_n6_curve: dict[str, Any] | None = None

    for idx, (label, n_init) in enumerate(bucket_specs):
        items = buckets[label]
        if not items:
            continue
        valid_rlo = [x["rlo_mvw"] for x in items if len(x["rlo_mvw"]) == 9]
        if not valid_rlo:
            continue
        orig_rlo = np.median(valid_rlo, axis=0)
        valid_vr = [x["v_rend"] for x in items if len(x["v_rend"]) == 8]
        orig_vr = np.median(valid_vr, axis=0) if valid_vr else np.full(8, math.nan)

        live_curve = _extract_remake_birth_curve(batch_results[2 * idx]["Ticks"], n_init, scaler, v_scale)
        legacy_curve = _extract_remake_birth_curve(batch_results[2 * idx + 1]["Ticks"], n_init, scaler, v_scale)
        if label == "N=6..10":
            live_n6_curve = live_curve

        live_rmse = float(np.sqrt(np.mean((np.asarray(live_curve["rend_lo_mvw_0_320ms"]) - orig_rlo) ** 2)))
        legacy_rmse = float(np.sqrt(np.mean((np.asarray(legacy_curve["rend_lo_mvw_0_320ms"]) - orig_rlo) ** 2)))
        live_v_rmse = (
            float(np.sqrt(np.mean((np.asarray(live_curve["v_ratio_k0_7"]) - orig_vr) ** 2)))
            if np.all(np.isfinite(orig_vr))
            else math.nan
        )
        legacy_v_rmse = (
            float(np.sqrt(np.mean((np.asarray(legacy_curve["v_ratio_k0_7"]) - orig_vr) ** 2)))
            if np.all(np.isfinite(orig_vr))
            else math.nan
        )

        live_rmses_all.append(live_rmse)
        legacy_rmses_all.append(legacy_rmse)
        if n_init >= 3:
            live_rmses_n4p.append(live_rmse)
            legacy_rmses_n4p.append(legacy_rmse)

        rendered_buckets[label] = {
            "original_births": len(items),
            "orig_cell_cpp_long_off_mvw_0_320ms": _round_list(orig_rlo, 2),
            "orig_cell_cpp_v_rend_k0_7": _round_list(orig_vr, 3),
            "live_remake_long_off_mvw_0_320ms": _round_list(live_curve["rend_lo_mvw_0_320ms"], 2),
            "live_remake_v_ratio_k0_7": _round_list(live_curve["v_ratio_k0_7"], 3),
            "live_rendered_rmse_mvw": _finite_or_none(live_rmse, 3),
            "live_rendered_v_ratio_rmse": _finite_or_none(live_v_rmse, 3),
            "live_settled_320ms_mvw": _finite_or_none(live_curve["settled_320ms_mvw"], 2),
            "live_backmost_k5": bool(live_curve["backmost_k5"]),
            "live_backmost_k8": bool(live_curve["backmost_k8"]),
            "legacy_remake_long_off_mvw_0_320ms": _round_list(legacy_curve["rend_lo_mvw_0_320ms"], 2),
            "legacy_rendered_rmse_mvw": _finite_or_none(legacy_rmse, 3),
            "legacy_rendered_v_ratio_rmse": _finite_or_none(legacy_v_rmse, 3),
            "legacy_settled_320ms_mvw": _finite_or_none(legacy_curve["settled_320ms_mvw"], 2),
            "legacy_backmost_k5": bool(legacy_curve["backmost_k5"]),
            "legacy_backmost_k8": bool(legacy_curve["backmost_k8"]),
        }

    # Legacy raw server-wire comparison (k = 0..5) retained for historical continuity
    orig_vr_med = np.median(np.asarray(wire_v_ratios_n3p), axis=0)
    orig_lo_med = np.median(np.asarray(wire_long_offsets_n3p), axis=0)
    if live_n6_curve is None:
        live_n6_curve = _extract_remake_birth_curve(batch_results[4]["Ticks"], 5, scaler, v_scale)
    remake_vr = live_n6_curve["v_ratio_k0_5"]
    remake_lo = live_n6_curve["wire_lo_orig_eq_k0_5"]
    orig_lo_mvw = [scaler.to_mvw(float(x), UnitSpace.ORIGINAL_PX, fleet_size=6) for x in orig_lo_med]
    remake_lo_mvw = live_n6_curve["rend_lo_mvw_0_320ms"][:6]
    curve_err = compute_spawn_shootback_curve_error(
        orig_lo_med, orig_vr_med, np.asarray(remake_lo), np.asarray(remake_vr)
    )

    return {
        "valid": True,
        "original_births_analyzed": total_births,
        "rendered_60fps_summary": {
            "live_mean_rmse_mvw_all_n": _finite_or_none(float(np.mean(live_rmses_all)), 3),
            "live_mean_rmse_mvw_n_ge_4": _finite_or_none(float(np.mean(live_rmses_n4p)), 3) if live_rmses_n4p else None,
            "legacy_mean_rmse_mvw_all_n": _finite_or_none(float(np.mean(legacy_rmses_all)), 3),
            "legacy_mean_rmse_mvw_n_ge_4": _finite_or_none(float(np.mean(legacy_rmses_n4p)), 3) if legacy_rmses_n4p else None,
        },
        "rendered_60fps_by_bucket": rendered_buckets,
        "orig_median_v_ratio_k0_5": _round_list(orig_vr_med, 3),
        "orig_median_long_offset_orig_px_k0_5": _round_list(orig_lo_med, 2),
        "orig_median_long_offset_mvw_k0_5": _round_list(orig_lo_mvw, 2),
        "remake_csharp_v_ratio_k0_5": _round_list(remake_vr, 3),
        "remake_csharp_long_offset_orig_eq_k0_5": _round_list(remake_lo, 2),
        "remake_csharp_long_offset_mvw_k0_5": _round_list(remake_lo_mvw, 2),
        "curve_error": {k: _finite_or_none(float(v), 3) for k, v in curve_err.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze spawn shootback ringdown vs C# Game.Engine.")
    parser.add_argument("--max-files", type=int, default=10)
    parser.add_argument("--max-packets", type=int, default=15000)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    res = analyze_spawn_shootback(args.max_files, args.max_packets)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
