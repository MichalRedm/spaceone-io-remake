/**
 * @file SCSS theme rule texture and emitter resolution service.
 * @module models/textureLoader
 *
 * @remarks
 * Service that encapsulates all texture and sprite definition resolution:
 * - Querying SCSS-parsed theme rules via `queryProperties()`.
 * - Resolving texture names to cached `PIXI.Texture` frame arrays.
 * - Building `PIXI.Sprite` and `PIXI.AnimatedSprite` display layers from definitions.
 * - Instantiating `pixi-particles` Emitter instances.
 */

import * as emittersJson from "../../img/game/emitters.json";
import * as PIXI from "pixi.js";
import * as particles from "pixi-particles";
import { textureCache } from "./textureCache";
import {
  createTextureFromDefinition,
  calculateScaleWithHeight,
  images,
} from "../rendering/atlasLoader";
import { queryProperties } from "../parser/parseTheme";
import { parseMapKey } from "./textureUtils";
import type { TextureDefinition } from "./textureUtils";
import type { CustomSpriteLayer } from "./renderedObject";
import type { CustomContainer } from "../rendering/customContainer";
import type { ThemeRule } from "../parser/parseTheme";
import { GroupParticle } from "./groupParticle";
import type { RenderedObject } from "./renderedObject";
import { resolveLayerAnimType } from "./spriteAnimator";

// ---------------------------------------------------------------------------
// TextureLoader
// ---------------------------------------------------------------------------

/**
 * Service providing texture lookup, sprite instantiation, and particle emitter configuration.
 */
export class TextureLoader {
  private readonly textureMapRules: ThemeRule[];
  private readonly spriteModeMapRules: ThemeRule[];
  private readonly _textureDefCache = new Map<
    string,
    TextureDefinition | null
  >();
  private readonly _spriteDefCache = new Map<
    string,
    Record<string, unknown> | null
  >();
  private readonly _hasEmitterLayersCache = new Map<string, boolean>();

  /**
   * Constructs a TextureLoader service bound to theme rules.
   *
   * @param textureMapRules - Base texture mapping theme rules.
   * @param spriteModeMapRules - Sprite mode modifier theme rules.
   */
  constructor(textureMapRules: ThemeRule[], spriteModeMapRules: ThemeRule[]) {
    this.textureMapRules = textureMapRules;
    this.spriteModeMapRules = spriteModeMapRules;
  }

  // -------------------------------------------------------------------------
  // Texture definition resolution
  // -------------------------------------------------------------------------

  /**
   * Looks up the texture definition object for a texture name from the SCSS theme rules.
   *
   * @param textureName - Symbolic texture name (e.g. `'ship_red'` or `'map[3]'`).
   * @returns Parsed `TextureDefinition` or `null` if no rule matches.
   */
  getTextureDefinition(textureName: string): TextureDefinition | null {
    const cached = this._textureDefCache.get(textureName);
    if (cached !== undefined) return cached;

    const mapKey = parseMapKey(textureName);
    const lookupKey = mapKey ? mapKey.name : textureName;

    let textureDefinition: TextureDefinition | null = null;
    try {
      const raw = queryProperties(
        { element: lookupKey },
        this.textureMapRules,
      ) as Record<string, string[]>;

      textureDefinition = this._normalizeDefinition(raw);
    } catch (e) {
      console.log("TEXTURE FAILED:", e);
    }
    if (!textureDefinition) console.log(`cannot load texture '${textureName}'`);

    this._textureDefCache.set(textureName, textureDefinition);
    return textureDefinition;
  }

  /**
   * Looks up the sprite mode definition (layer texture list) for `spriteName`
   * combined with the provided mode class strings.
   */
  getSpriteDefinition(
    spriteName: string,
    additional: string[] = [],
  ): Record<string, unknown> | null {
    const cacheKey = `${spriteName}__${additional.join("_")}`;
    const cached = this._spriteDefCache.get(cacheKey);
    if (cached !== undefined) return cached;

    const mapKey = parseMapKey(spriteName);
    const lookupName = mapKey ? mapKey.name : spriteName;

    let spriteDefinition: Record<string, unknown> | null = null;
    try {
      const raw = queryProperties(
        {
          element: lookupName.split("_")[0],
          class: lookupName.split("_").join(" ") + " " + additional.join(" "),
        },
        this.spriteModeMapRules,
      ) as Record<string, string[]>;

      spriteDefinition = this._normalizeDefinition(raw, [
        "textures",
        "layer-textures",
        "layer-cpu-levels",
        "layer-speeds",
      ]) as Record<string, unknown>;
    } catch (e) {
      console.log("SPRITE FAILED:", e);
    }
    if (!spriteDefinition) console.log(`Cannot find sprite: ${spriteName}`);

    this._spriteDefCache.set(cacheKey, spriteDefinition);
    return spriteDefinition;
  }

  /**
   * Returns a cached boolean indicating whether any layer for the given sprite
   * and mode classes is a particle emitter.
   */
  spriteHasEmitters(spriteName: string, additional: string[] = []): boolean {
    const cacheKey = `${spriteName}__${additional.join("_")}`;
    const cached = this._hasEmitterLayersCache.get(cacheKey);
    if (cached !== undefined) return cached;

    const spriteDef = this.getSpriteDefinition(spriteName, additional);
    const textures = spriteDef?.textures as string[] | undefined;
    let hasEmitter = false;
    if (textures) {
      for (let i = 0; i < textures.length; i++) {
        const texName = textures[i];
        if (!texName) continue;
        const texDef = this.getTextureDefinition(texName);
        if (texDef?.emitter) {
          hasEmitter = true;
          break;
        }
      }
    }
    this._hasEmitterLayersCache.set(cacheKey, hasEmitter);
    return hasEmitter;
  }

  /**
   * Pre-warms `_spriteDefCache`, `_textureDefCache`, and `_hasEmitterLayersCache`
   * for standard fleet, abandoned ship, bullet, and food variants during startup
   * so mid-game fleet entry does not trigger cold `css-select` scans.
   */
  prewarmCommonDefinitions(): void {
    const colors = ["blue", "cyan", "green", "orange", "pink", "red", "yellow"];
    const shipModes: string[][] = [["default"], ["default", "boost"]];
    const defaultModes: string[][] = [["default"]];

    for (let c = 0; c < colors.length; c++) {
      const color = colors[c]!;
      const shipName = `ship_${color}`;
      for (let m = 0; m < shipModes.length; m++) {
        this.spriteHasEmitters(shipName, shipModes[m]);
        const def = this.getSpriteDefinition(shipName, shipModes[m]);
        const textures = def?.textures as string[] | undefined;
        if (textures) {
          for (let t = 0; t < textures.length; t++) {
            const texName = textures[t];
            if (texName) this.getTextureDefinition(texName);
          }
        }
      }

      const otherNames = [
        `ship_ab_${color}`,
        `bullet_${color}`,
        `fish_${color}`,
      ];
      for (let n = 0; n < otherNames.length; n++) {
        const name = otherNames[n]!;
        this.spriteHasEmitters(name, defaultModes[0]);
        const def = this.getSpriteDefinition(name, defaultModes[0]);
        const textures = def?.textures as string[] | undefined;
        if (textures) {
          for (let t = 0; t < textures.length; t++) {
            const texName = textures[t];
            if (texName) this.getTextureDefinition(texName);
          }
        }
      }
    }
  }

  /**
   * Resolves a texture name to a cached array of `PIXI.Texture` frames.
   * Falls back to `createTextureFromDefinition` if not already cached.
   */
  loadTexture(
    textureDefinition: TextureDefinition,
    textureName: string,
  ): PIXI.Texture[] | null {
    if (!textureName) return null;
    const cleanName = String(textureName);

    let textures =
      textureCache[cleanName] ?? textureCache[cleanName.toLowerCase()];

    if (!textures && textureDefinition.file) {
      const fileKey = String(textureDefinition.file);
      textures = textureCache[fileKey] ?? textureCache[fileKey.toLowerCase()];
      if (textures) {
        textureCache[cleanName] = textures;
        return textures;
      }
    }

    if (!textures) {
      textures = createTextureFromDefinition(
        textureDefinition,
        textureName,
        true,
      );
    }

    return textures;
  }

  // -------------------------------------------------------------------------
  // Sprite / emitter construction
  // -------------------------------------------------------------------------

  /**
   * Builds a PIXI display object (Sprite or AnimatedSprite) for `textureName`.
   * Returns `null` if the definition is missing, is an emitter, or the texture
   * cannot be resolved.
   */
  buildSprite(
    textureName: string,
    spriteName: string,
    container: CustomContainer,
  ): CustomSpriteLayer | null {
    if (!textureName) return null;
    const textureDefinition = this.getTextureDefinition(textureName);
    if (!textureDefinition) return null;
    const textures = this.loadTexture(textureDefinition, textureName);
    if (!textures || !textures.length) return null;

    let pixiSprite: PIXI.Sprite | PIXI.AnimatedSprite | null = null;

    if (textureDefinition.animated) {
      const animated = new PIXI.AnimatedSprite(textures);
      animated.loop = Boolean(textureDefinition.loop);
      animated.animationSpeed = Number(
        textureDefinition["animation-speed"] ?? 1,
      );
      animated.parentGroup = container.bodyGroup;
      pixiSprite = animated;
    } else if (textureDefinition.emitter) {
      return null; // emitters are handled by buildEmitter()
    } else if (textureDefinition.map) {
      console.log("warning: requested tile from TextureLoader");
      return null;
    } else {
      const sprite = new PIXI.Sprite(textures[0]);
      sprite.parentGroup = container.bodyGroup;
      pixiSprite = sprite;
    }

    if (!pixiSprite) return null;

    // Apply definition properties
    if (textureDefinition.tint !== undefined) {
      if (typeof textureDefinition.tint === "string") {
        pixiSprite.tint = parseInt(textureDefinition.tint, 10);
      } else {
        pixiSprite.tint = Number(textureDefinition.tint);
      }
    }
    if (textureDefinition.alpha !== undefined) {
      pixiSprite.alpha = Number(textureDefinition.alpha);
    }
    const rawBlend =
      textureDefinition.blendMode ?? textureDefinition["blend-mode"];
    if (rawBlend !== undefined) {
      if (typeof rawBlend === "string") {
        const lower = rawBlend.toLowerCase();
        if (lower === "add" || lower === "lighter") {
          pixiSprite.blendMode = PIXI.BLEND_MODES.ADD;
        } else if (lower === "screen") {
          pixiSprite.blendMode = PIXI.BLEND_MODES.SCREEN;
        } else if (lower === "multiply") {
          pixiSprite.blendMode = PIXI.BLEND_MODES.MULTIPLY;
        } else {
          pixiSprite.blendMode = Number(rawBlend) || PIXI.BLEND_MODES.NORMAL;
        }
      } else {
        pixiSprite.blendMode = Number(rawBlend);
      }
    }

    pixiSprite.pivot.x = textures[0].width / 2;
    pixiSprite.pivot.y = textures[0].height / 2;
    pixiSprite.x = 0;
    pixiSprite.y = 0;

    const layer = pixiSprite as CustomSpriteLayer;
    layer.baseScale = calculateScaleWithHeight(
      textureDefinition,
      textures[0].height,
    );
    layer.scale.set(layer.baseScale, layer.baseScale);
    layer.textureDefinition = textureDefinition;
    layer.animType = resolveLayerAnimType(
      String(textureDefinition.file || "").toLowerCase(),
    );

    // Rotation
    let rot = Math.PI / 2;
    if (textureDefinition.rotate !== undefined) {
      const rotVal = String(textureDefinition.rotate);
      if (rotVal.endsWith("deg")) {
        rot = (parseFloat(rotVal) * Math.PI) / 180;
      } else {
        const num = parseFloat(rotVal);
        rot = Math.abs(num) > 6.283185 ? (num * Math.PI) / 180 : num;
      }
    }
    layer.baseRotation = rot;

    // Offset
    const offsetX =
      textureDefinition["offset-x"] !== undefined
        ? Number(textureDefinition["offset-x"])
        : textureDefinition.offset?.x !== undefined
          ? Number(textureDefinition.offset.x)
          : 0;
    const offsetY =
      textureDefinition["offset-y"] !== undefined
        ? Number(textureDefinition["offset-y"])
        : textureDefinition.offset?.y !== undefined
          ? Number(textureDefinition.offset.y)
          : 0;
    layer.baseOffset = { x: offsetX, y: offsetY };

    if (
      textureDefinition.animated &&
      pixiSprite instanceof PIXI.AnimatedSprite
    ) {
      pixiSprite.play();
    }

    return layer;
  }

  /**
   * Builds a `particles.Emitter` for `textureName` and attaches it to
   * the owning `RenderedObject`. Returns `null` if the definition is not
   * an emitter or the particle texture cannot be resolved.
   */
  buildEmitter(
    textureName: string,
    container: CustomContainer,
    owner: RenderedObject,
  ): particles.Emitter | null {
    const textureDefinition = this.getTextureDefinition(textureName);
    if (!textureDefinition || !textureDefinition.emitter) return null;

    const particleTextureName =
      (textureDefinition.particle as string | undefined) ?? "particle_cyan";
    const particleDef = this.getTextureDefinition(particleTextureName);
    if (!particleDef) return null;
    const particleTextures = this.loadTexture(particleDef, particleTextureName);
    if (!particleTextures || !particleTextures.length) return null;

    let emitterConfig: unknown = textureDefinition.emitter;
    if (typeof emitterConfig === "string") {
      emitterConfig = (emittersJson as Record<string, unknown>)[emitterConfig];
    }
    if (!emitterConfig) return null;

    const emitterLayer = new particles.Emitter(
      container.emitterContainer,
      particleTextures,
      emitterConfig as particles.OldEmitterConfig,
    );
    emitterLayer.emit = true;
    (emitterLayer as unknown as Record<string, unknown>).renderedObject = owner;
    emitterLayer.particleConstructor = GroupParticle;
    (emitterLayer as unknown as Record<string, unknown>).textureName =
      textureName;
    (emitterLayer as unknown as Record<string, unknown>).textureDefinition =
      textureDefinition;

    return emitterLayer;
  }

  /**
   * Creates an `HTMLImageElement` loaded from the file or URL specified in
   * a texture definition, or extracts it from `textureCache` as a fallback.
   */
  getImageFromTextureDefinition(
    textureDefinition: TextureDefinition,
  ): HTMLImageElement {
    const img = new Image();
    if (textureDefinition.url) {
      img.src = textureDefinition.url;
    } else if (textureDefinition.file) {
      const fileKey = String(textureDefinition.file);
      const src =
        images[fileKey] ??
        images[fileKey.toLowerCase()] ??
        images[`${fileKey}.png`] ??
        images[`${fileKey.toLowerCase()}.png`];
      if (src) {
        img.src = src;
      } else {
        const textures =
          textureCache[fileKey] ?? textureCache[fileKey.toLowerCase()];
        if (textures && textures[0]) {
          const tex = textures[0];
          try {
            const canvas = document.createElement("canvas");
            const ctx = canvas.getContext("2d");
            const srcImg = tex.baseTexture?.resource
              ?.source as CanvasImageSource;
            if (ctx && srcImg) {
              const f = tex.frame;
              canvas.width = f.width;
              canvas.height = f.height;
              ctx.drawImage(
                srcImg,
                f.x,
                f.y,
                f.width,
                f.height,
                0,
                0,
                f.width,
                f.height,
              );
              img.src = canvas.toDataURL();
            }
          } catch (e) {
            console.warn(
              `Could not extract texture '${fileKey}' from atlas:`,
              e,
            );
          }
        }
      }
    }
    return img;
  }

  // -------------------------------------------------------------------------
  // Internal helpers
  // -------------------------------------------------------------------------

  /**
   * Converts the raw `string[][]` map returned by `queryProperties` into a
   * flat object where single-element arrays are unwrapped to scalars.
   * Arrays listed in `keepArrayKeys` are never unwrapped.
   */
  private _normalizeDefinition(
    raw: Record<string, string[]>,
    keepArrayKeys: string[] = [],
  ): TextureDefinition | null {
    if (!raw) return null;
    const result: Record<string, unknown> = {};
    for (const key in raw) {
      const values = raw[key].map((x: string) => {
        try {
          return JSON.parse(x);
        } catch {
          return x;
        }
      });
      result[key] =
        !keepArrayKeys.includes(key) && values.length < 2 ? values[0] : values;
    }
    return result as TextureDefinition;
  }
}
