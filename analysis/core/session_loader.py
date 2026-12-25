"""
Session Loader & Batch Iterators for original `.playback` and `.s1rec` streams.
Delegates low-level binary decoding to `tools.recorder.original_format`.
"""

from __future__ import annotations

import glob
import os
from typing import Any, Generator, List, Optional, Tuple

from tools.recorder.original_format import (
    DEFAULT_ORIGINAL_PLAYBACK_DIR,
    OPCODE_WORLD_UPDATE,
    _BinaryReader as BinaryReader,
    iter_original_packets,
    parse_variable_header,
    parse_world_update,
)


def get_playback_files(
    playback_dir: Optional[str] = None,
    min_size_bytes: int = 500000,
    max_files: Optional[int] = None,
) -> List[str]:
    """Returns sorted list of playback files descending by size."""
    if playback_dir is None:
        playback_dir = str(DEFAULT_ORIGINAL_PLAYBACK_DIR)

    files = [
        f
        for f in glob.glob(os.path.join(playback_dir, "*"))
        if os.path.isfile(f) and os.path.getsize(f) >= min_size_bytes
    ]
    files.sort(key=lambda x: os.path.getsize(x), reverse=True)
    if max_files:
        files = files[:max_files]
    return files


def iterate_session_packets(
    filepath: str,
) -> Generator[Tuple[int, int, bytes], None, None]:
    """Yields `(packet_index, timestamp_ms, payload_bytes)` using `tools.recorder.original_format`."""
    for pkt in iter_original_packets(filepath):
        yield pkt.index, pkt.timestamp_ms, pkt.payload


def iterate_world_updates(
    filepath: str,
) -> Generator[Tuple[int, dict[str, Any]], None, None]:
    """Decodes and yields `(packet_index, world_update_dict)` for all `0x10` packets."""
    for pkt in iter_original_packets(filepath):
        try:
            reader = BinaryReader(pkt.payload)
            if parse_variable_header(reader) == OPCODE_WORLD_UPDATE:
                yield pkt.index, parse_world_update(reader)
        except Exception:
            continue


def load_world_update_stream(
    filepath: str,
    max_packets: Optional[int] = None,
) -> List[Tuple[int, dict[str, Any]]]:
    """Loads `(arrival_timestamp_ms, world_update_dict)` pairs for clock reconstruction."""
    out: List[Tuple[int, dict[str, Any]]] = []
    for pkt in iter_original_packets(filepath):
        try:
            reader = BinaryReader(pkt.payload)
            if parse_variable_header(reader) == OPCODE_WORLD_UPDATE:
                out.append((pkt.timestamp_ms, parse_world_update(reader)))
                if max_packets is not None and len(out) >= max_packets:
                    break
        except Exception:
            continue
    return out
