"""Immutable configuration and mutable fleet/ship state models for simulation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


def _default_base_thrust() -> list[float]:
    return [
        0.000,
        13.600, 11.799, 10.857, 10.236, 9.778, 9.419, 9.126, 8.880, 8.668, 8.483,
        8.319, 8.172, 8.038, 7.917, 7.806, 7.704, 7.608, 7.520, 7.437, 7.359,
        7.285, 7.217, 7.151, 7.089, 7.030, 6.974, 6.920, 6.869, 6.819, 6.772,
        6.727, 6.683, 6.641, 6.601, 6.562, 6.524, 6.487, 6.452, 6.418, 6.384,
        6.352, 6.321, 6.290, 6.261, 6.232, 6.204, 6.177, 6.150, 6.124, 6.099,
        6.074, 6.050, 6.026, 6.003, 5.981, 5.959, 5.937, 5.916, 5.895, 5.875,
        5.855, 5.836, 5.817, 5.798, 5.780, 5.761, 5.744, 5.726, 5.709, 5.692,
        5.676, 5.660, 5.644, 5.628, 5.612, 5.597, 5.582, 5.567, 5.553, 5.539,
        5.525, 5.511, 5.497, 5.484, 5.470, 5.457, 5.444, 5.432, 5.419, 5.407,
        5.394, 5.382, 5.370, 5.359, 5.347, 5.335, 5.324, 5.312, 5.300, 5.289,
    ]


@dataclass
class HookConfig:
    """Typed Python mirror of `Game.API.Common.Models.Hook`."""

    step_time: int = 40
    world_size: int = 1500
    base_thrust: list[float] = field(default_factory=_default_base_thrust)
    base_thrust_converter: float = 0.0024
    max_momentum_coefficient: float = 6.5
    turn_rate: float = 0.1393
    speed_dip: float = 0.4036
    boost_turn_rate: float = 0.0497
    boost_peak_base: float = 40.12
    boost_peak_slope: float = 5.00
    boost_cooldown_time_m: float = 14.0
    boost_cooldown_time_b: float = 1080.0
    boost_speed: float = 0.0
    boost_duration: int = 1000
    boost_duration2: int = 1000
    drag_abandoned: float = 0.98
    abandon_noise_velocity: float = 0.030
    abandon_noise_rotation: float = 0.0004
    flock_solid_diameter: float = 18.0
    flock_push_stiffness: float = 0.50
    flock_cohesion_distance: float = 60.0
    flock_cohesion_weight: float = 0.003
    flock_relaxation_iterations: int = 2
    flock_velocity_coupling: float = 1.0
    flock_velocity_damping: float = 0.30
    flock_max_impulse_ratio: float = 0.40
    flock_cursor_compaction_radius: float = 37.5
    flock_cursor_pull_strength: float = 0.25
    flock_steering_fade_radius: float = 62.5
    flock_max_convergence_angle: float = 0.08
    ship_add_radius: int = 3
    ship_add_momentum_multiplier: float = 0.05
    ship_spawn_catchup_multiplier: float = 1.0
    ship_spawn_ramp_ticks: int = 7
    ship_spawn_ramp_decay: float = 0.56
    ship_spawn_settled_push_scale: float = 0.0
    ship_spawn_forward_lead: float = 1.70
    ship_size: int = 10

    @classmethod
    def from_csharp_hook(cls, hook_dict: Mapping[str, Any]) -> HookConfig:
        """Constructs a `HookConfig` directly from `Game.Engine --dump-default-hook` JSON."""
        return cls(
            step_time=int(hook_dict.get("StepTime", 40)),
            world_size=int(hook_dict.get("WorldSize", 1500)),
            base_thrust=[float(x) for x in hook_dict.get("BaseThrust", _default_base_thrust())],
            base_thrust_converter=float(hook_dict.get("BaseThrustConverter", 0.0024)),
            max_momentum_coefficient=float(hook_dict.get("MaxMomentumCoefficient", 6.5)),
            turn_rate=float(hook_dict.get("TurnRate", 0.1393)),
            speed_dip=float(hook_dict.get("SpeedDip", 0.4036)),
            boost_turn_rate=float(hook_dict.get("BoostTurnRate", 0.0497)),
            boost_peak_base=float(hook_dict.get("BoostPeakBase", 40.12)),
            boost_peak_slope=float(hook_dict.get("BoostPeakSlope", 5.00)),
            boost_cooldown_time_m=float(hook_dict.get("BoostCooldownTimeM", 14.0)),
            boost_cooldown_time_b=float(hook_dict.get("BoostCooldownTimeB", 1080.0)),
            boost_speed=float(hook_dict.get("BoostSpeed", 0.0)),
            boost_duration=int(hook_dict.get("BoostDuration", 1000)),
            boost_duration2=int(hook_dict.get("BoostDuration2", 1000)),
            drag_abandoned=float(hook_dict.get("DragAbandoned", 0.98)),
            abandon_noise_velocity=float(hook_dict.get("AbandonNoiseVelocity", 0.030)),
            abandon_noise_rotation=float(hook_dict.get("AbandonNoiseRotation", 0.0004)),
            flock_solid_diameter=float(hook_dict.get("FlockSolidDiameter", 18.0)),
            flock_push_stiffness=float(hook_dict.get("FlockPushStiffness", 0.50)),
            flock_cohesion_distance=float(hook_dict.get("FlockCohesionDistance", 60.0)),
            flock_cohesion_weight=float(hook_dict.get("FlockCohesionWeight", 0.003)),
            flock_relaxation_iterations=int(hook_dict.get("FlockRelaxationIterations", 2)),
            flock_velocity_coupling=float(hook_dict.get("FlockVelocityCoupling", 1.0)),
            flock_velocity_damping=float(hook_dict.get("FlockVelocityDamping", 0.30)),
            flock_max_impulse_ratio=float(hook_dict.get("FlockMaxImpulseRatio", 0.40)),
            flock_cursor_compaction_radius=float(hook_dict.get("FlockCursorCompactionRadius", 37.5)),
            flock_cursor_pull_strength=float(hook_dict.get("FlockCursorPullStrength", 0.25)),
            flock_steering_fade_radius=float(hook_dict.get("FlockSteeringFadeRadius", 62.5)),
            flock_max_convergence_angle=float(hook_dict.get("FlockMaxConvergenceAngle", 0.08)),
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
