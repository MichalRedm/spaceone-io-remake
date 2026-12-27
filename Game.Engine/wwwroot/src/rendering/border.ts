/**
 * @file Outer world map boundary and danger zone visual graphic.
 * @module rendering/border
 *
 * @remarks
 * Coordinates in `updateWorldSize` are in **World Coordinates** centered at `(0, 0)`
 * with playable arena bounds `[-size, +size]`. Glow sprites use standard batched
 * `PIXI.Sprite` quads (no `TilingSprite`, no filters, zero per-frame work).
 */

import * as PIXI from "pixi.js";
import type { CustomContainer } from "./customContainer";
import { RenderedObject } from "../models/renderedObject";
import { hexToRGB } from "../math/hexColor";
import { Settings } from "../ui/settings";

const BORDER_CONSTANTS = {
  DEADZONE_COLOR_HEX: "#220000",
  LINE_COLOR: 0xff0000,
  LINE_WIDTH_HIGH: 4,
  LINE_WIDTH_LOW: 3,
  EDGE_WIDTH: 4000,
  GLOW_TEXTURE_SIZE: 150,
  GLOW_SIGMA_PX: 25,
  GLOW_PEAK_ALPHA: 0.08,
  GLOW_THICKNESS_WORLD: 120,
} as const;

interface BorderGlowTextures {
  horizontal: PIXI.Texture;
  vertical: PIXI.Texture;
  corner: PIXI.Texture;
}

let _glowTextures: BorderGlowTextures | null = null;

function gaussianAlpha(distancePx: number, twoSigmaSq: number): number {
  return (
    BORDER_CONSTANTS.GLOW_PEAK_ALPHA *
    Math.exp(-(distancePx * distancePx) / twoSigmaSq)
  );
}

function createCanvasTexture(canvas: HTMLCanvasElement): PIXI.Texture {
  const baseTex = new PIXI.BaseTexture(canvas, {
    scaleMode: PIXI.SCALE_MODES.LINEAR,
    wrapMode: PIXI.WRAP_MODES.CLAMP,
  });
  return new PIXI.Texture(baseTex);
}

/**
 * Lazily builds and caches the 1D edge and 2D corner Gaussian glow textures
 * matching original Spaceone.io `ctx->ShadowBlur(50, 255, 0, 0)`.
 *
 * @returns Cached horizontal, vertical, and top-left corner glow textures.
 */
function getGlowTextures(): BorderGlowTextures {
  if (_glowTextures) {
    return _glowTextures;
  }

  const size = BORDER_CONSTANTS.GLOW_TEXTURE_SIZE;
  const half = size / 2;
  const twoSigmaSq =
    2 * BORDER_CONSTANTS.GLOW_SIGMA_PX * BORDER_CONSTANTS.GLOW_SIGMA_PX;

  // Horizontal 1D Gaussian (for left & right vertical border walls)
  const canvasH = document.createElement("canvas");
  canvasH.width = size;
  canvasH.height = 2;
  const ctxH = canvasH.getContext("2d")!;
  const imgH = ctxH.createImageData(size, 2);
  const dataH = imgH.data;
  for (let x = 0; x < size; x++) {
    const d = x + 0.5 - half;
    const a = Math.round(gaussianAlpha(d, twoSigmaSq) * 255);
    for (let y = 0; y < 2; y++) {
      const idx = (y * size + x) * 4;
      dataH[idx] = 255;
      dataH[idx + 1] = 0;
      dataH[idx + 2] = 0;
      dataH[idx + 3] = a;
    }
  }
  ctxH.putImageData(imgH, 0, 0);

  // Vertical 1D Gaussian (for top & bottom horizontal border walls)
  const canvasV = document.createElement("canvas");
  canvasV.width = 2;
  canvasV.height = size;
  const ctxV = canvasV.getContext("2d")!;
  const imgV = ctxV.createImageData(2, size);
  const dataV = imgV.data;
  for (let y = 0; y < size; y++) {
    const d = y + 0.5 - half;
    const a = Math.round(gaussianAlpha(d, twoSigmaSq) * 255);
    for (let x = 0; x < 2; x++) {
      const idx = (y * 2 + x) * 4;
      dataV[idx] = 255;
      dataV[idx + 1] = 0;
      dataV[idx + 2] = 0;
      dataV[idx + 3] = a;
    }
  }
  ctxV.putImageData(imgV, 0, 0);

  // Top-left corner 2D Gaussian (edges extend along +x and +y from vertex (0, 0))
  const canvasC = document.createElement("canvas");
  canvasC.width = size;
  canvasC.height = size;
  const ctxC = canvasC.getContext("2d")!;
  const imgC = ctxC.createImageData(size, size);
  const dataC = imgC.data;
  for (let y = 0; y < size; y++) {
    const dy = y + 0.5 - half;
    for (let x = 0; x < size; x++) {
      const dx = x + 0.5 - half;
      const dH = dx >= 0 ? Math.abs(dy) : Math.hypot(dx, dy);
      const dV = dy >= 0 ? Math.abs(dx) : Math.hypot(dx, dy);
      const alpha = gaussianAlpha(Math.min(dH, dV), twoSigmaSq);
      const idx = (y * size + x) * 4;
      dataC[idx] = 255;
      dataC[idx + 1] = 0;
      dataC[idx + 2] = 0;
      dataC[idx + 3] = Math.round(alpha * 255);
    }
  }
  ctxC.putImageData(imgC, 0, 0);

  _glowTextures = {
    horizontal: createCanvasTexture(canvasH),
    vertical: createCanvasTexture(canvasV),
    corner: createCanvasTexture(canvasC),
  };

  return _glowTextures;
}

/**
 * Visual display controller rendering world perimeter boundary lines and outer deadzone fog.
 *
 * @remarks
 * Draws a `#220000` outer deadzone, a crisp `#ff0000` perimeter stroke (5px on medium/high,
 * 4px on low), and 8 batched `PIXI.Sprite` Gaussian glow quads (4 edges + 4 corners) with
 * zero corner overlap on `CustomContainer.backgroundGroup`.
 */
export class Border extends RenderedObject {
  /** Underlying PixiJS Graphics display instance for deadzone fog and crisp perimeter line. */
  graphics: PIXI.Graphics;
  /** Four boundary edge glow sprites. */
  topGlow: PIXI.Sprite;
  bottomGlow: PIXI.Sprite;
  leftGlow: PIXI.Sprite;
  rightGlow: PIXI.Sprite;
  /** Four boundary corner glow sprites. */
  topLeftGlow: PIXI.Sprite;
  topRightGlow: PIXI.Sprite;
  bottomLeftGlow: PIXI.Sprite;
  bottomRightGlow: PIXI.Sprite;
  /** World half-width / radius extent in world units. */
  worldSize = 6000;

  /**
   * Constructs a Border display object attached to the background group.
   *
   * @param container - Root game rendering container.
   */
  constructor(container: CustomContainer) {
    super(container);

    const { horizontal, vertical, corner } = getGlowTextures();

    // 1. Graphics for deadzone dark red fog (rendered behind glow)
    this.graphics = new PIXI.Graphics();
    this.graphics.parentGroup = this.container.backgroundGroup;
    this.container.addChild(this.graphics);

    // 2. Batched sprites for smooth continuous Gaussian halo glow
    this.topGlow = new PIXI.Sprite(vertical);
    this.bottomGlow = new PIXI.Sprite(vertical);
    this.leftGlow = new PIXI.Sprite(horizontal);
    this.rightGlow = new PIXI.Sprite(horizontal);

    this.topLeftGlow = new PIXI.Sprite(corner);
    this.topRightGlow = new PIXI.Sprite(corner);
    this.bottomRightGlow = new PIXI.Sprite(corner);
    this.bottomLeftGlow = new PIXI.Sprite(corner);

    const glowSprites = [
      this.topGlow,
      this.bottomGlow,
      this.leftGlow,
      this.rightGlow,
      this.topLeftGlow,
      this.topRightGlow,
      this.bottomRightGlow,
      this.bottomLeftGlow,
    ];
    for (const sprite of glowSprites) {
      sprite.parentGroup = this.container.backgroundGroup;
    }

    this.topLeftGlow.anchor.set(0.5, 0.5);
    this.topRightGlow.anchor.set(0.5, 0.5);
    this.bottomRightGlow.anchor.set(0.5, 0.5);
    this.bottomLeftGlow.anchor.set(0.5, 0.5);

    this.topLeftGlow.rotation = 0;
    this.topRightGlow.rotation = Math.PI / 2;
    this.bottomRightGlow.rotation = Math.PI;
    this.bottomLeftGlow.rotation = -Math.PI / 2;

    this.container.addChild(...glowSprites);

    this.updateWorldSize(6000);
  }

  /**
   * Re-draws outer boundary fog, perimeter lines, and Gaussian glow sprites
   * matching the server-configured arena radius.
   *
   * @param size - Arena boundary half-width in world units.
   */
  updateWorldSize(size: number): void {
    const edgeWidth = BORDER_CONSTANTS.EDGE_WIDTH;
    const isLow = Settings.graphics === "low";
    this.graphics.clear();

    // Dark red deadzone fog outside boundary
    const v = hexToRGB(BORDER_CONSTANTS.DEADZONE_COLOR_HEX, 1);
    this.graphics.beginFill(v[0] * 256 * 256 + v[1] * 256 + v[2], v[3]);
    this.graphics.drawRect(
      -size - edgeWidth,
      -size - edgeWidth,
      2 * size + 2 * edgeWidth,
      edgeWidth,
    );
    this.graphics.drawRect(-size - edgeWidth, -size, edgeWidth, 2 * size);
    this.graphics.drawRect(+size, -size, edgeWidth, 2 * size);
    this.graphics.drawRect(
      -size - edgeWidth,
      +size,
      2 * size + 2 * edgeWidth,
      edgeWidth,
    );
    this.graphics.endFill();

    // Core crisp boundary line (5px on high/medium matching GameRendering.cpp, 4px on low)
    const lineWidth = isLow
      ? BORDER_CONSTANTS.LINE_WIDTH_LOW
      : BORDER_CONSTANTS.LINE_WIDTH_HIGH;
    this.graphics.lineStyle(lineWidth, BORDER_CONSTANTS.LINE_COLOR, 1.0);
    this.graphics.drawRect(-size, -size, size * 2, size * 2);

    const glowSprites = [
      this.topGlow,
      this.bottomGlow,
      this.leftGlow,
      this.rightGlow,
      this.topLeftGlow,
      this.topRightGlow,
      this.bottomRightGlow,
      this.bottomLeftGlow,
    ];

    if (!isLow) {
      const glowThickness = BORDER_CONSTANTS.GLOW_THICKNESS_WORLD;
      const half = glowThickness / 2;
      const innerSpan = Math.max(0, 2 * size - glowThickness);

      for (const sprite of glowSprites) {
        sprite.visible = true;
      }

      // Edge strips span strictly between corner quads (zero double-blending overlap)
      this.topGlow.x = -size + half;
      this.topGlow.y = -size - half;
      this.topGlow.width = innerSpan;
      this.topGlow.height = glowThickness;

      this.bottomGlow.x = -size + half;
      this.bottomGlow.y = +size - half;
      this.bottomGlow.width = innerSpan;
      this.bottomGlow.height = glowThickness;

      this.leftGlow.x = -size - half;
      this.leftGlow.y = -size + half;
      this.leftGlow.width = glowThickness;
      this.leftGlow.height = innerSpan;

      this.rightGlow.x = +size - half;
      this.rightGlow.y = -size + half;
      this.rightGlow.width = glowThickness;
      this.rightGlow.height = innerSpan;

      // Corner quads centered on each arena vertex
      this.topLeftGlow.position.set(-size, -size);
      this.topLeftGlow.width = glowThickness;
      this.topLeftGlow.height = glowThickness;

      this.topRightGlow.position.set(+size, -size);
      this.topRightGlow.width = glowThickness;
      this.topRightGlow.height = glowThickness;

      this.bottomRightGlow.position.set(+size, +size);
      this.bottomRightGlow.width = glowThickness;
      this.bottomRightGlow.height = glowThickness;

      this.bottomLeftGlow.position.set(-size, +size);
      this.bottomLeftGlow.width = glowThickness;
      this.bottomLeftGlow.height = glowThickness;
    } else {
      for (const sprite of glowSprites) {
        sprite.visible = false;
      }
    }

    this.worldSize = size;
  }
}
