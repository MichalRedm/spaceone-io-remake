"""
Extracts clean, de-jittered, regime-isolated fleet slices across 6 canonical regimes:
  1. n1_cruise_turn
  2. boost_split
  3. multi_steady_far_cursor
  4. multi_close_cursor_compaction
  5. multi_hard_uturn
  6. spawn_shootback_births

Always splits train/val/test by recording session file to prevent frame leakage across splits.
"""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from analysis.lag.clock_reconstructor import DejitteredSession

CANONICAL_REGIMES: tuple[str, ...] = (
    "n1_cruise_turn",
    "boost_split",
    "multi_steady_far_cursor",
    "multi_close_cursor_compaction",
    "multi_hard_uturn",
    "spawn_shootback_births",
)


def _wrap_angle(a: float) -> float:
    return (a + math.pi) % (2.0 * math.pi) - math.pi


@dataclass
class RegimeSlice:
    """Self-contained de-jittered trajectory segment tagged with lag & input metadata."""

    regime: str
    recording_id: str
    fleet_id: int
    fleet_size: int
    start_elapsed_ms: int
    end_elapsed_ms: int
    tick_indices: list[int]
    delta_ticks: list[int]
    estimated_lag_ms: list[float]
    is_bft_zoh_repeat: list[bool]
    is_dashing: list[bool]
    bft: list[list[float]]
    dbf: list[list[float]]
    cell_ids: list[list[int]]
    positions: list[list[list[float]]]
    velocities: list[list[list[float]]]
    metadata: dict[str, Any] = field(default_factory=dict)


def _collect_fleet_timelines(session: DejitteredSession) -> dict[int, list[dict[str, Any]]]:
    timelines: dict[int, list[dict[str, Any]]] = defaultdict(list)
    if not session.packets:
        return timelines
    t0 = session.packets[0].arrival_ms
    for pkt in session.packets:
        elapsed = pkt.arrival_ms - t0
        for fl in pkt.world_update.get("fleets", []):
            fid = int(fl["id"])
            ships = [
                c
                for c in fl.get("cells", [])
                if not c.get("isBullet", False)
                and not c.get("isFood", False)
                and not c.get("isInDecay", False)
            ]
            if not ships:
                continue
            ships.sort(key=lambda c: int(c["id"]))
            timelines[fid].append(
                {
                    "elapsed_ms": elapsed,
                    "tick_index": pkt.tick_index,
                    "delta_ticks": pkt.delta_ticks,
                    "lag_ms": pkt.estimated_lag_ms,
                    "zoh": bool(pkt.fleet_zoh_repeat.get(fid, False)),
                    "is_dashing": bool(fl.get("isDashing", False)),
                    "fleet_size": int(fl.get("fleetSizeOnServer", len(ships))),
                    "bft": [float(fl.get("bftx", 0.0)), float(fl.get("bfty", 0.0))],
                    "dbf": [float(fl.get("dbfx", 1.0)), float(fl.get("dbfy", 0.0))],
                    "cell_ids": [int(c["id"]) for c in ships],
                    "positions": [[float(c["x"]), float(c["y"])] for c in ships],
                    "velocities": [[float(c["velX"]), float(c["velY"])] for c in ships],
                }
            )
    return timelines


def _build_slice(
    regime: str,
    recording_id: str,
    fleet_id: int,
    frames: list[dict[str, Any]],
    metadata: dict[str, Any] | None = None,
) -> RegimeSlice:
    return RegimeSlice(
        regime=regime,
        recording_id=recording_id,
        fleet_id=fleet_id,
        fleet_size=len(frames[0]["cell_ids"]),
        start_elapsed_ms=int(frames[0]["elapsed_ms"]),
        end_elapsed_ms=int(frames[-1]["elapsed_ms"]),
        tick_indices=[int(fr["tick_index"]) for fr in frames],
        delta_ticks=[int(fr["delta_ticks"]) for fr in frames],
        estimated_lag_ms=[float(fr["lag_ms"]) for fr in frames],
        is_bft_zoh_repeat=[bool(fr["zoh"]) for fr in frames],
        is_dashing=[bool(fr["is_dashing"]) for fr in frames],
        bft=[fr["bft"] for fr in frames],
        dbf=[fr["dbf"] for fr in frames],
        cell_ids=[fr["cell_ids"] for fr in frames],
        positions=[fr["positions"] for fr in frames],
        velocities=[fr["velocities"] for fr in frames],
        metadata=metadata or {},
    )


def extract_regime_slices(
    session: DejitteredSession,
    recording_id: str,
    regimes: tuple[str, ...] | list[str] = CANONICAL_REGIMES,
    min_length: int = 20,
    max_per_regime: int = 50,
) -> dict[str, list[RegimeSlice]]:
    """Extracts clean slices from a de-jittered session grouped by canonical regime."""
    wanted = set(regimes)
    out: dict[str, list[RegimeSlice]] = {r: [] for r in CANONICAL_REGIMES if r in wanted}
    timelines = _collect_fleet_timelines(session)

    for fid, frames in timelines.items():
        if len(frames) < 5:
            continue

        # 1. Constant-ID non-dashing runs for cruise/compaction/uturn/n1 regimes
        run: list[dict[str, Any]] = []
        for i, fr in enumerate(frames):
            contiguous = (
                i > 0
                and fr["tick_index"] == frames[i - 1]["tick_index"] + 1
                and fr["cell_ids"] == frames[i - 1]["cell_ids"]
                and not fr["is_dashing"]
                and not frames[i - 1]["is_dashing"]
            )
            if fr["is_dashing"]:
                if len(run) >= min_length:
                    _classify_and_append(run, recording_id, fid, out, wanted, max_per_regime)
                run = []
                continue
            if contiguous and run:
                run.append(fr)
            else:
                if len(run) >= min_length:
                    _classify_and_append(run, recording_id, fid, out, wanted, max_per_regime)
                run = [fr]
        if len(run) >= min_length:
            _classify_and_append(run, recording_id, fid, out, wanted, max_per_regime)

        # 2. Boost/split segments
        if "boost_split" in wanted and len(out["boost_split"]) < max_per_regime:
            for k in range(2, len(frames) - 18):
                if not frames[k - 1]["is_dashing"] and frames[k]["is_dashing"]:
                    seg = frames[k - 2 : k + 18]
                    if len(seg) >= 12 and seg[-1]["tick_index"] - seg[0]["tick_index"] <= 28:
                        out["boost_split"].append(
                            _build_slice("boost_split", recording_id, fid, seg, {"dash_idx": 2})
                        )
                        if len(out["boost_split"]) >= max_per_regime:
                            break

        # 3. Clean newborn ship spawn shootback births (k = -3 .. +15 around birth)
        if "spawn_shootback_births" in wanted and len(out["spawn_shootback_births"]) < max_per_regime:
            for k in range(3, len(frames) - 15):
                window = frames[k - 3 : k + 16]
                if any(fr["is_dashing"] for fr in window):
                    continue
                if any(window[m]["tick_index"] != window[m - 1]["tick_index"] + 1 for m in range(1, len(window))):
                    continue
                prev_ids = set(frames[k - 1]["cell_ids"])
                cur_ids = set(frames[k]["cell_ids"])
                if len(prev_ids) < 3 or len(cur_ids) != len(prev_ids) + 1:
                    continue
                new_ids = cur_ids - prev_ids
                if len(new_ids) != 1:
                    continue
                new_id = next(iter(new_ids))
                if not all(new_id in fr["cell_ids"] and len(fr["cell_ids"]) == len(cur_ids) for fr in frames[k : k + 16]):
                    continue
                pv = np.mean(np.asarray(frames[k - 1]["velocities"], dtype=np.float64), axis=0)
                if float(np.linalg.norm(pv)) < 5.0:
                    continue
                prev_centroid = np.mean(np.asarray(frames[k - 1]["positions"], dtype=np.float64), axis=0)
                out["spawn_shootback_births"].append(
                    _build_slice(
                        "spawn_shootback_births",
                        recording_id,
                        fid,
                        window,
                        {
                            "newborn_id": int(new_id),
                            "birth_frame_idx": 3,
                            "prev_centroid": [float(prev_centroid[0]), float(prev_centroid[1])],
                        },
                    )
                )
                if len(out["spawn_shootback_births"]) >= max_per_regime:
                    break

    return out


def _classify_and_append(
    run: list[dict[str, Any]],
    recording_id: str,
    fid: int,
    out: dict[str, list[RegimeSlice]],
    wanted: set[str],
    max_per_regime: int,
) -> None:
    n_ships = len(run[0]["cell_ids"])
    bft_dists = [math.hypot(fr["bft"][0], fr["bft"][1]) for fr in run]
    dbf_angles = [math.atan2(fr["dbf"][1], fr["dbf"][0]) for fr in run]
    bft_angles = [math.atan2(fr["bft"][1], fr["bft"][0]) for fr in run if math.hypot(fr["bft"][0], fr["bft"][1]) > 5.0]
    turn_total = sum(abs(_wrap_angle(dbf_angles[i + 1] - dbf_angles[i])) for i in range(len(dbf_angles) - 1))
    max_bft_jump = (
        max(abs(_wrap_angle(bft_angles[i + 1] - bft_angles[i])) for i in range(len(bft_angles) - 1))
        if len(bft_angles) >= 2
        else 0.0
    )

    if n_ships == 1:
        if "n1_cruise_turn" in wanted and len(out["n1_cruise_turn"]) < max_per_regime:
            out["n1_cruise_turn"].append(_build_slice("n1_cruise_turn", recording_id, fid, run))
        return

    if n_ships >= 3:
        if (
            "multi_close_cursor_compaction" in wanted
            and float(np.median(bft_dists)) < 85.0
            and len(out["multi_close_cursor_compaction"]) < max_per_regime
        ):
            out["multi_close_cursor_compaction"].append(
                _build_slice("multi_close_cursor_compaction", recording_id, fid, run)
            )
        elif (
            "multi_hard_uturn" in wanted
            and (max_bft_jump >= 2.2 or turn_total >= 1.8)
            and len(out["multi_hard_uturn"]) < max_per_regime
        ):
            out["multi_hard_uturn"].append(_build_slice("multi_hard_uturn", recording_id, fid, run))
        elif (
            "multi_steady_far_cursor" in wanted
            and float(np.median(bft_dists)) > 140.0
            and len(out["multi_steady_far_cursor"]) < max_per_regime
        ):
            out["multi_steady_far_cursor"].append(
                _build_slice("multi_steady_far_cursor", recording_id, fid, run)
            )


def split_slices_by_session(
    slices: list[RegimeSlice],
    train_frac: float = 0.6,
    val_frac: float = 0.2,
) -> dict[str, list[RegimeSlice]]:
    """Deterministically splits slices into train/val/test by recording_id hash."""
    out: dict[str, list[RegimeSlice]] = {"train": [], "val": [], "test": []}
    for sl in slices:
        digest = hashlib.sha256(sl.recording_id.encode("utf-8")).digest()
        u = int.from_bytes(digest[:4], "big") / float(2**32)
        if u < train_frac:
            out["train"].append(sl)
        elif u < train_frac + val_frac:
            out["val"].append(sl)
        else:
            out["test"].append(sl)
    return out
