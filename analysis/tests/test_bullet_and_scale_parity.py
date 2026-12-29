"""Parity tests for PR 8 ShotThrust calibration, worldConfig.ts sync, and ship sprite scale."""

from __future__ import annotations

import math
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pytest

from analysis.bridge.csharp_runner import CSharpPhysicsBridge

REPO_ROOT = Path(__file__).resolve().parents[2]
WORLD_CONFIG_TS = REPO_ROOT / "Game.Engine/wwwroot/src/models/worldConfig.ts"
FX_TS = REPO_ROOT / "Game.Engine/wwwroot/src/models/fx.ts"
TEXTURE_MAPS = [
    REPO_ROOT / "Game.Engine/wwwroot/src/models/textureMap_high.scss",
    REPO_ROOT / "Game.Engine/wwwroot/src/models/textureMap_medium.scss",
    REPO_ROOT / "Game.Engine/wwwroot/src/models/textureMap_low.scss",
]


def _round_away_from_zero(val: float) -> float:
    return float(Decimal(str(val)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _parse_scss_blocks(text: str) -> list[tuple[str, str]]:
    """Extracts flat `(selector, body)` blocks while stripping comments."""
    cleaned = re.sub(r"/\*[\s\S]*?\*/", "", text)
    cleaned = re.sub(r"//.*$", "", cleaned, flags=re.MULTILINE)
    blocks: list[tuple[str, str]] = []
    depth = 0
    sel_start = 0
    body_start = 0
    selector = ""
    for i, ch in enumerate(cleaned):
        if ch == "{":
            if depth == 0:
                selector = " ".join(cleaned[sel_start:i].split())
                body_start = i + 1
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                blocks.append((selector, cleaned[body_start:i]))
                sel_start = i + 1
    return blocks


def test_hook_shot_thrust_matches_empirical_law_and_monotonic_range() -> None:
    hook = CSharpPhysicsBridge().dump_default_hook()
    shot_thrust = [float(v) for v in hook["ShotThrust"]]
    bullet_life = [int(v) for v in hook["BulletLifeTable"]]
    stc = float(hook["ShotThrustConverter"])

    assert len(shot_thrust) == 101
    assert shot_thrust[0] == 0.0
    assert stc == pytest.approx(0.0013021, rel=1e-6)

    for n in range(1, 101):
        expected = _round_away_from_zero(45.0 * math.pow(n, -0.32))
        assert shot_thrust[n] == expected, f"N={n}: got {shot_thrust[n]}, expected {expected}"

    for n in range(1, 100):
        assert shot_thrust[n] >= shot_thrust[n + 1], f"Non-monotonic ShotThrust at N={n}"

    ranges = [shot_thrust[n] * (bullet_life[n] / 40.0) for n in range(1, 51)]
    for i in range(len(ranges) - 1):
        assert ranges[i + 1] <= ranges[i] + 1e-6, (
            f"Upward bullet range jump at N={i + 1}->{i + 2}: {ranges[i]:.1f} -> {ranges[i + 1]:.1f}"
        )


def test_world_config_ts_shot_thrust_matches_csharp_hook() -> None:
    hook = CSharpPhysicsBridge().dump_default_hook()
    cs_table = [float(v) for v in hook["ShotThrust"]]
    cs_stc = float(hook["ShotThrustConverter"])

    ts_text = WORLD_CONFIG_TS.read_text(encoding="utf-8")
    arr_match = re.search(r"shotThrust:\s*\[([\s\S]*?)\]", ts_text)
    assert arr_match is not None, "Could not locate shotThrust array in worldConfig.ts"
    ts_table = [float(tok.strip()) for tok in arr_match.group(1).split(",") if tok.strip()]

    stc_match = re.search(r"shotThrustConverter:\s*([0-9.eE+-]+)", ts_text)
    assert stc_match is not None, "Could not locate shotThrustConverter in worldConfig.ts"
    ts_stc = float(stc_match.group(1))

    assert len(ts_table) == len(cs_table) == 101
    for i, (t_val, c_val) in enumerate(zip(ts_table, cs_table)):
        assert t_val == pytest.approx(c_val, abs=1e-6), f"Index {i}: TS={t_val}, CS={c_val}"
    assert ts_stc == pytest.approx(cs_stc, rel=1e-6)
    assert "Math.pow(n1Val / speed, 3.125)" in ts_text


def test_ship_visual_sprite_scale_parity_across_tiers_and_fx() -> None:
    ship_tokens = ("dead_ship_", "ship_grey_upgrade_3", "ship_grey", "ship_purple", "ship_zed", "particle_ship_", "_boost")

    for scss_path in TEXTURE_MAPS:
        text = scss_path.read_text(encoding="utf-8")
        assert re.search(r"size\s*:\s*3\.1\s*;", text) is None, f"Stale size: 3.1 found in {scss_path.name}"

        blocks = _parse_scss_blocks(text)
        checked_count = 0
        saw_tile_128 = False
        for selector, body in blocks:
            if "ship_ab_yellow" in selector and "tile" in body:
                assert re.search(r"size\s*:\s*128\s*;", body) is not None, f"tile size 128 altered in {scss_path.name}"
                saw_tile_128 = True
                continue
            size_match = re.search(r"size\s*:\s*([0-9.]+)\s*;", body)
            if size_match and any(tok in selector for tok in ship_tokens):
                assert float(size_match.group(1)) == pytest.approx(2.81, abs=1e-6), (
                    f"{scss_path.name} selector '{selector}' has size {size_match.group(1)}, expected 2.81"
                )
                checked_count += 1

        assert checked_count >= 6, f"Expected >=6 ship size blocks checked in {scss_path.name}, got {checked_count}"
        if scss_path.name != "textureMap_low.scss":
            assert saw_tile_128, f"Expected ship_ab_yellow tile size 128 block in {scss_path.name}"

    fx_text = FX_TS.read_text(encoding="utf-8")
    assert "const baseShipScale = (shipSize / 121.0) * 2.81;" in fx_text
