"""
Golden-Trace Parity Gate comparing headless C# `Game.Engine --physics-sim` against Python
`make_remake_mirror_simulator()` across 14 canonical multi-ship scenarios.
"""

from __future__ import annotations

import math
from typing import Any

from analysis.simulator.engine import make_remake_mirror_simulator
from analysis.simulator.state import FleetState, HookConfig, ShipState, TickControl

from .csharp_runner import CSharpPhysicsBridge


def _make_grid_ships(n: int, spacing: float, vx: float, vy: float, angle: float) -> list[dict[str, Any]]:
    cols = max(1, int(math.ceil(math.sqrt(n))))
    rows = max(1, int(math.ceil(n / cols)))
    ships: list[dict[str, Any]] = []
    for i in range(n):
        r = i // cols
        c = i % cols
        x = (c - (cols - 1) / 2.0) * spacing
        y = (r - (rows - 1) / 2.0) * spacing
        ships.append(
            {
                "X": float(x),
                "Y": float(y),
                "MomentumX": float(vx),
                "MomentumY": float(vy),
                "Angle": float(angle),
                "AngleMovement": float(angle),
                "SpawnTicksRemaining": 0,
                "Abandoned": False,
            }
        )
    return ships


def build_golden_scenarios(default_hook: dict[str, Any]) -> list[dict[str, Any]]:
    """Constructs 14 deterministic parity scenarios exercising every major engine branch."""
    base_thrust = default_hook["BaseThrust"]
    btc = float(default_hook["BaseThrustConverter"])
    mmc = float(default_hook["MaxMomentumCoefficient"])

    def cruise(n: int) -> float:
        return float(base_thrust[n]) * btc * mmc

    v1 = cruise(1)
    v6 = cruise(6)
    v8 = cruise(8)
    v5 = cruise(5)
    v12 = cruise(12)

    return [
        {
            "Name": "n1_straight_cruise",
            "HookOverrides": {},
            "TotalTicks": 25,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(1, 0.0, v1, 0.0, 0.0),
            "Inputs": [{"Tick": t, "AimTargetX": 300.0, "AimTargetY": 0.0} for t in range(25)],
        },
        {
            "Name": "n1_uturn_180",
            "HookOverrides": {},
            "TotalTicks": 30,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(1, 0.0, v1, 0.0, 0.0),
            "Inputs": [
                {"Tick": t, "AimTargetX": 300.0 if t < 5 else -300.0, "AimTargetY": 0.0 if t < 5 else 2.0}
                for t in range(30)
            ],
        },
        {
            "Name": "n6_boost_and_split",
            "HookOverrides": {"AbandonNoiseVelocity": 0.0, "AbandonNoiseRotation": 0.0},
            "TotalTicks": 30,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(6, 20.0, v6, 0.0, 0.0),
            "Inputs": [
                {"Tick": t, "AimTargetX": 300.0, "AimTargetY": 20.0 * math.sin(t * 0.2), "Boost": (t == 5)}
                for t in range(30)
            ],
        },
        {
            "Name": "n8_close_cursor_compaction",
            "HookOverrides": {},
            "TotalTicks": 25,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(8, 16.0, v8, 0.0, 0.0),
            "Inputs": [{"Tick": t, "AimTargetX": 22.0, "AimTargetY": 8.0} for t in range(25)],
        },
        {
            "Name": "n8_legacy_pbd_override",
            "HookOverrides": {"FlockVelocityCoupling": 0.0},
            "TotalTicks": 25,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(8, 16.0, v8, 0.0, 0.0),
            "Inputs": [{"Tick": t, "AimTargetX": 22.0, "AimTargetY": 8.0} for t in range(25)],
        },
        {
            "Name": "n5_to_n6_spawn_shootback",
            "HookOverrides": {},
            "TotalTicks": 20,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(5, 22.0, v5, 0.0, 0.0),
            "Inputs": [
                {"Tick": t, "AimTargetX": 300.0, "AimTargetY": 0.0, "AddShips": 1 if t == 3 else 0}
                for t in range(20)
            ],
        },
        {
            "Name": "n12_hard_reversal",
            "HookOverrides": {},
            "TotalTicks": 25,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(12, 18.0, v12, 0.0, 0.0),
            "Inputs": [
                {"Tick": t, "AimTargetX": 300.0 if t < 4 else -300.0, "AimTargetY": 0.0 if t < 4 else 15.0}
                for t in range(25)
            ],
        },
        {
            "Name": "n6_overlapping_boost_split_fractional_coupling",
            "HookOverrides": {
                "AbandonNoiseVelocity": 0.0,
                "AbandonNoiseRotation": 0.0,
                "FlockVelocityCoupling": 0.5,
            },
            "TotalTicks": 30,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(6, 12.0, v6, 0.0, 0.0),
            "Inputs": [
                {"Tick": t, "AimTargetX": 300.0, "AimTargetY": 20.0 * math.sin(t * 0.2), "Boost": (t == 5)}
                for t in range(30)
            ],
        },
        {
            "Name": "n1_to_n2_spawn_collinear_ringdown",
            "HookOverrides": {},
            "TotalTicks": 20,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(1, 0.0, v1, 0.0, 0.0),
            "Inputs": [
                {"Tick": t, "AimTargetX": 300.0, "AimTargetY": 0.0, "AddShips": 1 if t == 2 else 0}
                for t in range(20)
            ],
        },
        {
            "Name": "n8_multi_turn_rate_ramp",
            "HookOverrides": {},
            "TotalTicks": 25,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(8, 18.0, v8, 0.0, 0.0),
            "Inputs": [
                {"Tick": t, "AimTargetX": 300.0 if t < 3 else -130.0, "AimTargetY": 0.0 if t < 3 else 270.0}
                for t in range(25)
            ],
        },
        {
            "Name": "n12_continuous_swarm_uturn_and_align",
            "HookOverrides": {},
            "TotalTicks": 25,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(12, 13.5, v12, 0.0, 0.0),
            "Inputs": [
                {"Tick": t, "AimTargetX": 300.0 if t < 4 else -300.0, "AimTargetY": 0.0 if t < 4 else 15.0}
                for t in range(25)
            ],
        },
        {
            "Name": "n8_legacy_pbd_velocity_coupled_compat",
            "HookOverrides": {
                "FlockContinuousSolver": False,
                "FlockSolidDiameter": 18.0,
                "FlockPushStiffness": 0.50,
                "FlockCohesionDistance": 60.0,
                "FlockCohesionWeight": 0.003,
                "FlockVelocityDamping": 0.30,
                "FlockMaxConvergenceAngle": 0.08,
            },
            "TotalTicks": 25,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(8, 16.0, v8, 0.0, 0.0),
            "Inputs": [{"Tick": t, "AimTargetX": 22.0, "AimTargetY": 8.0} for t in range(25)],
        },
        {
            "Name": "n8_close_cursor_aim_projection_split",
            "HookOverrides": {
                "AbandonNoiseVelocity": 0.0,
                "AbandonNoiseRotation": 0.0,
            },
            "TotalTicks": 30,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(8, 18.0, v8, 0.0, 0.0),
            "Inputs": [
                {"Tick": t, "AimTargetX": 8.0, "AimTargetY": 2.0, "Boost": (t == 4)}
                for t in range(30)
            ],
        },
        {
            "Name": "n6_legacy_boost_and_euclidean_split_compat",
            "HookOverrides": {
                "BoostSplitUseAimProjection": False,
                "BoostPeakExponent": 0.0,
                "BoostPeakBase": 48.07,
                "BoostPeakSlope": 5.99,
                "BoostSustainRatio": 0.77,
                "BoostDecelExponent": 1.0,
                "BoostImmediateSurge": False,
                "BoostTurnRate": 0.0497,
                "BoostTurnRateMulti": 0.0,
                "DragAbandoned": 0.98,
                "AbandonNoiseVelocity": 0.0,
                "AbandonNoiseRotation": 0.0,
            },
            "TotalTicks": 30,
            "FleetAngle": 0.0,
            "FleetTurnSign": 1.0,
            "InitialShips": _make_grid_ships(6, 18.0, v6, 0.0, 0.0),
            "Inputs": [
                {"Tick": t, "AimTargetX": 10.0, "AimTargetY": 4.0, "Boost": (t == 4)}
                for t in range(30)
            ],
        },
    ]


def _run_python_scenario(sc: dict[str, Any], default_hook: dict[str, Any]) -> list[dict[str, Any]]:
    merged = dict(default_hook)
    merged.update(sc.get("HookOverrides", {}))
    hook = HookConfig.from_csharp_hook(merged)
    sim = make_remake_mirror_simulator()

    ships = [
        ShipState(
            ship_id=idx + 1,
            x=float(sp["X"]),
            y=float(sp["Y"]),
            orig_x=float(sp["X"]),
            orig_y=float(sp["Y"]),
            vx=float(sp["MomentumX"]),
            vy=float(sp["MomentumY"]),
            angle=float(sp["Angle"]),
            orig_angle=float(sp["Angle"]),
            angle_movement=float(sp["AngleMovement"]),
            def_time_ms=1000,
            spawn_ticks_remaining=int(sp["SpawnTicksRemaining"]),
            abandoned=bool(sp["Abandoned"]),
        )
        for idx, sp in enumerate(sc["InitialShips"])
    ]
    n = max(1, len(ships))
    state = FleetState(
        time_ms=1000,
        fleet_angle=float(sc["FleetAngle"]),
        fleet_turn_sign=float(sc["FleetTurnSign"]),
        fleet_center_x=sum(s.x for s in ships) / n,
        fleet_center_y=sum(s.y for s in ships) / n,
        fleet_mom_x=sum(s.vx for s in ships) / n,
        fleet_mom_y=sum(s.vy for s in ships) / n,
        ships=[s for s in ships if not s.abandoned],
        abandoned_ships=[s for s in ships if s.abandoned],
        next_id=len(ships) + 1,
    )
    inputs_by_tick = {inp["Tick"]: inp for inp in sc["Inputs"]}

    def snapshot(st: FleetState) -> dict[str, Any]:
        combined = sorted(st.ships + st.abandoned_ships, key=lambda s: s.ship_id)
        return {
            "ships": [
                {"x": s.x, "y": s.y, "vx": s.vx, "vy": s.vy, "abandoned": s.abandoned}
                for s in combined
            ]
        }

    trace = [snapshot(state)]
    for tick in range(1, int(sc["TotalTicks"]) + 1):
        inp = inputs_by_tick.get(tick - 1, {})
        ctrl = TickControl(
            aim_target_x=float(inp.get("AimTargetX", 0.0)),
            aim_target_y=float(inp.get("AimTargetY", 0.0)),
            boost=bool(inp.get("Boost", False)),
            shoot=bool(inp.get("Shoot", False)),
            add_ships=int(inp.get("AddShips", 0)),
        )
        state = sim.step(state, ctrl, hook)
        trace.append(snapshot(state))
    return trace


def run_golden_parity_suite(
    tolerance: float = 1e-3,
    bridge: CSharpPhysicsBridge | None = None,
) -> dict[str, Any]:
    """Executes all 14 golden traces in both C# and Python and compares tick-by-tick state."""
    runner = bridge or CSharpPhysicsBridge()
    default_hook = runner.dump_default_hook()
    scenarios = build_golden_scenarios(default_hook)
    cs_batch = runner.run_batch(scenarios)

    results: list[dict[str, Any]] = []
    all_passed = True

    for sc, cs_res in zip(scenarios, cs_batch["Results"]):
        py_ticks = _run_python_scenario(sc, default_hook)
        cs_ticks = cs_res["Ticks"]
        max_pos_err = 0.0
        max_vel_err = 0.0
        mismatch = False

        if len(py_ticks) != len(cs_ticks):
            mismatch = True
        else:
            for py_t, cs_t in zip(py_ticks, cs_ticks):
                cs_ships = cs_t["Ships"]
                py_ships = py_t["ships"]
                if len(cs_ships) != len(py_ships):
                    mismatch = True
                    break
                # Compare ordered by (abandoned, sorted coordinates? IDs match exact creation order)
                for p_s, c_s in zip(py_ships, cs_ships):
                    pos_err = math.hypot(p_s["x"] - c_s["X"], p_s["y"] - c_s["Y"])
                    vel_err = math.hypot(p_s["vx"] - c_s["MomentumX"], p_s["vy"] - c_s["MomentumY"])
                    if pos_err > max_pos_err:
                        max_pos_err = pos_err
                    if vel_err > max_vel_err:
                        max_vel_err = vel_err

        passed = (not mismatch) and max_pos_err < tolerance and max_vel_err < tolerance
        all_passed = all_passed and passed
        results.append(
            {
                "name": sc["Name"],
                "ticks": len(cs_ticks),
                "max_pos_err": max_pos_err,
                "max_vel_err": max_vel_err,
                "ship_count_mismatch": mismatch,
                "passed": passed,
            }
        )

    return {"all_passed": all_passed, "tolerance": tolerance, "scenarios": results}
