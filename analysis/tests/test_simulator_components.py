"""Unit tests for composable physics simulator components and velocity-coupled flocking."""

from __future__ import annotations

import numpy as np
import pytest

from analysis.simulator.components import (
    ContinuousSpringDamperFlocking,
    RemakePositionPBDFlocking,
    VelocityCoupledXPBDFlocking,
)
from analysis.simulator.engine import make_remake_mirror_simulator
from analysis.simulator.state import FleetState, HookConfig, ShipState, TickControl


def _overlapping_pair_state(step_ms: float = 40.0) -> FleetState:
    v = 8.4 / step_ms
    return FleetState(
        time_ms=1000,
        fleet_angle=0.0,
        fleet_turn_sign=1.0,
        ships=[
            ShipState(
                ship_id=1,
                x=0.0,
                y=0.0,
                orig_x=0.0,
                orig_y=0.0,
                vx=v,
                vy=0.0,
                angle=0.0,
                angle_movement=0.0,
                def_time_ms=1000,
            ),
            ShipState(
                ship_id=2,
                x=6.0,
                y=2.0,
                orig_x=6.0,
                orig_y=2.0,
                vx=v,
                vy=0.0,
                angle=0.0,
                angle_movement=0.0,
                def_time_ms=1000,
            ),
        ],
    )


def test_velocity_coupled_xpbd_preserves_semi_implicit_euler_invariant() -> None:
    hook = HookConfig(flock_solid_diameter=20.0, flock_push_stiffness=0.5)
    sim = make_remake_mirror_simulator(flocking=VelocityCoupledXPBDFlocking(beta=1.0))
    state = _overlapping_pair_state(hook.step_time)
    prev_pos = {s.ship_id: (s.x, s.y) for s in state.ships}

    ctrl = TickControl(aim_target_x=300.0, aim_target_y=0.0)
    nxt = sim.step(state, ctrl, hook)

    # Every active ship must satisfy pos(k) - pos(k-1) == vel(k) * dt
    for s in nxt.ships:
        px, py = prev_pos[s.ship_id]
        dx = s.x - px
        dy = s.y - py
        assert dx == pytest.approx(s.vx * hook.step_time, abs=1e-4)
        assert dy == pytest.approx(s.vy * hook.step_time, abs=1e-4)


def test_remake_position_pbd_exhibits_position_velocity_decoupling_on_overlap() -> None:
    hook = HookConfig(flock_solid_diameter=20.0, flock_push_stiffness=0.5, flock_velocity_coupling=0.0)
    sim = make_remake_mirror_simulator(flocking=RemakePositionPBDFlocking())
    state = _overlapping_pair_state(hook.step_time)
    prev_pos = {s.ship_id: (s.x, s.y) for s in state.ships}

    nxt = sim.step(state, TickControl(aim_target_x=300.0, aim_target_y=0.0), hook)
    residuals = [
        np.hypot((s.x - prev_pos[s.ship_id][0]) - s.vx * hook.step_time, (s.y - prev_pos[s.ship_id][1]) - s.vy * hook.step_time)
        for s in nxt.ships
    ]
    assert max(residuals) > 0.5


def test_live_remake_flocking_preserves_forward_dead_reckoning_zero_snap() -> None:
    """With default FlockVelocityCoupling=1.0, ships never teleport on Project/Flocking ticks."""
    hook = HookConfig(flock_solid_diameter=20.0, flock_push_stiffness=0.5)
    sim = make_remake_mirror_simulator()
    s0 = _overlapping_pair_state(hook.step_time)
    ctrl = TickControl(aim_target_x=300.0, aim_target_y=0.0)

    s1 = sim.step(s0, ctrl, hook)
    for a, b in zip(s0.ships, s1.ships):
        assert b.x == pytest.approx(a.x + a.vx * hook.step_time, abs=1e-5)
        assert b.y == pytest.approx(a.y + a.vy * hook.step_time, abs=1e-5)
    assert s1.ships[1].vx > s1.ships[0].vx

    s2 = sim.step(s1, ctrl, hook)
    for a, b in zip(s1.ships, s2.ships):
        assert b.x == pytest.approx(a.x + a.vx * hook.step_time, abs=1e-5)
        assert b.y == pytest.approx(a.y + a.vy * hook.step_time, abs=1e-5)
    assert (s2.ships[1].x - s2.ships[0].x) > (s1.ships[1].x - s1.ships[0].x)


def test_live_remake_flocking_decays_to_zero_when_fleet_drops_to_one_ship() -> None:
    hook = HookConfig(flock_solid_diameter=20.0, flock_push_stiffness=0.5, flock_velocity_damping=0.3)
    sim = make_remake_mirror_simulator()
    s0 = _overlapping_pair_state(hook.step_time)
    ctrl = TickControl(aim_target_x=300.0, aim_target_y=0.0)
    s1 = sim.step(s0, ctrl, hook)
    assert abs(s1.ships[0].flock_vx) > 1e-4

    # Drop to single ship: PendingFlockImpulse must clear and FlockVelocity decay to 0.
    s1.ships = [s1.ships[0]]
    cur = s1
    for _ in range(15):
        cur = sim.step(cur, ctrl, hook)
    assert cur.ships[0].flock_vx == 0.0
    assert cur.ships[0].flock_vy == 0.0
    assert cur.ships[0].pending_flock_vx == 0.0
    assert cur.ships[0].pending_flock_vy == 0.0


def test_continuous_spring_damper_flocking_separates_and_creates_speed_variance() -> None:
    hook = HookConfig(flock_solid_diameter=22.0, flock_push_stiffness=0.5)
    sim = make_remake_mirror_simulator(
        flocking=ContinuousSpringDamperFlocking(k_repulse=0.0025, c_damp=0.15)
    )
    state = _overlapping_pair_state(hook.step_time)
    d0 = np.hypot(state.ships[1].x - state.ships[0].x, state.ships[1].y - state.ships[0].y)

    ctrl = TickControl(aim_target_x=300.0, aim_target_y=0.0)
    nxt = sim.step(state, ctrl, hook)
    d1 = np.hypot(nxt.ships[1].x - nxt.ships[0].x, nxt.ships[1].y - nxt.ships[0].y)
    assert d1 > d0
    speeds = [np.hypot(s.vx, s.vy) for s in nxt.ships]
    assert abs(speeds[1] - speeds[0]) > 1e-4


@pytest.mark.parametrize(
    "flocking_factory",
    [
        lambda: VelocityCoupledXPBDFlocking(beta=1.0),
        lambda: ContinuousSpringDamperFlocking(k_repulse=0.0025, c_damp=0.15),
    ],
)
def test_head_on_longitudinal_overlap_preserves_flocking_impulses_and_euler(flocking_factory) -> None:
    """Zero Y offset guarantees separation/speed diff comes purely from velocity-coupled flocking, not speed_dip."""
    hook = HookConfig(flock_solid_diameter=22.0, flock_push_stiffness=0.5)
    v = 8.4 / hook.step_time
    state = FleetState(
        time_ms=1000,
        fleet_angle=0.0,
        fleet_turn_sign=1.0,
        ships=[
            ShipState(
                ship_id=1,
                x=0.0,
                y=0.0,
                orig_x=0.0,
                orig_y=0.0,
                vx=v,
                vy=0.0,
                angle=0.0,
                angle_movement=0.0,
                def_time_ms=1000,
            ),
            ShipState(
                ship_id=2,
                x=6.0,
                y=0.0,
                orig_x=6.0,
                orig_y=0.0,
                vx=v,
                vy=0.0,
                angle=0.0,
                angle_movement=0.0,
                def_time_ms=1000,
            ),
        ],
    )
    prev_pos = {s.ship_id: (s.x, s.y) for s in state.ships}
    sim = make_remake_mirror_simulator(flocking=flocking_factory())
    nxt = sim.step(state, TickControl(aim_target_x=300.0, aim_target_y=0.0), hook)

    s0, s1 = sorted(nxt.ships, key=lambda s: s.ship_id)
    assert (s1.x - s0.x) > 6.0
    assert s1.vx > s0.vx
    for s in (s0, s1):
        px, py = prev_pos[s.ship_id]
        assert (s.x - px) == pytest.approx(s.vx * hook.step_time, abs=1e-4)
        assert (s.y - py) == pytest.approx(s.vy * hook.step_time, abs=1e-4)


def test_nan_flock_max_impulse_ratio_clamps_to_zero_without_bypass() -> None:
    hook = HookConfig(flock_solid_diameter=20.0, flock_push_stiffness=0.5, flock_max_impulse_ratio=float("nan"))
    sim = make_remake_mirror_simulator()
    s0 = _overlapping_pair_state(hook.step_time)
    nxt = sim.step(s0, TickControl(aim_target_x=300.0, aim_target_y=0.0), hook)
    for s in nxt.ships:
        assert np.isfinite(s.vx) and np.isfinite(s.vy)
        assert s.flock_vx == 0.0
        assert s.flock_vy == 0.0


def test_spawn_exponential_ringdown_and_n1_to_n2_collinear_settling() -> None:
    hook = HookConfig()
    sim = make_remake_mirror_simulator()
    ctrl = TickControl(aim_target_x=400.0, aim_target_y=0.0)

    # 1. N=5->6 exponential EMA ringdown & zero backmost ejection
    v5 = hook.base_thrust[5] * hook.base_thrust_converter * hook.max_momentum_coefficient
    init_5 = [
        ShipState(i + 1, x, y, x, y, v5, 0.0, 0.0, 0.0, def_time_ms=1000)
        for i, (x, y) in enumerate([(-19.0, -19.0), (-19.0, 19.0), (0.0, -19.0), (0.0, 19.0), (19.0, 0.0)])
    ]
    st = FleetState(time_ms=1000, fleet_angle=0.0, fleet_turn_sign=1.0, ships=init_5, next_id=6)
    for _ in range(15):
        st = sim.step(st, ctrl, hook)
    known = {s.ship_id for s in st.ships}
    st = sim.step(st, TickControl(aim_target_x=400.0, aim_target_y=0.0, add_ships=1), hook)
    nb_id = next(s.ship_id for s in st.ships if s.ship_id not in known)

    v_ratios = []
    for k in range(8):
        nb = next(s for s in st.ships if s.ship_id == nb_id)
        settled = [s for s in st.ships if s.ship_id != nb_id]
        sv_x = sum(s.vx for s in settled) / len(settled)
        v_ratios.append(nb.vx / sv_x)
        if k in (5, 7):
            sc_x = sum(s.x for s in settled) / len(settled)
            assert (nb.x - sc_x) >= min(s.x - sc_x for s in settled)
        st = sim.step(st, ctrl, hook)

    assert v_ratios[0] == pytest.approx(0.05, abs=0.02)
    assert v_ratios[1] == pytest.approx(1.0 - 0.95 * 0.56, abs=0.05)
    assert v_ratios[2] == pytest.approx(1.0 - 0.95 * (0.56**2), abs=0.06)
    assert v_ratios[7] == pytest.approx(1.0, abs=0.06)

    # 2. N=1->2 collinear birth opens diagonally without the -19 mVW backward cliff
    v1 = hook.base_thrust[1] * hook.base_thrust_converter * hook.max_momentum_coefficient
    st2 = FleetState(
        time_ms=1000,
        fleet_angle=0.0,
        fleet_turn_sign=1.0,
        ships=[ShipState(1, 0.0, 0.0, 0.0, 0.0, v1, 0.0, 0.0, 0.0, def_time_ms=1000)],
        next_id=2,
    )
    st2 = sim.step(st2, ctrl, hook)
    st2 = sim.step(st2, TickControl(aim_target_x=400.0, aim_target_y=0.0, add_ships=1), hook)
    for _ in range(12):
        st2 = sim.step(st2, ctrl, hook)
    s_a, s_b = sorted(st2.ships, key=lambda s: s.ship_id)
    assert abs(s_b.y - s_a.y) > 8.0
    assert (s_b.x - s_a.x) > -15.0

    # 3. Legacy fallback (ramp_decay=0.0) preserves 2-phase 1.15x catch-up surge
    legacy_hook = HookConfig(
        ship_spawn_ramp_decay=0.0,
        ship_spawn_ramp_ticks=3,
        ship_spawn_catchup_multiplier=1.15,
        ship_add_momentum_multiplier=0.20,
    )
    st_leg = FleetState(time_ms=1000, fleet_angle=0.0, fleet_turn_sign=1.0, ships=[s.copy() for s in init_5], next_id=6)
    for _ in range(5):
        st_leg = sim.step(st_leg, ctrl, legacy_hook)
    known_l = {s.ship_id for s in st_leg.ships}
    st_leg = sim.step(st_leg, TickControl(aim_target_x=400.0, aim_target_y=0.0, add_ships=1), legacy_hook)
    nb_l_id = next(s.ship_id for s in st_leg.ships if s.ship_id not in known_l)
    leg_vr = []
    for _ in range(4):
        nb_l = next(s for s in st_leg.ships if s.ship_id == nb_l_id)
        settled_l = [s for s in st_leg.ships if s.ship_id != nb_l_id]
        leg_vr.append(nb_l.vx / (sum(s.vx for s in settled_l) / len(settled_l)))
        st_leg = sim.step(st_leg, ctrl, legacy_hook)
    assert leg_vr[2] == pytest.approx(1.15, abs=0.04)


def test_calculate_turn_rate_ramps_from_n1_to_multi_and_handles_legacy_override() -> None:
    hook = HookConfig()
    assert hook.calculate_turn_rate(1) == pytest.approx(0.150, abs=1e-6)
    assert hook.calculate_turn_rate(0) == pytest.approx(0.150, abs=1e-6)
    assert hook.calculate_turn_rate(2) == pytest.approx(0.216, abs=1e-3)
    assert hook.calculate_turn_rate(6) == pytest.approx(0.2769, abs=1e-3)
    assert hook.calculate_turn_rate(20) == pytest.approx(0.3029, abs=1e-3)
    assert hook.calculate_turn_rate(100) < hook.turn_rate_multi

    # Legacy override disables multi-ship ramp cleanly
    legacy = HookConfig(turn_rate=0.1393, turn_rate_multi=0.0)
    for n in (1, 2, 6, 20):
        assert legacy.calculate_turn_rate(n) == pytest.approx(0.1393, abs=1e-6)

    # Non-finite or zero ramp half-N falls back safely
    step_hook = HookConfig(turn_rate=0.150, turn_rate_multi=0.315, turn_rate_ramp_half_n=0.0)
    assert step_hook.calculate_turn_rate(1) == pytest.approx(0.150, abs=1e-6)
    assert step_hook.calculate_turn_rate(2) == pytest.approx(0.315, abs=1e-6)

    nan_hook = HookConfig(turn_rate=float("nan"), turn_rate_multi=float("nan"))
    assert nan_hook.calculate_turn_rate(5) == pytest.approx(0.150, abs=1e-6)

    inf_half_hook = HookConfig(turn_rate=0.150, turn_rate_multi=0.315, turn_rate_ramp_half_n=float("inf"))
    assert inf_half_hook.calculate_turn_rate(10) == pytest.approx(0.150, abs=1e-6)


def test_continuous_swarm_conserves_settled_centroid_momentum_newtons_third_law() -> None:
    hook = HookConfig(
        flock_continuous_solver=True,
        flock_solid_diameter=15.2,
        flock_push_stiffness=0.35,
        flock_contact_damping=0.15,
        flock_alignment_weight=0.20,
        flock_alignment_radius=23.4,
        flock_cohesion_weight=0.030,
        flock_cohesion_distance=18.0,
    )
    v = 10.0 * hook.base_thrust_converter * hook.max_momentum_coefficient
    # Deliberately asymmetric positions & velocities with cursor far away (outside compaction radius)
    ships = [
        ShipState(1, -18.0, -5.0, -18.0, -5.0, v * 1.05, 0.01, 0.0, angle_movement=0.0, def_time_ms=1000),
        ShipState(2, -6.0, 4.0, -6.0, 4.0, v * 0.92, -0.02, 0.0, angle_movement=0.0, def_time_ms=1000),
        ShipState(3, 5.0, -2.0, 5.0, -2.0, v * 1.01, 0.015, 0.0, angle_movement=0.0, def_time_ms=1000),
        ShipState(4, 24.0, 12.0, 24.0, 12.0, v * 0.96, -0.005, 0.0, angle_movement=0.0, def_time_ms=1000),
    ]
    st = FleetState(
        time_ms=1000,
        fleet_center_x=sum(s.x for s in ships) / 4.0,
        fleet_center_y=sum(s.y for s in ships) / 4.0,
        fleet_mom_x=sum(s.vx for s in ships) / 4.0,
        fleet_mom_y=sum(s.vy for s in ships) / 4.0,
        ships=ships,
    )
    RemakePositionPBDFlocking().apply(st, TickControl(aim_target_x=400.0, aim_target_y=0.0), hook)
    sum_px = sum(s.pending_flock_vx for s in st.ships)
    sum_py = sum(s.pending_flock_vy for s in st.ships)
    assert abs(sum_px) < 1e-12
    assert abs(sum_py) < 1e-12
    assert max(abs(s.pending_flock_vx) + abs(s.pending_flock_vy) for s in st.ships) > 1e-5


def test_continuous_swarm_dashpot_opposes_closing_velocity_and_aligns_neighbors() -> None:
    base_hook = HookConfig(
        flock_continuous_solver=True,
        flock_solid_diameter=15.2,
        flock_push_stiffness=0.35,
        flock_contact_damping=0.20,
        flock_alignment_weight=0.0,
        flock_cohesion_weight=0.0,
        flock_cursor_pull_strength=0.0,
    )
    # Equal overlap (distance 10.0 < 15.2); approaching pair vs receding pair
    s_app = FleetState(
        time_ms=1000,
        fleet_center_x=5.0,
        fleet_center_y=0.0,
        ships=[
            ShipState(1, 0.0, 0.0, 0.0, 0.0, 0.05, 0.0, def_time_ms=1000),
            ShipState(2, 10.0, 0.0, 10.0, 0.0, -0.05, 0.0, def_time_ms=1000),
        ],
    )
    s_rec = FleetState(
        time_ms=1000,
        fleet_center_x=5.0,
        fleet_center_y=0.0,
        ships=[
            ShipState(1, 0.0, 0.0, 0.0, 0.0, -0.05, 0.0, def_time_ms=1000),
            ShipState(2, 10.0, 0.0, 10.0, 0.0, 0.05, 0.0, def_time_ms=1000),
        ],
    )
    ctrl = TickControl(aim_target_x=400.0, aim_target_y=0.0)
    RemakePositionPBDFlocking().apply(s_app, ctrl, base_hook)
    RemakePositionPBDFlocking().apply(s_rec, ctrl, base_hook)
    assert s_app.ships[1].pending_flock_vx > s_rec.ships[1].pending_flock_vx
    assert s_app.ships[0].pending_flock_vx < s_rec.ships[0].pending_flock_vx

    # Non-overlapping pair within alignment radius pulls velocities toward each other
    al_hook = HookConfig(**{**base_hook.__dict__, "flock_contact_damping": 0.0, "flock_alignment_weight": 0.25, "flock_alignment_radius": 25.0})
    s_al = FleetState(
        time_ms=1000,
        fleet_center_x=10.0,
        fleet_center_y=0.0,
        ships=[
            ShipState(1, 0.0, 0.0, 0.0, 0.0, 0.20, 0.05, def_time_ms=1000),
            ShipState(2, 20.0, 0.0, 20.0, 0.0, 0.10, -0.05, def_time_ms=1000),
        ],
    )
    RemakePositionPBDFlocking().apply(s_al, ctrl, al_hook)
    assert s_al.ships[0].pending_flock_vx < 0.0
    assert s_al.ships[1].pending_flock_vx > 0.0
    assert s_al.ships[0].pending_flock_vy < 0.0
    assert s_al.ships[1].pending_flock_vy > 0.0


def test_continuous_swarm_sanitizes_nonfinite_new_hook_fields() -> None:
    bad_hook = HookConfig(
        flock_continuous_solver=True,
        flock_solid_diameter=15.2,
        flock_push_stiffness=float("nan"),
        flock_contact_damping=float("nan"),
        flock_alignment_weight=float("inf"),
        flock_alignment_radius=float("nan"),
        flock_cohesion_weight=float("nan"),
        flock_cohesion_distance=float("nan"),
    )
    sim = make_remake_mirror_simulator()
    s0 = _overlapping_pair_state(bad_hook.step_time)
    nxt = sim.step(s0, TickControl(aim_target_x=300.0, aim_target_y=0.0), bad_hook)
    for s in nxt.ships:
        assert np.isfinite(s.x) and np.isfinite(s.y)
        assert np.isfinite(s.vx) and np.isfinite(s.vy)
    # Non-finite solid_diameter clears impulses safely
    bad_d = HookConfig(flock_continuous_solver=True, flock_solid_diameter=float("nan"))
    RemakePositionPBDFlocking().apply(s0, TickControl(aim_target_x=300.0, aim_target_y=0.0), bad_d)
    for s in s0.ships:
        assert s.pending_flock_vx == 0.0 and s.pending_flock_vy == 0.0


def test_nonfinite_flock_velocity_coupling_and_spawn_mult_clamped_safely() -> None:
    bad_hook = HookConfig(
        flock_solid_diameter=20.0,
        flock_push_stiffness=0.5,
        flock_velocity_coupling=float("nan"),
        ship_add_momentum_multiplier=2.5,
        speed_dip=float("nan"),
    )
    sim = make_remake_mirror_simulator()
    s0 = _overlapping_pair_state(bad_hook.step_time)
    nxt = sim.step(s0, TickControl(aim_target_x=300.0, aim_target_y=0.0, add_ships=1), bad_hook)
    assert len(nxt.ships) == 3
    for s in nxt.ships:
        assert np.isfinite(s.x) and np.isfinite(s.y)
        assert np.isfinite(s.vx) and np.isfinite(s.vy)
        assert s.flock_vx == 0.0 and s.flock_vy == 0.0
    new_ship = max(nxt.ships, key=lambda s: s.ship_id)
    v_settled = 8.4 / bad_hook.step_time
    assert np.hypot(new_ship.vx, new_ship.vy) <= v_settled * 1.15
