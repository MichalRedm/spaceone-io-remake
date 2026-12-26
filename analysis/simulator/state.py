"""Immutable configuration and mutable fleet/ship state models for simulation."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping


def _default_base_thrust() -> list[float]:
    return [
        0.000,
        14.430, 14.190, 13.000, 12.116, 11.607, 11.187, 10.830, 10.522, 10.252, 10.012,
        9.796, 9.601, 9.423, 9.260, 9.110, 8.970, 8.840, 8.719, 8.605, 8.498,
        8.397, 8.302, 8.211, 8.125, 8.043, 7.965, 7.891, 7.819, 7.751, 7.685,
        7.622, 7.562, 7.503, 7.447, 7.392, 7.340, 7.289, 7.240, 7.192, 7.146,
        7.101, 7.058, 7.016, 6.975, 6.935, 6.896, 6.858, 6.821, 6.785, 6.750,
        6.716, 6.682, 6.650, 6.618, 6.587, 6.556, 6.526, 6.497, 6.469, 6.441,
        6.413, 6.386, 6.360, 6.334, 6.309, 6.284, 6.260, 6.236, 6.212, 6.189,
        6.166, 6.144, 6.122, 6.101, 6.079, 6.059, 6.038, 6.018, 5.998, 5.978,
        5.959, 5.940, 5.921, 5.903, 5.885, 5.867, 5.849, 5.832, 5.815, 5.798,
        5.781, 5.765, 5.749, 5.733, 5.717, 5.701, 5.686, 5.671, 5.656, 5.641,
    ]


@dataclass
class HookConfig:
    """Typed Python mirror of `Game.API.Common.Models.Hook`."""

    step_time: int = 40
    world_size: int = 1500
    base_thrust: list[float] = field(default_factory=_default_base_thrust)
    base_thrust_converter: float = 0.0020032
    max_momentum_coefficient: float = 6.5
    turn_rate: float = 0.150
    turn_rate_multi: float = 0.315
    turn_rate_ramp_half_n: float = 1.5
    speed_dip: float = 0.300
    boost_turn_rate: float = 0.040
    boost_turn_rate_multi: float = 0.084
    boost_peak_base: float = 56.50
    boost_peak_slope: float = 5.99
    boost_peak_exponent: float = 0.195
    boost_sustain_ratio: float = 0.735
    boost_decel_exponent: float = 1.35
    boost_immediate_surge: bool = True
    boost_split_use_aim_projection: bool = True
    boost_cooldown_time_m: float = 0.0
    boost_cooldown_time_b: float = 1000.0
    boost_speed: float = 0.0
    boost_duration: int = 1000
    boost_duration2: int = 1000
    drag_abandoned: float = 0.975
    abandon_noise_velocity: float = 0.033
    abandon_noise_lateral_ratio: float = 0.48
    abandon_noise_rotation: float = 0.0004
    flock_continuous_solver: bool = True
    flock_solid_diameter: float = 15.2
    flock_push_stiffness: float = 0.35
    flock_contact_damping: float = 0.15
    flock_alignment_weight: float = 0.20
    flock_alignment_radius: float = 23.4
    flock_cohesion_distance: float = 18.0
    flock_cohesion_weight: float = 0.030
    flock_relaxation_iterations: int = 2
    flock_velocity_coupling: float = 1.0
    flock_velocity_damping: float = 0.55
    flock_max_impulse_ratio: float = 0.40
    flock_cursor_compaction_radius: float = 37.5
    flock_cursor_pull_strength: float = 0.25
    flock_steering_fade_radius: float = 62.5
    flock_max_convergence_angle: float = 0.015
    ship_add_radius: int = 3
    ship_add_momentum_multiplier: float = 0.05
    ship_spawn_catchup_multiplier: float = 1.0
    ship_spawn_ramp_ticks: int = 7
    ship_spawn_ramp_decay: float = 0.56
    ship_spawn_settled_push_scale: float = 0.0
    ship_spawn_forward_lead: float = 1.70
    ship_size: int = 10

    def calculate_turn_rate(self, ship_count: int) -> float:
        """Exact mirror of `Hook.CalculateTurnRate(int shipCount)`."""
        base_rate = float(self.turn_rate) if math.isfinite(self.turn_rate) else 0.150
        if ship_count <= 1 or not math.isfinite(self.turn_rate_multi) or self.turn_rate_multi <= 0.0:
            return base_rate
        if math.isinf(self.turn_rate_ramp_half_n) and self.turn_rate_ramp_half_n > 0.0:
            return base_rate
        half_n = float(self.turn_rate_ramp_half_n) if (math.isfinite(self.turn_rate_ramp_half_n) and self.turn_rate_ramp_half_n > 0.0) else 0.0
        if half_n <= 0.0:
            return float(self.turn_rate_multi)
        excess = float(ship_count - 1)
        return base_rate + (float(self.turn_rate_multi) - base_rate) * (excess / (excess + half_n))

    def calculate_boost_peak(self, ship_count: int) -> float:
        """Exact mirror of `Hook.CalculateBoostPeak(int shipCount)`."""
        n = max(1, int(ship_count))
        peak_base = float(self.boost_peak_base) if (math.isfinite(self.boost_peak_base) and self.boost_peak_base > 0.0) else 56.50
        if math.isfinite(self.boost_peak_exponent) and self.boost_peak_exponent > 0.0:
            return peak_base * (n ** (-float(self.boost_peak_exponent)))
        slope = float(self.boost_peak_slope) if math.isfinite(self.boost_peak_slope) else 0.0
        return max(1.0, peak_base - slope * math.log(n))

    def calculate_boost_turn_rate(self, ship_count: int) -> float:
        """Exact mirror of `Hook.CalculateBoostTurnRate(int shipCount)`."""
        base_rate = float(self.boost_turn_rate) if math.isfinite(self.boost_turn_rate) else 0.040
        if ship_count <= 1 or not math.isfinite(self.boost_turn_rate_multi) or self.boost_turn_rate_multi <= 0.0:
            return base_rate
        if math.isinf(self.turn_rate_ramp_half_n) and self.turn_rate_ramp_half_n > 0.0:
            return base_rate
        half_n = float(self.turn_rate_ramp_half_n) if (math.isfinite(self.turn_rate_ramp_half_n) and self.turn_rate_ramp_half_n > 0.0) else 0.0
        if half_n <= 0.0:
            return float(self.boost_turn_rate_multi)
        excess = float(ship_count - 1)
        return base_rate + (float(self.boost_turn_rate_multi) - base_rate) * (excess / (excess + half_n))

    @classmethod
    def from_csharp_hook(cls, hook_dict: Mapping[str, Any]) -> HookConfig:
        """Constructs a `HookConfig` directly from `Game.Engine --dump-default-hook` JSON."""
        return cls(
            step_time=int(hook_dict.get("StepTime", 40)),
            world_size=int(hook_dict.get("WorldSize", 1500)),
            base_thrust=[float(x) for x in hook_dict.get("BaseThrust", _default_base_thrust())],
            base_thrust_converter=float(hook_dict.get("BaseThrustConverter", 0.0020032)),
            max_momentum_coefficient=float(hook_dict.get("MaxMomentumCoefficient", 6.5)),
            turn_rate=float(hook_dict.get("TurnRate", 0.150)),
            turn_rate_multi=float(hook_dict.get("TurnRateMulti", 0.315)),
            turn_rate_ramp_half_n=float(hook_dict.get("TurnRateRampHalfN", 1.5)),
            speed_dip=float(hook_dict.get("SpeedDip", 0.300)),
            boost_turn_rate=float(hook_dict.get("BoostTurnRate", 0.040)),
            boost_turn_rate_multi=float(hook_dict.get("BoostTurnRateMulti", 0.084)),
            boost_peak_base=float(hook_dict.get("BoostPeakBase", 56.50)),
            boost_peak_slope=float(hook_dict.get("BoostPeakSlope", 5.99)),
            boost_peak_exponent=float(hook_dict.get("BoostPeakExponent", 0.195)),
            boost_sustain_ratio=float(hook_dict.get("BoostSustainRatio", 0.735)),
            boost_decel_exponent=float(hook_dict.get("BoostDecelExponent", 1.35)),
            boost_immediate_surge=bool(hook_dict.get("BoostImmediateSurge", True)),
            boost_split_use_aim_projection=bool(hook_dict.get("BoostSplitUseAimProjection", True)),
            boost_cooldown_time_m=float(hook_dict.get("BoostCooldownTimeM", 0.0)),
            boost_cooldown_time_b=float(hook_dict.get("BoostCooldownTimeB", 1000.0)),
            boost_speed=float(hook_dict.get("BoostSpeed", 0.0)),
            boost_duration=int(hook_dict.get("BoostDuration", 1000)),
            boost_duration2=int(hook_dict.get("BoostDuration2", 1000)),
            drag_abandoned=float(hook_dict.get("DragAbandoned", 0.975)),
            abandon_noise_velocity=float(hook_dict.get("AbandonNoiseVelocity", 0.033)),
            abandon_noise_lateral_ratio=float(hook_dict.get("AbandonNoiseLateralRatio", 0.48)),
            abandon_noise_rotation=float(hook_dict.get("AbandonNoiseRotation", 0.0004)),
            flock_continuous_solver=bool(hook_dict.get("FlockContinuousSolver", True)),
            flock_solid_diameter=float(hook_dict.get("FlockSolidDiameter", 15.2)),
            flock_push_stiffness=float(hook_dict.get("FlockPushStiffness", 0.35)),
            flock_contact_damping=float(hook_dict.get("FlockContactDamping", 0.15)),
            flock_alignment_weight=float(hook_dict.get("FlockAlignmentWeight", 0.20)),
            flock_alignment_radius=float(hook_dict.get("FlockAlignmentRadius", 23.4)),
            flock_cohesion_distance=float(hook_dict.get("FlockCohesionDistance", 18.0)),
            flock_cohesion_weight=float(hook_dict.get("FlockCohesionWeight", 0.030)),
            flock_relaxation_iterations=int(hook_dict.get("FlockRelaxationIterations", 2)),
            flock_velocity_coupling=float(hook_dict.get("FlockVelocityCoupling", 1.0)),
            flock_velocity_damping=float(hook_dict.get("FlockVelocityDamping", 0.55)),
            flock_max_impulse_ratio=float(hook_dict.get("FlockMaxImpulseRatio", 0.40)),
            flock_cursor_compaction_radius=float(hook_dict.get("FlockCursorCompactionRadius", 37.5)),
            flock_cursor_pull_strength=float(hook_dict.get("FlockCursorPullStrength", 0.25)),
            flock_steering_fade_radius=float(hook_dict.get("FlockSteeringFadeRadius", 62.5)),
            flock_max_convergence_angle=float(hook_dict.get("FlockMaxConvergenceAngle", 0.015)),
            ship_add_radius=int(hook_dict.get("ShipAddRadius", 3)),
            ship_add_momentum_multiplier=float(hook_dict.get("ShipAddMomentumMultiplier", 0.05)),
            ship_spawn_catchup_multiplier=float(hook_dict.get("ShipSpawnCatchupMultiplier", 1.0)),
            ship_spawn_ramp_ticks=int(hook_dict.get("ShipSpawnRampTicks", 7)),
            ship_spawn_ramp_decay=float(hook_dict.get("ShipSpawnRampDecay", 0.56)),
            ship_spawn_settled_push_scale=float(hook_dict.get("ShipSpawnSettledPushScale", 0.0)),
            ship_spawn_forward_lead=float(hook_dict.get("ShipSpawnForwardLead", 1.70)),
        )


@dataclass
class ShipState:
    """Mutable state of a single active or abandoned ship."""

    ship_id: int
    x: float
    y: float
    orig_x: float
    orig_y: float
    vx: float
    vy: float
    angle: float = 0.0
    orig_angle: float = 0.0
    angular_velocity: float = 0.0
    angle_movement: float = 0.0
    thrust_amount: float = 0.0
    def_time_ms: int = 1000
    spawn_ticks_remaining: int = 0
    flock_vx: float = 0.0
    flock_vy: float = 0.0
    pending_flock_vx: float = 0.0
    pending_flock_vy: float = 0.0
    abandoned: bool = False
    mode: int = 0
    is_dirty: bool = False

    def copy(self) -> ShipState:
        return ShipState(**self.__dict__)


@dataclass
class FleetState:
    """Complete mutable state of a simulated fleet and its abandoned ships."""

    time_ms: int
    fleet_angle: float = 0.0
    fleet_turn_sign: float = 1.0
    fleet_center_x: float = 0.0
    fleet_center_y: float = 0.0
    fleet_mom_x: float = 0.0
    fleet_mom_y: float = 0.0
    boost_until: int = 0
    boost_until2: int = 0
    boost_start_time: int = 0
    boost_cooldown_time: int = 0
    boost_cooldown_start: int = 0
    boost_angle: float = 0.0
    burden: float = 0.0
    next_id: int = 1000
    ships: list[ShipState] = field(default_factory=list)
    abandoned_ships: list[ShipState] = field(default_factory=list)

    def copy(self) -> FleetState:
        return FleetState(
            time_ms=self.time_ms,
            fleet_angle=self.fleet_angle,
            fleet_turn_sign=self.fleet_turn_sign,
            fleet_center_x=self.fleet_center_x,
            fleet_center_y=self.fleet_center_y,
            fleet_mom_x=self.fleet_mom_x,
            fleet_mom_y=self.fleet_mom_y,
            boost_until=self.boost_until,
            boost_until2=self.boost_until2,
            boost_start_time=self.boost_start_time,
            boost_cooldown_time=self.boost_cooldown_time,
            boost_cooldown_start=self.boost_cooldown_start,
            boost_angle=self.boost_angle,
            burden=self.burden,
            next_id=self.next_id,
            ships=[s.copy() for s in self.ships],
            abandoned_ships=[s.copy() for s in self.abandoned_ships],
        )


@dataclass
class TickControl:
    """Player input driving one simulation tick transition."""

    aim_target_x: float = 0.0
    aim_target_y: float = 0.0
    boost: bool = False
    shoot: bool = False
    add_ships: int = 0
