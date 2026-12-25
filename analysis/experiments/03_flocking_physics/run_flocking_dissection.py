#!/usr/bin/env python3
"""
Unified flocking dissection runner backed by the shared `analysis/` spine:
  - Semi-implicit Euler residual test (close vs far neighbors)
  - Katz/Lukeman anisotropic moving-frame force maps
  - Weak-form WSINDy sparse identification
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import numpy as np

from analysis.core.session_loader import get_playback_files, load_world_update_stream
from analysis.identification.force_maps import compute_anisotropic_force_maps
from analysis.identification.wsindy_flocking import WSINDyFlockingIdentifier
from analysis.lag.clock_reconstructor import reconstruct_server_clock
from analysis.telemetry.regime_slicer import extract_regime_slices


def run_dissection(max_files: int = 4, max_packets: int = 4000, window_len: int = 7) -> dict:
    files = get_playback_files(max_files=max_files)
    slices = []
    close_res: list[float] = []
    far_res: list[float] = []

    for fp in files:
        pkts = load_world_update_stream(fp, max_packets=max_packets)
        session = reconstruct_server_clock(pkts, source_path=Path(fp).name)
        by_r = extract_regime_slices(
            session,
            recording_id=Path(fp).name,
            regimes=["multi_steady_far_cursor", "multi_close_cursor_compaction"],
            max_per_regime=16,
        )
        for items in by_r.values():
            for sl in items:
                slices.append(
                    {
                        "positions": sl.positions,
                        "velocities": sl.velocities,
                        "bft": sl.bft,
                        "delta_ticks": sl.delta_ticks,
                        "is_bft_zoh_repeat": sl.is_bft_zoh_repeat,
                    }
                )
                pos = np.asarray(sl.positions, dtype=np.float64)
                vel = np.asarray(sl.velocities, dtype=np.float64)
                for t in range(1, pos.shape[0]):
                    if sl.delta_ticks[t] != 1:
                        continue
                    diff = pos[t, :, None, :] - pos[t, None, :, :]
                    dmat = np.sqrt(np.sum(diff * diff, axis=-1))
                    np.fill_diagonal(dmat, np.inf)
                    min_d = np.min(dmat, axis=1)
                    res = np.hypot(
                        (pos[t, :, 0] - pos[t - 1, :, 0]) - vel[t, :, 0],
                        (pos[t, :, 1] - pos[t - 1, :, 1]) - vel[t, :, 1],
                    )
                    for i in range(pos.shape[1]):
                        if min_d[i] < 26.0:
                            close_res.append(float(res[i]))
                        elif min_d[i] > 38.0:
                            far_res.append(float(res[i]))

    fmap = compute_anisotropic_force_maps(slices)
    wsindy = WSINDyFlockingIdentifier(window_len=window_len).fit(slices)

    def _pcts(vals: list[float]) -> dict:
        if not vals:
            return {"count": 0}
        arr = np.asarray(vals, dtype=np.float64)
        return {
            "count": int(arr.size),
            "mean": round(float(np.mean(arr)), 4),
            "p50": round(float(np.percentile(arr, 50)), 4),
            "p95": round(float(np.percentile(arr, 95)), 4),
            "p99": round(float(np.percentile(arr, 99)), 4),
        }

    return {
        "files": len(files),
        "slices": len(slices),
        "euler_residual_close_lt26px": _pcts(close_res),
        "euler_residual_far_gt38px": _pcts(far_res),
        "force_map_samples": fmap["sample_count"],
        "wsindy": wsindy,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run unified flocking dissection.")
    parser.add_argument("--max-files", type=int, default=4)
    parser.add_argument("--max-packets", type=int, default=4000)
    parser.add_argument("--window-len", type=int, default=7)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    report = run_dissection(args.max_files, args.max_packets, args.window_len)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
