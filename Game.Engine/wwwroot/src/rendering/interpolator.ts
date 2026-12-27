/**
 * @file Kinematic interpolation and angular dead-reckoning projection service.
 * @module rendering/interpolator
 *
 * @remarks
 * Performs authoritative dead reckoning between network snapshot intervals:
 * - Computes forward linear motion from momentum: $\mathbf{x}(t) = \mathbf{x}_0 + \mathbf{v} \cdot \Delta t$.
 * - Computes forward rotational angle: $\theta(t) = \theta_0 + \omega \cdot \Delta t$.
 * - Applies shortest-arc angle spherical interpolation (slerp) for smooth turns.
 */

import { Vector2 } from "../math/vector2";

/**
 * Tuning constants for exponential error-offset smoothing on snapshot reconciliation.
 */
export const INTERPOLATOR_CONSTANTS = {
  /** Exponential decay time constant (ms) for positional reconciliation error. */
  POSITION_ERROR_TAU_MS: 55,
  /** Exponential decay time constant (ms) for angular reconciliation error. */
  ANGLE_ERROR_TAU_MS: 40,
  /** Maximum positional discrepancy (World units) to smooth; larger jumps snap immediately. */
  MAX_SMOOTH_ERROR_DISTANCE: 250,
  /** Cutoff duration (ms) beyond ~8 time constants where decay is negligible. */
  ERROR_CUTOFF_MS: 450,
} as const;

/**
 * Projected 2D spatial point with heading angle in radians.
 */
export interface ProjectedPoint {
  /** Projected X coordinate in World pixels. */
  x: number;
  /** Projected Y coordinate in World pixels. */
  y: number;
  /** Projected heading angle in radians. */
  Angle: number;
}

/**
 * Contract for entity state objects that can undergo kinematic dead-reckoning.
 */
export interface InterpolableObject {
  /** Timestamp when kinematic parameters were defined in milliseconds. */
  DefinitionTime: number;
  /** Heading angle at definition time in radians. */
  OriginalAngle: number;
  /** Angular velocity in radians per millisecond. */
  AngularVelocity: number;
  /** Position at definition time in World units. */
  OriginalPosition: { x: number; y: number };
  /** Velocity vector in World units per millisecond. */
  Momentum: { x: number; y: number };
  /** Current interpolated angle in radians. */
  Angle?: number;
  /** Current interpolated position vector. */
  Position?: Vector2 | { x: number; y: number };
  /** Reused projection container. */
  projectedPoint?: ProjectedPoint;
  /** Previous frame snapshot for smoothing. */
  previous?:
    | {
        Position?: Vector2 | { x: number; y: number };
        Angle?: number;
        obsolete?: number;
      }
    | false;
  /** Residual position error (World units) captured when a new snapshot arrives. */
  errorOffset?: { x: number; y: number };
  /** Residual shortest-arc angular error (radians) captured when a new snapshot arrives. */
  errorAngle?: number;
  /** Authoritative timestamp (ms) when `errorOffset`/`errorAngle` was recorded. */
  errorStartTime?: number;
}

/**
 * Dead-reckoning and interpolation projection calculator.
 */
export class Interpolator {
  /**
   * Constructs an Interpolator service.
   *
   * @param _settings - Optional interpolator configuration settings.
   */
  constructor(_settings: Record<string, unknown> = {}) {}

  /**
   * Computes the signed shortest angular distance between two radian angles.
   *
   * @param a0 - Source angle in radians.
   * @param a1 - Target angle in radians.
   * @returns Shortest signed angular displacement in radians $[-\pi, \pi]$.
   */
  shortAngleDist(a0: number, a1: number): number {
    const max = Math.PI * 2;
    const da = (a1 - a0) % max;
    return ((2 * da) % max) - da;
  }

  /**
   * Performs shortest-arc linear interpolation between two angles in radians.
   *
   * @param a0 - Source angle in radians.
   * @param a1 - Target angle in radians.
   * @param t - Interpolation alpha factor $[0.0, 1.0]$.
   * @returns Interpolated angle in radians.
   */
  angleLerp(a0: number, a1: number, t: number): number {
    return a0 + this.shortAngleDist(a0, a1) * t;
  }

  /**
   * Standard linear interpolation between two scalar numbers clamped to $[0.0, 1.0]$.
   *
   * @param value1 - Start scalar.
   * @param value2 - End scalar.
   * @param amount - Interpolation factor.
   * @returns Interpolated scalar.
   */
  lerp(value1: number, value2: number, amount: number): number {
    amount = amount < 0 ? 0 : amount;
    amount = amount > 1 ? 1 : amount;
    return value1 + (value2 - value1) * amount;
  }

  /**
   * Projects an entity forward in time from its definition timestamp using linear momentum and angular velocity,
   * applying pure idempotent exponential error decay from the last snapshot reconciliation.
   *
   * @remarks
   * Safe to invoke multiple times per frame for the same entity (e.g. from `Renderer`, `Flag`, and `Leaderboard`)
   * because decay is computed strictly as a function of `time - object.errorStartTime`.
   *
   * @param object - Kinematic entity data model.
   * @param time - Authoritative render timestamp in milliseconds.
   * @returns Projected world coordinate and angle.
   */
  projectObject(object: InterpolableObject, time: number): ProjectedPoint {
    const timeShift = time - object.DefinitionTime;
    const rawAngle = object.OriginalAngle + timeShift * object.AngularVelocity;
    const rawX = object.OriginalPosition.x + timeShift * object.Momentum.x;
    const rawY = object.OriginalPosition.y + timeShift * object.Momentum.y;

    let posX = rawX;
    let posY = rawY;
    let angle = rawAngle;

    if (object.errorStartTime !== undefined) {
      const elapsed = Math.max(0, time - object.errorStartTime);
      if (elapsed < INTERPOLATOR_CONSTANTS.ERROR_CUTOFF_MS) {
        if (
          object.errorOffset &&
          (object.errorOffset.x !== 0 || object.errorOffset.y !== 0)
        ) {
          const posDecay = Math.exp(
            -elapsed / INTERPOLATOR_CONSTANTS.POSITION_ERROR_TAU_MS,
          );
          posX += object.errorOffset.x * posDecay;
          posY += object.errorOffset.y * posDecay;
        }
        if (object.errorAngle) {
          const angleDecay = Math.exp(
            -elapsed / INTERPOLATOR_CONSTANTS.ANGLE_ERROR_TAU_MS,
          );
          angle += object.errorAngle * angleDecay;
        }
      }
    }

    object.Angle = angle;

    if (object.Position) {
      object.Position.x = posX;
      object.Position.y = posY;
    } else {
      object.Position = new Vector2(posX, posY);
    }

    if (!object.projectedPoint) {
      object.projectedPoint = { x: 0, y: 0, Angle: 0 };
    }

    object.projectedPoint.x = posX;
    object.projectedPoint.y = posY;
    object.projectedPoint.Angle = angle;
    return object.projectedPoint;
  }

  /**
   * Records the positional and angular reconciliation offset between an entity's previous visual
   * state and its newly updated raw kinematic projection so sudden velocity/heading changes
   * decay smoothly instead of teleporting.
   *
   * @param object - Kinematic entity whose server snapshot fields have already been updated.
   * @param prevX - Previous visual X coordinate in World units before the snapshot update.
   * @param prevY - Previous visual Y coordinate in World units before the snapshot update.
   * @param prevAngle - Previous visual heading angle in radians before the snapshot update.
   * @param time - Authoritative client time (ms) at snapshot application.
   */
  reconcileSnapshot(
    object: InterpolableObject,
    prevX: number,
    prevY: number,
    prevAngle: number,
    time: number,
  ): void {
    const timeShift = time - object.DefinitionTime;
    const newRawX = object.OriginalPosition.x + timeShift * object.Momentum.x;
    const newRawY = object.OriginalPosition.y + timeShift * object.Momentum.y;
    const newRawAngle =
      object.OriginalAngle + timeShift * object.AngularVelocity;

    const errX = prevX - newRawX;
    const errY = prevY - newRawY;
    const maxDist = INTERPOLATOR_CONSTANTS.MAX_SMOOTH_ERROR_DISTANCE;

    if (!object.errorOffset) {
      object.errorOffset = { x: 0, y: 0 };
    }
    if (errX * errX + errY * errY <= maxDist * maxDist) {
      object.errorOffset.x = errX;
      object.errorOffset.y = errY;
    } else {
      object.errorOffset.x = 0;
      object.errorOffset.y = 0;
    }

    object.errorAngle = this.shortAngleDist(newRawAngle, prevAngle);
    object.errorStartTime = time;
  }
}
