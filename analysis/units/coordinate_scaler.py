"""
Explicit unit-space conversions between:
  - ORIGINAL_PX: original Spaceone.io server world units (1920x1080 ref viewport at N=1)
  - VIEWPORT_NORM: dimensionless fraction of reference viewport width (VW)
  - REMAKE_UNITS: Game.Engine world units (zoom=1000 ref viewport)

Forbids silent unscaled copying of spatial radii across engines.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Any, Callable, Mapping


class UnitSpace(str, Enum):
    """Canonical spatial coordinate systems used in Spaceone.io physics analysis."""

    ORIGINAL_PX = "original_px"
    VIEWPORT_NORM = "viewport_norm"
    REMAKE_UNITS = "remake_units"


def default_orig_camera_zoom(fleet_size: int) -> float:
    """
    Alive-player camera zoom factor for original Spaceone.io WASM client.
    Returns constant `1.0` across all fleet sizes: `reference/space1-original/client/wasm-src/GameRendering.cpp`
    lines 394-395 hardcode `f = 1;` immediately after the legacy Agar.io power-law expression, and
    `GameRendering.h:71` scales purely by screen resolution (`max(height / 1080.0, width / 1920.0)`).
    Custom zoom curves (e.g. spectator mode) may still be injected via `CoordinateScaler.orig_zoom_fn`.
    """
    _ = fleet_size
    return 1.0


@dataclass(frozen=True)
class CoordinateScaler:
    """Immutable unit converter anchored on reference viewports and Hook converters."""

    orig_ref_viewport_w: float = 1920.0
    remake_ref_viewport_w: float = 1000.0
    tick_ms: float = 40.0
    base_thrust_converter: float = 0.0020032
    max_momentum_coeff: float = 6.5
    shot_thrust_converter: float = 0.0013021
    orig_zoom_fn: Callable[[int], float] = default_orig_camera_zoom
    remake_zoom_fn: Callable[[int], float] = lambda _n: 1.0

    @classmethod
    def from_hook_dict(
        cls,
        hook: Mapping[str, Any],
        orig_ref_viewport_w: float = 1920.0,
        remake_ref_viewport_w: float = 1000.0,
    ) -> CoordinateScaler:
        """Constructs a scaler directly from a dumped `Hook.Default` JSON dictionary."""
        return cls(
            orig_ref_viewport_w=float(orig_ref_viewport_w),
            remake_ref_viewport_w=float(remake_ref_viewport_w),
            tick_ms=float(hook.get("StepTime", 40) or 40),
            base_thrust_converter=float(hook.get("BaseThrustConverter", 0.0020032)),
            max_momentum_coeff=float(hook.get("MaxMomentumCoefficient", 6.5)),
            shot_thrust_converter=float(hook.get("ShotThrustConverter", 0.0013021)),
        )

    def orig_camera_zoom(self, fleet_size: int = 1) -> float:
        """Returns original WASM viewport scale factor for fleet size `N`."""
        return float(self.orig_zoom_fn(max(1, int(fleet_size))))

    def remake_camera_zoom(self, fleet_size: int = 1) -> float:
        """Returns remake camera zoom factor for fleet size `N` (currently constant 1.0)."""
        return float(self.remake_zoom_fn(max(1, int(fleet_size))))

    def visible_viewport_width(self, space: UnitSpace, fleet_size: int = 1) -> float:
        """Returns visible viewport width measured in `space` units for fleet size `N`."""
        if space == UnitSpace.VIEWPORT_NORM:
            return 1.0
        if space == UnitSpace.ORIGINAL_PX:
            return self.orig_ref_viewport_w / self.orig_camera_zoom(fleet_size)
        if space == UnitSpace.REMAKE_UNITS:
            return self.remake_ref_viewport_w / self.remake_camera_zoom(fleet_size)
        raise ValueError(f"Unsupported unit space: {space!r}")

    def orig_to_remake_spatial_scale(self, fleet_size: int = 1) -> float:
        """Multiplier converting `ORIGINAL_PX` lengths into `REMAKE_UNITS` at equal screen proportion."""
        return self.visible_viewport_width(UnitSpace.REMAKE_UNITS, fleet_size) / self.visible_viewport_width(
            UnitSpace.ORIGINAL_PX, fleet_size
        )

    def orig_to_remake_velocity_scale(self) -> float:
        """
        Multiplier converting original `px/tick` ship velocities into remake `units/tick`.
        Equals `BaseThrustConverter * MaxMomentumCoefficient * StepTime` (`0.520832` ≈ `1000/1920` at defaults).
        """
        return self.base_thrust_converter * self.max_momentum_coeff * self.tick_ms

    def orig_to_remake_bullet_velocity_scale(self) -> float:
        """Multiplier converting original `px/tick` bullet speeds into remake `units/tick`."""
        return self.shot_thrust_converter * 10.0 * self.tick_ms

    def convert_length(
        self,
        value: float,
        src: UnitSpace,
        dst: UnitSpace,
        fleet_size: int = 1,
    ) -> float:
        """Converts a length between `src` and `dst` via dimensionless viewport width."""
        if src == dst:
            return float(value)
        src_vw = self.visible_viewport_width(src, fleet_size)
        dst_vw = self.visible_viewport_width(dst, fleet_size)
        return float(value) * (dst_vw / src_vw)

    def convert_velocity_per_tick(
        self,
        value: float,
        src: UnitSpace,
        dst: UnitSpace,
        fleet_size: int = 1,
    ) -> float:
        """
        Converts velocity per tick transitively via visible viewport width so
        `ORIGINAL_PX -> VIEWPORT_NORM -> REMAKE_UNITS` matches `ORIGINAL_PX -> REMAKE_UNITS`.
        """
        return self.convert_length(value, src, dst, fleet_size=fleet_size)

    def convert_engine_speed_per_tick(
        self,
        value: float,
        src: UnitSpace,
        dst: UnitSpace,
    ) -> float:
        """
        Converts ship velocity per tick using the authoritative `Hook` converter ratio
        (`BaseThrustConverter * MaxMomentumCoefficient * StepTime`, `0.520832` ≈ `1000/1920` at defaults).
        Kept separate from viewport-normalized `convert_velocity_per_tick` to prevent silent
        spatial-vs-velocity scale mixing.
        """
        if src == dst:
            return float(value)
        v_scale = self.orig_to_remake_velocity_scale()
        if src == UnitSpace.ORIGINAL_PX and dst == UnitSpace.REMAKE_UNITS:
            return float(value) * v_scale
        if src == UnitSpace.REMAKE_UNITS and dst == UnitSpace.ORIGINAL_PX:
            return float(value) / v_scale
        raise ValueError(
            f"Engine converter speed scaling is only defined between ORIGINAL_PX and REMAKE_UNITS, got {src} -> {dst}."
        )

    def to_mvw(self, value: float, space: UnitSpace, fleet_size: int = 1) -> float:
        """Converts a spatial measurement into milliviewport-widths (1/1000 of visible viewport width)."""
        return 1000.0 * self.convert_length(value, space, UnitSpace.VIEWPORT_NORM, fleet_size=fleet_size)
