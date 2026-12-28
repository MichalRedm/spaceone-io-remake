/**
 * @file Boost trail and projectile particle controller with group lag compensation and lifetime fading.
 * @module models/groupParticle
 *
 * @remarks
 * Custom `particles.Particle` subclass that synchronizes position with the owning `RenderedObject`
 * (for boost trail lag compensation) and applies lifecycle alpha corrections for boost and bullet fade-in/fade-out curves.
 */

import * as particles from "pixi-particles";
import { WorldConfig } from "./worldConfig";
import type { RenderedObject } from "./renderedObject";

/** Time window in milliseconds over which a bullet/laser particle fades in at spawn (Option A fast ramp). */
const BULLET_FADE_IN_MS = 60;
/** Time window in milliseconds over which a bullet/laser particle fades out before expiry. */
const BULLET_FADE_OUT_MS = 120;

let _currentFrameTime = 0;

/**
 * Sets the cached frame timestamp in milliseconds for all particle simulations in the current frame.
 *
 * @param time - Current wall-clock time from `performance.now()`.
 */
export function setParticleFrameTime(time: number): void {
  _currentFrameTime = time;
}

/**
 * Retrieves the cached frame timestamp, falling back to `performance.now()` if unset.
 */
export function getParticleFrameTime(): number {
  return _currentFrameTime > 0 ? _currentFrameTime : performance.now();
}

/**
 * Group-aware particle controller.
 *
 * @remarks
 * Boost particles lag-compensate their position with the parent ship's frame delta (`positionDelta`),
 * and bullet/laser particles apply a smooth fade-in + fade-out alpha curve based on the projectile's remaining lifetime.
 */
export class GroupParticle extends particles.Particle {
  /** Optional reference to server body state for size scaling. */
  body: unknown;
  /** Owning visual controller instance. */
  renderedObject?: RenderedObject;
  /** Whether this particle belongs to an active thruster/boost emitter. */
  isBoostParticle: boolean;
  /** Precomputed boolean indicating if this particle belongs to a bullet or laser projectile. */
  isBulletOrLaser: boolean;

  // Fast-path cached linear interpolation parameters (zero acceleration / zero rotSpeed / no ease / constant color).
  private _useFastPath = false;
  private _dirX = 0;
  private _dirY = 0;
  private _startAlpha = 1;
  private _deltaAlpha = 0;
  private _startScale = 1;
  private _deltaScale = 0;
  private _startSpeed = 0;
  private _deltaSpeed = 0;

  /**
   * Constructs a GroupParticle instance rendered directly inside `FastParticleContainer`
   * (bypassing `pixi-layers` per-particle sorting).
   *
   * @param emitter - Parent Pixi particle emitter.
   */
  constructor(emitter: particles.Emitter) {
    super(emitter);
    this.isBoostParticle = false;
    this.isBulletOrLaser = false;
    this._syncEmitterMetadata();
  }

  private _syncEmitterMetadata(): void {
    const emitterAny = this.emitter as unknown as {
      renderedObject?: RenderedObject;
      textureDefinition?: { emitter?: string };
      emitterAnimType?: number;
    };
    this.renderedObject = emitterAny.renderedObject;
    this.body = emitterAny.renderedObject?.body;

    if (emitterAny.emitterAnimType !== undefined) {
      this.isBoostParticle = emitterAny.emitterAnimType === 1;
      this.isBulletOrLaser = emitterAny.emitterAnimType === 2;
    } else {
      const emitterKey = String(emitterAny.textureDefinition?.emitter ?? "");
      this.isBoostParticle = emitterKey.startsWith("boost");
      const spriteStr = String(
        (this.body as { Sprite?: string })?.Sprite ?? "",
      );
      this.isBulletOrLaser =
        spriteStr.startsWith("bullet") || spriteStr.startsWith("laser");
    }
  }

  /**
   * Initializes particle kinematics, refreshes pooled emitter ownership references,
   * and caches linear fast-path constants when acceleration, rotation speed, ease,
   * and color gradients are absent.
   */
  override init(): void {
    this._syncEmitterMetadata();
    super.init();

    const p = this as unknown as {
      ease: unknown;
      rotationSpeed: number;
      rotationAcceleration: number;
      _doAlpha: boolean;
      _doScale: boolean;
      _doSpeed: boolean;
      _doColor: boolean;
      _doAcceleration: boolean;
      alphaList: {
        current: {
          value: number;
          next: { value: number; time: number } | null;
        };
        ease: unknown;
      };
      scaleList: {
        current: {
          value: number;
          next: { value: number; time: number } | null;
        };
        ease: unknown;
      };
      speedList: {
        current: {
          value: number;
          next: { value: number; time: number } | null;
        };
        ease: unknown;
      };
      velocity: { x: number; y: number };
    };

    const aNext = p.alphaList.current?.next ?? null;
    const scNext = p.scaleList.current?.next ?? null;
    const spNext = p.speedList.current?.next ?? null;

    const canUseFastPath =
      !p.ease &&
      !p._doColor &&
      !p._doAcceleration &&
      p.rotationSpeed === 0 &&
      p.rotationAcceleration === 0 &&
      (!p._doAlpha ||
        (aNext !== null && aNext.time >= 1 && !p.alphaList.ease)) &&
      (!p._doScale ||
        (scNext !== null && scNext.time >= 1 && !p.scaleList.ease)) &&
      (!p._doSpeed ||
        (spNext !== null && spNext.time >= 1 && !p.speedList.ease));

    this._useFastPath = canUseFastPath;
    if (canUseFastPath) {
      if (p._doAlpha && aNext) {
        this._startAlpha = p.alphaList.current.value;
        this._deltaAlpha = aNext.value - this._startAlpha;
      }
      if (p._doScale && scNext) {
        this._startScale = p.scaleList.current.value;
        this._deltaScale = scNext.value - this._startScale;
      }
      if (p._doSpeed && spNext) {
        this._startSpeed = p.speedList.current.value;
        this._deltaSpeed = spNext.value - this._startSpeed;
        const vx = p.velocity.x;
        const vy = p.velocity.y;
        const len = Math.sqrt(vx * vx + vy * vy);
        if (len > 0) {
          this._dirX = vx / len;
          this._dirY = vy / len;
        } else {
          this._dirX = 0;
          this._dirY = 0;
        }
      }
    }
  }

  /**
   * Updates particle kinematic position, boost lag compensation, and lifetime alpha modulation.
   *
   * @param delta - Frame elapsed time factor in seconds.
   * @returns Normalized particle age ratio $[0.0, 1.0]$, or `-1` if expired.
   */
  override update(delta: number): number {
    const ro = this.renderedObject;

    // --- Boost trail position lag compensation ---
    if (this.isBoostParticle && ro?.positionDelta) {
      this.position.x += ro.positionDelta.x;
      this.position.y += ro.positionDelta.y;
    }

    // --- Body-size scale multiplier ---
    const bodySize = (this.body as { Size?: number })?.Size;
    const scaleMult =
      this.body && bodySize && !this.isBulletOrLaser
        ? Math.max(0.5, bodySize / 50.0)
        : 1.0;
    this.scaleMultiplier = scaleMult;

    let ret: number;
    if (this._useFastPath) {
      const p = this as unknown as {
        age: number;
        maxLife: number;
        _oneOverLife: number;
        _doAlpha: boolean;
        _doScale: boolean;
        _doNormalMovement: boolean;
        _doSpeed: boolean;
        speedMultiplier: number;
        velocity: { x: number; y: number };
      };

      p.age += delta;
      if (p.age >= p.maxLife || p.age < 0) {
        this.kill();
        return -1;
      }

      const lerp = p.age * p._oneOverLife;

      if (p._doAlpha) {
        this.alpha = this._startAlpha + this._deltaAlpha * lerp;
      }
      if (p._doScale) {
        const s = (this._startScale + this._deltaScale * lerp) * scaleMult;
        this.scale.x = s;
        this.scale.y = s;
      }
      if (p._doNormalMovement) {
        if (p._doSpeed) {
          const speed =
            (this._startSpeed + this._deltaSpeed * lerp) * p.speedMultiplier;
          this.position.x += this._dirX * speed * delta;
          this.position.y += this._dirY * speed * delta;
        } else {
          this.position.x += p.velocity.x * delta;
          this.position.y += p.velocity.y * delta;
        }
      }
      ret = lerp;
    } else {
      ret = super.update(delta);
      if (ret === -1) return -1;
    }

    const now = getParticleFrameTime();

    // --- Boost particle phase-3 alpha fade ---
    if (this.isBoostParticle && ro) {
      if (!ro.isBoosting) {
        this.alpha = 0.0;
      } else {
        const boostElapsed = now - ro.boostStartTime;
        if (boostElapsed >= WorldConfig.boostPhase2BurnMs) {
          const phase3Elapsed = boostElapsed - WorldConfig.boostPhase2BurnMs;
          const phase3Progress = Math.min(
            1.0,
            Math.max(0.0, phase3Elapsed / WorldConfig.boostPhase3DurationMs),
          );
          this.alpha *= 1.0 - phase3Progress;
        }
      }
    }

    // --- Bullet/laser fade-in + fade-out alpha curve ---
    if (ro && this.isBulletOrLaser) {
      const age = now - ro.spawnTime;
      const remaining = ro.bulletLifetime - age;
      const fadeIn = Math.min(1.0, age / BULLET_FADE_IN_MS);
      const fadeOut =
        remaining < BULLET_FADE_OUT_MS
          ? Math.max(0.0, remaining / BULLET_FADE_OUT_MS)
          : 1.0;
      this.alpha *= fadeIn * fadeOut;
    }

    return ret;
  }
}
