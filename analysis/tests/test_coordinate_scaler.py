"""Unit tests for explicit UnitSpace conversions and fleet-size zoom scaling."""

from __future__ import annotations

import pytest

from analysis.units.coordinate_scaler import CoordinateScaler, UnitSpace


def test_round_trip_conversions_across_all_spaces_and_sizes() -> None:
    scaler = CoordinateScaler()
    for n in (1, 5, 10, 25, 60):
        for src in (UnitSpace.ORIGINAL_PX, UnitSpace.VIEWPORT_NORM, UnitSpace.REMAKE_UNITS):
            for dst in (UnitSpace.ORIGINAL_PX, UnitSpace.VIEWPORT_NORM, UnitSpace.REMAKE_UNITS):
                val = 60.0
                converted = scaler.convert_length(val, src, dst, fleet_size=n)
                back = scaler.convert_length(converted, dst, src, fleet_size=n)
                assert back == pytest.approx(val, abs=1e-9)


def test_60_orig_px_scales_down_to_remake_units() -> None:
    scaler = CoordinateScaler()
    remake_val = scaler.convert_length(60.0, UnitSpace.ORIGINAL_PX, UnitSpace.REMAKE_UNITS, fleet_size=1)
    assert remake_val == pytest.approx(60.0 * (1000.0 / 1920.0), rel=1e-9)
    assert remake_val < 35.0


def test_velocity_scale_from_hook_matches_converter_invariant() -> None:
    scaler = CoordinateScaler.from_hook_dict(
        {
            "BaseThrustConverter": 0.0024,
            "MaxMomentumCoefficient": 6.5,
            "StepTime": 40,
            "ShotThrustConverter": 0.00156,
        }
    )
    assert scaler.orig_to_remake_velocity_scale() == pytest.approx(0.624, rel=1e-9)
    # 13.60 orig px/tick * 0.624 = 8.4864 remake units/tick
    v_remake = scaler.convert_velocity_per_tick(
        13.60, UnitSpace.ORIGINAL_PX, UnitSpace.REMAKE_UNITS
    )
    assert v_remake == pytest.approx(8.4864, rel=1e-6)


def test_mvw_and_orig_camera_zoom_decrease_with_fleet_size() -> None:
    scaler = CoordinateScaler()
    assert scaler.orig_camera_zoom(1) == pytest.approx(1.0)
    assert scaler.orig_camera_zoom(10) < scaler.orig_camera_zoom(1)
    assert 0.45 <= scaler.orig_camera_zoom(60) < 1.0
    assert scaler.remake_camera_zoom(10) == pytest.approx(1.0)
    assert scaler.to_mvw(1920.0, UnitSpace.ORIGINAL_PX, fleet_size=1) == pytest.approx(1000.0)
    assert scaler.to_mvw(1000.0, UnitSpace.REMAKE_UNITS, fleet_size=1) == pytest.approx(1000.0)
