#!/usr/bin/env python3
"""
Boost, split-selection, abandoned-ship dispersion, and cooldown benchmark comparing
live C# `Game.Engine --physics-sim` against pre-PR-7 legacy Hook overrides across
archived Spaceone.io recordings:
  1. Split selection rule comparison (Idea 2 aim-projection half-space vs. Idea 1
     finite-radius Euclidean distance, plus velocity/ring/FIFO/LIFO baselines)
  2. Out-of-sample (session-split even=train / odd=test) 25-tick boost rollout error
     (speed RMSE, H10, H25, turning H25) driven directly by live C# `Game.Engine`
  3. Abandoned-ship dispersion (CV_4t, Hstd_4t, lon/lat ratio) & 8-tick drag ratio
  4. Inter-dash cooldown floor verification (dt = 26 ticks = 1040 ms)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import numpy as np

from analysis.bridge.csharp_runner import CSharpPhysicsBridge
from analysis.core.session_loader import get_playback_files, iterate_world_updates
from analysis.units.coordinate_scaler import CoordinateScaler


LEGACY_PRE_PR7_BOOST_OVERRIDES: dict[str, Any] = {
    "BoostSplitUseAimProjection": False,
    "BoostPeakExponent": 0.0,
    "BoostPeakBase": 48.07,
    "BoostPeakSlope": 5.99,
    "BoostSustainRatio": 0.77,
    "BoostDecelExponent": 1.0,
    "BoostImmediateSurge": False,
    "BoostTurnRate": 0.0497,
    "BoostTurnRateMulti": 0.0,
    "BoostCooldownTimeM": 14.0,
    "BoostCooldownTimeB": 1080.0,
    "DragAbandoned": 0.98,
    "AbandonNoiseVelocity": 0.030,
    "AbandonNoiseLateralRatio": 1.0,
}

DEFAULT_AIM_DIST_ORIG_PX = 400.0


def _finite_or_none(val: float, ndigits: int = 4) -> float | None:
    return round(float(val), ndigits) if math.isfinite(val) else None


def _extract_boost_and_split_data(max_files: int) -> dict[str, Any]:
    files = get_playback_files(max_files=max_files)
    r_list = [30.0, 60.0, 120.0, 250.0, 500.0]

    def _new_bucket() -> dict[str, list[int]]:
        return defaultdict(lambda: [0, 0, 0, 0])

    rules_tm1 = _new_bucket()
    rules_t0 = _new_bucket()
    rules_n10 = _new_bucket()
    rules_sharp = _new_bucket()
    ring_candidates = 0
    total_splits = 0

    rollouts: list[dict[str, Any]] = []
    ab_drag_ratios: list[float] = []
    ab_disp_by_n: dict[str, list[tuple[float, float, float, float]]] = defaultdict(list)
    inter_dash_ticks: Counter[int] = Counter()

    for f_idx, fp in enumerate(files):
        pkts = [p for _, p in iterate_world_updates(fp)]
        f_hist: dict[int, list[tuple[Any, ...]]] = defaultdict(list)

        for ti, pkt in enumerate(pkts):
            for f in pkt.get("fleets") or []:
                fid = int(f["id"])
                active: dict[int, tuple[float, float]] = {}
                splitting: dict[int, tuple[float, float]] = {}
                for c in f.get("cells") or []:
                    if c.get("isFood"):
                        continue
                    if c.get("isBullet"):
                        continue
                    if c.get("isSplitting"):
                        splitting[int(c["id"])] = (float(c["x"]), float(c["y"]))
                    else:
                        active[int(c["id"])] = (float(c["x"]), float(c["y"]))
                if active or splitting:
                    f_hist[fid].append(
                        (
                            ti,
                            active,
                            splitting,
                            bool(f.get("isDashing")),
                            float(f.get("dbfx", 0.0)),
                            float(f.get("dbfy", 0.0)),
                        )
                    )

        split_name = "train" if (f_idx % 2 == 0) else "test"
        for seq in f_hist.values():
            by_ti = {r[0]: r for r in seq}
            d_starts: list[int] = []
            for idx in range(1, len(seq)):
                ti, act, spl, dash, dx, dy = seq[idx]
                ti_p, act_p, spl_p, dash_p, dx_p, dy_p = seq[idx - 1]
                if not (dash and not dash_p and ti == ti_p + 1):
                    continue
                d_starts.append(ti)

                kept_ids = set(act_p.keys()) & set(act.keys())
                ab_ids = set(act_p.keys()) & set(spl.keys())
                n_pre = len(act_p)
                k_ab = len(ab_ids)
                n_post = len(kept_ids)
                if not (n_pre >= 2 and k_ab == n_pre // 2 and n_post == n_pre - k_ab):
                    continue

                total_splits += 1
                dn = math.hypot(dx_p, dy_p)
                if dn > 1e-6:
                    ux, uy = dx_p / dn, dy_p / dn
                    cx1 = sum(p[0] for p in act_p.values()) / n_pre
                    cy1 = sum(p[1] for p in act_p.values()) / n_pre
                    pos_t0 = {
                        s: act[s] if s in kept_ids else spl[s]
                        for s in act_p
                    }
                    cx0 = sum(p[0] for p in pos_t0.values()) / n_pre
                    cy0 = sum(p[1] for p in pos_t0.values()) / n_pre

                    vx_m = float(np.mean([pos_t0[s][0] - act_p[s][0] for s in ab_ids]))
                    vy_m = float(np.mean([pos_t0[s][1] - act_p[s][1] for s in ab_ids]))
                    vn = math.hypot(vx_m, vy_m)
                    ang_dv = (
                        math.degrees(math.acos(max(-1.0, min(1.0, (vx_m * ux + vy_m * uy) / vn))))
                        if vn > 1e-3
                        else 0.0
                    )
                    is_sharp = ang_dv > 35.0

                    def _score_and_record(
                        name: str, scores: dict[int, float], bucket: dict[str, list[int]]
                    ) -> int:
                        pred = set(sorted(scores.keys(), key=lambda s: scores[s])[:k_ab])
                        hits = len(pred & ab_ids)
                        bucket[name][0] += hits
                        bucket[name][1] += k_ab
                        bucket[name][2] += 1 if pred == ab_ids else 0
                        bucket[name][3] += 1
                        return hits

                    sc_inf1 = {s: (act_p[s][0] - cx1) * ux + (act_p[s][1] - cy1) * uy for s in act_p}
                    sc_inf0 = {s: (pos_t0[s][0] - cx0) * ux + (pos_t0[s][1] - cy0) * uy for s in act_p}
                    h_inf1 = _score_and_record("proj_dbf_prev(inf)", sc_inf1, rules_tm1)
                    _score_and_record("proj_dbf_prev(inf)", sc_inf0, rules_t0)
                    if n_pre >= 10:
                        _score_and_record("proj_dbf_prev(inf)", sc_inf1, rules_n10)
                    if is_sharp:
                        _score_and_record("proj_dbf_prev(inf)", sc_inf1, rules_sharp)

                    h_r30 = 0
                    for r in r_list:
                        tx1, ty1 = cx1 + ux * r, cy1 + uy * r
                        sc_r1 = {s: -((act_p[s][0] - tx1) ** 2 + (act_p[s][1] - ty1) ** 2) for s in act_p}
                        hr = _score_and_record(f"dist_R{int(r)}", sc_r1, rules_tm1)
                        if r == 30.0:
                            h_r30 = hr
                        tx0, ty0 = cx0 + ux * r, cy0 + uy * r
                        sc_r0 = {s: -((pos_t0[s][0] - tx0) ** 2 + (pos_t0[s][1] - ty0) ** 2) for s in act_p}
                        _score_and_record(f"dist_R{int(r)}", sc_r0, rules_t0)
                        if n_pre >= 10:
                            _score_and_record(f"dist_R{int(r)}", sc_r1, rules_n10)
                        if is_sharp:
                            _score_and_record(f"dist_R{int(r)}", sc_r1, rules_sharp)

                    if h_r30 >= h_inf1 + 2:
                        ring_candidates += 1

                    sc_ring = {s: -((act_p[s][0] - cx1) ** 2 + (act_p[s][1] - cy1) ** 2) for s in act_p}
                    _score_and_record("outermost_ring_R0", sc_ring, rules_tm1)
                    if vn > 1e-3:
                        vxu, vyu = vx_m / vn, vy_m / vn
                        sc_vel = {s: (act_p[s][0] - cx1) * vxu + (act_p[s][1] - cy1) * vyu for s in act_p}
                        _score_and_record("proj_vel", sc_vel, rules_tm1)
                    sc_fifo = {s: float(s) for s in act_p}
                    _score_and_record("id_oldest_fifo", sc_fifo, rules_tm1)
                    sc_lifo = {s: -float(s) for s in act_p}
                    _score_and_record("id_newest_lifo", sc_lifo, rules_tm1)

                # Abandoned ship 8-tick drag ratio
                for sid in ab_ids:
                    spds: list[float] = []
                    for k in range(0, 10):
                        r0 = by_ti.get(ti + k)
                        r1 = by_ti.get(ti + k + 1)
                        if r0 and r1 and sid in r0[2] and sid in r1[2]:
                            spds.append(math.hypot(r1[2][sid][0] - r0[2][sid][0], r1[2][sid][1] - r0[2][sid][1]))
                        else:
                            break
                    if len(spds) >= 9 and spds[0] > 4.0 and spds[8] > 2.0:
                        ab_drag_ratios.append((spds[8] / spds[0]) ** (1.0 / 8.0))

                # Abandoned ship 4-tick dispersion by N_pre
                if n_pre >= 6 and k_ab >= 3 and (ti + 4) in by_ti:
                    r0, r4 = by_ti[ti], by_ti[ti + 4]
                    common_ab = [s for s in ab_ids if s in r0[2] and s in r4[2]]
                    if len(common_ab) >= 3:
                        disps = np.array(
                            [[r4[2][s][0] - r0[2][s][0], r4[2][s][1] - r0[2][s][1]] for s in common_ab],
                            dtype=np.float64,
                        )
                        mvec = np.mean(disps, axis=0)
                        mlen = float(np.linalg.norm(mvec))
                        if mlen > 8.0:
                            ux_a, uy_a = mvec / mlen
                            lon = disps[:, 0] * ux_a + disps[:, 1] * uy_a
                            lat = -disps[:, 0] * uy_a + disps[:, 1] * ux_a
                            mags = np.linalg.norm(disps, axis=1)
                            angs = np.degrees(np.arctan2(lat, lon))
                            cv = float(np.std(mags) / np.mean(mags))
                            hstd = float(np.std(angs))
                            lon_rel = float(np.std(lon) / mlen)
                            lat_rel = float(np.std(lat) / mlen)
                            bname = (
                                "N6..7" if n_pre <= 7
                                else "N8..11" if n_pre <= 11
                                else "N12..19" if n_pre <= 19
                                else "N20+"
                            )
                            ab_disp_by_n[bname].append((cv, hstd, lon_rel, lat_rel))
                            ab_disp_by_n["ALL"].append((cv, hstd, lon_rel, lat_rel))

                # Full 25-tick clean boost rollout for live C# benchmark
                ok26 = all(
                    (ti + k) in by_ti and len(by_ti[ti + k][1]) == (n_pre if k < 0 else n_post)
                    for k in range(-2, 26)
                )
                if ok26 and all(s in by_ti[ti - 2][1] for s in kept_ids):
                    k_cents: list[tuple[float, float]] = []
                    for k in range(-2, 26):
                        ac = by_ti[ti + k][1]
                        ids = kept_ids if k < 0 else ac.keys()
                        k_cents.append(
                            (
                                sum(ac[s][0] for s in ids) / n_post,
                                sum(ac[s][1] for s in ids) / n_post,
                            )
                        )
                    dbfs = [(by_ti[ti + k][4], by_ti[ti + k][5]) for k in range(-1, 25)]
                    rollouts.append(
                        {
                            "split": split_name,
                            "n_post": n_post,
                            "n_pre": n_pre,
                            "k_cents": k_cents,
                            "dbfs": dbfs,
                        }
                    )

            for j in range(1, len(d_starts)):
                dt = d_starts[j] - d_starts[j - 1]
                if dt <= 40:
                    inter_dash_ticks[dt] += 1

    def _summarize_bucket(b: dict[str, list[int]]) -> dict[str, dict[str, float]]:
        return {
            name: {
                "ship_accuracy_pct": round(100.0 * vals[0] / max(1, vals[1]), 2),
                "exact_split_pct": round(100.0 * vals[2] / max(1, vals[3]), 2),
                "splits": vals[3],
            }
            for name, vals in b.items()
        }

    disp_summary = {}
    for k, rows in ab_disp_by_n.items():
        arr = np.array(rows, dtype=np.float64)
        disp_summary[k] = {
            "splits": len(rows),
            "cv_4t": round(float(np.mean(arr[:, 0])), 4),
            "hstd_4t_deg": round(float(np.mean(arr[:, 1])), 2),
            "lon_std_rel": round(float(np.mean(arr[:, 2])), 4),
            "lat_std_rel": round(float(np.mean(arr[:, 3])), 4),
        }

    return {
        "total_splits": total_splits,
        "ring_cut_candidates": ring_candidates,
        "rules_tm1": _summarize_bucket(rules_tm1),
        "rules_t0": _summarize_bucket(rules_t0),
        "rules_n10_tm1": _summarize_bucket(rules_n10),
        "rules_sharp_tm1": _summarize_bucket(rules_sharp),
        "abandoned_drag_8tick_median": _finite_or_none(float(np.median(ab_drag_ratios)), 4) if ab_drag_ratios else None,
        "abandoned_drag_samples": len(ab_drag_ratios),
        "abandoned_dispersion_orig": disp_summary,
        "rollouts": rollouts,
        "inter_dash_min_ticks": min(inter_dash_ticks.keys()) if inter_dash_ticks else None,
        "inter_dash_min_ms": (min(inter_dash_ticks.keys()) * 40) if inter_dash_ticks else None,
        "inter_dash_count_at_min": inter_dash_ticks[min(inter_dash_ticks.keys())] if inter_dash_ticks else 0,
    }


def _eval_boost_rollouts_csharp(
    bridge: CSharpPhysicsBridge,
    default_hook: dict[str, Any],
    hook_overrides: dict[str, Any],
    rollouts: list[dict[str, Any]],
) -> dict[str, dict[str, float | int | None]]:
    merged = dict(default_hook)
    merged.update(hook_overrides)
    scaler = CoordinateScaler.from_hook_dict(merged)
    w_scale = scaler.orig_to_remake_velocity_scale()
    step_ms = float(merged.get("StepTime", 40) or 40)

    scenarios: list[dict[str, Any]] = []
    meta: list[tuple[str, bool, list[tuple[float, float]]]] = []
    for idx, ro in enumerate(rollouts):
        n_post = int(ro["n_post"])
        n_pre = 2 * n_post  # exact floor(2*n_post / 2) = n_post post-split ships
        k_cents = ro["k_cents"]
        dbfs = ro["dbfs"]
        vx0 = k_cents[1][0] - k_cents[0][0]
        vy0 = k_cents[1][1] - k_cents[0][1]
        ang0 = math.atan2(vy0, vx0) if math.hypot(vx0, vy0) > 0.1 else math.atan2(dbfs[0][1], dbfs[0][0])
        dx0, dy0 = math.cos(ang0), math.sin(ang0)
        v_ms = (math.hypot(vx0, vy0) * w_scale) / step_ms
        # Place front n_post ships strictly ahead along aim direction and back n_post behind
        # so the C# split produces the exact clean post-split fleet size `n_post`.
        init_ships = []
        for i in range(n_pre):
            is_front = i >= n_post
            lon_orig = (20.0 if is_front else -20.0)
            lat_orig = ((i % n_post) - (n_post - 1) / 2.0) * 32.0
            sx = (lon_orig * dx0 - lat_orig * dy0) * w_scale
            sy = (lon_orig * dy0 + lat_orig * dx0) * w_scale
            init_ships.append(
                {
                    "X": sx,
                    "Y": sy,
                    "MomentumX": v_ms * dx0,
                    "MomentumY": v_ms * dy0,
                    "Angle": ang0,
                    "AngleMovement": ang0,
                    "SpawnTicksRemaining": 0,
                    "Abandoned": False,
                }
            )
        # Re-center initial front cluster at (0, 0) to match k_cents[1]
        fx = sum(s["X"] for s in init_ships[n_post:]) / n_post
        fy = sum(s["Y"] for s in init_ships[n_post:]) / n_post
        for s in init_ships:
            s["X"] -= fx
            s["Y"] -= fy

        inputs = []
        max_turn_req = 0.0
        for k in range(25):
            ax, ay = dbfs[k]
            alen = math.hypot(ax, ay)
            if alen > 1e-6:
                ux, uy = ax / alen, ay / alen
                if k < 12:
                    ang_d = abs((math.atan2(uy, ux) - ang0 + math.pi) % (2.0 * math.pi) - math.pi)
                    if ang_d > max_turn_req:
                        max_turn_req = ang_d
            else:
                ux, uy = dx0, dy0
            inputs.append(
                {
                    "Tick": k,
                    "AimTargetX": ux * DEFAULT_AIM_DIST_ORIG_PX * w_scale,
                    "AimTargetY": uy * DEFAULT_AIM_DIST_ORIG_PX * w_scale,
                    "Boost": (k == 0),
                }
            )
        sc_overrides = dict(hook_overrides)
        sc_overrides["WorldSize"] = 8000
        sc_overrides["OutOfBoundsDeathLine"] = 0
        sc_overrides["AbandonNoiseVelocity"] = 0.0
        sc_overrides["AbandonNoiseRotation"] = 0.0
        scenarios.append(
            {
                "Name": f"boost_{idx}",
                "HookOverrides": sc_overrides,
                "TotalTicks": 25,
                "FleetAngle": ang0,
                "FleetTurnSign": 1.0,
                "InitialShips": init_ships,
                "Inputs": inputs,
            }
        )
        # Convert original coordinates relative to k_cents[1]
        ox0, oy0 = k_cents[1]
        rel_orig = [(p[0] - ox0, p[1] - oy0) for p in k_cents[1:]]  # idx 0=k-1, idx 1=k0..idx 25=k24
        meta.append((ro["split"], max_turn_req > 0.45, rel_orig))

    batch = bridge.run_batch(scenarios)
    buckets: dict[str, dict[str, list[float]]] = {
        "train": defaultdict(list),
        "test": defaultdict(list),
    }
    for (split_name, is_turn, rel_orig), res in zip(meta, batch["Results"]):
        ticks = res["Ticks"]
        prev_cx, prev_cy = 0.0, 0.0
        for k in range(25):
            active = [s for s in ticks[k + 1]["Ships"] if not s["Abandoned"]]
            if not active:
                continue
            cx = sum(s["X"] for s in active) / len(active) / w_scale
            cy = sum(s["Y"] for s in active) / len(active) / w_scale
            sim_v = math.hypot(cx - prev_cx, cy - prev_cy)
            ox, oy = rel_orig[k + 1]
            pox, poy = rel_orig[k]
            orig_v = math.hypot(ox - pox, oy - poy)
            buckets[split_name]["spd_sq_err"].append((sim_v - orig_v) ** 2)
            pos_err = math.hypot(cx - ox, cy - oy)
            if k == 9:
                buckets[split_name]["h10"].append(pos_err)
            if k == 24:
                buckets[split_name]["h25"].append(pos_err)
                if is_turn:
                    buckets[split_name]["turn_h25"].append(pos_err)
            prev_cx, prev_cy = cx, cy

    out: dict[str, dict[str, float | int | None]] = {}
    for split_name in ("train", "test"):
        b = buckets[split_name]
        out[split_name] = {
            "rollouts": len(b["h25"]),
            "speed_rmse_orig_px_per_tick": _finite_or_none(math.sqrt(float(np.mean(b["spd_sq_err"]))), 3) if b["spd_sq_err"] else None,
            "h10_orig_px": _finite_or_none(float(np.mean(b["h10"])), 2) if b["h10"] else None,
            "h25_orig_px": _finite_or_none(float(np.mean(b["h25"])), 2) if b["h25"] else None,
            "turn_h25_orig_px": _finite_or_none(float(np.mean(b["turn_h25"])), 2) if b["turn_h25"] else None,
        }
    return out


def _eval_abandon_dispersion_csharp(
    bridge: CSharpPhysicsBridge,
    default_hook: dict[str, Any],
    hook_overrides: dict[str, Any],
    trials_per_n: int = 20,
) -> dict[str, dict[str, float | None]]:
    merged = dict(default_hook)
    merged.update(hook_overrides)
    scaler = CoordinateScaler.from_hook_dict(merged)
    w_scale = scaler.orig_to_remake_velocity_scale()
    step_ms = float(merged.get("StepTime", 40) or 40)
    btc = float(merged["BaseThrustConverter"])
    mmc = float(merged["MaxMomentumCoefficient"])
    bt = merged["BaseThrust"]

    scenarios = []
    meta_n = []
    for n_pre in (6, 9, 15, 24):
        v_ms = float(bt[min(n_pre, len(bt) - 1)]) * btc * mmc
        cols = max(1, int(math.ceil(math.sqrt(n_pre))))
        rows = max(1, int(math.ceil(n_pre / cols)))
        for tr in range(trials_per_n):
            init_ships = [
                {
                    "X": ((i % cols) - (cols - 1) / 2.0) * 18.0,
                    "Y": ((i // cols) - (rows - 1) / 2.0) * 18.0,
                    "MomentumX": v_ms,
                    "MomentumY": 0.0,
                    "Angle": 0.0,
                    "AngleMovement": 0.0,
                    "SpawnTicksRemaining": 0,
                    "Abandoned": False,
                }
                for i in range(n_pre)
            ]
            sc_ov = dict(hook_overrides)
            sc_ov["WorldSize"] = 8000
            sc_ov["OutOfBoundsDeathLine"] = 0
            scenarios.append(
                {
                    "Name": f"disp_n{n_pre}_{tr}",
                    "HookOverrides": sc_ov,
                    "TotalTicks": 5,
                    "FleetAngle": 0.0,
                    "FleetTurnSign": 1.0,
                    "InitialShips": init_ships,
                    "Inputs": [
                        {"Tick": k, "AimTargetX": 400.0 * w_scale, "AimTargetY": 0.0, "Boost": (k == 0)}
                        for k in range(5)
                    ],
                }
            )
            meta_n.append(n_pre)

    batch = bridge.run_batch(scenarios)
    by_n: dict[int, list[tuple[float, float, float, float]]] = defaultdict(list)
    for n_pre, res in zip(meta_n, batch["Results"]):
        t1 = {s["Id"]: s for s in res["Ticks"][1]["Ships"] if s["Abandoned"]}
        t5 = {s["Id"]: s for s in res["Ticks"][5]["Ships"] if s["Abandoned"]}
        common = [sid for sid in t1 if sid in t5]
        if len(common) < 3:
            continue
        disps = np.array(
            [[t5[s]["X"] - t1[s]["X"], t5[s]["Y"] - t1[s]["Y"]] for s in common],
            dtype=np.float64,
        )
        mvec = np.mean(disps, axis=0)
        mlen = float(np.linalg.norm(mvec))
        if mlen < 1e-6:
            continue
        ux, uy = mvec / mlen
        lon = disps[:, 0] * ux + disps[:, 1] * uy
        lat = -disps[:, 0] * uy + disps[:, 1] * ux
        mags = np.linalg.norm(disps, axis=1)
        angs = np.degrees(np.arctan2(lat, lon))
        by_n[n_pre].append(
            (
                float(np.std(mags) / np.mean(mags)),
                float(np.std(angs)),
                float(np.std(lon) / mlen),
                float(np.std(lat) / mlen),
            )
        )

    out: dict[str, dict[str, float | None]] = {}
    for n_pre in (6, 9, 15, 24):
        rows = by_n[n_pre]
        if not rows:
            out[f"N={n_pre}"] = {
                "cv_4t": None,
                "hstd_4t_deg": None,
                "lon_std_rel": None,
                "lat_std_rel": None,
                "lon_lat_ratio": None,
            }
            continue
        arr = np.array(rows, dtype=np.float64)
        lon_m = float(np.mean(arr[:, 2]))
        lat_m = float(np.mean(arr[:, 3]))
        out[f"N={n_pre}"] = {
            "cv_4t": _finite_or_none(float(np.mean(arr[:, 0])), 4),
            "hstd_4t_deg": _finite_or_none(float(np.mean(arr[:, 1])), 2),
            "lon_std_rel": _finite_or_none(lon_m, 4),
            "lat_std_rel": _finite_or_none(lat_m, 4),
            "lon_lat_ratio": _finite_or_none(lon_m / lat_m if lat_m > 1e-6 else float("nan"), 2),
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark boost, split rule, abandon dispersion, and cooldown.")
    parser.add_argument("--max-files", type=int, default=17)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    data = _extract_boost_and_split_data(args.max_files)
    bridge = CSharpPhysicsBridge()
    default_hook = bridge.dump_default_hook()

    live_boost = _eval_boost_rollouts_csharp(bridge, default_hook, {}, data["rollouts"])
    legacy_boost = _eval_boost_rollouts_csharp(bridge, default_hook, LEGACY_PRE_PR7_BOOST_OVERRIDES, data["rollouts"])

    live_disp = _eval_abandon_dispersion_csharp(bridge, default_hook, {})
    legacy_disp = _eval_abandon_dispersion_csharp(bridge, default_hook, LEGACY_PRE_PR7_BOOST_OVERRIDES)

    report = {
        "files_scanned": args.max_files,
        "split_selection": {
            "total_splits": data["total_splits"],
            "ring_cut_candidates_r30_beats_inf_by_2": data["ring_cut_candidates"],
            "pre_split_tm1": data["rules_tm1"],
            "split_tick_t0": data["rules_t0"],
            "pre_split_n_ge_10": data["rules_n10_tm1"],
            "pre_split_sharp_turns_gt_35deg": data["rules_sharp_tm1"],
        },
        "boost_rollout_csharp": {
            "live_pr7": live_boost,
            "legacy_pre_pr7": legacy_boost,
        },
        "abandoned_physics": {
            "original_drag_8tick_median": data["abandoned_drag_8tick_median"],
            "original_drag_samples": data["abandoned_drag_samples"],
            "live_drag_abandoned": default_hook.get("DragAbandoned"),
            "original_dispersion_4t": data["abandoned_dispersion_orig"],
            "live_pr7_dispersion_4t": live_disp,
            "legacy_pre_pr7_dispersion_4t": legacy_disp,
        },
        "boost_cooldown": {
            "original_min_inter_dash_ticks": data["inter_dash_min_ticks"],
            "original_min_inter_dash_ms": data["inter_dash_min_ms"],
            "original_count_at_min": data["inter_dash_count_at_min"],
            "live_cooldown_m": default_hook.get("BoostCooldownTimeM"),
            "live_cooldown_b": default_hook.get("BoostCooldownTimeB"),
        },
    }

    text = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
