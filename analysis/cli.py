"""Unified CLI for Spaceone.io physics reproduction (`uv run --project analysis python -m analysis`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tools.recorder.timeparse import parse_timestamp_sec

from analysis.bridge.verify_parity import run_golden_parity_suite
from analysis.core.session_loader import get_playback_files, load_world_update_stream
from analysis.identification.force_maps import compute_anisotropic_force_maps
from analysis.identification.wsindy_flocking import WSINDyFlockingIdentifier
from analysis.lag.clock_reconstructor import reconstruct_server_clock
from analysis.recorder_bridge.digital_twin import mine_golden_clips, render_twin_comparison_mp4
from analysis.telemetry.regime_slicer import CANONICAL_REGIMES, extract_regime_slices


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m analysis",
        description="Spaceone.io physics reproduction, lag estimation, parity verification, and Digital Twin CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_dj = sub.add_parser("dejitter", help="Reconstruct server tick clock and variable arrival lag statistics.")
    p_dj.add_argument("recording", help="Recording path or original ID")
    p_dj.add_argument("--max-packets", type=int, default=None)

    p_sl = sub.add_parser("extract-slices", help="Extract regime-isolated trajectory slices from playbacks.")
    p_sl.add_argument("--max-files", type=int, default=5)
    p_sl.add_argument("--output", required=True)

    p_par = sub.add_parser("verify-parity", help="Run C# <-> Python Golden-Trace Parity Gate.")
    p_par.add_argument("--tolerance", type=float, default=1e-3)

    p_id = sub.add_parser("identify", help="Run Katz/Lukeman force maps and WSINDy sparse flocking identification.")
    p_id.add_argument("--max-files", type=int, default=4)
    p_id.add_argument("--window-len", type=int, default=7)
    p_id.add_argument("--output", default=None)

    p_mc = sub.add_parser("mine-clips", help="Mine clean original recording clips for a given regime.")
    p_mc.add_argument("--regime", choices=CANONICAL_REGIMES, default="multi_large_cruise")
    p_mc.add_argument("--duration", type=float, default=15.0)
    p_mc.add_argument("--top-k", type=int, default=5)
    p_mc.add_argument("--max-files", type=int, default=10)

    p_tw = sub.add_parser("twin", help="Build and render synchronized Original vs Remake Digital Twin MP4s.")
    p_tw.add_argument("--recording", required=True)
    p_tw.add_argument("--start", type=parse_timestamp_sec, required=True)
    p_tw.add_argument("--end", type=parse_timestamp_sec, required=True)
    p_tw.add_argument("-o", "--output-dir", required=True)
    p_tw.add_argument("--profile", default="agent")
    p_tw.add_argument("--speed", type=float, default=1.0)
    p_tw.add_argument("--engine", choices=("csharp", "python"), default="csharp")
    p_tw.add_argument("--apply-jitter", action="store_true")
    p_tw.add_argument("--no-overlay-info", action="store_true")

    args = parser.parse_args(argv)

    if args.command == "dejitter":
        from tools.recorder.original_format import resolve_original_recording

        path = resolve_original_recording(args.recording)
        pkts = load_world_update_stream(str(path), max_packets=args.max_packets)
        s = reconstruct_server_clock(pkts, source_path=path.name)
        print(
            json.dumps(
                {
                    "recording_id": s.source_path,
                    "packets": len(s.packets),
                    "tick_ms_estimate": round(s.tick_ms_estimate, 4),
                    "dropped_tick_fraction": round(s.dropped_tick_fraction, 5),
                    "lag_p50_ms": round(s.lag_p50_ms, 2),
                    "lag_p95_ms": round(s.lag_p95_ms, 2),
                    "lag_max_ms": round(s.lag_max_ms, 2),
                    "zoh_repeat_rate": round(s.zoh_repeat_rate, 4),
                },
                indent=2,
            )
        )
        return 0

    if args.command == "verify-parity":
        report = run_golden_parity_suite(tolerance=args.tolerance)
        print(json.dumps(report, indent=2))
        return 0 if report["all_passed"] else 1

    if args.command == "extract-slices":
        summary: dict[str, int] = {r: 0 for r in CANONICAL_REGIMES}
        payload: dict[str, list[dict]] = {r: [] for r in CANONICAL_REGIMES}
        for fp in get_playback_files(max_files=args.max_files):
            pkts = load_world_update_stream(fp, max_packets=4000)
            s = reconstruct_server_clock(pkts, source_path=Path(fp).name)
            by_r = extract_regime_slices(s, recording_id=Path(fp).name)
            for r, items in by_r.items():
                summary[r] += len(items)
                payload[r].extend([sl.__dict__ for sl in items])
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"counts": summary, "slices": payload}), encoding="utf-8")
        print(json.dumps(summary, indent=2))
        return 0

    if args.command == "identify":
        slices = []
        for fp in get_playback_files(max_files=args.max_files):
            pkts = load_world_update_stream(fp, max_packets=3500)
            s = reconstruct_server_clock(pkts, source_path=Path(fp).name)
            by_r = extract_regime_slices(
                s,
                recording_id=Path(fp).name,
                regimes=["multi_small_cruise", "multi_large_cruise"],
                max_per_regime=12,
            )
            for items in by_r.values():
                for sl in items:
                    slices.append(
                        {
                            "positions": sl.positions,
                            "velocities": sl.velocities,
                            "dbf": sl.dbf,
                            "delta_ticks": sl.delta_ticks,
                            "is_dbf_zoh_repeat": sl.is_dbf_zoh_repeat,
                        }
                    )
        fmap = compute_anisotropic_force_maps(slices)
        wsindy = WSINDyFlockingIdentifier(window_len=args.window_len).fit(slices)
        report = {
            "slices_used": len(slices),
            "force_map_samples": fmap["sample_count"],
            "wsindy": wsindy,
        }
        if args.output:
            Path(args.output).parent.mkdir(parents=True, exist_ok=True)
            Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 0

    if args.command == "mine-clips":
        clips = mine_golden_clips(
            regime=args.regime,
            duration_sec=args.duration,
            top_k=args.top_k,
            max_files=args.max_files,
        )
        print(json.dumps(clips, indent=2))
        return 0

    if args.command == "twin":
        res = render_twin_comparison_mp4(
            recording_id=args.recording,
            start_sec=args.start,
            end_sec=args.end,
            output_dir=args.output_dir,
            profile=args.profile,
            speed=args.speed,
            engine=args.engine,
            apply_estimated_jitter=args.apply_jitter,
            overlay_info=not args.no_overlay_info,
        )
        print(json.dumps(res, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
