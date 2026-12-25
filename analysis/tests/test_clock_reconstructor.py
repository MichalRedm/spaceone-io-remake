"""Unit tests for Paxson lower-convex-hull clock & jitter reconstruction."""

from __future__ import annotations

import math

import pytest

from analysis.lag.clock_reconstructor import reconstruct_server_clock


def _make_wu(
    bullet_x: float,
    bullet_life: int,
    ship_x: float,
    ship_vx: float,
    dbfx: float,
    dbfy: float,
    fleet_id: int = 1,
    bullet_vx: float = 20.0,
) -> dict:
    return {
        "fleets": [
            {
                "id": fleet_id,
                "isMyFleet": True,
                "isDashing": False,
                "dashTicks": 0,
                "bcx": int(ship_x),
                "bcy": 0,
                "dbfx": dbfx,
                "dbfy": dbfy,
                "bftx": 0,
                "bfty": 30,
                "cells": [
                    {
                        "id": 100,
                        "x": int(ship_x),
                        "y": 0,
                        "velX": int(ship_vx),
                        "velY": 0,
                        "isBullet": False,
                        "isFood": False,
                        "isInDecay": False,
                        "isSplitting": False,
                    },
                    {
                        "id": 200,
                        "x": int(bullet_x),
                        "y": 0,
                        "velX": int(bullet_vx),
                        "velY": 0,
                        "isBullet": True,
                        "isFood": False,
                        "isInDecay": False,
                        "isSplitting": False,
                        "bulletLife": bullet_life,
                        "maxBulletLife": 40,
                    },
                ],
            }
        ]
    }


def test_reconstruct_clock_recovers_burst_stall_and_dropped_ticks() -> None:
    """
    Synthetic 25 Hz (40 ms/tick) stream with:
    - normal ticks 0..9
    - packet burst at tick 5 (arrives 36 ms late at k=4, so dt=4ms between k=4 and k=5)
    - dropped ticks between k=6 and k=9 (delta_ticks=3)
    - stalled packet at k=10 (arrives +140ms late)
    """
    true_ticks = [0, 1, 2, 3, 4, 5, 6, 9, 10, 11, 12]
    jitter_ms = [0.0, 2.0, 1.0, 3.0, 36.0, 0.0, 1.0, 0.0, 140.0, 5.0, 0.0]

    packets = []
    for k, j in zip(true_ticks, jitter_ms):
        arr_ms = int(1000 + k * 40 + j)
        ang = 0.2 if k in (2, 3) else k * 0.1
        wu = _make_wu(
            bullet_x=k * 20.0,
            bullet_life=k,
            ship_x=k * 10.0,
            ship_vx=10.0,
            dbfx=math.cos(ang),
            dbfy=math.sin(ang),
        )
        packets.append((arr_ms, wu))

    session = reconstruct_server_clock(packets, nominal_tick_ms=40.0)

    assert [p.tick_index for p in session.packets] == true_ticks
    assert [p.delta_ticks for p in session.packets] == [0, 1, 1, 1, 1, 1, 1, 3, 1, 1, 1]
    assert session.packets[7].is_dropped_tick_gap is True
    assert session.packets[5].is_dropped_tick_gap is False
    assert all(p.estimated_lag_ms >= -1e-9 for p in session.packets)
    assert session.packets[4].estimated_lag_ms == pytest.approx(36.0, abs=1.0)
    assert session.packets[8].estimated_lag_ms == pytest.approx(140.0, abs=1.0)
    assert session.tick_ms_estimate == pytest.approx(40.0, abs=0.5)
    assert session.packets[3].fleet_zoh_repeat.get(1) is True
    assert session.packets[4].fleet_zoh_repeat.get(1) is False


def test_reconstruct_clock_handles_bullet_life_countdown_and_empty_input() -> None:
    empty = reconstruct_server_clock([])
    assert empty.packets == []
    assert empty.dropped_tick_fraction == 0.0
    assert empty.lag_p50_ms == 0.0

    # Original recordings can report bulletLife counting DOWN rather than UP.
    packets = [
        (1000, _make_wu(0.0, 40, 0.0, 10.0, 1.0, 0.0)),
        (1040, _make_wu(20.0, 39, 10.0, 10.0, 0.99, 0.14)),
        (1082, _make_wu(60.0, 37, 30.0, 10.0, 0.98, 0.20)),
    ]
    session = reconstruct_server_clock(packets, nominal_tick_ms=40.0)
    assert [p.tick_index for p in session.packets] == [0, 1, 3]
    assert session.packets[2].delta_ticks == 2
    assert session.packets[2].is_dropped_tick_gap is True


def test_reconstruct_clock_resists_long_session_clock_drift() -> None:
    """Over 1200 packets with 0.25 ms/tick drift, sliding lower envelope keeps lag bounded."""
    packets = []
    for k in range(1200):
        arr_ms = int(round(1000.0 + k * 40.25 + (12.0 if k % 50 == 10 else 0.0)))
        packets.append((arr_ms, _make_wu(k * 20.0, k % 30, k * 10.0, 10.0, 1.0, 0.0)))
    session = reconstruct_server_clock(packets, nominal_tick_ms=40.0)
    assert session.lag_p95_ms < 40.0
    assert session.lag_max_ms < 60.0
