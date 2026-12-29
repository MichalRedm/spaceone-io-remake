"""Digital Twin counterfactual `.s1rec` generation and side-by-side MP4 comparison via `tools/recorder`."""

from .digital_twin import (
    build_digital_twin_s1rec,
    mine_golden_clips,
    render_twin_comparison_mp4,
)

__all__ = [
    "mine_golden_clips",
    "build_digital_twin_s1rec",
    "render_twin_comparison_mp4",
]
