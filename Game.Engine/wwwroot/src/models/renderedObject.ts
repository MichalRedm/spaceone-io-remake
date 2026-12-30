/**
 * @file Base entity visual controller (Facade / View Controller) for cached world objects.
 * @module models/renderedObject
 *
 * @remarks
 * `RenderedObject` is the primary display object lifecycle manager:
 * - Owns and manages PIXI.Sprite, AnimatedSprite, and Emitter layers in the scene graph.
 * - Ingests server snapshot updates (`update`) and tracks boost, invulnerability, and decay timings.
 * - Delegates per-frame kinematic transforms and alpha curves to `SpriteAnimator`.
 * - Delegates texture asset lookup to `TextureLoader`.
 */

import * as PIXI from "pixi.js";
import "pixi-layers";
import * as particles from "pixi-particles";
import { CustomContainer } from "../rendering/customContainer";
import type { Camera } from "../rendering/camera";
import { WorldConfig } from "./worldConfig";
import type { BodyState } from "./cache";
import type { Interpolator, ProjectedPoint } from "../rendering/interpolator";
import {
  SpriteAnimator,
  LayerAnimType,
  groupBoostTimes,
  groupInvulnerableTimes,
  groupBulletData,
  pruneStaticState,
  type AnimationContext,
} from "./spriteAnimator";
import { TextureLoader } from "./textureLoader";
import { getDefaultTextureMapRules } from "./textureMap";
import { getDefaultSpriteModeMapRules } from "./spriteModeMap";
import { Settings } from "../ui/settings";
import { GameAudio } from "../audio/gameAudio";
import {
  calculateScaleWithHeight,
  preloadAllGameTextures,
} from "../rendering/atlasLoader";
import { textureCache } from "./textureCache";
import {
  decodeModes,
  parseMapKey,
  type TextureDefinition,
} from "./textureUtils";

const _textureMapRules = getDefaultTextureMapRules(Settings.graphics);
const _spriteModeMapRules = getDefaultSpriteModeMapRules(Settings.graphics);

// Initialise the atlas textures once at module load time.
textureCache.initAtlases = () => {
  preloadAllGameTextures(_textureMapRules, true);
};
textureCache.initAtlases();

/** Module-level singleton used by all RenderedObject instances. */
const _loader = new TextureLoader(_textureMapRules, _spriteModeMapRules);

/** Module-level singleton for per-frame animation. */
const _animator = new SpriteAnimator();

/**
 * A PIXI.Sprite augmented with the cached metadata from its texture definition.
 * The extra fields are written once at sprite creation time and read each frame
 * by `SpriteAnimator`.
 */
export interface CustomSpriteLayer extends PIXI.Sprite {
  textureDefinition?: TextureDefinition;
  baseScale?: number;
  baseAlpha?: number;
  baseOffset?: { x: number; y: number };
  baseRotation?: number;
  zOrder?: number;
  animType?: LayerAnimType;
  isOneShotAnim?: boolean;
}

/**
 * Determines the effective rendering z-order for a sprite given the entity's
 * sprite name prefix and the group-provided z-index hint.
 */
function resolveEffectiveZ(
  spriteName: string | false,
  zIndex: number,
  layerIndex: number,
  bodyID: number,
): number {
  const spriteStr = String(spriteName || "");
  const isShip = spriteStr.startsWith("ship");
  const isBullet =
    spriteStr.startsWith("bullet") || spriteStr.startsWith("laser");
  const isFlag = spriteStr.startsWith("ctf_flag") || spriteStr.includes("flag");

  let effectiveZ = zIndex;
  if (isFlag) {
    effectiveZ = 300;
  } else if (!effectiveZ || effectiveZ === 0) {
    effectiveZ = isShip ? 200 : isBullet ? 100 : 50;
  } else {
    if (isShip && effectiveZ < 200) effectiveZ = 200;
    else if (isBullet && effectiveZ >= 200) effectiveZ = 100;
  }
  return effectiveZ + layerIndex + bodyID / 100000;
}

export class RenderedObject {
  // ── Public state (read by SpriteAnimator via AnimationContext) ─────────────
  container: CustomContainer;
  currentSpriteName: string | false;
  currentMode: number;
  currentZIndex: number;
  activeTextures: Record<string, CustomSpriteLayer>;
  activeEmitters: Record<string, particles.Emitter>;
  body?: BodyState | null;
  spriteLayers?: CustomSpriteLayer[] | false;
  emitterLayers?: particles.Emitter[] | false;
  lastTime: number;

  lastPosition: { x: number; y: number };
  positionDelta: { x: number; y: number };
  spawnTime: number;
  isBoosting: boolean;
  boostStartTime: number;
  bulletLifetime: number;
  isAbandoned: boolean;
  abandonedStartTime: number;
  isInvulnerable: boolean;
  invulnerableStartTime: number;
  private _animCtx: AnimationContext;
  private _isCulled = false;
  private _bulletLifetimeResolved = false;

  constructor(container: CustomContainer) {
    this.container = container;
    this.currentSpriteName = false;
    this.currentMode = 0;
    this.currentZIndex = 0;
    this.lastTime = 0;
    this.activeTextures = {};
    this.activeEmitters = {};
    this.lastPosition = { x: 0, y: 0 };
    this.positionDelta = { x: 0, y: 0 };
    this.spawnTime = performance.now();
    this.isBoosting = false;
    this.boostStartTime = 0;
    this.bulletLifetime = 1840;
    this.isAbandoned = false;
    this.abandonedStartTime = 0;
    this.isInvulnerable = false;
    this.invulnerableStartTime = 0;
    this._animCtx = {
      spriteLayers: false,
      emitterLayers: false,
      body: null,
      isBoosting: false,
      boostStartTime: 0,
      isInvulnerable: false,
      invulnerableStartTime: 0,
      isAbandoned: false,
      abandonedStartTime: 0,
      spawnTime: this.spawnTime,
      bulletLifetime: this.bulletLifetime,
      positionDelta: this.positionDelta,
    };
  }

  // ── Static helpers (delegated to module-level _loader / textureUtils) ───────

  /** @deprecated Import `getTextureDefinition` from `renderedObject` module instead. */
  static getTextureDefinition(
    textureName: string,
  ): ReturnType<TextureLoader["getTextureDefinition"]> {
    return _loader.getTextureDefinition(textureName);
  }

  /** @deprecated Import `loadTexture` from `renderedObject` module instead. */
  static loadTexture(
    textureDefinition: Parameters<TextureLoader["loadTexture"]>[0],
    textureName: string,
  ): ReturnType<TextureLoader["loadTexture"]> {
    return _loader.loadTexture(textureDefinition, textureName);
  }

  /** @deprecated Import `getSpriteDefinition` from `renderedObject` module instead. */
  static getSpriteDefinition(
    spriteName: string,
    additional?: string[],
  ): ReturnType<TextureLoader["getSpriteDefinition"]> {
    return _loader.getSpriteDefinition(spriteName, additional);
  }

  /** @deprecated Import `parseMapKey` from `textureUtils` module instead. */
  static parseMapKey(mapKey: string): { name: string; mapID: number } | false {
    return parseMapKey(mapKey);
  }

  /** @deprecated Import `getTextureImage` from `renderedObject` module instead. */
  static getTextureImage(textureName: string): HTMLImageElement {
    const textureDefinition = _loader.getTextureDefinition(textureName);
    if (!textureDefinition) return new Image();
    return _loader.getImageFromTextureDefinition(textureDefinition);
  }

  // ── Sprite layer management ────────────────────────────────────────────────

  getModeMap(spriteName: string | false, mode: number): string[] | false {
    if (!spriteName) return false;
    const modes = decodeModes(mode, spriteName);
    const spriteDefinition = _loader.getSpriteDefinition(spriteName, modes);
    const textures = spriteDefinition?.textures as string[] | undefined;
    return textures ?? false;
  }

  buildSpriteLayers(
    spriteName: string | false,
    mode: number,
    zIndex: number,
    precomputedLayers?: string[] | false,
  ): CustomSpriteLayer[] | false {
    const layers =
      precomputedLayers !== undefined
        ? precomputedLayers
        : this.getModeMap(spriteName, mode);
    if (!layers) return false;

    const spriteLayers: CustomSpriteLayer[] = [];

    for (let i = 0; i < layers.length; i++) {
      const textureName = layers[i];
      if (!textureName) continue;

      let spriteLayer: CustomSpriteLayer | null = null;
      if (this.activeTextures[textureName]) {
        spriteLayer = this.activeTextures[textureName];
        // Restart cached one-shot animated sprites on reuse.
        if (
          spriteLayer.isOneShotAnim &&
          !(spriteLayer as PIXI.AnimatedSprite).playing
        ) {
          (spriteLayer as PIXI.AnimatedSprite).gotoAndPlay(0);
        }
      } else {
        spriteLayer = _loader.buildSprite(
          textureName,
          String(spriteName || ""),
          this.container,
        );
      }

      if (spriteLayer !== null) {
        spriteLayer.zOrder = resolveEffectiveZ(
          spriteName,
          zIndex,
          i,
          this.body?.ID ?? 0,
        );
        spriteLayers.push(spriteLayer);
        this.activeTextures[textureName] = spriteLayer;
      }
    }

    // Destroy layers that are no longer in the active set.
    for (const key in this.activeTextures) {
      if (layers.indexOf(key) === -1) {
        const layer = this.activeTextures[key];
        if (layer) {
          layer.parent?.removeChild(layer);
          layer.destroy();
        }
        delete this.activeTextures[key];
      }
    }

    return spriteLayers;
  }

  buildEmitterLayers(
    spriteName: string | false,
    mode: number,
    zIndex: number,
    precomputedLayers?: string[] | false,
  ): particles.Emitter[] | false {
    const layers =
      precomputedLayers !== undefined
        ? precomputedLayers
        : this.getModeMap(spriteName, mode);
    if (!layers) return false;

    const emitterLayers: particles.Emitter[] = [];

    for (let i = 0; i < layers.length; i++) {
      const textureName = layers[i];
      if (!textureName) continue;

      let emitterLayer: particles.Emitter | null = null;
      if (this.activeEmitters[textureName]) {
        emitterLayer = this.activeEmitters[textureName];
      } else {
        emitterLayer = _loader.buildEmitter(textureName, this.container, this);
      }

      if (emitterLayer !== null) {
        (emitterLayer as unknown as { zOrder: number }).zOrder =
          resolveEffectiveZ(spriteName, zIndex, i, this.body?.ID ?? 0);
        emitterLayers.push(emitterLayer);
        this.activeEmitters[textureName] = emitterLayer;
      }
    }

    // Return emitters no longer in the active set to the pool.
    for (const key in this.activeEmitters) {
      if (layers.indexOf(key) === -1) {
        const layer = this.activeEmitters[key];
        if (layer) {
          _loader.releaseEmitter(layer);
        }
        delete this.activeEmitters[key];
      }
    }

    return emitterLayers;
  }

  // ── Lifecycle ──────────────────────────────────────────────────────────────

  destroy(): void {
    this.destroySprites();
  }

  destroySprites(): void {
    if (this.spriteLayers) {
      for (let i = 0; i < this.spriteLayers.length; i++) {
        const layer = this.spriteLayers[i];
        if (layer) {
          layer.parent?.removeChild(layer);
          layer.destroy();
        }
      }
      this.spriteLayers = false;
      this.activeTextures = {};
    }

    if (this.emitterLayers) {
      for (let i = 0; i < this.emitterLayers.length; i++) {
        const layer = this.emitterLayers[i];
        if (layer) {
          _loader.releaseEmitter(layer);
        }
      }
      this.emitterLayers = false;
      this.activeEmitters = {};
    }
  }

  refreshSprite(): void {
    this.setSprite(
      this.currentSpriteName,
      this.currentMode,
      this.currentZIndex,
      true,
    );
  }

  setSprite(
    spriteName: string | false,
    mode: number,
    zIndex: number,
    reload = false,
  ): void {
    if (
      reload ||
      spriteName !== this.currentSpriteName ||
      mode !== this.currentMode ||
      zIndex !== this.currentZIndex
    ) {
      const spriteStr = String(spriteName || "");
      const isAb =
        spriteStr.startsWith("ship_ab") ||
        (Array.isArray(mode) && (mode as unknown as string[]).includes("ab"));
      if (isAb && !this.isAbandoned) {
        this.isAbandoned = true;
        this.abandonedStartTime = performance.now();
      }
      if (spriteName !== this.currentSpriteName) {
        this._bulletLifetimeResolved = false;
      }

      this.currentSpriteName = spriteName;
      this.currentMode = mode;
      this.currentZIndex = zIndex;

      if (reload) this.destroySprites();

      const modes = spriteName ? decodeModes(mode, spriteStr) : [];
      const layers: string[] | false = spriteName
        ? ((_loader.getSpriteDefinition(spriteStr, modes)?.textures as
            string[] | undefined) ?? false)
        : false;

      this.spriteLayers = this.buildSpriteLayers(
        spriteName,
        mode,
        zIndex,
        layers,
      );

      const entityParent = this.container.entityContainer ?? this.container;
      if (this.spriteLayers && this.spriteLayers.length) {
        for (let i = 0; i < this.spriteLayers.length; i++) {
          const layer = this.spriteLayers[i];
          if (layer) {
            if (this._isCulled && layer.visible) {
              layer.visible = false;
            }
            if (!layer.parent) {
              entityParent.addChild(layer);
            }
          }
        }
      }

      const hasEmitters =
        Boolean(spriteName) && _loader.spriteHasEmitters(spriteStr, modes);
      if (hasEmitters || Object.keys(this.activeEmitters).length > 0) {
        this.emitterLayers = this.buildEmitterLayers(
          spriteName,
          mode,
          zIndex,
          layers,
        );
        if (this._isCulled && this.emitterLayers) {
          for (let i = 0; i < this.emitterLayers.length; i++) {
            const emitter = this.emitterLayers[i];
            if (emitter && emitter.emit) {
              emitter.emit = false;
            }
          }
        }
      } else {
        this.emitterLayers = false;
      }
    }
  }

  fixLoadingTextureScales(): void {
    if (this.spriteLayers && this.spriteLayers.length) {
      for (let i = 0; i < this.spriteLayers.length; i++) {
        const layer = this.spriteLayers[i];
        if (layer && layer.textureDefinition) {
          layer.baseScale = calculateScaleWithHeight(
            layer.textureDefinition,
            layer.texture.height,
          );
        }
      }
    }
  }

  // ── Render pipeline entry points ───────────────────────────────────────────

  /**
   * Computes the projected world position and heading angle for this entity.
   * Overridden by subclasses (e.g. Flag) for carrier synchronization or smoothing.
   *
   * @param time - Authoritative render timestamp in milliseconds.
   * @param interpolator - Dead-reckoning kinematic interpolator.
   * @returns Projected 2D spatial point with heading angle in radians.
   */
  computePosition(time: number, interpolator: Interpolator): ProjectedPoint {
    return interpolator.projectObject(this.body!, time);
  }

  /**
   * Called once per render frame. Resolves the interpolated position,
   * delegates all animation to `SpriteAnimator`, and advances particle emitters.
   * Culls rendering and transform calculations if entity is outside camera frustum.
   */
  preRender(
    time: number,
    interpolator: Interpolator,
    _fleetID?: number,
    camera?: Camera,
    frameNow = performance.now(),
  ): void {
    if (this.body) {
      const newPosition = this.computePosition(time, interpolator);
      this._updatePositionDelta(newPosition);

      const isVisible =
        !camera || camera.isWorldPointInView(newPosition.x, newPosition.y, 350);

      if (!isVisible) {
        if (this.spriteLayers && this.spriteLayers.length) {
          for (let i = 0; i < this.spriteLayers.length; i++) {
            const layer = this.spriteLayers[i];
            if (layer && layer.visible) {
              layer.visible = false;
            }
          }
        }
        if (this.emitterLayers && this.emitterLayers.length) {
          for (let i = 0; i < this.emitterLayers.length; i++) {
            const emitter = this.emitterLayers[i];
            if (emitter && emitter.emit) {
              emitter.emit = false;
            }
          }
        }
        this._isCulled = true;
      } else {
        if (this._isCulled) {
          if (this.emitterLayers && this.emitterLayers.length) {
            for (let i = 0; i < this.emitterLayers.length; i++) {
              const emitter = this.emitterLayers[i];
              if (emitter) {
                emitter.resetPositionTracking();
              }
            }
          }
          this._isCulled = false;
        }
        const ctx = this._buildAnimationContext();
        _animator.animate(ctx, newPosition, this.body.Size, frameNow);
      }
    } else {
      if (this.spriteLayers && this.spriteLayers.length) {
        for (let i = 0; i < this.spriteLayers.length; i++) {
          const layer = this.spriteLayers[i];
          if (layer && layer.visible) {
            layer.visible = false;
          }
        }
      }
      if (this.emitterLayers && this.emitterLayers.length) {
        for (let i = 0; i < this.emitterLayers.length; i++) {
          const emitter = this.emitterLayers[i];
          if (emitter && emitter.emit) {
            emitter.emit = false;
          }
        }
      }
    }

    if (this.lastTime > 0 && this.emitterLayers && this.emitterLayers.length) {
      const dt = (time - this.lastTime) * 0.001;
      for (let i = 0; i < this.emitterLayers.length; i++) {
        const e = this.emitterLayers[i];
        if (e && (e.emit || e.particleCount > 0)) {
          e.update(dt);
        }
      }
    }

    this.lastTime = time;
  }

  /**
   * Called when a new server snapshot arrives for this entity.
   * Updates body state, synchronises boost/invulnerability state with group
   * peers, computes bullet lifetime, and triggers sprite rebuilding if needed.
   */
  update(updateData: BodyState, now?: number): void {
    this.body = updateData;

    const isBoostNow = (updateData.Mode & 1) !== 0;
    const groupID = updateData.Group || 0;
    const currentNow = now !== undefined ? now : performance.now();
    if (now === undefined) {
      pruneStaticState(currentNow);
    }

    // --- Boost state machine ---
    if (isBoostNow) {
      if (!this.isBoosting) {
        this.isBoosting = true;
        this.boostStartTime =
          groupID && groupBoostTimes[groupID]
            ? groupBoostTimes[groupID]
            : currentNow;
        if (!groupID || !groupBoostTimes[groupID]) {
          if (groupID) {
            groupBoostTimes[groupID] = currentNow;
          }
          const bx =
            updateData.Position?.x ?? updateData.OriginalPosition?.x ?? 0;
          const by =
            updateData.Position?.y ?? updateData.OriginalPosition?.y ?? 0;
          GameAudio.onFleetBoost(groupID, bx, by);
        }
      }
    } else if (this.isBoosting) {
      this.isBoosting = false;
      this.boostStartTime = 0;
      if (groupID && groupBoostTimes[groupID]) {
        delete groupBoostTimes[groupID];
      }
    }

    // --- Invulnerability state machine ---
    const isInvulnerableNow = (updateData.Mode & 2) !== 0;
    if (isInvulnerableNow) {
      if (!this.isInvulnerable) {
        this.isInvulnerable = true;
        this.invulnerableStartTime =
          groupID && groupInvulnerableTimes[groupID]
            ? groupInvulnerableTimes[groupID]
            : currentNow;
        if (groupID && !groupInvulnerableTimes[groupID]) {
          groupInvulnerableTimes[groupID] = currentNow;
        }
      }
    } else if (this.isInvulnerable) {
      this.isInvulnerable = false;
      this.invulnerableStartTime = 0;
      if (groupID && groupInvulnerableTimes[groupID]) {
        delete groupInvulnerableTimes[groupID];
      }
    }

    // --- Bullet lifetime ---
    if (!this._bulletLifetimeResolved) {
      const spriteStr = String(
        this.body?.Sprite || this.currentSpriteName || "",
      );
      if (spriteStr.startsWith("bullet") || spriteStr.startsWith("laser")) {
        const existing = groupID ? groupBulletData[groupID] : undefined;
        if (existing && currentNow - existing.spawnTime < 500) {
          this.spawnTime = existing.spawnTime;
          this.bulletLifetime = existing.lifetime;
        } else {
          const m = updateData.Momentum;
          if (m) {
            const speed =
              Math.sqrt(m.x * m.x + m.y * m.y) / WorldConfig.shotThrustScale;
            const shipCount = WorldConfig.getShipCountFromSpeed(speed);
            this.bulletLifetime =
              WorldConfig.bulletLifeTable[shipCount] ?? 1985 + 25 * shipCount;
          }
          if (groupID) {
            groupBulletData[groupID] = {
              spawnTime: this.spawnTime,
              lifetime: this.bulletLifetime,
            };
          }
        }
        this._bulletLifetimeResolved = true;
      }
    }

    this.setSprite(
      updateData.Sprite ?? false,
      updateData.Mode,
      updateData.zIndex ?? 0,
    );
  }

  // ── Iteration helpers ──────────────────────────────────────────────────────

  foreachLayer(action: (layer: CustomSpriteLayer, i: number) => void): void {
    if (this.spriteLayers && this.spriteLayers.length) {
      for (let i = 0; i < this.spriteLayers.length; i++) {
        const layer = this.spriteLayers[i];
        if (layer) action(layer, i);
      }
    }
  }

  foreachEmitter(
    action: (emitter: particles.Emitter, i: number) => void,
  ): void {
    if (this.emitterLayers && this.emitterLayers.length) {
      for (let i = 0; i < this.emitterLayers.length; i++) {
        const emitter = this.emitterLayers[i];
        if (emitter) action(emitter, i);
      }
    }
  }

  // ── Private helpers ────────────────────────────────────────────────────────

  /** Computes positionDelta for particle lag-compensation. */
  private _updatePositionDelta(newPosition: ProjectedPoint): void {
    if (this.lastPosition.x !== 0 || this.lastPosition.y !== 0) {
      this.positionDelta.x = newPosition.x - this.lastPosition.x;
      this.positionDelta.y = newPosition.y - this.lastPosition.y;
    } else {
      this.positionDelta.x = 0;
      this.positionDelta.y = 0;
    }
    this.lastPosition.x = newPosition.x;
    this.lastPosition.y = newPosition.y;
  }

  /** Builds the `AnimationContext` snapshot passed to `SpriteAnimator`. */
  private _buildAnimationContext(): AnimationContext {
    this._animCtx.spriteLayers = this.spriteLayers ?? false;
    this._animCtx.emitterLayers = this.emitterLayers ?? false;
    this._animCtx.body = this.body;
    this._animCtx.isBoosting = this.isBoosting;
    this._animCtx.boostStartTime = this.boostStartTime;
    this._animCtx.isInvulnerable = this.isInvulnerable;
    this._animCtx.invulnerableStartTime = this.invulnerableStartTime;
    this._animCtx.isAbandoned = this.isAbandoned;
    this._animCtx.abandonedStartTime = this.abandonedStartTime;
    this._animCtx.spawnTime = this.spawnTime;
    this._animCtx.bulletLifetime = this.bulletLifetime;
    return this._animCtx;
  }
}

// ---------------------------------------------------------------------------
// Module-level re-exports for callers (tile.ts, ship.ts, controls.ts …)
// These are thin delegates to the module-level _loader singleton so callers
// can import named functions without reaching into the class.
// ---------------------------------------------------------------------------

export function getTextureDefinition(
  textureName: string,
): ReturnType<TextureLoader["getTextureDefinition"]> {
  return _loader.getTextureDefinition(textureName);
}

export function loadTexture(
  textureDefinition: Parameters<TextureLoader["loadTexture"]>[0],
  textureName: string,
): ReturnType<TextureLoader["loadTexture"]> {
  return _loader.loadTexture(textureDefinition, textureName);
}

export function getSpriteDefinition(
  spriteName: string,
  additional?: string[],
): ReturnType<TextureLoader["getSpriteDefinition"]> {
  return _loader.getSpriteDefinition(spriteName, additional);
}

export function getTextureImage(textureName: string): HTMLImageElement {
  return RenderedObject.getTextureImage(textureName);
}

/**
 * Pre-warms SCSS sprite/texture definitions for all common colors and modes.
 */
export function prewarmCommonSpriteDefinitions(): void {
  _loader.prewarmCommonDefinitions();
}
