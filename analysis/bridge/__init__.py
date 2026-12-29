"""Headless C# Game.Engine bridge and automated Golden-Trace parity gate."""

from __future__ import annotations

from .csharp_runner import CSharpPhysicsBridge
from .verify_parity import build_golden_scenarios, run_golden_parity_suite

__all__ = ["CSharpPhysicsBridge", "build_golden_scenarios", "run_golden_parity_suite"]
