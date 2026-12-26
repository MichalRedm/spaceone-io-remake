"""
Pluggable physics components for composable fleet simulation:
  - SteeringComponent (RemakeSteering)
  - PropulsionComponent (RemakePropulsion)
  - BoostSplitComponent (RemakeBoostSplit)
  - FlockingComponent (RemakePositionPBDFlocking, VelocityCoupledXPBDFlocking, ContinuousSpringDamperFlocking)
  - LifecycleComponent (RemakeAddShipLifecycle)
"""

from __future__ import annotations

import math
import random
from typing import Protocol

from .state import FleetState, HookConfig, ShipState, TickControl


def _wrap_angle(diff: float) -> float:
    wrapped = (diff + math.pi) % (math.pi * 2.0)
    if wrapped < 0.0:
        wrapped += math.pi * 2.0
    return wrapped - math.pi


def _clamp(value: float, lo: float, hi: float) -> float:
    if value < lo:
        return lo
    if value > hi:
        return hi
    return value


class SteeringComponent(Protocol):
    def apply(self, state: FleetState, ctrl: TickControl, hook: HookConfig, is_boosting: bool) -> None: ...


class PropulsionComponent(Protocol):
    def apply(self, state: FleetState, hook: HookConfig, is_boosting: bool) -> None: ...


class BoostSplitComponent(Protocol):
    def handle_trigger(self, state: FleetState, ctrl: TickControl, hook: HookConfig) -> tuple[bool, bool]: ...
    def step_abandoned(self, state: FleetState, hook: HookConfig) -> None: ...


class FlockingComponent(Protocol):
    def apply(self, state: FleetState, ctrl: TickControl, hook: HookConfig) -> None: ...


class LifecycleComponent(Protocol):
    def spawn_new(self, state: FleetState, count: int, hook: HookConfig) -> None: ...


class RemakeBoostSplit:
    """Exact mirror of boost/split activation, aim-projection split selection, and abandoned ship damping in `Fleet.cs` & `Ship.cs`."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng if rng is not None else random.Random()

    def handle_trigger(self, state: FleetState, ctrl: TickControl, hook: HookConfig) -> tuple[bool, bool]:
        is_boosting = state.time_ms < state.boost_until
        is_boost_initial = False
        if state.time_ms > state.boost_cooldown_time and ctrl.boost and len(state.ships) > 1:
            count = len(state.ships)
            state.boost_cooldown_time = state.time_ms + int(
                hook.boost_cooldown_time_m * count + hook.boost_cooldown_time_b
            )
            state.boost_cooldown_start = state.time_ms
            state.boost_until = state.time_ms + hook.boost_duration
            state.boost_until2 = state.time_ms + hook.boost_duration2
            state.boost_start_time = state.time_ms

            bm_x = sum(s.vx for s in state.ships)
            bm_y = sum(s.vy for s in state.ships)
            bm_sq = bm_x * bm_x + bm_y * bm_y
            if bm_sq > 1e-8:
                inv_bm = 1.0 / math.sqrt(bm_sq)
                bv_x, bv_y = bm_x * inv_bm, bm_y * inv_bm
            else:
                bv_x, bv_y = 0.0, 0.0
            comb_x = bv_x + ctrl.aim_target_x * 0.75
            comb_y = bv_y + ctrl.aim_target_y * 0.75
            state.boost_angle = (
                math.atan2(comb_y, comb_x) if (comb_x * comb_x + comb_y * comb_y) > 1e-8 else state.fleet_angle
            )
            is_boost_initial = True

            ship_loss = count // 2
            if hook.boost_split_use_aim_projection:
                split_cx = sum(s.x for s in state.ships) / count
                split_cy = sum(s.y for s in state.ships) / count
                aim_sq = ctrl.aim_target_x * ctrl.aim_target_x + ctrl.aim_target_y * ctrl.aim_target_y
                if aim_sq > 1e-6:
                    inv_a = 1.0 / math.sqrt(aim_sq)
                    aim_dx, aim_dy = ctrl.aim_target_x * inv_a, ctrl.aim_target_y * inv_a
                elif bm_sq > 1e-8:
                    aim_dx, aim_dy = bv_x, bv_y
                else:
                    aim_dx, aim_dy = math.cos(state.fleet_angle), math.sin(state.fleet_angle)
                scores = [(s.x - split_cx) * aim_dx + (s.y - split_cy) * aim_dy for s in state.ships]
            else:
                mx = state.fleet_center_x + ctrl.aim_target_x
                my = state.fleet_center_y + ctrl.aim_target_y
                scores = [-((mx - s.x) ** 2 + (my - s.y) ** 2) for s in state.ships]

            # Python sorted() is Timsort (stable ascending), matching C# stable insertion sort on tie order.
            order = sorted(range(count), key=lambda i: scores[i])
            abandon_indices = set(order[:ship_loss])

            noise_vel = hook.abandon_noise_velocity
            has_vel_noise = math.isfinite(noise_vel) and noise_vel > 0.0
            lat_ratio = (
                _clamp(hook.abandon_noise_lateral_ratio, 0.0, 1.0)
                if math.isfinite(hook.abandon_noise_lateral_ratio)
                else 0.48
            )
            noise_rot = hook.abandon_noise_rotation
            has_rot_noise = math.isfinite(noise_rot) and noise_rot > 0.0
            fm_sq = state.fleet_mom_x * state.fleet_mom_x + state.fleet_mom_y * state.fleet_mom_y

            kept: list[ShipState] = []
            for idx, s in enumerate(state.ships):
                if idx in abandon_indices:
                    s.abandoned = True
                    if has_vel_noise:
                        msq = s.vx * s.vx + s.vy * s.vy
                        if msq > 1e-8:
                            inv_m = 1.0 / math.sqrt(msq)
                            fwd_x, fwd_y = s.vx * inv_m, s.vy * inv_m
                        elif fm_sq > 1e-8:
                            inv_f = 1.0 / math.sqrt(fm_sq)
                            fwd_x, fwd_y = state.fleet_mom_x * inv_f, state.fleet_mom_y * inv_f
                        else:
                            fwd_x, fwd_y = math.cos(state.fleet_angle), math.sin(state.fleet_angle)
                        perp_x, perp_y = -fwd_y, fwd_x
                        d_lon = (self._rng.random() * 2.0 - 1.0) * noise_vel
                        d_lat = (self._rng.random() * 2.0 - 1.0) * (noise_vel * lat_ratio)
                        s.vx += fwd_x * d_lon + perp_x * d_lat
                        s.vy += fwd_y * d_lon + perp_y * d_lat
                    if has_rot_noise:
                        sign = 1.0 if self._rng.random() > 0.5 else -1.0
                        mag = 0.25 * noise_rot + 0.75 * self._rng.random() * noise_rot
                        s.angular_velocity = sign * mag
                    s.thrust_amount = 0.0
                    s.mode = 0
                    s.flock_vx = 0.0
                    s.flock_vy = 0.0
                    s.pending_flock_vx = 0.0
                    s.pending_flock_vy = 0.0
                    s.is_dirty = True
                    state.abandoned_ships.append(s)
                else:
                    kept.append(s)
            state.ships = kept

        return is_boosting, is_boost_initial

    def step_abandoned(self, state: FleetState, hook: HookConfig) -> None:
        drag = _clamp(hook.drag_abandoned, 0.0, 1.0) if math.isfinite(hook.drag_abandoned) else 0.975
        for s in state.abandoned_ships:
            nvx = s.vx * drag
            nvy = s.vy * drag
            if nvx != s.vx or nvy != s.vy:
                s.vx = nvx
                s.vy = nvy
                s.is_dirty = True
            if s.angular_velocity != 0.0:
                s.angular_velocity *= drag
                if abs(s.angular_velocity) < 1e-6:
                    s.angular_velocity = 0.0
                s.is_dirty = True


class RemakeSteering:
    """Exact mirror of proximity-faded steering and unified `FleetTurnSign` in `Fleet.cs`."""

    def __init__(
        self,
        max_convergence_angle: float | None = None,
        fade_distance: float | None = None,
    ) -> None:
        self.max_convergence_angle = max_convergence_angle
        self.fade_distance = fade_distance

    def apply(self, state: FleetState, ctrl: TickControl, hook: HookConfig, is_boosting: bool) -> None:
        ax = ctrl.aim_target_x
        ay = ctrl.aim_target_y
        target_len = math.hypot(ax, ay)
        angle = math.atan2(ay, ax)

        if target_len > 0.001:
            fleet_diff = _wrap_angle(angle - state.fleet_angle)
            if abs(fleet_diff) > 0.001:
                state.fleet_turn_sign = 1.0 if fleet_diff >= 0.0 else -1.0
            fleet_max_turn = (
                hook.calculate_boost_turn_rate(len(state.ships))
                if is_boosting
                else hook.calculate_turn_rate(len(state.ships))
            )
            state.fleet_angle += _clamp(fleet_diff, -fleet_max_turn, fleet_max_turn)
        elif state.fleet_mom_x * state.fleet_mom_x + state.fleet_mom_y * state.fleet_mom_y > 0.001:
            state.fleet_angle = math.atan2(state.fleet_mom_y, state.fleet_mom_x)

        mouse_x = state.fleet_center_x + ax
        mouse_y = state.fleet_center_y + ay
        n_ships = len(state.ships)
        base_thrust = (
            hook.base_thrust[n_ships] * hook.base_thrust_converter
            if n_ships < len(hook.base_thrust)
            else hook.base_thrust[-1] * hook.base_thrust_converter
        )

        for ship in state.ships:
            spd = math.hypot(ship.vx, ship.vy)
            if target_len > 0.001:
                if ship.angle != angle:
                    ship.angle = angle
                    ship.is_dirty = True
                to_mx = mouse_x - ship.x
                to_my = mouse_y - ship.y
                raw_ang = math.atan2(to_my, to_mx)
                diff = _wrap_angle(raw_ang - angle)
                dist_to_mouse = math.hypot(to_mx, to_my)
                max_conv = (
                    hook.flock_max_convergence_angle
                    if self.max_convergence_angle is None
                    else self.max_convergence_angle
                )
                fade_r = hook.flock_steering_fade_radius if self.fade_distance is None else self.fade_distance
                fade_factor = _clamp(dist_to_mouse / fade_r, 0.0, 1.0) if fade_r > 0.001 else 1.0
                dyn_max = max_conv * fade_factor
                ship.angle_movement = angle + _clamp(diff, -dyn_max, dyn_max)
            elif spd > 0.001:
                ang = math.atan2(ship.vy, ship.vx)
                if ship.angle != ang:
                    ship.angle = ang
                    ship.is_dirty = True
                ship.angle_movement = ang

            ship.thrust_amount = base_thrust * (1.0 - state.burden)
            new_mode = 1 if is_boosting else 0
            if ship.mode != new_mode:
                ship.mode = new_mode
                ship.is_dirty = True


class RemakePropulsion:
    """Exact mirror of bounded turn-rate kinematics, speed dip, 3-phase boost, and spawn ramp in `Ship.cs`."""

    def apply(self, state: FleetState, hook: HookConfig, is_boosting: bool) -> None:
        fleet_size = max(1, len(state.ships))
        step_ms = float(hook.step_time if hook.step_time > 0 else 40)
        cruise_turn_rate = hook.calculate_turn_rate(fleet_size)
        boost_turn_rate = hook.calculate_boost_turn_rate(fleet_size)
        scale = hook.base_thrust_converter * hook.max_momentum_coefficient * (1.0 - state.burden)
        raw_v_peak = hook.calculate_boost_peak(fleet_size) * scale
        sustain_ratio = _clamp(hook.boost_sustain_ratio, 0.1, 1.0) if math.isfinite(hook.boost_sustain_ratio) else 0.735
        decel_exp = _clamp(hook.boost_decel_exponent, 0.25, 4.0) if math.isfinite(hook.boost_decel_exponent) else 1.35
        elapsed_ms = state.time_ms - (state.boost_until - hook.boost_duration)
        t_boost = _clamp(elapsed_ms / step_ms, 0.0, 24.0)

        for ship in state.ships:
            base_cruise = ship.thrust_amount * hook.max_momentum_coefficient
            bvx = ship.vx - ship.flock_vx
            bvy = ship.vy - ship.flock_vy
            curr_spd = math.hypot(bvx, bvy)
            target_ang = ship.angle_movement
            curr_ang = math.atan2(bvy, bvx) if curr_spd > 0.0001 else target_ang

            angle_diff = _wrap_angle(target_ang - curr_ang)
            if abs(angle_diff) > 2.6:
                angle_diff = state.fleet_turn_sign * abs(angle_diff)

            if is_boosting:
                v_peak = max(base_cruise, raw_v_peak)
                v_sustain = max(base_cruise, sustain_ratio * v_peak)
                if t_boost <= 4.0:
                    surge_frac = (
                        _clamp((t_boost + 1.0) / 5.0, 0.0, 1.0)
                        if hook.boost_immediate_surge
                        else _clamp(t_boost / 4.0, 0.0, 1.0)
                    )
                    eff_speed = base_cruise + (v_peak - base_cruise) * surge_frac
                    max_turn = boost_turn_rate
                elif t_boost <= 9.0:
                    eff_speed = v_sustain
                    max_turn = boost_turn_rate
                else:
                    decel_prog = _clamp((t_boost - 9.0) / 15.0, 0.0, 1.0)
                    rem = _clamp(1.0 - decel_prog, 0.0, 1.0)
                    eff_speed = base_cruise + (v_sustain - base_cruise) * (rem ** decel_exp)
                    max_turn = boost_turn_rate + (cruise_turn_rate - boost_turn_rate) * decel_prog
            else:
                turn_frac = abs(angle_diff) / math.pi
                speed_dip = _clamp(hook.speed_dip, 0.0, 0.95) if math.isfinite(hook.speed_dip) else 0.0
                eff_speed = base_cruise * (1.0 - speed_dip * turn_frac)
                max_turn = cruise_turn_rate

            was_spawning = False
            if ship.spawn_ticks_remaining > 0 and hook.ship_spawn_ramp_ticks > 0:
                was_spawning = True
                ramp_ticks = hook.ship_spawn_ramp_ticks
                step_index = max(0, ramp_ticks - ship.spawn_ticks_remaining)
                ship.spawn_ticks_remaining -= 1

                base_mult = hook.ship_add_momentum_multiplier
                base_mult = _clamp(base_mult, 0.0, 1.0) if math.isfinite(base_mult) else 0.0
                ramp_decay = hook.ship_spawn_ramp_decay
                spawn_mult = 1.0

                if ship.spawn_ticks_remaining > 0 and ramp_ticks >= 2:
                    if 0.0 < ramp_decay < 1.0:
                        spawn_mult = 1.0 - (1.0 - base_mult) * (ramp_decay ** (step_index + 1))
                    else:
                        catchup_peak = hook.ship_spawn_catchup_multiplier
                        active_steps = ramp_ticks - 1
                        use_catchup = ramp_ticks >= 3 and catchup_peak > 1.0 and fleet_size > 2
                        slow_steps = max(1, active_steps // 2) if ramp_ticks >= 3 else active_steps
                        if step_index < slow_steps:
                            progress = (step_index + 1) / float(slow_steps + 1)
                            eased = progress * progress * (3.0 - 2.0 * progress)
                            spawn_mult = base_mult + (1.0 - base_mult) * eased
                        elif use_catchup:
                            catchup_steps = active_steps - slow_steps
                            u = (step_index - slow_steps + 0.5) / float(catchup_steps)
                            spawn_mult = 1.0 + (catchup_peak - 1.0) * math.sin(math.pi * u)

                eff_speed *= spawn_mult
            elif ship.spawn_ticks_remaining > 0:
                ship.spawn_ticks_remaining = 0

            new_ang = curr_ang + _clamp(angle_diff, -max_turn, max_turn)
            base_vx = eff_speed * math.cos(new_ang)
            base_vy = eff_speed * math.sin(new_ang)

            vel_coupling = hook.flock_velocity_coupling
            vel_coupling = _clamp(vel_coupling, 0.0, 1.0) if math.isfinite(vel_coupling) else 0.0
            if vel_coupling > 0.0001:
                damping = hook.flock_velocity_damping
                damping = _clamp(damping, 0.0, 0.95) if math.isfinite(damping) else 0.0
                max_ratio = hook.flock_max_impulse_ratio
                if not (max_ratio > 0.0) or math.isinf(max_ratio):
                    max_ratio = 0.0
                nfx = ship.flock_vx * damping + ship.pending_flock_vx
                nfy = ship.flock_vy * damping + ship.pending_flock_vy
                if not (math.isfinite(nfx) and math.isfinite(nfy)):
                    nfx, nfy = 0.0, 0.0
                flock_speed_ref = max(eff_speed, base_cruise) if was_spawning else eff_speed
                max_flock_spd = flock_speed_ref * max_ratio
                if not (max_flock_spd > 1e-6):
                    nfx, nfy = 0.0, 0.0
                else:
                    fsq = nfx * nfx + nfy * nfy
                    if fsq > max_flock_spd * max_flock_spd:
                        scale_f = max_flock_spd / math.sqrt(fsq)
                        nfx *= scale_f
                        nfy *= scale_f
                if nfx * nfx + nfy * nfy < 1e-12:
                    nfx, nfy = 0.0, 0.0
                ship.flock_vx = nfx
                ship.flock_vy = nfy
                ship.pending_flock_vx = 0.0
                ship.pending_flock_vy = 0.0
                nvx = base_vx + nfx
                nvy = base_vy + nfy
            else:
                ship.flock_vx = 0.0
                ship.flock_vy = 0.0
                ship.pending_flock_vx = 0.0
                ship.pending_flock_vy = 0.0
                nvx = base_vx
                nvy = base_vy

            if nvx != ship.vx or nvy != ship.vy:
                ship.vx = nvx
                ship.vy = nvy
                ship.is_dirty = True


def _attenuate_spawn_push(
    px: float,
    py: float,
    self_spawn_rem: int,
    other_spawn_rem: int,
    ramp_ticks: int,
    settled_push_scale: float,
    fwd_x: float,
    fwd_y: float,
    self_index: int,
    other_index: int,
) -> tuple[float, float, float]:
    if self_spawn_rem <= 0 and other_spawn_rem <= 0:
        return px, py, 1.0
    if self_spawn_rem <= 0:
        ramp_progress = _clamp(1.0 - (other_spawn_rem / float(ramp_ticks)), 0.0, 1.0) if ramp_ticks > 0 else 1.0
        scale = ramp_progress * settled_push_scale
        return px * scale, py * scale, scale
    raw_sq = px * px + py * py
    dot = px * fwd_x + py * fwd_y
    lat_x = px - fwd_x * dot
    lat_y = py - fwd_y * dot
    if raw_sq > 1e-8 and (lat_x * lat_x + lat_y * lat_y) < 1e-4 * raw_sq:
        parity = 1.0 if ((self_index ^ other_index) & 1) == 0 else -1.0
        order = 1.0 if self_index > other_index else -1.0
        sign = parity * order
        perp_x = -fwd_y
        perp_y = fwd_x
        mag = sign * math.sqrt(raw_sq) * 0.35
        lat_x = perp_x * mag
        lat_y = perp_y * mag
    return lat_x, lat_y, 1.0


class RemakePositionPBDFlocking:
    """Exact bit-faithful mirror of `Game.Engine/Core/Steering/Flocking.cs` (continuous solver & legacy PBD)."""

    def apply(self, state: FleetState, ctrl: TickControl, hook: HookConfig) -> None:
        ships = state.ships
        count = len(ships)
        if count < 2:
            for s in ships:
                s.pending_flock_vx = 0.0
                s.pending_flock_vy = 0.0
            return
        solid_d = hook.flock_solid_diameter
        if not math.isfinite(solid_d) or solid_d <= 0.001:
            for s in ships:
                s.pending_flock_vx = 0.0
                s.pending_flock_vy = 0.0
            return

        vel_coupling = _clamp(hook.flock_velocity_coupling, 0.0, 1.0) if math.isfinite(hook.flock_velocity_coupling) else 0.0
        step_ms = float(hook.step_time if hook.step_time > 0 else 40)

        if hook.flock_continuous_solver and vel_coupling > 0.0001:
            self._apply_continuous(state, ctrl, hook, solid_d, vel_coupling, step_ms)
        else:
            self._apply_legacy_pbd(state, ctrl, hook, solid_d, vel_coupling, step_ms)

    def _apply_continuous(
        self,
        state: FleetState,
        ctrl: TickControl,
        hook: HookConfig,
        solid_d: float,
        vel_coupling: float,
        step_ms: float,
    ) -> None:
        ships = state.ships
        count = len(ships)

        push_stiffness = hook.flock_push_stiffness if (math.isfinite(hook.flock_push_stiffness) and hook.flock_push_stiffness > 0.0) else 0.0
        contact_damping = _clamp(hook.flock_contact_damping, 0.0, 1.0) if math.isfinite(hook.flock_contact_damping) else 0.0
        align_weight = _clamp(hook.flock_alignment_weight, 0.0, 1.0) if math.isfinite(hook.flock_alignment_weight) else 0.0
        align_radius = hook.flock_alignment_radius if (math.isfinite(hook.flock_alignment_radius) and hook.flock_alignment_radius > 0.001) else 0.0
        align_radius_sq = align_radius * align_radius
        coh_weight = hook.flock_cohesion_weight if (math.isfinite(hook.flock_cohesion_weight) and hook.flock_cohesion_weight > 0.0) else 0.0
        coh_scale = hook.flock_cohesion_distance if (math.isfinite(hook.flock_cohesion_distance) and hook.flock_cohesion_distance > 1.0) else 1.0
        comp_r = hook.flock_cursor_compaction_radius if (math.isfinite(hook.flock_cursor_compaction_radius) and hook.flock_cursor_compaction_radius > 0.001) else 0.0
        comp_r_sq = comp_r * comp_r
        cursor_pull = hook.flock_cursor_pull_strength if (math.isfinite(hook.flock_cursor_pull_strength) and hook.flock_cursor_pull_strength > 0.0) else 0.0
        ramp_ticks = hook.ship_spawn_ramp_ticks
        settled_scale = hook.ship_spawn_settled_push_scale if (math.isfinite(hook.ship_spawn_settled_push_scale) and hook.ship_spawn_settled_push_scale > 0.0) else 0.0
        inv_step_ms = 1.0 / step_ms

        mom_sq = state.fleet_mom_x * state.fleet_mom_x + state.fleet_mom_y * state.fleet_mom_y
        if mom_sq > 1e-8:
            inv = 1.0 / math.sqrt(mom_sq)
            fwd_x = state.fleet_mom_x * inv
            fwd_y = state.fleet_mom_y * inv
        else:
            fwd_x = math.cos(state.fleet_angle)
            fwd_y = math.sin(state.fleet_angle)

        cx = state.fleet_center_x
        cy = state.fleet_center_y
        mouse_x = cx + ctrl.aim_target_x
        mouse_y = cy + ctrl.aim_target_y

        int_x = [0.0] * count
        int_y = [0.0] * count
        ext_x = [0.0] * count
        ext_y = [0.0] * count
        al_vx = [0.0] * count
        al_vy = [0.0] * count
        al_cnt = [0] * count

        # Pass 1: Local cursor compaction (external) & saturating centroid cohesion (internal)
        for i in range(count):
            if ships[i].spawn_ticks_remaining > 0:
                continue
            px, py = ships[i].x, ships[i].y
            if comp_r > 0.001 and cursor_pull > 0.0:
                tmx = mouse_x - px
                tmy = mouse_y - py
                dsq = tmx * tmx + tmy * tmy
                if 0.001 < dsq < comp_r_sq:
                    dist = math.sqrt(dsq)
                    pull = cursor_pull * (1.0 - (dist / comp_r))
                    ext_x[i] += (tmx / dist) * (pull * inv_step_ms)
                    ext_y[i] += (tmy / dist) * (pull * inv_step_ms)
            if count >= 3 and coh_weight > 0.0:
                tcx = cx - px
                tcy = cy - py
                dsq = tcx * tcx + tcy * tcy
                if dsq > 1e-6:
                    dist = math.sqrt(dsq)
                    mag = coh_weight * (dist / (dist + coh_scale))
                    int_x[i] += (tcx / dist) * (mag * inv_step_ms)
                    int_y[i] += (tcy / dist) * (mag * inv_step_ms)

        # Pass 2: Pairwise smooth repulsion + radial contact dashpot + local alignment
        for i in range(count):
            ax, ay = ships[i].x, ships[i].y
            avx, avy = ships[i].vx, ships[i].vy
            sa = ships[i].spawn_ticks_remaining
            for j in range(i + 1, count):
                bx, by = ships[j].x, ships[j].y
                bvx, bvy = ships[j].vx, ships[j].vy
                sb = ships[j].spawn_ticks_remaining
                rx = bx - ax
                ry = by - ay
                dsq = rx * rx + ry * ry
                mid_x = 0.5 * (ax + bx)
                mid_y = 0.5 * (ay + by)
                d_mouse = math.hypot(mid_x - mouse_x, mid_y - mouse_y)
                local_scale = 0.95 + 0.05 * _clamp(d_mouse / comp_r, 0.0, 1.0) if comp_r > 0.001 else 1.0
                pair_d = solid_d * local_scale

                if dsq < pair_d * pair_d:
                    if dsq <= 0.001:
                        ang = i * 2.39996323 + j
                        nx, ny = math.cos(ang), math.sin(ang)
                        overlap = pair_d
                        smooth = 1.0
                    else:
                        dist = math.sqrt(dsq)
                        nx, ny = rx / dist, ry / dist
                        overlap = pair_d - dist
                        smooth = 1.0 - (dist / pair_d)

                    disp_mag = push_stiffness * overlap * (0.5 + 0.5 * smooth)
                    if contact_damping > 0.0 and sa <= 0 and sb <= 0:
                        rel_vel_n = (bvx - avx) * nx + (bvy - avy) * ny
                        if rel_vel_n < 0.0:
                            disp_mag += (-rel_vel_n * step_ms) * contact_damping

                    raw_x, raw_y = nx * disp_mag, ny * disp_mag
                    px_a, py_a, _ = _attenuate_spawn_push(
                        -raw_x, -raw_y, sa, sb, ramp_ticks, settled_scale, fwd_x, fwd_y, i, j
                    )
                    px_b, py_b, _ = _attenuate_spawn_push(
                        raw_x, raw_y, sb, sa, ramp_ticks, settled_scale, fwd_x, fwd_y, j, i
                    )
                    int_x[i] += px_a * inv_step_ms
                    int_y[i] += py_a * inv_step_ms
                    int_x[j] += px_b * inv_step_ms
                    int_y[j] += py_b * inv_step_ms

                if align_weight > 0.0 and align_radius > 0.001 and sa <= 0 and sb <= 0 and dsq < align_radius_sq:
                    dvx = bvx - avx
                    dvy = bvy - avy
                    al_vx[i] += dvx
                    al_vy[i] += dvy
                    al_cnt[i] += 1
                    al_vx[j] -= dvx
                    al_vy[j] -= dvy
                    al_cnt[j] += 1

        # Pass 3: Alignment average + exact Newton's 3rd Law zero-mean on settled ships
        if align_weight > 0.0:
            for i in range(count):
                if al_cnt[i] > 0:
                    int_x[i] += (al_vx[i] / al_cnt[i]) * align_weight
                    int_y[i] += (al_vy[i] / al_cnt[i]) * align_weight

        settled_count = 0
        sum_x = 0.0
        sum_y = 0.0
        for i in range(count):
            if ships[i].spawn_ticks_remaining <= 0:
                sum_x += int_x[i]
                sum_y += int_y[i]
                settled_count += 1
        if settled_count >= 2:
            mean_x = sum_x / settled_count
            mean_y = sum_y / settled_count
            for i in range(count):
                if ships[i].spawn_ticks_remaining <= 0:
                    int_x[i] -= mean_x
                    int_y[i] -= mean_y

        # Pass 4: Commit to PendingFlockImpulse & optional fractional position split
        for i in range(count):
            tx = int_x[i] + ext_x[i]
            ty = int_y[i] + ext_y[i]
            if not (math.isfinite(tx) and math.isfinite(ty)):
                ships[i].pending_flock_vx = 0.0
                ships[i].pending_flock_vy = 0.0
                continue
            if vel_coupling < 0.9999 and (tx != 0.0 or ty != 0.0):
                ships[i].x += tx * (step_ms * (1.0 - vel_coupling))
                ships[i].y += ty * (step_ms * (1.0 - vel_coupling))
                ships[i].is_dirty = True
            ships[i].pending_flock_vx = tx * vel_coupling
            ships[i].pending_flock_vy = ty * vel_coupling

    def _apply_legacy_pbd(
        self,
        state: FleetState,
        ctrl: TickControl,
        hook: HookConfig,
        solid_d: float,
        vel_coupling: float,
        step_ms: float,
    ) -> None:
        ships = state.ships
        count = len(ships)

        push_stiffness = hook.flock_push_stiffness
        coh_dist = hook.flock_cohesion_distance
        coh_weight = hook.flock_cohesion_weight
        iterations = max(1, hook.flock_relaxation_iterations)
        ramp_ticks = hook.ship_spawn_ramp_ticks
        settled_scale = hook.ship_spawn_settled_push_scale if (math.isfinite(hook.ship_spawn_settled_push_scale) and hook.ship_spawn_settled_push_scale > 0.0) else 0.0
        comp_r = hook.flock_cursor_compaction_radius
        comp_r_sq = comp_r * comp_r
        cursor_pull = hook.flock_cursor_pull_strength

        mom_sq = state.fleet_mom_x * state.fleet_mom_x + state.fleet_mom_y * state.fleet_mom_y
        if mom_sq > 1e-8:
            inv = 1.0 / math.sqrt(mom_sq)
            fwd_x = state.fleet_mom_x * inv
            fwd_y = state.fleet_mom_y * inv
        else:
            fwd_x = math.cos(state.fleet_angle)
            fwd_y = math.sin(state.fleet_angle)

        mouse_x = state.fleet_center_x + ctrl.aim_target_x
        mouse_y = state.fleet_center_y + ctrl.aim_target_y

        work_x = [s.x for s in ships]
        work_y = [s.y for s in ships]

        for _ in range(iterations):
            # Pass 1: Local cursor compaction pull (scaled remake units)
            if comp_r > 0.001 and cursor_pull > 0.0:
                for i in range(count):
                    if ships[i].spawn_ticks_remaining > 0:
                        continue
                    tmx = mouse_x - work_x[i]
                    tmy = mouse_y - work_y[i]
                    dsq = tmx * tmx + tmy * tmy
                    if 0.001 < dsq < comp_r_sq:
                        dist = math.sqrt(dsq)
                        pull = cursor_pull * (1.0 - (dist / comp_r))
                        work_x[i] += (tmx / dist) * pull
                        work_y[i] += (tmy / dist) * pull

            # Pass 2: Soft straggler cohesion towards fleet centroid
            if coh_weight > 0.00001 and count >= 3:
                cx = state.fleet_center_x
                cy = state.fleet_center_y
                for i in range(count):
                    if ships[i].spawn_ticks_remaining > 0:
                        continue
                    tcx = cx - work_x[i]
                    tcy = cy - work_y[i]
                    dsq = tcx * tcx + tcy * tcy
                    if dsq > coh_dist * coh_dist:
                        dist = math.sqrt(dsq)
                        factor = (dist - coh_dist) * coh_weight
                        work_x[i] += (tcx / dist) * factor
                        work_y[i] += (tcy / dist) * factor

            # Pass 3: Pairwise Jacobi solid-disc non-penetration
            disp_x = [0.0] * count
            disp_y = [0.0] * count
            weights = [0.0] * count

            for i in range(count):
                ax, ay = work_x[i], work_y[i]
                sa = ships[i].spawn_ticks_remaining
                for j in range(i + 1, count):
                    bx, by = work_x[j], work_y[j]
                    rx = bx - ax
                    ry = by - ay
                    dsq = rx * rx + ry * ry
                    mid_x = 0.5 * (ax + bx)
                    mid_y = 0.5 * (ay + by)
                    d_mouse = math.hypot(mid_x - mouse_x, mid_y - mouse_y)
                    local_scale = 0.95 + 0.05 * _clamp(d_mouse / comp_r, 0.0, 1.0) if comp_r > 0.001 else 1.0
                    pair_d = solid_d * local_scale

                    if 0.001 < dsq < pair_d * pair_d:
                        dist = math.sqrt(dsq)
                        overlap = pair_d - dist
                        smooth = 1.0 - (dist / pair_d)
                        mag = overlap * 0.5 * push_stiffness * (0.5 + 0.5 * smooth)
                        raw_x = (rx / dist) * mag
                        raw_y = (ry / dist) * mag
                    elif dsq <= 0.001:
                        ang = i * 2.39996323 + j
                        mag = pair_d * 0.5 * push_stiffness
                        raw_x = math.cos(ang) * mag
                        raw_y = math.sin(ang) * mag
                    else:
                        continue

                    sb = ships[j].spawn_ticks_remaining
                    px_a, py_a, w_a = _attenuate_spawn_push(
                        -raw_x, -raw_y, sa, sb, ramp_ticks, settled_scale, fwd_x, fwd_y, i, j
                    )
                    px_b, py_b, w_b = _attenuate_spawn_push(
                        raw_x, raw_y, sb, sa, ramp_ticks, settled_scale, fwd_x, fwd_y, j, i
                    )
                    disp_x[i] += px_a
                    disp_y[i] += py_a
                    weights[i] += w_a
                    disp_x[j] += px_b
                    disp_y[j] += py_b
                    weights[j] += w_b

            for i in range(count):
                if weights[i] > 0.001:
                    denom = max(1.0, math.sqrt(weights[i]))
                    work_x[i] += disp_x[i] / denom
                    work_y[i] += disp_y[i] / denom

        inv_step_ms = vel_coupling / step_ms
        for i in range(count):
            tdx = work_x[i] - ships[i].x
            tdy = work_y[i] - ships[i].y
            if not (math.isfinite(tdx) and math.isfinite(tdy)):
                ships[i].pending_flock_vx = 0.0
                ships[i].pending_flock_vy = 0.0
                continue
            if vel_coupling < 0.9999 and (tdx != 0.0 or tdy != 0.0):
                ships[i].x += tdx * (1.0 - vel_coupling)
                ships[i].y += tdy * (1.0 - vel_coupling)
                ships[i].is_dirty = True
            if vel_coupling > 0.0001:
                ships[i].pending_flock_vx = tdx * inv_step_ms
                ships[i].pending_flock_vy = tdy * inv_step_ms
            else:
                ships[i].pending_flock_vx = 0.0
                ships[i].pending_flock_vy = 0.0


class VelocityCoupledXPBDFlocking:
    """
    Experimental velocity-coupled XPBD flocking: resolves overlap positions then writes
    damped correction back into velocity so `(x_k - x_{k-1}) == v_k * dt` holds identically.
    """

    def __init__(self, beta: float = 1.0, inner: RemakePositionPBDFlocking | None = None) -> None:
        self.beta = beta
        self._inner = inner or RemakePositionPBDFlocking()

    def apply(self, state: FleetState, ctrl: TickControl, hook: HookConfig) -> None:
        if len(state.ships) < 2:
            return
        pre = [(s.x, s.y) for s in state.ships]
        inner_hook = HookConfig(**{**hook.__dict__, "flock_velocity_coupling": 0.0})
        self._inner.apply(state, ctrl, inner_hook)
        dt = float(hook.step_time if hook.step_time > 0 else 40)
        for s, (px, py) in zip(state.ships, pre):
            dx = (s.x - px) * self.beta
            dy = (s.y - py) * self.beta
            s.x = px + dx
            s.y = py + dy
            s.vx += dx / dt
            s.vy += dy / dt
            s.is_dirty = True


class ContinuousSpringDamperFlocking:
    """
    Experimental continuous spring-damper swarm solver integrating Hookean repulsion,
    relative-velocity dashpot damping, soft cohesion, and local cursor pull directly into velocity.
    """

    def __init__(
        self,
        k_repulse: float = 0.0020,
        c_damp: float = 0.12,
        k_cohesion: float = 0.00015,
        cursor_pull: float = 0.0003,
        cursor_radius: float = 60.0,
    ) -> None:
        self.k_repulse = k_repulse
        self.c_damp = c_damp
        self.k_cohesion = k_cohesion
        self.cursor_pull = cursor_pull
        self.cursor_radius = cursor_radius

    def apply(self, state: FleetState, ctrl: TickControl, hook: HookConfig) -> None:
        ships = state.ships
        n = len(ships)
        if n < 2:
            return
        dt = float(hook.step_time if hook.step_time > 0 else 40)
        d_solid = hook.flock_solid_diameter
        d_coh = hook.flock_cohesion_distance
        mx = state.fleet_center_x + ctrl.aim_target_x
        my = state.fleet_center_y + ctrl.aim_target_y

        dvx = [0.0] * n
        dvy = [0.0] * n

        for i in range(n):
            si = ships[i]
            # Cursor pull
            tmx = mx - si.x
            tmy = my - si.y
            dm = math.hypot(tmx, tmy)
            if 0.001 < dm < self.cursor_radius:
                gain = self.cursor_pull * (1.0 - dm / self.cursor_radius)
                dvx[i] += (tmx / dm) * gain * dt
                dvy[i] += (tmy / dm) * gain * dt

            # Outer cohesion
            if n >= 3 and self.k_cohesion > 0.0:
                tcx = state.fleet_center_x - si.x
                tcy = state.fleet_center_y - si.y
                dc = math.hypot(tcx, tcy)
                if dc > d_coh:
                    gain = self.k_cohesion * (dc - d_coh)
                    dvx[i] += (tcx / dc) * gain * dt
                    dvy[i] += (tcy / dc) * gain * dt

            for j in range(i + 1, n):
                sj = ships[j]
                rx = sj.x - si.x
                ry = sj.y - si.y
                d = math.hypot(rx, ry)
                if d < d_solid:
                    if d <= 0.001:
                        ang = i * 2.39996323 + j
                        nx, ny = math.cos(ang), math.sin(ang)
                        overlap = d_solid
                    else:
                        nx, ny = rx / d, ry / d
                        overlap = d_solid - d

                    # Spring repulsion along contact normal
                    fx = -nx * (self.k_repulse * overlap)
                    fy = -ny * (self.k_repulse * overlap)
                    # Dashpot damping along contact normal
                    rvx = sj.vx - si.vx
                    rvy = sj.vy - si.vy
                    rel_n = rvx * nx + rvy * ny
                    damp = self.c_damp * rel_n
                    fx += nx * damp / dt
                    fy += ny * damp / dt

                    dvx[i] += fx * dt * 0.5
                    dvy[i] += fy * dt * 0.5
                    dvx[j] -= fx * dt * 0.5
                    dvy[j] -= fy * dt * 0.5

        for i in range(n):
            ships[i].vx += dvx[i]
            ships[i].vy += dvy[i]
            ships[i].is_dirty = True


class RemakeAddShipLifecycle:
    """Exact mirror of `Fleet.AddShip()` for joining ships (`Ships.Count > 0`)."""

    def spawn_new(self, state: FleetState, count: int, hook: HookConfig) -> None:
        if count <= 0:
            return
        step_ms = float(hook.step_time if hook.step_time > 0 else 40)
        for _ in range(count):
            if not state.ships:
                break
            n = len(state.ships)
            avg_x = sum(s.x for s in state.ships) / n
            avg_y = sum(s.y for s in state.ships) / n
            avg_vx = sum(s.vx for s in state.ships) / n
            avg_vy = sum(s.vy for s in state.ships) / n
            forward_lead = hook.ship_spawn_forward_lead if math.isfinite(hook.ship_spawn_forward_lead) else 0.0
            init_mom_mult = hook.ship_add_momentum_multiplier
            init_mom_mult = _clamp(init_mom_mult, 0.0, 1.0) if math.isfinite(init_mom_mult) else 0.0
            lead_x = avg_vx * (step_ms * forward_lead)
            lead_y = avg_vy * (step_ms * forward_lead)
            mom_sq = avg_vx * avg_vx + avg_vy * avg_vy
            ang = math.atan2(avg_vy, avg_vx) if mom_sq > 1e-6 else state.fleet_angle

            ship = ShipState(
                ship_id=state.next_id,
                x=avg_x + lead_x,
                y=avg_y + lead_y,
                orig_x=avg_x + lead_x,
                orig_y=avg_y + lead_y,
                vx=avg_vx * init_mom_mult,
                vy=avg_vy * init_mom_mult,
                angle=ang,
                orig_angle=ang,
                def_time_ms=state.time_ms,
                spawn_ticks_remaining=max(0, hook.ship_spawn_ramp_ticks),
                abandoned=False,
                mode=0,
                is_dirty=True,
            )
            state.next_id += 1
            state.ships.append(ship)
