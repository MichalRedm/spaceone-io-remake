#!/usr/bin/env python3
"""
Empirical bullet speed benchmark comparing live C# `Game.Engine` `Hook.Default.ShotThrust`
against pre-PR-8 (`49.121 * N^-0.2633`) and legacy pre-PR-5 (`41.0 * N^-0.2633`, `stc=0.00156`)
across archived Spaceone.io recordings:
  1. Multi-packet unbiased server displacement speed (`dbl >= 3` ticks, grouped by `maxBulletLife` -> N)
     in both `orig px/tick` and `mVW/s`.
  2. Held-out test-split fresh-bullet speed (`bulletLife >= maxBulletLife - 2`,
     `|maxBulletLife - BulletLifeTable[N]/40| <= 1.5`) vs. wire-truncation-corrected mean (`+0.715`)
     and raw wire speed, plus exact integer match rate over `N = 1..47`.
  3. Velocity inheritance slope (`spd` vs. ship velocity projection) and dashing vs. cruising delta.
  4. Bullet range monotonicity `R(N) = ShotThrust[N] * BulletLifeTable[N] / 40` across `N = 1..50`.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import numpy as np

from analysis.bridge.csharp_runner import CSharpPhysicsBridge
from analysis.core.session_loader import get_playback_files, iterate_world_updates

ORIG_VIEWPORT_WIDTH_PX = 1920.0
REMAKE_VIEWPORT_WIDTH_UNITS = 1000.0
TICKS_PER_SEC = 25.0
ORIG_PX_PER_TICK_TO_MVW_S = (REMAKE_VIEWPORT_WIDTH_UNITS / ORIG_VIEWPORT_WIDTH_PX) * TICKS_PER_SEC
WIRE_TRUNCATION_BIAS_PX_TICK = 0.715


def _finite_or_none(val: float, ndigits: int = 4) -> float | None:
    return round(float(val), ndigits) if math.isfinite(val) else None


def _rmse(preds: list[float], targets: list[float]) -> float:
    if not preds:
        return float("nan")
    arr_p = np.asarray(preds, dtype=np.float64)
    arr_t = np.asarray(targets, dtype=np.float64)
    return float(np.sqrt(np.mean((arr_p - arr_t) ** 2)))


def _wrmse(preds: list[float], targets: list[float], weights: list[float]) -> float:
    if not preds:
        return float("nan")
    arr_p = np.asarray(preds, dtype=np.float64)
    arr_t = np.asarray(targets, dtype=np.float64)
    arr_w = np.asarray(weights, dtype=np.float64)
    denom = float(np.sum(arr_w))
    if denom <= 0.0:
        return float("nan")
    return float(np.sqrt(np.sum(arr_w * (arr_p - arr_t) ** 2) / denom))


def _mvw_s_from_shot_thrust(val: float, shot_thrust_converter: float) -> float:
    return val * shot_thrust_converter * 10.0 * 1000.0


def _collect_bullet_metrics(
    files: list[Path],
    bullet_life_table: list[int],
) -> dict[str, Any]:
    ml_to_ns: dict[int, list[int]] = defaultdict(list)
    for n in range(1, len(bullet_life_table)):
        ml_to_ns[int(round(bullet_life_table[n] / 40.0))].append(n)

    multi_by_n: dict[int, list[float]] = defaultdict(list)
    fresh_train_nd: dict[int, list[float]] = defaultdict(list)
    fresh_test_nd: dict[int, list[float]] = defaultdict(list)
    fresh_all_nd: dict[int, list[float]] = defaultdict(list)
    fresh_all_d: dict[int, list[float]] = defaultdict(list)
    inherit_samples: list[tuple[int, float, float]] = []

    total_unique_bullets = 0
    total_multi_tracks = 0

    for f_idx, fpath in enumerate(files):
        first_seen: dict[int, tuple[int, int, int, int, int, int, int]] = {}
        seen_fresh: set[int] = set()

        for _tick, wu in iterate_world_updates(fpath):
            for fl in wu.get("fleets", []):
                is_dashing = bool(fl.get("isDashing", False))
                cells = fl.get("cells", [])
                ships = [
                    c
                    for c in cells
                    if not c.get("isBullet")
                    and not c.get("isFood")
                    and not c.get("isSplitting")
                    and not c.get("isInDecay")
                ]
                n_ships = len(ships)
                if n_ships > 0:
                    vx_s = sum(float(s.get("velX", 0.0)) for s in ships) / n_ships
                    vy_s = sum(float(s.get("velY", 0.0)) for s in ships) / n_ships
                    sv = math.hypot(vx_s, vy_s)
                else:
                    vx_s, vy_s, sv = 0.0, 0.0, 0.0

                for bc in cells:
                    if not bc.get("isBullet"):
                        continue
                    bid = int(bc["id"])
                    bl_cur = int(bc.get("bulletLife", 0) or 0)
                    ml = int(bc.get("maxBulletLife", 0) or 0)
                    vx = int(bc.get("velX", 0))
                    vy = int(bc.get("velY", 0))
                    x = int(bc.get("x", 0))
                    y = int(bc.get("y", 0))

                    if bid not in first_seen:
                        total_unique_bullets += 1
                        first_seen[bid] = (bl_cur, x, y, vx, vy, ml, f_idx)
                    else:
                        bl0, x0, y0, vx0, vy0, ml0, _ = first_seen[bid]
                        dbl = bl0 - bl_cur
                        if dbl >= 3:
                            v_wire = math.hypot(vx0, vy0)
                            v_true = math.hypot((x - x0) / dbl, (y - y0) / dbl)
                            if v_wire > 5.0 and abs(v_true - v_wire) < 3.0:
                                total_multi_tracks += 1
                                ns = ml_to_ns.get(ml0, [])
                                if len(ns) == 1:
                                    multi_by_n[ns[0]].append(v_true)

                    if bid in seen_fresh or n_ships < 1 or n_ships >= len(bullet_life_table):
                        continue
                    exp_ml = bullet_life_table[n_ships] / 40.0
                    if ml <= 0 or bl_cur < ml - 2 or abs(ml - exp_ml) > 1.5:
                        continue
                    spd = math.hypot(vx, vy)
                    if spd < 1.0:
                        continue
                    seen_fresh.add(bid)

                    if is_dashing:
                        fresh_all_d[n_ships].append(spd)
                    else:
                        fresh_all_nd[n_ships].append(spd)
                        if f_idx % 2 == 0:
                            fresh_train_nd[n_ships].append(spd)
                        else:
                            fresh_test_nd[n_ships].append(spd)
                        if sv > 3.0 and n_ships in (1, 2, 3, 5, 10, 15, 20):
                            v_proj = (vx * vx_s + vy * vy_s) / spd
                            inherit_samples.append((n_ships, spd, v_proj))

    return {
        "total_unique_bullets": total_unique_bullets,
        "total_multi_tracks": total_multi_tracks,
        "multi_by_n": multi_by_n,
        "fresh_train_nd": fresh_train_nd,
        "fresh_test_nd": fresh_test_nd,
        "fresh_all_nd": fresh_all_nd,
        "fresh_all_d": fresh_all_d,
        "inherit_samples": inherit_samples,
    }


def _evaluate_config(
    name: str,
    shot_thrust_table: list[float],
    shot_thrust_converter: float,
    data: dict[str, Any],
    bullet_life_table: list[int],
) -> dict[str, Any]:
    # 1. Multi-packet unbiased server speed (orig px/tick and mVW/s)
    multi_preds_px: list[float] = []
    multi_tgts_px: list[float] = []
    multi_wts: list[float] = []
    multi_preds_mvw: list[float] = []
    multi_tgts_mvw: list[float] = []

    for n, vals in sorted(data["multi_by_n"].items()):
        if len(vals) < 3 or n >= len(shot_thrust_table):
            continue
        tgt = float(np.mean(vals))
        pred = float(shot_thrust_table[n])
        multi_preds_px.append(pred)
        multi_tgts_px.append(tgt)
        multi_wts.append(float(len(vals)))
        multi_preds_mvw.append(_mvw_s_from_shot_thrust(pred, shot_thrust_converter))
        multi_tgts_mvw.append(tgt * ORIG_PX_PER_TICK_TO_MVW_S)

    # 2. Held-out test-split fresh-bullet speed (corrected mean + 0.715 and raw wire mean)
    test_preds_px: list[float] = []
    test_tgts_corr: list[float] = []
    test_tgts_raw: list[float] = []
    test_wts: list[float] = []
    test_preds_mvw: list[float] = []
    test_tgts_mvw: list[float] = []
    exact_int_matches = 0
    exact_int_total = 0

    for n, vals in sorted(data["fresh_test_nd"].items()):
        if len(vals) < 5 or n >= len(shot_thrust_table):
            continue
        raw_mean = float(np.mean(vals))
        corr_mean = raw_mean + WIRE_TRUNCATION_BIAS_PX_TICK
        pred = float(shot_thrust_table[n])
        test_preds_px.append(pred)
        test_tgts_corr.append(corr_mean)
        test_tgts_raw.append(raw_mean)
        test_wts.append(float(len(vals)))
        test_preds_mvw.append(_mvw_s_from_shot_thrust(pred, shot_thrust_converter))
        test_tgts_mvw.append(corr_mean * ORIG_PX_PER_TICK_TO_MVW_S)
        exact_int_total += 1
        if int(round(pred)) == int(round(corr_mean)):
            exact_int_matches += 1

    # 3. Range monotonicity across N=1..50
    max_n = min(50, len(shot_thrust_table) - 1, len(bullet_life_table) - 1)
    ranges = [shot_thrust_table[n] * (bullet_life_table[n] / 40.0) for n in range(1, max_n + 1)]
    jumps = [ranges[i + 1] - ranges[i] for i in range(len(ranges) - 1)]
    max_upward_jump = max((j for j in jumps if j > 0.0), default=0.0)
    upward_jump_count = sum(1 for j in jumps if j > 1e-6)

    return {
        "name": name,
        "shot_thrust_converter": shot_thrust_converter,
        "multi_packet_n_buckets": len(multi_preds_px),
        "multi_packet_tracks": int(sum(multi_wts)),
        "multi_packet_rmse_orig_px_tick": _finite_or_none(_rmse(multi_preds_px, multi_tgts_px)),
        "multi_packet_wrmse_orig_px_tick": _finite_or_none(_wrmse(multi_preds_px, multi_tgts_px, multi_wts)),
        "multi_packet_rmse_mvw_s": _finite_or_none(_rmse(multi_preds_mvw, multi_tgts_mvw)),
        "test_fresh_n_buckets": len(test_preds_px),
        "test_fresh_rmse_corr_orig_px_tick": _finite_or_none(_rmse(test_preds_px, test_tgts_corr)),
        "test_fresh_wrmse_corr_orig_px_tick": _finite_or_none(_wrmse(test_preds_px, test_tgts_corr, test_wts)),
        "test_fresh_rmse_raw_orig_px_tick": _finite_or_none(_rmse(test_preds_px, test_tgts_raw)),
        "test_fresh_rmse_corr_mvw_s": _finite_or_none(_rmse(test_preds_mvw, test_tgts_mvw)),
        "test_fresh_exact_int_matches": exact_int_matches,
        "test_fresh_exact_int_total": exact_int_total,
        "range_1_50_max_upward_jump_px": _finite_or_none(max_upward_jump),
        "range_1_50_upward_jump_count": upward_jump_count,
    }


def _compute_inheritance_and_dash(data: dict[str, Any]) -> dict[str, Any]:
    by_n: dict[int, tuple[list[float], list[float]]] = defaultdict(lambda: ([], []))
    for n, spd, v_proj in data["inherit_samples"]:
        by_n[n][0].append(v_proj)
        by_n[n][1].append(spd)

    slopes: dict[str, float | None] = {}
    for n in sorted(by_n):
        projs, spds = by_n[n]
        if len(spds) >= 30 and float(np.std(projs)) > 0.5:
            slope = float(np.polyfit(projs, spds, 1)[0])
            slopes[str(n)] = _finite_or_none(slope)

    dash_deltas: list[float] = []
    for n, d_vals in sorted(data["fresh_all_d"].items()):
        nd_vals = data["fresh_all_nd"].get(n, [])
        if len(d_vals) >= 15 and len(nd_vals) >= 15:
            dash_deltas.append(float(np.median(d_vals) - np.median(nd_vals)))

    return {
        "velocity_inheritance_slopes": slopes,
        "dash_minus_cruise_median_px_tick": _finite_or_none(float(np.median(dash_deltas))) if dash_deltas else None,
        "dash_comparison_n_buckets": len(dash_deltas),
    }


def run_benchmark(max_files: int = 0, output_json: str | None = None) -> dict[str, Any]:
    hook = CSharpPhysicsBridge().dump_default_hook()
    bl_table: list[int] = [int(x) for x in hook["BulletLifeTable"]]
    live_st: list[float] = [float(x) for x in hook["ShotThrust"]]
    live_stc = float(hook["ShotThrustConverter"])

    pre_pr8_st = [0.0] + [49.121 * (n ** -0.2633) for n in range(1, len(live_st))]
    legacy_pre_pr5_st = [0.0] + [41.0 * (n ** -0.2633) for n in range(1, len(live_st))]

    files = list(get_playback_files())
    if max_files > 0:
        files = files[:max_files]

    data = _collect_bullet_metrics(files, bl_table)

    configs = [
        _evaluate_config("LivePR8", live_st, live_stc, data, bl_table),
        _evaluate_config("PrePR8", pre_pr8_st, live_stc, data, bl_table),
        _evaluate_config("LegacyPrePR5", legacy_pre_pr5_st, 0.00156, data, bl_table),
    ]
    invariants = _compute_inheritance_and_dash(data)

    report: dict[str, Any] = {
        "files_analyzed": len(files),
        "total_unique_bullets": data["total_unique_bullets"],
        "total_multi_packet_tracks_dbl_ge_3": data["total_multi_tracks"],
        "configs": configs,
        "invariants": invariants,
    }

    print("=" * 96)
    print(
        f"BULLET SPEED BENCHMARK ({len(files)} files, {data['total_unique_bullets']:,} unique bullets, "
        f"{data['total_multi_tracks']:,} multi-packet tracks)"
    )
    print("=" * 96)
    print(
        f"{'Config':<14} | {'MultiRMSE(px)':>13} | {'MultiRMSE(mVW/s)':>16} | "
        f"{'TestRMSE_corr':>13} | {'TestRMSE(mVW/s)':>15} | {'MaxJump(px)':>11}"
    )
    print("-" * 96)
    for c in configs:
        print(
            f"{c['name']:<14} | "
            f"{str(c['multi_packet_rmse_orig_px_tick']):>13} | "
            f"{str(c['multi_packet_rmse_mvw_s']):>16} | "
            f"{str(c['test_fresh_rmse_corr_orig_px_tick']):>13} | "
            f"{str(c['test_fresh_rmse_corr_mvw_s']):>15} | "
            f"{str(c['range_1_50_max_upward_jump_px']):>11}"
        )
    print("-" * 96)
    print(
        f"Velocity inheritance slopes: {invariants['velocity_inheritance_slopes']}\n"
        f"Dash - cruise median delta:  {invariants['dash_minus_cruise_median_px_tick']} orig px/tick "
        f"({invariants['dash_comparison_n_buckets']} N buckets)"
    )

    if output_json:
        out_path = Path(output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
        print(f"[+] Wrote RFC-8259 JSON report to {out_path}")

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark remake ShotThrust against archived Spaceone.io bullets.")
    parser.add_argument("--max-files", type=int, default=0, help="Limit playback files (0 = all 17).")
    parser.add_argument("--output-json", type=str, default=None, help="Optional path for strict RFC-8259 JSON output.")
    args = parser.parse_args()
    run_benchmark(max_files=args.max_files, output_json=args.output_json)


if __name__ == "__main__":
    main()
