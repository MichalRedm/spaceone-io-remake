"""
Deterministic tick runner mirroring `Game.Engine/Core/World.cs` `StepAt()` lifecycle order:
  1. Project(time_ms)
  2. Fleet.Think(): Boost trigger -> FleetCenter/Momentum -> Flocking.Relaxation -> Steering
  3. Ship.Think(): Propulsion & abandoned drag
  4. CreateDestroy(): EarnedShips -> AddShip()
  5. UpdateDirtyBodies(): commit anchor (OriginalPosition, OriginalAngle, DefinitionTime)
"""

from __future__ import annotations

from dataclasses import dataclass

from .components import (
    BoostSplitComponent,
    FlockingComponent,
    LifecycleComponent,
    PropulsionComponent,
    RemakeAddShipLifecycle,
    RemakeBoostSplit,
    RemakePositionPBDFlocking,
    RemakePropulsion,
    RemakeSteering,
    SteeringComponent,
    VelocityCoupledXPBDFlocking,
)
from .state import FleetState, HookConfig, TickControl


@dataclass
class FleetSimulator:
    """Composable single-fleet simulator supporting drop-in physics component swaps."""

    steering: SteeringComponent
    propulsion: PropulsionComponent
    boost_split: BoostSplitComponent
    flocking: FlockingComponent
    lifecycle: LifecycleComponent
    post_project_velocity_coupled: bool = False

    def step(self, state: FleetState, ctrl: TickControl, hook: HookConfig) -> FleetState:
        """Advances `state` by one fixed timestep (`hook.step_time` ms) and returns the new state."""
        nxt = state.copy()
        step_ms = int(hook.step_time if hook.step_time > 0 else 40)
        sim_time = nxt.time_ms + step_ms
        nxt.time_ms = sim_time

        # 1. RebuildDynamicIndex / Body.Project(Time)
        pre_proj_pos: dict[int, tuple[float, float]] = {}
        for s in nxt.ships:
            pre_proj_pos[s.ship_id] = (s.x, s.y)
            if s.def_time_ms == 0:
                s.def_time_ms = sim_time
            dt = float(sim_time - s.def_time_ms)
            s.x = s.orig_x + s.vx * dt
            s.y = s.orig_y + s.vy * dt
            s.angle = s.orig_angle + s.angular_velocity * dt

        for s in nxt.abandoned_ships:
            if s.def_time_ms == 0:
                s.def_time_ms = sim_time
            dt = float(sim_time - s.def_time_ms)
            s.x = s.orig_x + s.vx * dt
            s.y = s.orig_y + s.vy * dt
            s.angle = s.orig_angle + s.angular_velocity * dt

        # 2. Fleet.Think()
        is_boosting, _ = self.boost_split.handle_trigger(nxt, ctrl, hook)
        if nxt.ships:
            n = len(nxt.ships)
            nxt.fleet_center_x = sum(s.x for s in nxt.ships) / n
            nxt.fleet_center_y = sum(s.y for s in nxt.ships) / n
            nxt.fleet_mom_x = sum(s.vx for s in nxt.ships) / n
            nxt.fleet_mom_y = sum(s.vy for s in nxt.ships) / n
        else:
            nxt.fleet_center_x = 0.0
            nxt.fleet_center_y = 0.0
            nxt.fleet_mom_x = 0.0
            nxt.fleet_mom_y = 0.0

        if not self.post_project_velocity_coupled:
            # Exact Game.Engine order: Flocking.Relaxation -> Steering -> Propulsion
            self.flocking.apply(nxt, ctrl, hook)
            self.steering.apply(nxt, ctrl, hook, is_boosting)

            # 3. Ship.Think() re-evaluates `World.Time < Fleet.BoostUntil`, which is TRUE immediately
            # on the boost activation tick (unlike Fleet.Think()'s pre-trigger local `isBoosting`).
            ship_is_boosting = nxt.time_ms < nxt.boost_until
            self.propulsion.apply(nxt, hook, ship_is_boosting)
            self.boost_split.step_abandoned(nxt, hook)
        else:
            # Velocity-coupled experimental models: compute base propulsion first, then apply
            # swarm velocity impulses so repulsion/damping/cohesion are NOT overwritten by propulsion,
            # and perform a single semi-implicit Euler integration `x = pre + v * dt`.
            self.steering.apply(nxt, ctrl, hook, is_boosting)
            ship_is_boosting = nxt.time_ms < nxt.boost_until
            self.propulsion.apply(nxt, hook, ship_is_boosting)
            self.boost_split.step_abandoned(nxt, hook)

            dt_f = float(step_ms)
            for s in nxt.ships:
                px, py = pre_proj_pos.get(s.ship_id, (s.x, s.y))
                s.x = px + s.vx * dt_f
                s.y = py + s.vy * dt_f

            if nxt.ships:
                n = len(nxt.ships)
                nxt.fleet_center_x = sum(s.x for s in nxt.ships) / n
                nxt.fleet_center_y = sum(s.y for s in nxt.ships) / n
                nxt.fleet_mom_x = sum(s.vx for s in nxt.ships) / n
                nxt.fleet_mom_y = sum(s.vy for s in nxt.ships) / n

            self.flocking.apply(nxt, ctrl, hook)

            for s in nxt.ships:
                px, py = pre_proj_pos.get(s.ship_id, (s.x, s.y))
                s.x = px + s.vx * dt_f
                s.y = py + s.vy * dt_f
                s.is_dirty = True

        # 4. CreateDestroy()
        if ctrl.add_ships > 0:
            self.lifecycle.spawn_new(nxt, ctrl.add_ships, hook)

        # 5. UpdateDirtyBodies()
        for s in nxt.ships:
            if s.is_dirty:
                s.def_time_ms = sim_time
                s.orig_x = s.x
                s.orig_y = s.y
                s.orig_angle = s.angle
                s.is_dirty = False

        for s in nxt.abandoned_ships:
            if s.is_dirty:
                s.def_time_ms = sim_time
                s.orig_x = s.x
                s.orig_y = s.y
                s.orig_angle = s.angle
                s.is_dirty = False

        return nxt


def make_remake_mirror_simulator(
    flocking: FlockingComponent | None = None,
) -> FleetSimulator:
    """Builds the exact Remake mirror simulator (or substitutes an experimental `flocking` law)."""
    flock = flocking if flocking is not None else RemakePositionPBDFlocking()
    vel_coupled = not isinstance(flock, RemakePositionPBDFlocking)
    return FleetSimulator(
        steering=RemakeSteering(),
        propulsion=RemakePropulsion(),
        boost_split=RemakeBoostSplit(),
        flocking=flock,
        lifecycle=RemakeAddShipLifecycle(),
        post_project_velocity_coupled=vel_coupled,
    )
