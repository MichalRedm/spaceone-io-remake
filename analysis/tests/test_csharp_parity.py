"""Automated Golden-Trace Parity Gate: headless C# Game.Engine vs Python RemakeMirror."""

from __future__ import annotations

import pytest

from analysis.bridge.verify_parity import run_golden_parity_suite


def test_golden_trace_parity_matches_csharp_engine_within_1e_3() -> None:
    report = run_golden_parity_suite(tolerance=1e-3)
    assert len(report["scenarios"]) == 10
    for sc in report["scenarios"]:
        assert sc["passed"] is True, (
            f"Parity failed for {sc['name']}: "
            f"max_pos_err={sc['max_pos_err']:.6f}, max_vel_err={sc['max_vel_err']:.6f}, "
            f"ship_count_mismatch={sc.get('ship_count_mismatch')}"
        )
        assert sc["max_pos_err"] < 1e-3
        assert sc["max_vel_err"] < 1e-3
