"""Tests for Digital Twin `.s1rec` emission, replay compatibility, and clip mining."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analysis.bridge.csharp_runner import CSharpPhysicsBridge
from analysis.bridge.verify_parity import build_golden_scenarios
from analysis.recorder_bridge.digital_twin import build_digital_twin_s1rec, mine_golden_clips
from tools.recorder.format import inspect_replay, is_s1rec_file, read_replay
from tools.recorder.original_format import DEFAULT_ORIGINAL_PLAYBACK_DIR


def test_csharp_emit_s1rec_is_valid_replay_archive(tmp_path: Path) -> None:
    s1rec_out = tmp_path / "csharp_twin.s1rec"
    bridge = CSharpPhysicsBridge()
    hook = bridge.dump_default_hook()
    sc = build_golden_scenarios(hook)[0]
    sc["InitialElapsedMs"] = 2000
    sc["EmitS1RecPath"] = str(s1rec_out)
    bridge.run_batch([sc])

    assert s1rec_out.is_file()
    assert is_s1rec_file(s1rec_out) is True
    info = inspect_replay(s1rec_out)
    assert info["world_view_frames"] == sc["TotalTicks"] + 1
    assert info["duration_ms"] == 2000
    archive = read_replay(s1rec_out)
    assert archive.frames[0].elapsed_ms == 2000


def test_digital_twin_builder_and_clip_miner_on_archived_playback(tmp_path: Path) -> None:
    if not (DEFAULT_ORIGINAL_PLAYBACK_DIR / "2LTLT1~F").is_file():
        pytest.skip("Archived recording 2LTLT1~F not present in workspace.")

    clips = mine_golden_clips(regime="multi_large_cruise", duration_sec=6.0, top_k=2, max_files=2)
    assert len(clips) >= 1
    assert clips[0]["end_sec"] > clips[0]["start_sec"]

    twin_path = tmp_path / "twin_slice.s1rec"
    sc_path = tmp_path / "scorecard.json"
    summary = build_digital_twin_s1rec(
        recording_id="2LTLT1~F",
        start_sec=90.0,
        end_sec=94.0,
        out_s1rec=twin_path,
        engine="csharp",
        scorecard_out=sc_path,
    )
    assert twin_path.is_file()
    assert sc_path.is_file()
    assert is_s1rec_file(twin_path) is True
    assert summary["scorecard"]["valid"] is True
    assert summary["lead_in_ms"] >= 0
    assert summary["world_scale"] > 0.0
    assert summary["converter_to_viewport_ratio_n0"] > 0.0
    raw_json = sc_path.read_text(encoding="utf-8")
    parsed = json.loads(
        raw_json,
        parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"Non-RFC-8259 JSON token: {c}")),
    )
    assert parsed["lead_in_ms"] == summary["lead_in_ms"]
    info = inspect_replay(twin_path)
    assert info["world_view_frames"] > 10


def test_python_digital_twin_emits_valid_s1rec(tmp_path: Path) -> None:
    if not (DEFAULT_ORIGINAL_PLAYBACK_DIR / "2LTLT1~F").is_file():
        pytest.skip("Archived recording 2LTLT1~F not present in workspace.")

    twin_path = tmp_path / "twin_py.s1rec"
    summary = build_digital_twin_s1rec(
        recording_id="2LTLT1~F",
        start_sec=90.0,
        end_sec=92.0,
        out_s1rec=twin_path,
        engine="python",
    )
    assert twin_path.is_file()
    assert is_s1rec_file(twin_path) is True
    assert summary["scorecard"]["valid"] is True
    assert inspect_replay(twin_path)["world_view_frames"] > 10


def test_digital_twin_handles_skipped_myfleet_gaps_and_monotonic_jitter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Skipped `isMyFleet` packets must expand by `tick_index` diff, and stall recoveries must stay monotonic."""
    import math
    import analysis.recorder_bridge.digital_twin as dt_mod

    fake_frames = [
        {
            "elapsed_ms": 500,
            "tick_index": 10,
            "delta_ticks": 1,
            "estimated_lag_ms": 140.0,
            "zoh_repeat": False,
            "is_dashing": False,
            # `bft` is perpendicular +90 deg front bar; Digital Twin must steer along `dbf` (+X), NOT `bft` (+Y).
            "bft": (0.0, 300.0),
            "dbf": (1.0, 0.0),
            "ships": [
                {"id": 1, "x": 0.0, "y": -15.0, "velX": 12.0, "velY": 0.0},
                {"id": 2, "x": 0.0, "y": 15.0, "velX": 12.0, "velY": 0.0},
            ],
            "bcx": 0.0,
            "bcy": 0.0,
            "name": "GapTest",
        },
        {
            # Simulate 2 skipped non-alive `isMyFleet` packets: tick_index jumped by 3 while raw delta_ticks=1,
            # with stall spike `estimated_lag_ms=140.0` -> `sim_t + lag = 760ms`.
            "elapsed_ms": 620,
            "tick_index": 13,
            "delta_ticks": 1,
            "estimated_lag_ms": 140.0,
            "zoh_repeat": False,
            "is_dashing": False,
            # `bft` is perpendicular +90 deg front bar; Digital Twin must steer along `dbf` (+X), NOT `bft` (+Y).
            "bft": (0.0, 300.0),
            "dbf": (1.0, 0.0),
            "ships": [
                {"id": 1, "x": 36.0, "y": -15.0, "velX": 12.0, "velY": 0.0},
                {"id": 2, "x": 36.0, "y": 15.0, "velX": 12.0, "velY": 0.0},
                {"id": 3, "x": 30.0, "y": 0.0, "velX": 10.0, "velY": 0.0},
            ],
            "bcx": 34.0,
            "bcy": 0.0,
            "name": "GapTest",
        },
        {
            # Stall recovery: `estimated_lag_ms` drops 140ms -> 5ms (`660 + 5 = 665ms < 760ms` if unclamped).
            "elapsed_ms": 660,
            "tick_index": 14,
            "delta_ticks": 1,
            "estimated_lag_ms": 5.0,
            "zoh_repeat": False,
            "is_dashing": False,
            # `bft` is perpendicular +90 deg front bar; Digital Twin must steer along `dbf` (+X), NOT `bft` (+Y).
            "bft": (0.0, 300.0),
            "dbf": (1.0, 0.0),
            "ships": [
                {"id": 1, "x": 48.0, "y": -15.0, "velX": 12.0, "velY": 0.0},
                {"id": 2, "x": 48.0, "y": 15.0, "velX": 12.0, "velY": 0.0},
                {"id": 3, "x": 42.0, "y": 0.0, "velX": 11.0, "velY": 0.0},
            ],
            "bcx": 46.0,
            "bcy": 0.0,
            "name": "GapTest",
        },
    ]
    fake_meta = {"recording_id": "synthetic_gap", "source": "mock"}
    minimal_hook = {
        "StepTime": 40,
        "WorldSize": 1500,
        "BaseThrustConverter": 0.0024,
        "MaxMomentumCoefficient": 6.5,
        "ShotThrustConverter": 0.00156,
    }
    captured_sim_arr: list[float] = []
    orig_eval = dt_mod.evaluate_scorecard_variable_n

    def _spy_eval(*args, **kwargs):
        captured_sim_arr.extend(float(x) for x in kwargs["sim_arrival_ms"])
        return orig_eval(*args, **kwargs)

    captured_add_ships: list[int] = []
    captured_aims: list[tuple[float, float]] = []
    orig_make_sim = dt_mod.make_remake_mirror_simulator

    def _spy_make_sim(*args, **kwargs):
        sim = orig_make_sim(*args, **kwargs)
        orig_step = sim.step

        def _spy_step(state, ctrl, hook):
            captured_add_ships.append(int(ctrl.add_ships))
            captured_aims.append((float(ctrl.aim_target_x), float(ctrl.aim_target_y)))
            return orig_step(state, ctrl, hook)

        sim.step = _spy_step
        return sim

    monkeypatch.setattr(dt_mod, "resolve_original_recording", lambda _rec: tmp_path / "synthetic_gap")
    monkeypatch.setattr(dt_mod, "_extract_my_fleet_window", lambda _p, _s, _e: (fake_frames, fake_meta))
    monkeypatch.setattr(dt_mod.CSharpPhysicsBridge, "dump_default_hook", lambda _self: minimal_hook)
    monkeypatch.setattr(dt_mod, "evaluate_scorecard_variable_n", _spy_eval)
    monkeypatch.setattr(dt_mod, "make_remake_mirror_simulator", _spy_make_sim)

    twin_path = tmp_path / "gap_jitter_twin.s1rec"
    summary = build_digital_twin_s1rec(
        recording_id="synthetic_gap",
        start_sec=0.5,
        end_sec=0.7,
        out_s1rec=twin_path,
        engine="python",
        apply_estimated_jitter=True,
    )
    # Total ticks must be (13 - 10) + (14 - 13) = 4 (NOT 2 from raw delta_ticks=1).
    assert summary["ticks"] == 4
    archive = read_replay(twin_path)
    assert len(archive.frames) == 5
    timestamps = [fr.elapsed_ms for fr in archive.frames]
    assert timestamps == [500, 680, 720, 760, 760]
    assert captured_sim_arr == [500.0, 760.0, 760.0]
    # Multi-tick gap (dk=3) must not enqueue add_ships.
    assert captured_add_ships == [0, 0, 0, 0]
    # AimTarget must track `dbf` (+X), never perpendicular `bft` (+Y).
    assert len(captured_aims) == 4
    assert all(ax > 100.0 and abs(ay) < 1e-6 for ax, ay in captured_aims)
    assert math.isfinite(summary["scorecard"]["game_feel"]["rendered_60fps_rmse_mvw"])


def test_regime_slicer_excludes_is_splitting_abandoned_cells() -> None:
    from analysis.lag.clock_reconstructor import DejitteredPacket, DejitteredSession
    from analysis.telemetry.regime_slicer import extract_regime_slices

    packets = []
    for k in range(25):
        packets.append(
            DejitteredPacket(
                packet_index=k,
                arrival_ms=k * 40,
                tick_index=k,
                delta_ticks=1,
                estimated_lag_ms=0.0,
                is_dropped_tick_gap=False,
                world_update={
                    "fleets": [
                        {
                            "id": 1,
                            "fleetSizeOnServer": 3,
                            "bcx": k * 10.0,
                            "bcy": 0.0,
                            "dbfx": 1.0,
                            "dbfy": 0.0,
                            "bftx": 0.0,
                            "bfty": 30.0,
                            "isDashing": False,
                            "cells": [
                                {"id": 1, "x": k * 10.0, "y": -10.0, "velX": 10.0, "velY": 0.0, "isBullet": False, "isFood": False, "isSplitting": False, "isInDecay": False},
                                {"id": 2, "x": k * 10.0, "y": 10.0, "velX": 10.0, "velY": 0.0, "isBullet": False, "isFood": False, "isSplitting": False, "isInDecay": False},
                                {"id": 3, "x": k * 10.0 + 15.0, "y": 0.0, "velX": 10.0, "velY": 0.0, "isBullet": False, "isFood": False, "isSplitting": False, "isInDecay": False},
                                {"id": 99, "x": -100.0, "y": 80.0, "velX": 2.0, "velY": 0.0, "isBullet": False, "isFood": False, "isSplitting": True, "isInDecay": False},
                            ],
                        }
                    ]
                },
                fleet_zoh_repeat={1: False},
            )
        )
    sess = DejitteredSession(
        source_path="synthetic_split",
        tick_ms_estimate=40.0,
        origin_ms=0.0,
        lag_p50_ms=0.0,
        lag_p95_ms=0.0,
        lag_max_ms=0.0,
        zoh_repeat_rate=0.0,
        dropped_tick_fraction=0.0,
        packets=packets,
    )
    by_r = extract_regime_slices(sess, "synthetic_split", regimes=["multi_small_cruise"], min_length=20)
    assert len(by_r["multi_small_cruise"]) == 1
    sl = by_r["multi_small_cruise"][0]
    assert sl.fleet_size == 3
    assert all(99 not in ids for ids in sl.cell_ids)


def test_digital_twin_excludes_is_splitting_from_scorecard_and_spatial_scale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`orig_active` and `viewport_spatial_scale_n0` must exclude `isSplitting=True` abandoned cells."""
    import analysis.recorder_bridge.digital_twin as dt_mod

    fake_frames = [
        {
            "elapsed_ms": 0,
            "tick_index": 0,
            "delta_ticks": 1,
            "estimated_lag_ms": 0.0,
            "zoh_repeat": False,
            "is_dashing": False,
            "bft": (0.0, 200.0),
            "dbf": (1.0, 0.0),
            "ships": [
                {"id": 1, "x": 0.0, "y": -10.0, "velX": 12.0, "velY": 0.0, "isSplitting": False},
                {"id": 2, "x": 0.0, "y": 10.0, "velX": 12.0, "velY": 0.0, "isSplitting": False},
                {"id": 99, "x": -120.0, "y": 50.0, "velX": 4.0, "velY": 0.0, "isSplitting": True},
            ],
            "bcx": 0.0,
            "bcy": 0.0,
            "name": "SplitFilterTest",
        },
        {
            "elapsed_ms": 40,
            "tick_index": 1,
            "delta_ticks": 1,
            "estimated_lag_ms": 0.0,
            "zoh_repeat": False,
            "is_dashing": False,
            "bft": (0.0, 200.0),
            "dbf": (1.0, 0.0),
            "ships": [
                {"id": 1, "x": 12.0, "y": -10.0, "velX": 12.0, "velY": 0.0, "isSplitting": False},
                {"id": 2, "x": 12.0, "y": 10.0, "velX": 12.0, "velY": 0.0, "isSplitting": False},
                {"id": 99, "x": -116.0, "y": 50.0, "velX": 3.9, "velY": 0.0, "isSplitting": True},
            ],
            "bcx": 12.0,
            "bcy": 0.0,
            "name": "SplitFilterTest",
        },
    ]

    captured_orig_counts: list[int] = []
    captured_spatial_ns: list[int] = []
    orig_eval = dt_mod.evaluate_scorecard_variable_n
    orig_scale_fn = dt_mod.CoordinateScaler.orig_to_remake_spatial_scale

    def spy_eval(*args, **kwargs):
        orig_p = kwargs.get("orig_pos_frames", args[0] if args else [])
        captured_orig_counts.extend(len(arr) for arr in orig_p)
        return orig_eval(*args, **kwargs)

    def spy_scale(self, n):
        captured_spatial_ns.append(int(n))
        return orig_scale_fn(self, n)

    monkeypatch.setattr(dt_mod, "resolve_original_recording", lambda rid: tmp_path / "dummy")
    monkeypatch.setattr(dt_mod, "_extract_my_fleet_window", lambda p, s, e: (fake_frames, {"recording_id": "dummy"}))
    monkeypatch.setattr(dt_mod, "evaluate_scorecard_variable_n", spy_eval)
    monkeypatch.setattr(dt_mod.CoordinateScaler, "orig_to_remake_spatial_scale", spy_scale)

    twin_path = tmp_path / "split_filter.s1rec"
    dt_mod.build_digital_twin_s1rec(
        recording_id="dummy",
        start_sec=0.0,
        end_sec=0.1,
        out_s1rec=twin_path,
        engine="python",
    )
    assert captured_orig_counts == [2, 2]
    assert captured_spatial_ns == [2]
