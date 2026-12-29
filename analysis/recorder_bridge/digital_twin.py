"""
Digital Twin counterfactual replay bridge connecting `analysis/` with `tools/recorder`:
  1. `mine_golden_clips`: ranks clean original gameplay windows for multimodal agent review.
  2. `build_digital_twin_s1rec`: extracts de-jittered initial state + player `bft` inputs from
     an original `.playback` slice, centers at `(0, 0)` with safe headless arena bounds, runs
     C# `Game.Engine --physics-sim --emit-s1rec` or Python `FleetSimulator`, and writes `scorecard.json`.
  3. `render_twin_comparison_mp4`: renders both Original WASM and Remake Twin `.mp4` clips offline
     and stitches synchronized `side_by_side.mp4` (`hstack`) + `overlay_50.mp4` via `ffmpeg`.
"""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from analysis.bridge.csharp_runner import CSharpPhysicsBridge
from analysis.core.session_loader import load_world_update_stream
from analysis.lag.clock_reconstructor import reconstruct_server_clock
from analysis.metrics.scorecard import evaluate_scorecard_variable_n
from analysis.simulator.engine import make_remake_mirror_simulator
from analysis.simulator.state import FleetState, HookConfig, ShipState, TickControl
from analysis.telemetry.regime_slicer import extract_regime_slices
from analysis.units.coordinate_scaler import CoordinateScaler, UnitSpace
from tools.recorder.flatbuffers_wire import AllMessages, MiniFlatBufferBuilder, _NET_BODY_STRUCT
from tools.recorder.format import ReplayWriter
from tools.recorder.original_format import list_original_recordings, resolve_original_recording
from tools.recorder.timeparse import format_timestamp

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
# Original S2C `0x10` transmits unit aim direction `dbf` (not cursor distance); synthesize far-cursor AimTarget.
DEFAULT_AIM_TARGET_DIST_ORIG_PX = 300.0


def _sanitize_json(obj: Any) -> Any:
    """Replaces non-finite floats (NaN/Inf) with None for strict RFC-8259 JSON output."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    return obj


def _encode_net_world_view_quantum(
    time_ms: int,
    fleet_id: int,
    cam_x: float,
    cam_y: float,
    cam_vx: float,
    cam_vy: float,
    cam_ang: float,
    ships: list[ShipState],
    deleted_ids: list[int],
    send_group_header: bool,
    tracked_name: str,
    world_size: int,
) -> bytes:
    """Encodes a minimal valid `NetQuantum(NetWorldView)` FlatBuffer matching `game.fbs`."""
    b = MiniFlatBufferBuilder(2048)

    # Groups vector
    group_offs: list[int] = []
    if send_group_header:
        cap_off = b.create_string(tracked_name)
        col_off = b.create_string("cyan")
        cust_off = b.create_string("")
        b.start_object(7)
        b.add_uint32(0, fleet_id, 0)
        b.add_uint8(1, 1, 0)  # GroupTypes.Fleet
        b.add_offset(2, cap_off, 0)
        b.add_uint32(3, 200, 0)
        b.add_offset(5, col_off, 0)
        b.add_offset(6, cust_off, 0)
        group_offs.append(b.end_object())
    b._prep(4, 4 * len(group_offs))
    for off in reversed(group_offs):
        b.put_uoffset(off)
    b.put_uint32(len(group_offs))
    groups_vec = b.offset()

    # Empty groupDeletes vector
    b._prep(4, 0)
    b.put_uint32(0)
    group_dels_vec = b.offset()

    # Deletes vector
    b._prep(4, 4 * len(deleted_ids))
    for did in reversed(deleted_ids):
        b.put_uint32(did)
    deletes_vec = b.offset()

    # Updates vector (array of 44-byte NetBody structs)
    b._prep(4, _NET_BODY_STRUCT.size * len(ships))
    for s in reversed(ships):
        sprite_id = 14 if s.abandoned else 7  # ship_ab_cyan=14, ship_cyan=7
        packed = _NET_BODY_STRUCT.pack(
            int(s.ship_id),
            int(s.def_time_ms),
            float(s.orig_x),
            float(s.orig_y),
            float(s.vx),
            float(s.vy),
            float(s.orig_angle),
            float(s.angular_velocity),
            2,  # Size/5 = 10/5 = 2
            sprite_id,
            int(s.mode),
            0 if s.abandoned else int(fleet_id),
        )
        b._place_bytes(packed)
    b.put_uint32(len(ships))
    updates_vec = b.offset()

    cam_bytes = _NET_BODY_STRUCT.pack(
        0, int(time_ms), float(cam_x), float(cam_y), float(cam_vx), float(cam_vy), float(cam_ang), 0.0, 0, 0, 0, 0
    )

    b.start_object(15)
    b.add_uint32(0, int(time_ms), 0)
    b._prep(4, 0)
    b._place_bytes(cam_bytes)
    b._slot(1)  # camera struct
    b.add_uint32(2, int(fleet_id), 0)
    b.add_bool(3, any(not s.abandoned for s in ships), True)
    b.add_offset(4, updates_vec, 0)
    b.add_offset(5, deletes_vec, 0)
    b.add_offset(6, groups_vec, 0)
    b.add_offset(7, group_dels_vec, 0)
    b.add_uint32(9, 1, 0)
    b.add_uint8(11, 255, 0)
    b.add_uint8(12, 255, 0)
    b._prep(2, 0)
    b.put_uint16(int(world_size) & 0xFFFF)
    b._slot(13)
    wv_off = b.end_object()

    b.start_object(2)
    b.add_uint8(0, int(AllMessages.NetWorldView), 0)
    b.add_offset(1, wv_off, 0)
    q_off = b.end_object()
    b._prep(b._minalign, 4)
    b.put_uoffset(q_off)
    return bytes(b._buf[b._space :])


def mine_golden_clips(
    regime: str,
    duration_sec: float = 15.0,
    top_k: int = 5,
    max_files: int = 12,
    playback_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Scans archived original recordings and ranks clean candidate clips for multimodal review."""
    recs = list_original_recordings(playback_dir=playback_dir)[:max_files]
    candidates: list[dict[str, Any]] = []

    for rec in recs:
        rec_path = rec["file"]
        rec_id = rec["recording_id"]
        pkts = load_world_update_stream(rec_path)
        if not pkts:
            continue
        session = reconstruct_server_clock(pkts, source_path=rec_id)
        by_regime = extract_regime_slices(
            session,
            recording_id=rec_id,
            regimes=[regime],
            min_length=max(10, int(duration_sec * 10)) if regime != "spawn_shootback_births" else 11,
            max_per_regime=8,
        )
        for sl in by_regime.get(regime, []):
            start_s = max(0.0, sl.start_elapsed_ms / 1000.0)
            end_s = max(start_s + duration_sec, sl.end_elapsed_ms / 1000.0)
            if regime == "spawn_shootback_births":
                start_s = max(0.0, start_s - 2.0)
                end_s = start_s + duration_sec
            else:
                end_s = min(end_s, start_s + duration_sec)
            lag_p95 = float(np.percentile(sl.estimated_lag_ms, 95)) if sl.estimated_lag_ms else 999.0
            candidates.append(
                {
                    "recording_id": rec_id,
                    "regime": regime,
                    "fleet_size": sl.fleet_size,
                    "frames": len(sl.tick_indices),
                    "start_sec": round(start_s, 2),
                    "end_sec": round(end_s, 2),
                    "start_fmt": format_timestamp(start_s),
                    "end_fmt": format_timestamp(end_s),
                    "lag_p95_ms": round(lag_p95, 2),
                    "dropped_ticks": sum(1 for dk in sl.delta_ticks[1:] if dk > 1),
                }
            )

    candidates.sort(key=lambda c: (c["dropped_ticks"], c["lag_p95_ms"], -c["frames"]))
    return candidates[:top_k]


def _extract_my_fleet_window(
    recording_path: Path,
    start_sec: float,
    end_sec: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    pkts = load_world_update_stream(str(recording_path))
    if not pkts:
        raise ValueError(f"No 0x10 WorldUpdate packets decoded from {recording_path}.")
    session = reconstruct_server_clock(pkts, source_path=recording_path.name)
    t0 = session.packets[0].arrival_ms
    start_ms = int(round(start_sec * 1000.0))
    end_ms = int(round(end_sec * 1000.0))

    frames: list[dict[str, Any]] = []
    for pkt in session.packets:
        elapsed = pkt.arrival_ms - t0
        if elapsed < start_ms:
            continue
        if elapsed > end_ms:
            break
        my_fleet = next((f for f in pkt.world_update.get("fleets", []) if f.get("isMyFleet")), None)
        if my_fleet is None:
            continue
        ships = [
            c
            for c in my_fleet.get("cells", [])
            if not c.get("isBullet", False) and not c.get("isFood", False) and not c.get("isInDecay", False)
        ]
        if not ships:
            continue
        ships.sort(key=lambda c: int(c["id"]))
        frames.append(
            {
                "elapsed_ms": elapsed - start_ms,
                "tick_index": pkt.tick_index,
                "delta_ticks": pkt.delta_ticks,
                "estimated_lag_ms": pkt.estimated_lag_ms,
                "zoh_repeat": bool(pkt.fleet_zoh_repeat.get(int(my_fleet["id"]), False)),
                "is_dashing": bool(my_fleet.get("isDashing", False)),
                "bft": (float(my_fleet.get("bftx", 0.0)), float(my_fleet.get("bfty", 0.0))),
                "dbf": (float(my_fleet.get("dbfx", 1.0)), float(my_fleet.get("dbfy", 0.0))),
                "ships": ships,
                "bcx": float(my_fleet.get("bcx", 0.0)),
                "bcy": float(my_fleet.get("bcy", 0.0)),
                "name": str(my_fleet.get("name") or "OrigTwin"),
            }
        )

    if len(frames) < 2:
        raise ValueError(
            f"Found only {len(frames)} alive `isMyFleet` frames in [{start_sec:.2f}s, {end_sec:.2f}s] of {recording_path.name}."
        )
    meta = {
        "recording_id": recording_path.name,
        "tick_ms_estimate": session.tick_ms_estimate,
        "lag_p50_ms": session.lag_p50_ms,
        "lag_p95_ms": session.lag_p95_ms,
        "zoh_repeat_rate": session.zoh_repeat_rate,
        "dropped_tick_fraction": session.dropped_tick_fraction,
    }
    return frames, meta


def build_digital_twin_s1rec(
    recording_id: str,
    start_sec: float,
    end_sec: float,
    out_s1rec: str | Path,
    engine: str = "csharp",
    hook_overrides: dict[str, Any] | None = None,
    apply_estimated_jitter: bool = False,
    bridge: CSharpPhysicsBridge | None = None,
    scorecard_out: str | Path | None = None,
) -> dict[str, Any]:
    """
    Reconstructs a Digital Twin `.s1rec` archive from an original Spaceone.io slice using the
    exact same player inputs (true `dbf` unit aim direction, dash starts, ship births), centered
    at `(0, 0)` with safe non-OOB arena bounds.
    """
    rec_path = resolve_original_recording(recording_id)
    frames, meta = _extract_my_fleet_window(rec_path, start_sec, end_sec)

    runner = bridge or CSharpPhysicsBridge()
    default_hook = runner.dump_default_hook()
    overrides = {"WorldSize": 8000, "OutOfBoundsDeathLine": 0}
    if hook_overrides:
        overrides.update(hook_overrides)
    merged_hook = dict(default_hook)
    merged_hook.update(overrides)

    scaler = CoordinateScaler.from_hook_dict(merged_hook)
    step_ms = float(merged_hook.get("StepTime", 40) or 40)
    # Use a single consistent engine world scale (`vel_scale`) across positions, bft, and velocities
    # so distance/tick == velocity/tick with zero silent scale distortion.
    world_scale = scaler.orig_to_remake_velocity_scale()
    active_n0 = len([c for c in frames[0]["ships"] if not c.get("isSplitting", False)]) or len(frames[0]["ships"])
    viewport_spatial_scale_n0 = scaler.orig_to_remake_spatial_scale(active_n0)
    lead_in_ms = max(0, int(frames[0]["elapsed_ms"]))

    # Re-center around initial fleet centroid to avoid false OOB death inside Remake arena.
    cx0 = frames[0]["bcx"]
    cy0 = frames[0]["bcy"]
    dbf0 = frames[0]["dbf"]
    fleet_ang0 = math.atan2(dbf0[1], dbf0[0])

    init_ships: list[dict[str, Any]] = []
    for c in frames[0]["ships"]:
        vx_ms = (float(c["velX"]) * world_scale) / step_ms
        vy_ms = (float(c["velY"]) * world_scale) / step_ms
        ang = math.atan2(vy_ms, vx_ms) if (vx_ms * vx_ms + vy_ms * vy_ms) > 1e-8 else fleet_ang0
        init_ships.append(
            {
                "X": (float(c["x"]) - cx0) * world_scale,
                "Y": (float(c["y"]) - cy0) * world_scale,
                "MomentumX": vx_ms,
                "MomentumY": vy_ms,
                "Angle": ang,
                "AngleMovement": ang,
                "SpawnTicksRemaining": 0,
                "Abandoned": bool(c.get("isSplitting", False)),
            }
        )

    # Expand dropped server-tick gaps and skipped non-alive `isMyFleet` packets using `tick_index`
    # deltas so simulated time stays locked to original server time without drifting.
    inputs: list[dict[str, Any]] = []
    frame_sim_ticks: list[int] = [0]
    cur_tick = 0
    last_elapsed_val = lead_in_ms
    for i in range(1, len(frames)):
        cur = frames[i]
        prv = frames[i - 1]
        dk = max(1, int(cur["tick_index"] - prv["tick_index"]))
        # Drive AimTarget strictly from unit aim direction `dbf` (NOT perpendicular `bft` front bar).
        dbf_x, dbf_y = float(cur["dbf"][0]), float(cur["dbf"][1])
        dbf_len = math.hypot(dbf_x, dbf_y)
        if dbf_len > 1e-6:
            ux, uy = dbf_x / dbf_len, dbf_y / dbf_len
        else:
            ux, uy = math.cos(fleet_ang0), math.sin(fleet_ang0)
        aim_x = ux * DEFAULT_AIM_TARGET_DIST_ORIG_PX * world_scale
        aim_y = uy * DEFAULT_AIM_TARGET_DIST_ORIG_PX * world_scale
        boost = bool(cur["is_dashing"] and not prv["is_dashing"])
        add_ships = 0
        # Only infer births on contiguous single-tick transitions so death+respawn inside a gap cannot over-add.
        if not cur["is_dashing"] and not prv["is_dashing"] and dk == 1:
            cur_ids = {int(c["id"]) for c in cur["ships"] if not c.get("isSplitting")}
            prv_ids = {int(c["id"]) for c in prv["ships"] if not c.get("isSplitting")}
            add_ships = max(0, len(cur_ids - prv_ids))

        for sub in range(dk):
            is_final = sub == dk - 1
            sim_t_ms = lead_in_ms + int(round((cur_tick + 1) * step_ms))
            elapsed_val = sim_t_ms + (int(round(cur["estimated_lag_ms"])) if apply_estimated_jitter else 0)
            elapsed_val = max(last_elapsed_val, max(0, elapsed_val))
            last_elapsed_val = elapsed_val
            inputs.append(
                {
                    "Tick": cur_tick,
                    "AimTargetX": aim_x,
                    "AimTargetY": aim_y,
                    "Boost": boost if is_final else False,
                    "Shoot": False,
                    "AddShips": add_ships if is_final else 0,
                    "ElapsedMs": elapsed_val,
                }
            )
            cur_tick += 1
        frame_sim_ticks.append(cur_tick)
    total_ticks = cur_tick

    out_path = Path(out_s1rec)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    player_name = f"Twin:{frames[0]['name']}"

    if engine == "csharp":
        sc_req = {
            "Name": f"twin_{rec_path.name}",
            "HookOverrides": overrides,
            "TotalTicks": total_ticks,
            "StartCenterX": 0.0,
            "StartCenterY": 0.0,
            "FleetAngle": fleet_ang0,
            "FleetTurnSign": 1.0,
            "PlayerName": player_name,
            "ShipSprite": "ship_cyan",
            "InitialElapsedMs": lead_in_ms,
            "InitialShips": init_ships,
            "Inputs": inputs,
            "EmitS1RecPath": str(out_path),
        }
        cs_res = runner.run_batch([sc_req])["Results"][0]
        sim_pos_list = []
        sim_vel_list = []
        for idx_tick in frame_sim_ticks:
            tk = cs_res["Ticks"][min(idx_tick, len(cs_res["Ticks"]) - 1)]
            active = [s for s in tk["Ships"] if not s["Abandoned"]] or tk["Ships"]
            sim_pos_list.append(
                np.array([[s["X"] / world_scale, s["Y"] / world_scale] for s in active], dtype=np.float64)
            )
            sim_vel_list.append(
                np.array(
                    [
                        [(s["MomentumX"] * step_ms) / world_scale, (s["MomentumY"] * step_ms) / world_scale]
                        for s in active
                    ],
                    dtype=np.float64,
                )
            )
    elif engine == "python":
        hook = HookConfig.from_csharp_hook(merged_hook)
        sim = make_remake_mirror_simulator()
        ships = [
            ShipState(
                ship_id=idx + 1,
                x=float(sp["X"]),
                y=float(sp["Y"]),
                orig_x=float(sp["X"]),
                orig_y=float(sp["Y"]),
                vx=float(sp["MomentumX"]),
                vy=float(sp["MomentumY"]),
                angle=float(sp["Angle"]),
                orig_angle=float(sp["Angle"]),
                angle_movement=float(sp["AngleMovement"]),
                def_time_ms=1000,
                spawn_ticks_remaining=0,
                abandoned=bool(sp["Abandoned"]),
            )
            for idx, sp in enumerate(init_ships)
        ]
        state = FleetState(
            time_ms=1000,
            fleet_angle=fleet_ang0,
            fleet_turn_sign=1.0,
            ships=[s for s in ships if not s.abandoned],
            abandoned_ships=[s for s in ships if s.abandoned],
            next_id=len(ships) + 1,
        )
        sent_ids: set[int] = set()
        sim_pos_list = []
        sim_vel_list = []
        frame_sim_tick_set = set(frame_sim_ticks)
        last_el_ms = 0
        with ReplayWriter(
            out_path,
            {
                "world": "physics-sim",
                "source": "python-digital-twin",
                "world_size": int(hook.world_size),
                "pov": True,
                "tracked_fleet_id": 1,
                "tracked_name": player_name,
            },
        ) as rw:
            for t in range(total_ticks + 1):
                if t > 0:
                    inp = inputs[t - 1]
                    state = sim.step(
                        state,
                        TickControl(
                            aim_target_x=inp["AimTargetX"],
                            aim_target_y=inp["AimTargetY"],
                            boost=inp["Boost"],
                            shoot=inp["Shoot"],
                            add_ships=inp["AddShips"],
                        ),
                        hook,
                    )
                    el_ms = int(inp["ElapsedMs"])
                else:
                    el_ms = lead_in_ms
                el_ms = max(last_el_ms, el_ms)
                last_el_ms = el_ms
                combined = state.ships + state.abandoned_ships
                cur_ids = {s.ship_id for s in combined}
                dels = sorted(sent_ids - cur_ids)
                sent_ids = cur_ids
                active = state.ships or combined
                cx = sum(s.x for s in active) / len(active)
                cy = sum(s.y for s in active) / len(active)
                cvx = sum(s.vx for s in active) / len(active)
                cvy = sum(s.vy for s in active) / len(active)
                payload = _encode_net_world_view_quantum(
                    time_ms=state.time_ms,
                    fleet_id=1,
                    cam_x=cx,
                    cam_y=cy,
                    cam_vx=cvx,
                    cam_vy=cvy,
                    cam_ang=state.fleet_angle,
                    ships=combined,
                    deleted_ids=dels,
                    send_group_header=(t == 0),
                    tracked_name=player_name,
                    world_size=int(hook.world_size),
                )
                rw.write_frame(el_ms, payload)
                if t in frame_sim_tick_set:
                    sim_pos_list.append(
                        np.array([[s.x / world_scale, s.y / world_scale] for s in active], dtype=np.float64)
                    )
                    sim_vel_list.append(
                        np.array(
                            [[(s.vx * step_ms) / world_scale, (s.vy * step_ms) / world_scale] for s in active],
                            dtype=np.float64,
                        )
                    )
    else:
        raise ValueError(f"Unsupported engine '{engine}'. Choose 'csharp' or 'python'.")

    # Evaluate over active non-splitting ships per frame so orig and sim compare apples-to-apples.
    orig_p_list: list[np.ndarray] = []
    orig_v_list: list[np.ndarray] = []
    for fr in frames:
        orig_active = [c for c in fr["ships"] if not c.get("isSplitting", False)] or fr["ships"]
        orig_p_list.append(
            np.array([[float(c["x"]) - cx0, float(c["y"]) - cy0] for c in orig_active], dtype=np.float64)
        )
        orig_v_list.append(
            np.array([[float(c["velX"]), float(c["velY"])] for c in orig_active], dtype=np.float64)
        )
    t_common = min(len(orig_p_list), len(sim_pos_list))
    orig_arr_ms = np.array([fr["elapsed_ms"] for fr in frames[:t_common]], dtype=np.float64)
    sim_arr_ms = np.array(
        [lead_in_ms] + [inputs[idx - 1]["ElapsedMs"] for idx in frame_sim_ticks[1:t_common]],
        dtype=np.float64,
    )
    sim_arr_ms = np.maximum.accumulate(sim_arr_ms)
    aim_angs = np.array([math.atan2(fr["dbf"][1], fr["dbf"][0]) for fr in frames[:t_common]], dtype=np.float64)
    # Keep steady constant-`dbf` cruise frames (do NOT mask out ZOH repeats here).
    valid_mask = np.array(
        [
            (
                (fr["delta_ticks"] == 1 if idx == 0 else (fr["tick_index"] - frames[idx - 1]["tick_index"]) == 1)
                and not fr["is_dashing"]
            )
            for idx, fr in enumerate(frames[:t_common])
        ],
        dtype=bool,
    )

    scorecard = evaluate_scorecard_variable_n(
        orig_pos_frames=orig_p_list[:t_common],
        orig_vel_frames=orig_v_list[:t_common],
        sim_pos_frames=sim_pos_list[:t_common],
        sim_vel_frames=sim_vel_list[:t_common],
        aim_angles=aim_angs,
        valid_step_mask=valid_mask,
        tick_ms=step_ms,
        orig_arrival_ms=orig_arr_ms,
        sim_arrival_ms=sim_arr_ms,
        scaler=scaler,
        space=UnitSpace.ORIGINAL_PX,
    )

    summary = {
        "recording": meta,
        "engine": engine,
        "s1rec_path": str(out_path),
        "window_sec": [float(start_sec), float(end_sec)],
        "lead_in_ms": lead_in_ms,
        "ticks": int(total_ticks),
        "world_scale": world_scale,
        "viewport_spatial_scale_n0": viewport_spatial_scale_n0,
        "converter_to_viewport_ratio_n0": world_scale / viewport_spatial_scale_n0,
        "apply_estimated_jitter": apply_estimated_jitter,
        "scorecard": scorecard,
    }
    if scorecard_out is not None:
        sc_path = Path(scorecard_out)
        sc_path.parent.mkdir(parents=True, exist_ok=True)
        sc_path.write_text(json.dumps(_sanitize_json(summary), indent=2, allow_nan=False), encoding="utf-8")
    return summary


def render_twin_comparison_mp4(
    recording_id: str,
    start_sec: float,
    end_sec: float,
    output_dir: str | Path,
    profile: str = "agent",
    speed: float = 1.0,
    engine: str = "csharp",
    hook_overrides: dict[str, Any] | None = None,
    apply_estimated_jitter: bool = False,
    overlay_info: bool = True,
) -> dict[str, Any]:
    """
    Produces synchronized `orig.mp4`, `remake_twin.mp4`, `side_by_side.mp4`, `overlay_50.mp4`,
    and `scorecard.json` using `tools/recorder` + `ffmpeg`.
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    twin_s1rec = out_dir / "remake_twin.s1rec"
    scorecard_path = out_dir / "scorecard.json"
    orig_mp4 = out_dir / "orig.mp4"
    remake_mp4 = out_dir / "remake_twin.mp4"
    sbs_mp4 = out_dir / "side_by_side.mp4"
    overlay_mp4 = out_dir / "overlay_50.mp4"

    summary = build_digital_twin_s1rec(
        recording_id=recording_id,
        start_sec=start_sec,
        end_sec=end_sec,
        out_s1rec=twin_s1rec,
        engine=engine,
        hook_overrides=hook_overrides,
        apply_estimated_jitter=apply_estimated_jitter,
        scorecard_out=scorecard_path,
    )

    rec_base = ["uv", "run", "--project", str(REPO_ROOT / "tools" / "recorder"), "python", "-m", "tools.recorder"]
    orig_cmd = [
        *rec_base,
        "original",
        "render",
        recording_id,
        "-o",
        str(orig_mp4),
        "--profile",
        profile,
        "--start",
        f"{start_sec:.3f}",
        "--end",
        f"{end_sec:.3f}",
        "--speed",
        str(speed),
    ]
    remake_cmd = [
        *rec_base,
        "render",
        str(twin_s1rec),
        "-o",
        str(remake_mp4),
        "--profile",
        profile,
        "--speed",
        str(speed),
        "--no-audio",
        "--ui-preset",
        "clean",
    ]
    if overlay_info:
        orig_cmd.append("--overlay-info")
        remake_cmd.append("--overlay-info")

    for label, cmd in (("original render", orig_cmd), ("remake render", remake_cmd)):
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"tools.recorder {label} failed (exit {proc.returncode}): {proc.stderr or proc.stdout}")

    # Side-by-side hstack
    sbs_cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(orig_mp4),
        "-i",
        str(remake_mp4),
        "-filter_complex",
        "[0:v][1:v]hstack=inputs=2:shortest=1[v]",
        "-map",
        "[v]",
        "-c:v",
        "libx264",
        "-crf",
        "24",
        "-pix_fmt",
        "yuv420p",
        str(sbs_mp4),
    ]
    # 50%-alpha blend overlay
    ov_cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(orig_mp4),
        "-i",
        str(remake_mp4),
        "-filter_complex",
        "[0:v]format=gbrp[a];[1:v]format=gbrp[b];[a][b]blend=all_mode=average:shortest=1,format=yuv420p[v]",
        "-map",
        "[v]",
        "-c:v",
        "libx264",
        "-crf",
        "24",
        "-pix_fmt",
        "yuv420p",
        str(overlay_mp4),
    ]
    for label, cmd in (("hstack", sbs_cmd), ("overlay_50", ov_cmd)):
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg {label} failed (exit {proc.returncode}): {proc.stderr or proc.stdout}")

    summary["artifacts"] = {
        "orig_mp4": str(orig_mp4),
        "remake_twin_mp4": str(remake_mp4),
        "side_by_side_mp4": str(sbs_mp4),
        "overlay_50_mp4": str(overlay_mp4),
        "scorecard_json": str(scorecard_path),
    }
    scorecard_path.write_text(json.dumps(_sanitize_json(summary), indent=2, allow_nan=False), encoding="utf-8")
    return summary
