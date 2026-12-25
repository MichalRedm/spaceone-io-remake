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

    clips = mine_golden_clips(regime="multi_steady_far_cursor", duration_sec=6.0, top_k=2, max_files=2)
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
