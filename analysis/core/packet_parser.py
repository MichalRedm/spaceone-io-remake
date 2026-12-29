"""
Packet Parser compatibility layer delegating to `tools.recorder.original_format`
so Spaceone.io binary decoding has a single canonical source of truth.
"""

from tools.recorder.original_format import (
    _parse_cell as parse_cell,
    _parse_fleet as parse_fleet,
    parse_borders,
    parse_variable_header,
    parse_world_update,
)

__all__ = [
    "parse_variable_header",
    "parse_cell",
    "parse_fleet",
    "parse_borders",
    "parse_world_update",
]
