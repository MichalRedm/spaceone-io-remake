/**
 * @file O(1) swap-pop PixiJS containers for order-independent entity layers and GPU-batched particles.
 * @module rendering/fastContainers
 *
 * @remarks
 * Standard `PIXI.Container.addChildAt` and `removeChild` perform O(N) `indexOf` + `splice`
 * operations that degrade to O(K*N) during 100-ship fleet spawns, volleys, and deletions.
 * - `FastSwapContainer`: used for `pixi-layers` z-sorted entity sprites whose array order does not affect draw order.
 * - `FastParticleContainer`: used for commutative `SCREEN`-blended `GroupParticle` instances,
 *   bypassing `pixi-layers` sorting and standard per-sprite `updateTransform` / `calculateVertices`.
 */

import * as PIXI from "pixi.js";

/** Internal child marker recording the child's current index inside a swap-pop container. */
interface SwapTrackedChild extends PIXI.DisplayObject {
  _swapIdx?: number;
}

/**
 * Shared O(1) single-child append for swap-pop containers.
 */
function fastPushChild(
  container: PIXI.Container,
  child: PIXI.DisplayObject,
): void {
  if (child.parent === container) {
    return;
  }
  if (child.parent) {
    child.parent.removeChild(child);
  }
  child.parent = container;
  container.sortDirty = true;
  if (child.transform) {
    (child.transform as unknown as { _parentID: number })._parentID = -1;
  }
  const idx = container.children.length;
  (child as SwapTrackedChild)._swapIdx = idx;
  container.children.push(child);
  (container as unknown as { _boundsID: number })._boundsID++;
  (
    container as unknown as { onChildrenChange: (index: number) => void }
  ).onChildrenChange(idx);
}

/**
 * Shared O(1) swap-pop single-child removal for swap-pop containers.
 * Falls back to `indexOf` if `_swapIdx` is missing or stale.
 */
function fastSwapRemoveChild(
  container: PIXI.Container,
  child: PIXI.DisplayObject,
): PIXI.DisplayObject | null {
  const children = container.children;
  const tracked = child as SwapTrackedChild;
  let idx = tracked._swapIdx;
  if (idx === undefined || idx < 0 || children[idx] !== child) {
    idx = children.indexOf(child);
    if (idx === -1) {
      return null;
    }
  }

  (child as unknown as { parent: PIXI.Container | null }).parent = null;
  if (child.transform) {
    (child.transform as unknown as { _parentID: number })._parentID = -1;
  }
  tracked._swapIdx = undefined;

  const lastIdx = children.length - 1;
  if (idx !== lastIdx) {
    const last = children[lastIdx]!;
    children[idx] = last;
    (last as SwapTrackedChild)._swapIdx = idx;
  }
  children.pop();

  (container as unknown as { _boundsID: number })._boundsID++;
  (
    container as unknown as { onChildrenChange: (index: number) => void }
  ).onChildrenChange(idx);
  return child;
}

/**
 * `PIXI.Container` subclass providing O(1) `addChild` and O(1) swap-pop `removeChild`
 * for children sorted externally by `pixi-layers` `zOrder`.
 */
export class FastSwapContainer extends PIXI.Container {
  override addChild<TChildren extends PIXI.DisplayObject[]>(
    ...children: TChildren
  ): TChildren[0] {
    if (children.length === 1) {
      fastPushChild(this, children[0]!);
      return children[0]!;
    }
    for (let i = 0; i < children.length; i++) {
      fastPushChild(this, children[i]!);
    }
    return children[0]!;
  }

  override removeChild<TChildren extends PIXI.DisplayObject[]>(
    ...children: TChildren
  ): TChildren[0] {
    if (children.length === 1) {
      return (fastSwapRemoveChild(this, children[0]!) ??
        null) as unknown as TChildren[0];
    }
    for (let i = 0; i < children.length; i++) {
      fastSwapRemoveChild(this, children[i]!);
    }
    return children[0]!;
  }
}

/**
 * `PIXI.ParticleContainer` subclass configured for commutative `SCREEN`-blended
 * emitter particles (`bullet` and `boost`), with O(1) `addChild` and swap-pop `removeChild`.
 *
 * @remarks
 * Must NOT have `parentGroup` assigned to itself or its children — wrap it inside
 * `emitterContainer` (`parentGroup = bodyGroup`, `zOrder = 0`, `layerableChildren = false`)
 * so `pixi-layers` treats the entire particle batch as a single display node.
 */
export class FastParticleContainer extends PIXI.ParticleContainer {
  /** Whether `pixi-layers` should traverse children individually (always `false`). */
  layerableChildren = false;

  constructor(maxSize = 4096) {
    super(
      maxSize,
      {
        vertices: true,
        position: true,
        rotation: true,
        uvs: true,
        tint: true,
      },
      Math.min(maxSize, 16384),
      true,
    );
    this.roundPixels = false;
    this.blendMode = PIXI.BLEND_MODES.SCREEN;
  }

  override addChild<TChildren extends PIXI.DisplayObject[]>(
    ...children: TChildren
  ): TChildren[0] {
    if (children.length === 1) {
      fastPushChild(this, children[0]!);
      return children[0]!;
    }
    for (let i = 0; i < children.length; i++) {
      fastPushChild(this, children[i]!);
    }
    return children[0]!;
  }

  override removeChild<TChildren extends PIXI.DisplayObject[]>(
    ...children: TChildren
  ): TChildren[0] {
    if (children.length === 1) {
      return (fastSwapRemoveChild(this, children[0]!) ??
        null) as unknown as TChildren[0];
    }
    for (let i = 0; i < children.length; i++) {
      fastSwapRemoveChild(this, children[i]!);
    }
    return children[0]!;
  }
}
