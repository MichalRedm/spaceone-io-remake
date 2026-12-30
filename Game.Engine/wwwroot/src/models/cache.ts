/**
 * @file Spatial entity and hierarchical group cache.
 * @module models/cache
 *
 * @remarks
 * Maintains client-side state for all active bodies (`BodyState`) and groupings (`GroupState`)
 * synced from authoritative server snapshots. Performs delta updates, object pooling, visual controller
 * instantiation (`Ship`, `Bullet`, `Tile`, `RenderedObject`), and z-ordered iteration passes.
 */

import { Bullet } from "./bullet";
import { Ship } from "./ship";
import { RenderedObject } from "./renderedObject";
import { Fleet } from "./fleet";
import { Tile } from "./tile";
import { Flag } from "./flag";
import { CustomContainer } from "../rendering/customContainer";
import { FX } from "./fx";
import { GameAudio } from "../audio/gameAudio";
import { pruneStaticState } from "./spriteAnimator";
import type { Vector2 } from "../math/vector2";
import type { Camera } from "../rendering/camera";
import type { Interpolator } from "../rendering/interpolator";

/**
 * State representing a logical grouping of entities (e.g. a player fleet).
 */
export interface GroupState {
  /** Authoritative unique group identifier. */
  ID: number;
  /** Fleet caption or player display name. */
  Caption?: string;
  /** Group type index (e.g. 1 = Fleet). */
  Type?: number;
  /** Vertical z-index layering order. */
  ZIndex?: number;
  /** Custom JSON string or parsed object attached by the server. */
  CustomData?: string;
  /** Renderer is a Fleet instance when a group has an active fleet. */
  renderer?: Fleet;
}

/**
 * State snapshot of an individual kinematic entity (ship, projectile, food, obstacle).
 */
export interface BodyState {
  /** Authoritative unique entity identifier. */
  ID: number;
  /** Timestamp when original kinematics were defined in milliseconds. */
  DefinitionTime: number;
  /** Heading angle at definition time in radians. */
  OriginalAngle: number;
  /** Angular velocity in radians per millisecond. */
  AngularVelocity: number;
  /** World position coordinates at definition time. */
  OriginalPosition: { x: number; y: number };
  /** Linear momentum / velocity vector in world units per millisecond. */
  Momentum: { x: number; y: number };
  /** Collision radius or visual scale size. */
  Size: number;
  /** Texture or sprite name symbol (e.g. `'ship_red'`, `'bullet_cyan'`). */
  Sprite: string | null;
  /** Bitmask mode flags (boost, shields, upgrades). */
  Mode: number;
  /** Parent group identifier (0 if unassociated). */
  Group: number;
  /** Current interpolated angle in radians. */
  Angle?: number;
  /** Current interpolated world position. */
  Position?: Vector2 | { x: number; y: number };
  /** Previous snapshot state for kinematic projection. */
  previous?: BodyState | false;
  /** Residual position error (World units) captured when a new snapshot arrives. */
  errorOffset?: { x: number; y: number };
  /** Authoritative timestamp (ms) when `errorOffset` was recorded. */
  errorStartTime?: number;
  /** Authoritative timestamp matching the cached `projectedPoint`. */
  lastProjectedTime?: number;
  /** Visual controller responsible for display list management. */
  renderer?: RenderedObject | Ship | Bullet | Tile;
  /** Parent group state reference. */
  group?: GroupState | null;
  /** Computed display z-index. */
  zIndex?: number;
  /** Timestamp when entity was marked obsolete. */
  obsolete?: number;
}

/**
 * High-performance spatial entity cache and delta-sync manager.
 */
export class Cache {
  container: CustomContainer;
  /** Optional active camera used to cull off-screen transient FX explosions. */
  camera?: Camera;
  bodies: Record<string, BodyState>;
  groups: Record<string, GroupState>;
  private bodiesMap: Map<number, BodyState>;
  private groupsMap: Map<number, GroupState>;
  private bodiesByGroup: Map<number, Set<BodyState>>;
  private bodyIndexedGroup: Map<number, number>;
  private orphanBodySets: Set<BodyState>[];
  private sortedGroups: GroupState[];
  private groupsDirty: boolean;
  private defaultGroup: GroupState;
  private _boomPositions: Array<{ x: number; y: number }> = [];
  private _foodDeletePositions: Array<{ x: number; y: number }> = [];
  private _earlyBulletDeletePositions: Array<{ x: number; y: number }> = [];
  private _newVolleys = new Map<
    number,
    { sumX: number; sumY: number; count: number }
  >();
  private _resolvedVolleys: Array<{
    vx: number;
    vy: number;
    count: number;
    isOwn: boolean;
  }> = [];
  static count = 0;

  /**
   * Constructs an empty entity cache bound to a rendering container.
   *
   * @param container - Root game rendering container.
   */
  constructor(container: CustomContainer) {
    this.container = container;
    this.bodies = {};
    this.groups = {};
    this.bodiesMap = new Map();
    this.groupsMap = new Map();
    this.bodiesByGroup = new Map();
    this.bodyIndexedGroup = new Map();
    this.orphanBodySets = [];
    this.sortedGroups = [];
    this.groupsDirty = true;
    this.defaultGroup = { ID: 0 };
    this.clear();
  }

  private addBodyToGroup(body: BodyState, groupID: number): void {
    const indexedGroupID = this.bodyIndexedGroup.get(body.ID);
    if (indexedGroupID === groupID) {
      const existingSet = this.bodiesByGroup.get(groupID);
      if (existingSet?.has(body)) {
        return;
      }
    } else if (indexedGroupID !== undefined) {
      this.removeBodyFromGroup(body);
    }

    let set = this.bodiesByGroup.get(groupID);
    if (!set) {
      set = new Set<BodyState>();
      this.bodiesByGroup.set(groupID, set);
      if (groupID !== 0 && !this.groupsMap.has(groupID)) {
        this.groupsDirty = true;
      }
    }
    set.add(body);
    this.bodyIndexedGroup.set(body.ID, groupID);
  }

  private removeBodyFromGroup(body: BodyState, fallbackGroupID?: number): void {
    const groupID =
      this.bodyIndexedGroup.get(body.ID) ??
      fallbackGroupID ??
      (body.Group || 0);
    this.bodyIndexedGroup.delete(body.ID);

    const set = this.bodiesByGroup.get(groupID);
    if (set) {
      set.delete(body);
      if (set.size === 0 && groupID !== 0) {
        this.bodiesByGroup.delete(groupID);
        if (!this.groupsMap.has(groupID)) {
          this.groupsDirty = true;
        }
      }
    }
  }

  private syncBodyGroup(body: BodyState, targetGroupID: number): void {
    const indexedGroupID = this.bodyIndexedGroup.get(body.ID);
    if (indexedGroupID === targetGroupID) {
      return;
    }
    if (indexedGroupID !== undefined) {
      this.removeBodyFromGroup(body);
    }
    this.addBodyToGroup(body, targetGroupID);
  }

  private sortGroups(): void {
    this.sortedGroups = Array.from(this.groupsMap.values());
    this.sortedGroups.sort((a, b) => (a.ZIndex ?? 0) - (b.ZIndex ?? 0));
    this.orphanBodySets.length = 0;
    for (const [groupID, bodies] of this.bodiesByGroup.entries()) {
      if (groupID !== 0 && !this.groupsMap.has(groupID) && bodies.size > 0) {
        this.orphanBodySets.push(bodies);
      }
    }
    this.groupsDirty = false;
  }

  /**
   * Destroys all visual controllers and clears all cached entities and groups.
   */
  clear(): void {
    for (const body of this.bodiesMap.values()) {
      if (body?.renderer) body.renderer.destroy();
    }

    if (this.defaultGroup.renderer) {
      this.defaultGroup.renderer.destroy();
      this.defaultGroup.renderer = undefined;
    }
    for (const group of this.groupsMap.values()) {
      if (group?.renderer) group.renderer.destroy();
    }

    FX.clear();

    this.bodies = {};
    this.groups = {};
    this.bodiesMap.clear();
    this.groupsMap.clear();
    this.bodiesByGroup.clear();
    this.bodyIndexedGroup.clear();
    this.orphanBodySets = [];
    this.sortedGroups = [];
    this.groupsDirty = true;
    Cache.count = 0;
    GameAudio.onWorldReset();
  }

  /**
   * Alias for `clear()`.
   */
  empty(): void {
    this.clear();
  }

  /**
   * Triggers sprite and texture reload across all active body renderers.
   */
  refreshSprites(): void {
    this.foreach((body) => {
      if (body?.renderer) body.renderer.refreshSprite();
    }, this);
  }

  /**
   * Applies a delta snapshot update received from the server.
   *
   * @remarks
   * Handles deletion of removed entities and groups, triggers explosion effects for destroyed
   * bullets/food/ships, registers newly spawned objects, and updates existing kinematic records.
   *
   * @param updates - Array of updated body states.
   * @param deletes - Array of deleted body IDs.
   * @param groups - Array of updated group states.
   * @param groupDeletes - Array of deleted group IDs.
   * @param time - Authoritative server snapshot timestamp in milliseconds.
   * @param myFleetID - Local player's own fleet group ID.
   */
  update(
    updates: BodyState[],
    deletes: number[],
    groups: GroupState[],
    groupDeletes: number[],
    time: number,
    myFleetID: number,
  ): void {
    let i = 0;
    const snapshotNow = performance.now();
    pruneStaticState(snapshotNow);

    const boomPositions = this._boomPositions;
    const foodDeletePositions = this._foodDeletePositions;
    const earlyBulletDeletePositions = this._earlyBulletDeletePositions;
    const newVolleys = this._newVolleys;
    const resolvedVolleys = this._resolvedVolleys;
    boomPositions.length = 0;
    foodDeletePositions.length = 0;
    earlyBulletDeletePositions.length = 0;
    newVolleys.clear();
    resolvedVolleys.length = 0;

    // delete objects that should no longer exist
    for (i = 0; i < deletes.length; i++) {
      const deleteKey = deletes[i];
      if (deleteKey === undefined) continue;

      const body = this.bodiesMap.get(deleteKey);
      if (body) {
        this.removeBodyFromGroup(body);
        this.bodiesMap.delete(deleteKey);
        Cache.count--;

        const spriteStr = String(body.Sprite || "");
        const renderer = body.renderer as RenderedObject | undefined;
        const pos =
          body.Position ??
          (renderer?.lastPosition &&
          (renderer.lastPosition.x !== 0 || renderer.lastPosition.y !== 0)
            ? renderer.lastPosition
            : body.OriginalPosition);
        const x = pos?.x ?? 0;
        const y = pos?.y ?? 0;

        if (spriteStr.startsWith("fish")) {
          if (!this.camera || this.camera.isWorldPointInView(x, y, 450)) {
            const color = spriteStr.split("_")[1] || "cyan";
            FX.spawnFoodExplosion(color, x, y);
          }
          if (GameAudio.isWithinArena(x, y)) {
            foodDeletePositions.push({ x, y });
          }
        } else if (
          spriteStr.startsWith("bullet") ||
          spriteStr.startsWith("laser")
        ) {
          const spawnTime = renderer?.spawnTime ?? snapshotNow;
          const lifetime = renderer?.bulletLifetime ?? 1840;
          const age = snapshotNow - spawnTime;
          // Only explode if destroyed early by collision (before natural fade-out)
          if (age < lifetime - 100) {
            if (!this.camera || this.camera.isWorldPointInView(x, y, 450)) {
              const parts = spriteStr.split("_");
              const color = parts.length > 1 ? parts[1] : "cyan";
              FX.spawnBulletExplosion(color, x, y);
            }
            earlyBulletDeletePositions.push({ x, y });
          }
        }

        if (body.renderer) body.renderer.destroy();
      }
    }

    // delete groups that should no longer exist
    for (i = 0; i < groupDeletes.length; i++) {
      const deleteKey = groupDeletes[i];
      if (deleteKey === undefined) continue;
      const group = this.groupsMap.get(deleteKey);

      if (group) {
        if (group.renderer) group.renderer.destroy();
        this.groupsMap.delete(deleteKey);
        const groupSet = this.bodiesByGroup.get(deleteKey);
        if (groupSet && groupSet.size === 0) {
          this.bodiesByGroup.delete(deleteKey);
        }
        this.groupsDirty = true;
      }
    }

    // update groups that should be here
    for (i = 0; i < groups.length; i++) {
      const group = groups[i];
      if (!group) continue;
      let existing = this.groupsMap.get(group.ID);

      if (!existing) {
        if (group.Type == 1) group.renderer = new Fleet(this.container, this);

        existing = group;
        this.groupsDirty = true;
      } else {
        if (existing.ZIndex !== group.ZIndex) {
          this.groupsDirty = true;
        }
        existing.ID = group.ID;
        existing.Caption = group.Caption;
        existing.Type = group.Type;
        existing.ZIndex = group.ZIndex;
        existing.CustomData = group.CustomData;
      }

      if (existing.renderer) existing.renderer.update(existing, myFleetID);

      this.groupsMap.set(group.ID, existing);
    }

    // update objects that should be here
    for (i = 0; i < updates.length; i++) {
      const update = updates[i];
      if (!update) continue;
      const existing = this.bodiesMap.get(update.ID);

      if (existing && existing === update) {
        this.syncBodyGroup(update, update.Group || 0);
        let group: GroupState | null = null;
        if (update.Group != 0) group = this.getGroup(update.Group) ?? null;
        update.group = group;
        update.zIndex = group ? group.ZIndex || 0 : 0;

        const renderer = update.renderer as RenderedObject | undefined;
        if (
          renderer &&
          update.Sprite !== renderer.currentSpriteName &&
          !(renderer instanceof Flag)
        ) {
          const spriteStr = String(update.Sprite || "");
          if (spriteStr.startsWith("ctf_flag") || spriteStr.includes("flag")) {
            renderer.destroy();
            update.renderer = new Flag(this.container, this);
          }
        }

        if (update.renderer) update.renderer.update(update, snapshotNow);
        continue;
      }

      this.bodiesMap.set(update.ID, update);

      if (existing) {
        this.removeBodyFromGroup(existing);
        this.addBodyToGroup(update, update.Group || 0);

        const spriteStr = String(update.Sprite || existing.Sprite || "");
        const isFlag =
          spriteStr.startsWith("ctf_flag") || spriteStr.includes("flag");
        if (isFlag && !(existing.renderer instanceof Flag)) {
          if (existing.renderer) existing.renderer.destroy();
          update.renderer = new Flag(this.container, this);
        } else {
          update.renderer = existing.renderer;
        }
        update.previous = false;

        existing.previous = false;
        existing.renderer = undefined;
        existing.obsolete = time;

        if (update.Size === -1) update.Size = existing.Size;

        if (update.Sprite === null) update.Sprite = existing.Sprite;

        if (update.OriginalAngle === -999)
          update.OriginalAngle = existing.OriginalAngle;
        if (update.AngularVelocity === -999)
          update.AngularVelocity = existing.AngularVelocity;

        let group: GroupState | null = null;
        if (update.Group != 0) group = this.getGroup(update.Group) ?? null;
        update.group = group;
        update.zIndex = 0;
        if (group) update.zIndex = group.ZIndex || 0;

        if (update.renderer) update.renderer.update(update, snapshotNow);
      }

      if (!existing) {
        this.addBodyToGroup(update, update.Group || 0);

        let group: GroupState | null = null;
        if (update.Group != 0) {
          group = this.getGroup(update.Group) ?? null;
          if (group) {
            switch (group.Type) {
              case 1: {
                let ship =
                  update.renderer instanceof Ship
                    ? update.renderer
                    : new Ship(this.container);
                update.renderer = ship;

                let fleet = group.renderer;
                if (!fleet) fleet = new Fleet(this.container, this);
                group.renderer = fleet;

                if (fleet) fleet.addShip(ship);
                break;
              }

              case 3:
              case 4:
                let bullet = update.renderer;
                if (!bullet) bullet = new Bullet(this.container, this);
                update.renderer = bullet;
                break;

              case 6:
                let tile = update.renderer;
                if (!tile) tile = new Tile(this.container, this);
                update.renderer = tile;
                break;
            }
          }
        }

        if (update.Sprite === "boom") {
          const colors = [
            "cyan",
            "blue",
            "cyan",
            "green",
            "orange",
            "pink",
            "red",
            "yellow",
          ];
          const color = colors[update.Mode] || "cyan";
          const boomX = update.OriginalPosition?.x ?? 0;
          const boomY = update.OriginalPosition?.y ?? 0;
          if (
            !this.camera ||
            this.camera.isWorldPointInView(boomX, boomY, 450)
          ) {
            FX.spawnShipExplosion(color, boomX, boomY, update.Size || 50);
          }
          boomPositions.push({ x: boomX, y: boomY });
          GameAudio.onShipExplode(boomX, boomY, update.Size || 50);
        } else {
          const spriteStr = String(update.Sprite || "");
          if (spriteStr.startsWith("bullet") || spriteStr.startsWith("laser")) {
            const volleyKey = update.Group || update.ID;
            const bx = update.OriginalPosition?.x ?? 0;
            const by = update.OriginalPosition?.y ?? 0;
            const entry = newVolleys.get(volleyKey);
            if (entry) {
              entry.sumX += bx;
              entry.sumY += by;
              entry.count += 1;
            } else {
              newVolleys.set(volleyKey, { sumX: bx, sumY: by, count: 1 });
            }
          }

          if (!update.renderer) {
            const isFlag =
              spriteStr.startsWith("ctf_flag") || spriteStr.includes("flag");
            if (isFlag) {
              update.renderer = new Flag(this.container, this);
            } else {
              update.renderer = new RenderedObject(this.container);
            }
          }

          update.group = group;
          update.zIndex = 0;
          if (group) update.zIndex = group.ZIndex || 0;

          if (update.renderer) update.renderer.update(update, snapshotNow);
        }

        Cache.count++;
      }
    }

    // Coalesce same-tick bullet hits when a boom or food pickup occurred at the same spot
    const COALESCE_RADIUS_SQ = 80 * 80;
    for (let b = 0; b < earlyBulletDeletePositions.length; b++) {
      const bp = earlyBulletDeletePositions[b];
      if (!bp) continue;
      let suppressed = false;
      for (let k = 0; k < boomPositions.length; k++) {
        const kp = boomPositions[k];
        if (!kp) continue;
        const dx = bp.x - kp.x;
        const dy = bp.y - kp.y;
        if (dx * dx + dy * dy <= COALESCE_RADIUS_SQ) {
          suppressed = true;
          break;
        }
      }
      if (!suppressed) {
        for (let f = 0; f < foodDeletePositions.length; f++) {
          const fp = foodDeletePositions[f];
          if (!fp) continue;
          const dx = bp.x - fp.x;
          const dy = bp.y - fp.y;
          if (dx * dx + dy * dy <= COALESCE_RADIUS_SQ) {
            suppressed = true;
            break;
          }
        }
      }
      if (!suppressed) {
        GameAudio.onBulletHit(bp.x, bp.y);
      }
    }

    const ownBodies =
      myFleetID !== 0 ? this.bodiesByGroup.get(myFleetID) : undefined;

    // Emit at most one food pickup chime per snapshot tick, gated to own-fleet proximity when alive
    if (foodDeletePositions.length > 0) {
      if (myFleetID === 0) {
        const firstFood = foodDeletePositions[0];
        if (firstFood) {
          GameAudio.onFoodCollect(firstFood.x, firstFood.y);
        }
      } else if (ownBodies) {
        const OWN_FOOD_PROXIMITY_SQ = 260 * 260;
        let bestFood: { x: number; y: number } | null = null;
        let bestDistSq = OWN_FOOD_PROXIMITY_SQ;
        for (let f = 0; f < foodDeletePositions.length; f++) {
          const fp = foodDeletePositions[f];
          if (!fp) continue;
          for (const ownBody of ownBodies) {
            const ox = ownBody.Position?.x ?? ownBody.OriginalPosition.x;
            const oy = ownBody.Position?.y ?? ownBody.OriginalPosition.y;
            const dx = fp.x - ox;
            const dy = fp.y - oy;
            const distSq = dx * dx + dy * dy;
            if (distSq <= bestDistSq) {
              bestDistSq = distSq;
              bestFood = fp;
            }
          }
        }
        if (bestFood) {
          GameAudio.onFoodCollect(bestFood.x, bestFood.y);
        }
      }
    }

    // Emit one deduplicated laser sound per volley group, prioritizing own fleet shots first
    if (newVolleys.size > 0) {
      const OWN_PROXIMITY_SQ = 220 * 220;
      for (const volley of newVolleys.values()) {
        const vx = volley.sumX / volley.count;
        const vy = volley.sumY / volley.count;
        let isOwn = false;
        if (ownBodies) {
          for (const ownBody of ownBodies) {
            const ox = ownBody.Position?.x ?? ownBody.OriginalPosition.x;
            const oy = ownBody.Position?.y ?? ownBody.OriginalPosition.y;
            const dx = vx - ox;
            const dy = vy - oy;
            if (dx * dx + dy * dy <= OWN_PROXIMITY_SQ) {
              isOwn = true;
              break;
            }
          }
        }
        resolvedVolleys.push({ vx, vy, count: volley.count, isOwn });
      }
      resolvedVolleys.sort((a, b) => Number(b.isOwn) - Number(a.isOwn));
      for (const volley of resolvedVolleys) {
        GameAudio.onLaserVolley(
          volley.vx,
          volley.vy,
          volley.count,
          volley.isOwn,
        );
      }
    }

    GameAudio.onSnapshotComplete();
  }

  /**
   * Executes the per-frame pre-render pass across all active bodies and groups
   * using direct loops (zero closure allocations and zero `.call()` dispatches).
   */
  preRenderAll(
    currentTime: number,
    interpolator: Interpolator,
    fleetID: number,
    isSpectating: boolean,
    camera: Camera | undefined,
    frameNow: number,
  ): void {
    if (this.groupsDirty) {
      this.sortGroups();
    }

    const group0Bodies = this.bodiesByGroup.get(0);
    if (group0Bodies) {
      for (const body of group0Bodies) {
        if (body.renderer) {
          body.renderer.preRender(
            currentTime,
            interpolator,
            fleetID,
            camera,
            frameNow,
          );
        }
      }
    }

    const sortedGroups = this.sortedGroups;
    for (let i = 0; i < sortedGroups.length; i++) {
      const group = sortedGroups[i];
      if (!group) continue;
      if (group.ID !== 0) {
        const bodiesInGroup = this.bodiesByGroup.get(group.ID);
        if (bodiesInGroup) {
          for (const body of bodiesInGroup) {
            if (body.renderer) {
              body.renderer.preRender(
                currentTime,
                interpolator,
                fleetID,
                camera,
                frameNow,
              );
            }
          }
        }
      }
    }

    const orphanBodySets = this.orphanBodySets;
    for (let i = 0; i < orphanBodySets.length; i++) {
      const bodiesInGroup = orphanBodySets[i];
      if (!bodiesInGroup) continue;
      for (const body of bodiesInGroup) {
        if (body.renderer) {
          body.renderer.preRender(
            currentTime,
            interpolator,
            fleetID,
            camera,
            frameNow,
          );
        }
      }
    }

    if (this.defaultGroup.renderer) {
      this.defaultGroup.renderer.preRender(
        currentTime,
        interpolator,
        fleetID,
        isSpectating,
        camera,
      );
    }

    for (let i = 0; i < sortedGroups.length; i++) {
      const group = sortedGroups[i];
      if (group?.renderer) {
        group.renderer.preRender(
          currentTime,
          interpolator,
          fleetID,
          isSpectating,
          camera,
        );
      }
    }
  }

  /**
   * Iterates through all active bodies in ascending group z-index order.
   *
   * @param action - Callback invoked for each body.
   * @param thisObj - Optional `this` context for callback execution.
   */
  foreach(action: (body: BodyState) => void, thisObj?: unknown): void {
    if (this.groupsDirty) {
      this.sortGroups();
    }

    const group0Bodies = this.bodiesByGroup.get(0);
    if (group0Bodies) {
      for (const body of group0Bodies) {
        action.call(thisObj, body);
      }
    }

    for (let i = 0; i < this.sortedGroups.length; i++) {
      const group = this.sortedGroups[i];
      if (group && group.ID !== 0) {
        const bodiesInGroup = this.bodiesByGroup.get(group.ID);
        if (bodiesInGroup) {
          for (const body of bodiesInGroup) {
            action.call(thisObj, body);
          }
        }
      }
    }

    for (let i = 0; i < this.orphanBodySets.length; i++) {
      const bodiesInGroup = this.orphanBodySets[i];
      if (!bodiesInGroup) continue;
      for (const body of bodiesInGroup) {
        action.call(thisObj, body);
      }
    }
  }

  /**
   * Iterates through all active groups in ascending z-index order.
   *
   * @param action - Callback invoked for each group.
   * @param thisObj - Optional `this` context for callback execution.
   */
  foreachGroup(action: (group: GroupState) => void, thisObj?: unknown): void {
    if (this.groupsDirty) {
      this.sortGroups();
    }

    action.call(thisObj, this.defaultGroup);

    for (let i = 0; i < this.sortedGroups.length; i++) {
      const group = this.sortedGroups[i];
      if (group) {
        action.call(thisObj, group);
      }
    }
  }

  /**
   * Retrieves a cached group state object by its authoritative group ID.
   *
   * @param groupID - Group identifier.
   * @returns `GroupState` or `undefined` if not present.
   */
  getGroup(groupID: number): GroupState | undefined {
    return this.groupsMap.get(groupID);
  }

  /**
   * Retrieves a cached body state object by its authoritative body ID.
   *
   * @param bodyID - Body identifier.
   * @returns `BodyState` or `undefined` if not present.
   */
  getBody(bodyID: number): BodyState | undefined {
    return this.bodiesMap.get(bodyID);
  }
}
