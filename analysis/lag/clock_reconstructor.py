"""
Causal server-tick and variable arrival-lag estimator for intercepted WebSocket recordings.

Implements:
  1. Integer server-tick increment recovery (`delta_ticks >= 1`) by consensus voting across
     deterministic server counters (`bulletLife`, `dashTicks`) and constant-velocity entities.
  2. Paxson lower-convex-hull clock fit:
       t_arr[i] = t_0 + alpha * k[i] + tau[i],  with tau[i] >= 0 and alpha ~= 40.0 ms.
  3. Per-fleet zero-order-hold (ZOH) input repeat tagging on server-latched `(bftx, bfty)`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np


@dataclass
class DejitteredPacket:
    """Single `0x10` WorldUpdate packet annotated with reconstructed server tick and lag."""

    packet_index: int
    arrival_ms: int
    tick_index: int
    delta_ticks: int
    estimated_lag_ms: float
    is_dropped_tick_gap: bool
    world_update: dict[str, Any]
    fleet_zoh_repeat: dict[int, bool] = field(default_factory=dict)


@dataclass
class DejitteredSession:
    """Summary and de-jittered timeline for one recorded WebSocket session."""

    source_path: str
    tick_ms_estimate: float
    origin_ms: float
    packets: list[DejitteredPacket]
    dropped_tick_fraction: float
    lag_p50_ms: float
    lag_p95_ms: float
    lag_max_ms: float
    zoh_repeat_rate: float


def _index_entities(wu: dict[str, Any]) -> tuple[dict[int, dict], dict[int, dict], dict[int, tuple[int, int, bool, int]]]:
    bullets: dict[int, dict] = {}
    ships: dict[int, dict] = {}
    fleets: dict[int, tuple[int, int, bool, int]] = {}
    for fl in wu.get("fleets", []):
        fid = int(fl.get("id", 0))
        is_dash = bool(fl.get("isDashing", False))
        dash_ticks = int(fl.get("dashTicks", 0))
        fleets[fid] = (int(fl.get("bftx", 0)), int(fl.get("bfty", 0)), is_dash, dash_ticks)
        for cell in fl.get("cells", []):
            cid = int(cell["id"])
            if cell.get("isBullet", False):
                bullets[cid] = cell
            elif not cell.get("isFood", False) and not cell.get("isInDecay", False) and not is_dash:
                ships[cid] = cell
    return bullets, ships, fleets


def _infer_delta_ticks(
    prev_bullets: dict[int, dict],
    curr_bullets: dict[int, dict],
    prev_ships: dict[int, dict],
    curr_ships: dict[int, dict],
    prev_fleets: dict[int, tuple[int, int, bool, int]],
    curr_fleets: dict[int, tuple[int, int, bool, int]],
    arrival_dt_ms: float,
    nominal_tick_ms: float,
) -> int:
    counter_votes: list[int] = []
    kinematic_votes: list[int] = []

    for cid, cur in curr_bullets.items():
        prv = prev_bullets.get(cid)
        if prv is None:
            continue
        bl_prev = prv.get("bulletLife")
        bl_cur = cur.get("bulletLife")
        if bl_prev is not None and bl_cur is not None:
            dl = abs(int(bl_cur) - int(bl_prev))
            if 1 <= dl <= 20:
                counter_votes.append(dl)
        spd = math.hypot(float(cur["velX"]), float(cur["velY"]))
        if spd >= 4.0:
            dist = math.hypot(float(cur["x"]) - float(prv["x"]), float(cur["y"]) - float(prv["y"]))
            vote = int(round(dist / spd))
            if 1 <= vote <= 20:
                kinematic_votes.append(vote)

    for fid, (_, _, cur_dash, cur_dt) in curr_fleets.items():
        prv_fl = prev_fleets.get(fid)
        if prv_fl is not None and prv_fl[2] and cur_dash:
            dd = abs(cur_dt - prv_fl[3])
            if 1 <= dd <= 20:
                counter_votes.append(dd)

    if counter_votes:
        return max(1, int(round(float(np.median(counter_votes)))))

    for cid, cur in curr_ships.items():
        prv = prev_ships.get(cid)
        if prv is None:
            continue
        spd = math.hypot(float(cur["velX"]), float(cur["velY"]))
        if spd >= 4.0:
            dist = math.hypot(float(cur["x"]) - float(prv["x"]), float(cur["y"]) - float(prv["y"]))
            vote = int(round(dist / spd))
            if 1 <= vote <= 20:
                kinematic_votes.append(vote)

    if kinematic_votes:
        return max(1, int(round(float(np.median(kinematic_votes)))))

    if arrival_dt_ms > 1.75 * nominal_tick_ms:
        return max(1, int(round(arrival_dt_ms / nominal_tick_ms)))
    return 1


def _lower_convex_hull_slope(ticks: np.ndarray, arrivals: np.ndarray, nominal_tick_ms: float) -> float:
    """
    Computes the dominant slope of the lower convex hull of `(ticks, arrivals)` constrained
    within `[nominal_tick_ms - 0.5, nominal_tick_ms + 0.5]` to reject drift outliers.
    """
    if len(ticks) < 2 or int(ticks[-1] - ticks[0]) == 0:
        return nominal_tick_ms

    hull: list[tuple[float, float]] = []
    for k_val, t_val in zip(ticks.astype(float), arrivals.astype(float)):
        while len(hull) >= 2:
            x1, y1 = hull[-2]
            x2, y2 = hull[-1]
            cross = (x2 - x1) * (t_val - y1) - (y2 - y1) * (k_val - x1)
            if cross <= 0.0:
                hull.pop()
            else:
                break
        hull.append((k_val, t_val))

    if len(hull) < 2:
        return nominal_tick_ms

    best_span = -1.0
    best_slope = nominal_tick_ms
    lo = nominal_tick_ms - 0.5
    hi = nominal_tick_ms + 0.5
    for i in range(len(hull) - 1):
        dk = hull[i + 1][0] - hull[i][0]
        if dk <= 0:
            continue
        slope = (hull[i + 1][1] - hull[i][1]) / dk
        if lo <= slope <= hi and dk > best_span:
            best_span = dk
            best_slope = slope
    return float(best_slope)


def reconstruct_server_clock(
    packets: Sequence[tuple[int, dict[str, Any]]],
    nominal_tick_ms: float = 40.0,
    source_path: str = "",
) -> DejitteredSession:
    """
    Reconstructs integer server tick indices and non-negative per-packet arrival lag
    from a sequence of `(arrival_timestamp_ms, world_update_dict)` tuples.
    """
    if not packets:
        return DejitteredSession(
            source_path=source_path,
            tick_ms_estimate=nominal_tick_ms,
            origin_ms=0.0,
            packets=[],
            dropped_tick_fraction=0.0,
            lag_p50_ms=0.0,
            lag_p95_ms=0.0,
            lag_max_ms=0.0,
            zoh_repeat_rate=0.0,
        )

    tick_indices: list[int] = [0]
    delta_ticks_list: list[int] = [0]
    arrival_list: list[int] = [int(packets[0][0])]
    zoh_flags_per_pkt: list[dict[int, bool]] = [{}]

    prev_bullets, prev_ships, prev_fleets = _index_entities(packets[0][1])
    zoh_total = 0
    zoh_repeats = 0

    for i in range(1, len(packets)):
        arr_ms = int(packets[i][0])
        wu = packets[i][1]
        cur_bullets, cur_ships, cur_fleets = _index_entities(wu)
        arr_dt = float(arr_ms - arrival_list[-1])

        dk = _infer_delta_ticks(
            prev_bullets,
            cur_bullets,
            prev_ships,
            cur_ships,
            prev_fleets,
            cur_fleets,
            arrival_dt_ms=arr_dt,
            nominal_tick_ms=nominal_tick_ms,
        )
        tick_indices.append(tick_indices[-1] + dk)
        delta_ticks_list.append(dk)
        arrival_list.append(arr_ms)

        pkt_zoh: dict[int, bool] = {}
        for fid, (bftx, bfty, _, _) in cur_fleets.items():
            prv_fl = prev_fleets.get(fid)
            if prv_fl is not None:
                is_repeat = (bftx == prv_fl[0]) and (bfty == prv_fl[1])
                pkt_zoh[fid] = is_repeat
                zoh_total += 1
                if is_repeat:
                    zoh_repeats += 1
        zoh_flags_per_pkt.append(pkt_zoh)

        prev_bullets, prev_ships, prev_fleets = cur_bullets, cur_ships, cur_fleets

    ticks_arr = np.asarray(tick_indices, dtype=np.float64)
    arr_arr = np.asarray(arrival_list, dtype=np.float64)
    alpha = _lower_convex_hull_slope(ticks_arr, arr_arr, nominal_tick_ms)
    origin_ms = float(np.min(arr_arr - alpha * ticks_arr))
    lags = np.maximum(0.0, arr_arr - (origin_ms + alpha * ticks_arr))

    out_packets: list[DejitteredPacket] = []
    for i, (arr_ms, wu) in enumerate(packets):
        dk = delta_ticks_list[i]
        out_packets.append(
            DejitteredPacket(
                packet_index=i,
                arrival_ms=int(arr_ms),
                tick_index=int(tick_indices[i]),
                delta_ticks=int(dk),
                estimated_lag_ms=float(lags[i]),
                is_dropped_tick_gap=(dk > 1),
                world_update=wu,
                fleet_zoh_repeat=zoh_flags_per_pkt[i],
            )
        )

    dropped_count = sum(1 for dk in delta_ticks_list[1:] if dk > 1)
    n_transitions = max(1, len(delta_ticks_list) - 1)
    return DejitteredSession(
        source_path=source_path,
        tick_ms_estimate=alpha,
        origin_ms=origin_ms,
        packets=out_packets,
        dropped_tick_fraction=float(dropped_count / n_transitions) if len(delta_ticks_list) > 1 else 0.0,
        lag_p50_ms=float(np.percentile(lags, 50)),
        lag_p95_ms=float(np.percentile(lags, 95)),
        lag_max_ms=float(np.max(lags)),
        zoh_repeat_rate=float(zoh_repeats / zoh_total) if zoh_total > 0 else 0.0,
    )
