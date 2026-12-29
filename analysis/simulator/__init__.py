"""Composable multi-body physics simulator mirroring Game.Engine lifecycle order."""

from .components import (
    BoostSplitComponent,
    ContinuousSpringDamperFlocking,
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
from .engine import FleetSimulator, make_remake_mirror_simulator
from .state import FleetState, HookConfig, ShipState, TickControl

__all__ = [
    "HookConfig",
    "ShipState",
    "FleetState",
    "TickControl",
    "SteeringComponent",
    "PropulsionComponent",
    "BoostSplitComponent",
    "FlockingComponent",
    "LifecycleComponent",
    "RemakeSteering",
    "RemakePropulsion",
    "RemakeBoostSplit",
    "RemakePositionPBDFlocking",
    "VelocityCoupledXPBDFlocking",
    "ContinuousSpringDamperFlocking",
    "RemakeAddShipLifecycle",
    "FleetSimulator",
    "make_remake_mirror_simulator",
]
