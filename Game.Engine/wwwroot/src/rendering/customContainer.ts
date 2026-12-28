/**
 * @file PixiJS root scene container subclass with layered display groups.
 * @module rendering/customContainer
 */

import { Container } from "pixi.js";
import type {
  FastParticleContainer,
  FastSwapContainer,
} from "./fastContainers";

/**
 * Root PIXI container subclass with specialized layer groups and sub-containers.
 *
 * @remarks
 * Houses display groups from `pixi-layers` for z-ordering (`bodyGroup`, `backgroundGroup`),
 * composite tilemap layer (`tiles`), entity layer (`entityContainer`), particle emitters
 * (`emitterContainer`, `fxContainer`, `particleContainer`), and debug canvas (`plotly`).
 */
export class CustomContainer extends Container {
  /** Display group for game entities (ships, bullets, particles, text). */
  bodyGroup: any;
  /** HTML element container for debug Plotly graph canvas. */
  plotly: any;
  /** CompositeRectTileLayer for single-pass background map tile rendering. */
  tiles: any;
  /** Display group for background tiles and boundary borders. */
  backgroundGroup: any;
  /** O(1) swap-pop container holding z-ordered entity sprite layers. */
  entityContainer?: FastSwapContainer;
  /** PIXI container grouped once in `bodyGroup` at `zOrder = 0` wrapping `fxContainer` and `particleContainer`. */
  emitterContainer: any;
  /** Sub-container holding pooled ADD-blended FX explosion sprites. */
  fxContainer?: Container;
  /** Dedicated GPU-batched ParticleContainer holding SCREEN-blended emitter particles. */
  particleContainer?: FastParticleContainer;
}
