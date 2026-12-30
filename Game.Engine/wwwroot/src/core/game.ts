/**
 * @file Primary client orchestration module for Spaceone.io Remake.
 * @module core/game
 *
 * @remarks
 * Orchestrates all client-side subsystems:
 * - PixiJS WebGL canvas application and layered rendering container.
 * - FlatBuffers WebSocket network snapshot ingestion (`NetWorldView`).
 * - Entity state cache (`Cache`) synchronization and kinematic extrapolation.
 * - Smooth camera tracking with lag-decay physics.
 * - 60 FPS animation ticker loop (`app.ticker`).
 * - Player input aggregation and 100Hz control packet transmission.
 * - HUD, minimap, leaderboard, log notifications, and UI modal bindings.
 */

import "./bootstrap";
import "../styles/main.scss";
import * as PIXI from "pixi.js";
import { Game as FBGame } from "../network/game_generated";

import { Renderer } from "../rendering/renderer";
import { Background } from "../rendering/background";
import { Border } from "../rendering/border";
import { Overlay } from "../ui/overlay";
import { spriteIndices } from "../models/spriteIndices";
import { Camera } from "../rendering/camera";
import { Cache } from "../models/cache";
import type { BodyState, GroupState } from "../models/cache";
import { Interpolator } from "../rendering/interpolator";
import { Leaderboard, clear as clearLeaderboards } from "../ui/leaderboard";
import { Minimap } from "../ui/minimap";
import { HUD } from "../ui/hud";
import { Log } from "../ui/log";
import type { LogEntryExtraData } from "../ui/log";
import { Cooldown } from "../ui/cooldown";
import { FX } from "../models/fx";
import { Controls } from "../ui/controls";
import { message } from "../ui/chat";
import { Connection } from "../network/connection";
import { getToken } from "../network/discord";
import { WorldConfig } from "../models/worldConfig";
import { Settings } from "../ui/settings";
import { Events } from "./events";
import { ArenaLink } from "../network/arenaLink";
import {
  LobbyCallbacks,
  handlePrivateWorldClosed,
  selectCreatedPrivateWorld,
  toggleLobby,
  updateCurrentWorldPlayerCount,
} from "../network/lobby";
import type { WorldInfo } from "../network/lobby";
import "pixi-layers";
import * as pixi_tilemap from "pixi-tilemap";
import "../ui/changelog";
import "../ui/hintBox";
import { bootstrapPopups } from "../ui/popupUtils";
import { initPrivateWorld } from "../ui/privateWorld";
import { initFeaturedVideo } from "../ui/featuredVideo";
import { show, hide, fadeIn, animateOpacity } from "../ui/domUtils";
import { Vector2 } from "../math/vector2";
import { CustomContainer } from "../rendering/customContainer";
import { FastSwapContainer } from "../rendering/fastContainers";
import { preloadAllAssets } from "../rendering/atlasLoader";
import { prewarmCommonSpriteDefinitions } from "../models/renderedObject";
import { GameAudio } from "../audio/gameAudio";
import { ReplayController } from "../replay/replayBridge";
import { isReplayMode } from "../replay/virtualClock";

const replayMode = isReplayMode();
let replayDeathMenuEnabled = false;
let replayPovMode = true;

bootstrapPopups();
initPrivateWorld({
  onWorldCreated: (world) => {
    selectCreatedPrivateWorld(world);
  },
  onWorldDeleted: (arenaId) => {
    if (
      currentWorld &&
      currentWorld.isPrivate &&
      currentWorld.arenaID?.toLowerCase() === arenaId.toLowerCase()
    ) {
      // Server initiates a ~3.6s "Universe Collapsing" sequence when players are connected;
      // safety fallback refreshes only if still connected to this same private arena.
      const targetWorldKey = currentWorld.world;
      setTimeout(() => {
        if (
          currentWorld &&
          currentWorld.isPrivate &&
          currentWorld.arenaID?.toLowerCase() === arenaId.toLowerCase()
        ) {
          LobbyCallbacks.joinWorld?.(targetWorldKey);
        }
      }, 4200);
    } else {
      LobbyCallbacks.joinWorld?.("default");
    }
  },
});
if (!replayMode) {
  initFeaturedVideo();
}
GameAudio.init();

window.Game = window.Game || {};
const pixiAny = (window as any).PIXI;
pixiAny.tilemap = pixiAny.tilemap || pixi_tilemap;

const size = { width: 1000, height: 500 };
const canvas = document.getElementById("game-canvas") as HTMLCanvasElement;
let zoom = 1000;
/** Original Spaceone.io SolveCamera() per-60Hz-frame EMA drag (2/3 -> 33.3 ms lag at 60 Hz). */
const cameraDrag = 2 / 3;

PIXI.settings.SCALE_MODE = PIXI.SCALE_MODES.LINEAR;
const app = new PIXI.Application(<any>{
  view: canvas,
  transparent: true,
});
if (replayMode) {
  app.ticker.stop();
  app.ticker.minFPS = 1;
}
app.stage = new pixiAny.display.Stage();
(<any>app.stage).group.enableSort = true;
const container = new CustomContainer();
app.stage.addChild(container);

// Preload all assets and warm up GPU before gameplay
const assetsReadyPromise = preloadAllAssets(app, true).then(() => {
  prewarmCommonSpriteDefinitions();
});

const backgroundGroup = new pixiAny.display.Group(0, true);
const tileGroup = new pixiAny.display.Group(1, true);
const bodyGroup = new pixiAny.display.Group(2, true);

app.stage.addChild(new pixiAny.display.Layer(backgroundGroup));
app.stage.addChild(new pixiAny.display.Layer(tileGroup));
app.stage.addChild(new pixiAny.display.Layer(bodyGroup));

container.backgroundGroup = backgroundGroup;
container.bodyGroup = bodyGroup;

container.tiles = new (
  pixiAny.tilemap.CompositeRectTileLayer || pixi_tilemap.CompositeRectTileLayer
)(0);
container.tiles.parentGroup = tileGroup;
container.addChild(container.tiles);

const background = new Background(container);
const border = new Border(container);
container.plotly = document.getElementById("plotly");
const overlay = new Overlay(container, canvas, container.plotly);
container.entityContainer = new FastSwapContainer();
container.addChild(container.entityContainer);
FX.init(container);
const camera = new Camera(size);

const interpolator = new Interpolator();
const renderer = new Renderer(container, camera);
const leaderboard = new Leaderboard();
const minimap = new Minimap(app.stage, size);
const hud = new HUD();
const log = new Log();
const cooldown = new Cooldown();

let isSpectating = false;

let angle = 0.0;
let aimTarget = new Vector2(0, 0);
let d = 500; // for steering with arrows

let keyboardSteering = false;
let keyboardSteeringSpeed = 0.075;

/**
 * Current snapshot metadata of the active server world view.
 */
interface GameViewState {
  /** Authoritative server timestamp of the view packet in milliseconds. */
  time: number;
  /** Whether the local player currently has an active living fleet. */
  isAlive: boolean;
  /** Optional camera focus target entity (e.g. spectated fleet or player ship). */
  camera?: BodyState;
}

const cache = new Cache(container);
cache.camera = camera;
const selfNickContainer = document.getElementById("self-nick-container");
const _fbNetBody = new FBGame.Engine.Networking.FlatBuffers.NetBody();
const _fbOrigPos = new FBGame.Engine.Networking.FlatBuffers.Vec2();
const _fbVel = new FBGame.Engine.Networking.FlatBuffers.Vec2();
const _fbNetGroup = new FBGame.Engine.Networking.FlatBuffers.NetGroup();
const _fbCamera = new FBGame.Engine.Networking.FlatBuffers.NetBody();
const _updatesBuf: BodyState[] = [];
const _deletesBuf: number[] = [];
const _groupsBuf: GroupState[] = [];
const _groupDeletesBuf: number[] = [];
let view: GameViewState | null = null;
let serverTimeOffset: number | false = false;
let lastOffset = 0;
let gameTime = 0;
let lastPosition: Vector2 | null = null;
let worldSize = 1000;

let CustomData: string | null = null;
let CustomDataTime: number | null = null;

let currentWorld: WorldInfo | false = false;

Controls.registerCanvas(canvas);

const arenaClosingBanner = document.getElementById("arena-closing-banner");
let isArenaClosing = false;
let isArenaCollapseDangerShown = false;

function resetArenaClosingUi(): void {
  isArenaClosing = false;
  isArenaCollapseDangerShown = false;
  lastDangerZoneState = null;
  document.body.classList.remove("arena-collapsing");
  background.resetClosingFade();
  if (arenaClosingBanner) {
    arenaClosingBanner.hidden = true;
    arenaClosingBanner.textContent = "";
    arenaClosingBanner.classList.remove("arena-closing-banner--danger");
  }
  if (dangerZoneWarning) {
    dangerZoneWarning.classList.remove("danger-zone-warning--visible");
  }
}

const connection = new Connection();
connection.onPrivateWorldClosed = (reason: string) => {
  resetArenaClosingUi();
  clearDeathUiTimeout();
  lastAliveState = false;
  isSpectating = false;
  isSpawning = false;
  pendingSpawn = false;
  document.body.classList.remove("alive", "spectating");
  document.body.classList.add("dead");
  fadeIn(".visibility", 800);
  animateOpacity("#overlay", 0.8, 800);
  hide(".visibility3");
  handlePrivateWorldClosed(reason);
};
connection.onArenaClosing = (phase: string, secondsLeft: number) => {
  isArenaClosing = true;
  if (arenaClosingBanner) {
    arenaClosingBanner.hidden = false;
    if (phase === "collapsing") {
      isArenaCollapseDangerShown = true;
      arenaClosingBanner.textContent = "DANGER! UNIVERSE COLLAPSING!";
      arenaClosingBanner.classList.add("arena-closing-banner--danger");
      if (dangerZoneWarning) {
        dangerZoneWarning.classList.add("danger-zone-warning--visible");
      }
      document.body.classList.add("arena-collapsing");
      background.setClosingFade(true);
    } else {
      const secs = Math.max(1, Math.floor(secondsLeft));
      arenaClosingBanner.textContent = `ARENA CLOSING SOON (${secs}s)`;
      arenaClosingBanner.classList.remove("arena-closing-banner--danger");
    }
  }
};

function syncLiveClientSettings(): void {
  connection.bandwidthThrottle = Settings.bandwidth;
  hud.update();
  selfNickContainer?.classList.toggle("is-hidden", !Settings.showOwnName);
}

syncLiveClientSettings();
window.addEventListener("spaceone:settings-changed", syncLiveClientSettings);

window.Game.primaryConnection = connection;
window.Game.isBackgrounded = false;
window.Game.cache = cache;
window.Game.controls = Controls;

window.Game.reinitializeWorld = function () {
  if (currentWorld) Controls.initializeWorld(currentWorld);

  background.refreshSprite();
};

const arenaLink = new ArenaLink();

document
  .getElementById("generate-link-button")
  ?.addEventListener("click", function () {
    arenaLink.copy();
  });

function getCurrentGameTime(): number {
  return (
    performance.now() + (serverTimeOffset !== false ? serverTimeOffset : 0)
  );
}

/**
 * Deserializes a FlatBuffers `NetBody` network buffer into a strongly-typed `BodyState` object.
 *
 * @param cache - Entity cache instance.
 * @param body - Raw FlatBuffers NetBody pointer.
 * @param snapshotTime - Authoritative client time (ms) used to reconcile snapshot error offsets.
 * @returns Deserialized BodyState object, or `null` if body pointer is null.
 */
function bodyFromServer(
  cache: Cache,
  body: FBGame.Engine.Networking.FlatBuffers.NetBody | null,
  snapshotTime: number,
): BodyState | null {
  if (!body) return null;
  const id = body.id();
  const originalPosition = body.originalPosition(_fbOrigPos);
  const momentum = body.velocity(_fbVel);
  const groupID = body.group();

  const spriteIndex = body.sprite();
  let spriteName: string | null = null;
  if (spriteIndex >= 1000) spriteName = `map[${spriteIndex - 1000}]`;
  else spriteName = spriteIndices[spriteIndex] ?? null;

  const existing = cache.getBody(id);
  if (existing) {
    const prevVisual = interpolator.projectObject(existing, snapshotTime);
    const prevX = prevVisual.x;
    const prevY = prevVisual.y;

    existing.DefinitionTime = body.definitionTime();
    const sz = body.size();
    if (sz !== -1) existing.Size = sz * 5;
    if (spriteName !== null) existing.Sprite = spriteName;
    existing.Mode = body.mode();
    existing.Group = groupID;
    const origAngle = body.originalAngle();
    if (origAngle !== -999) existing.OriginalAngle = origAngle;
    const angVel = body.angularVelocity();
    if (angVel !== -999) existing.AngularVelocity = angVel;
    if (momentum) {
      if (existing.Momentum) {
        existing.Momentum.x = momentum.x();
        existing.Momentum.y = momentum.y();
      } else {
        existing.Momentum = new Vector2(momentum.x(), momentum.y());
      }
    }
    if (originalPosition) {
      if (existing.OriginalPosition) {
        existing.OriginalPosition.x = originalPosition.x();
        existing.OriginalPosition.y = originalPosition.y();
      } else {
        existing.OriginalPosition = new Vector2(
          originalPosition.x(),
          originalPosition.y(),
        );
      }
    }
    existing.lastProjectedTime = undefined;
    interpolator.reconcileSnapshot(existing, prevX, prevY, snapshotTime);
    return existing;
  }

  return {
    ID: id,
    DefinitionTime: body.definitionTime(),
    Size: (body.size() === -1 ? 0 : body.size()) * 5,
    Sprite: spriteName,
    Mode: body.mode(),
    Group: groupID,
    OriginalAngle: body.originalAngle() === -999 ? 0 : body.originalAngle(),
    AngularVelocity:
      body.angularVelocity() === -999 ? 0 : body.angularVelocity(),
    Momentum: momentum
      ? new Vector2(momentum.x(), momentum.y())
      : new Vector2(0, 0),
    OriginalPosition: originalPosition
      ? new Vector2(originalPosition.x(), originalPosition.y())
      : new Vector2(0, 0),
  };
}

/**
 * Deserializes a FlatBuffers `NetGroup` network buffer into a strongly-typed `GroupState` object.
 *
 * @param _cache - Entity cache instance.
 * @param group - Raw FlatBuffers NetGroup pointer.
 * @returns Deserialized GroupState object, or `null` if group pointer is null.
 */
function groupFromServer(
  _cache: Cache,
  group: FBGame.Engine.Networking.FlatBuffers.NetGroup | null,
): GroupState | null {
  if (!group) return null;
  let customData = group.customData();
  if (customData) {
    try {
      customData = JSON.parse(customData);
    } catch {
      // keep raw string
    }
  }

  return {
    ID: group.group(),
    Caption: group.caption() ?? undefined,
    Type: group.type(),
    ZIndex: group.zindex(),
    CustomData: customData ?? undefined,
  };
}

connection.onLeaderboard = (lb) => {
  const currentFleetID = fleetID || ownFleetID;
  leaderboard.update(lb, lastPosition ?? new Vector2(0, 0), currentFleetID);
  minimap.update(lb, worldSize, currentFleetID);
};

let fleetID = 0;
let ownFleetID = 0;
let lastAliveState: boolean | null = null;
let aliveSince: number | null = null;
let spawnGraceUntil = 0;
let joiningWorld = false;

const spawnButton = document.getElementById("spawn") as HTMLInputElement | null;
let isSpawning = false;
let pendingSpawn = false;
let spawnTimeout: ReturnType<typeof setTimeout> | null = null;
let deathUiTimeout: ReturnType<typeof setTimeout> | null = null;

function clearDeathUiTimeout(): void {
  if (deathUiTimeout) {
    clearTimeout(deathUiTimeout);
    deathUiTimeout = null;
  }
}

function setSpawnButtonState(state: "ready" | "connecting" | "spawning"): void {
  if (!spawnButton) return;
  if (state === "ready") {
    spawnButton.value = "PLAY";
    spawnButton.disabled = false;
    spawnButton.classList.remove("btn--disabled");
  } else if (state === "connecting") {
    spawnButton.value = "CONNECTING...";
    spawnButton.disabled = true;
    spawnButton.classList.add("btn--disabled");
  } else if (state === "spawning") {
    spawnButton.value = "JOINING...";
    spawnButton.disabled = true;
    spawnButton.classList.add("btn--disabled");
  }
}

connection.onConnected = () => {
  connection.sendAuthenticate(getToken() ?? "");
  if (pendingSpawn) {
    pendingSpawn = false;
    doSpawn();
  } else if (!isSpawning) {
    setSpawnButtonState("ready");
  }
};

connection.onDisconnected = () => {
  if (isSpawning || pendingSpawn) {
    setSpawnButtonState("connecting");
  }

  view = null;
  ownFleetID = 0;

  if (lastAliveState || isSpectating) {
    lastAliveState = false;
    isSpectating = false;
    isSpawning = false;
    pendingSpawn = false;
    if (spawnTimeout) {
      clearTimeout(spawnTimeout);
      spawnTimeout = null;
    }
    clearDeathUiTimeout();
    document.body.classList.remove("alive");
    document.body.classList.remove("spectating");
    document.body.classList.add("dead");
    fadeIn(".visibility", 1500);
    animateOpacity("#overlay", 0.8, 1000);
    hide(".visibility3");
  }
  GameAudio.setState(false, false, 0, worldSize);
};

connection.onView = (newView) => {
  viewCounter++;

  view = {
    time: newView.time(),
    isAlive: newView.isAlive(),
  };

  fleetID = newView.fleetID();
  if (view.isAlive) {
    ownFleetID = fleetID;
  }
  if (view.isAlive && !lastAliveState) {
    lastAliveState = true;
    isSpawning = false;
    pendingSpawn = false;
    spawnGraceUntil = performance.now() + GameAudio.getPostSpawnGraceMs();
    GameAudio.setState(true, false, ownFleetID, worldSize);
    GameAudio.onPlayerSpawn();
    clearDeathUiTimeout();
    if (spawnTimeout) {
      clearTimeout(spawnTimeout);
      spawnTimeout = null;
    }
    setSpawnButtonState("ready");
    isSpectating = false;
    document.body.classList.remove("dead");
    document.body.classList.remove("spectating");
    document.body.classList.add("alive");
    canvas.style.visibility = "initial";
    hide(".visibility");
    hide(".visibility4");
    show(".visibility2");
    show(".visibility3");
    hud.update();
    const overlay = document.getElementById("overlay");
    if (overlay) {
      overlay.style.transition = "none";
      overlay.style.opacity = "0";
    }
  } else if (!view.isAlive && lastAliveState) {
    lastAliveState = false;
    isSpawning = false;
    pendingSpawn = false;
    if (spawnTimeout) {
      clearTimeout(spawnTimeout);
      spawnTimeout = null;
    }
    setSpawnButtonState("ready");

    clearDeathUiTimeout();
    deathUiTimeout = setTimeout(function () {
      deathUiTimeout = null;
      document.body.classList.remove("alive");
      if (!replayMode || !replayPovMode) {
        document.body.classList.add("spectating");
      }
      document.body.classList.add("dead");
      if (!replayMode || replayDeathMenuEnabled) {
        fadeIn(".visibility", 2000);
        animateOpacity("#overlay", 0.8, 2000);
      }
      hide(".visibility3");
      hud.update();
    }, 1000);

    Events.Death((gameTime - (aliveSince ?? gameTime)) / 1000);
    GameAudio.setState(false, isSpectating, ownFleetID, worldSize);
    GameAudio.onPlayerDeath();
  }

  lastOffset = view.time - performance.now();
  if (serverTimeOffset === false) {
    serverTimeOffset = lastOffset;
  } else {
    const offsetDelta = lastOffset - serverTimeOffset;
    if (Math.abs(offsetDelta) > 250) {
      serverTimeOffset = lastOffset;
    } else {
      serverTimeOffset += offsetDelta * 0.05;
    }
  }
  const snapshotTime = getCurrentGameTime();

  const groupsLength = newView.groupsLength();
  _groupsBuf.length = 0;
  for (let u = 0; u < groupsLength; u++) {
    const group = newView.groups(u, _fbNetGroup);
    const parsed = groupFromServer(cache, group);
    if (parsed) _groupsBuf.push(parsed);
  }

  const updatesLength = newView.updatesLength();
  _updatesBuf.length = 0;
  for (let u = 0; u < updatesLength; u++) {
    const update = newView.updates(u, _fbNetBody);
    const parsed = bodyFromServer(cache, update, snapshotTime);
    if (parsed) _updatesBuf.push(parsed);
  }

  const announcementsLength = newView.announcementsLength();
  for (let u = 0; u < announcementsLength; u++) {
    const announcement = newView.announcements(u);
    if (!announcement) continue;
    switch (announcement.type()) {
      case "join": {
        const worldKey = announcement.text() ?? "";
        if (!joiningWorld && LobbyCallbacks.joinWorld) {
          joiningWorld = true;
          console.log("received join: " + worldKey);
          LobbyCallbacks.joinWorld(worldKey);
        }
        break;
      }
      default: {
        let extra: LogEntryExtraData | undefined = undefined;
        const extraRaw = announcement.extraData();
        if (extraRaw) {
          try {
            extra = JSON.parse(extraRaw);
          } catch {
            // ignore
          }
        }

        log.addEntry({
          type: announcement.type() ?? "",
          text: announcement.text() ?? "",
          pointsDelta: announcement.pointsDelta(),
          extraData: extra,
        });
        break;
      }
    }
  }

  updateCounter += updatesLength;

  _deletesBuf.length = 0;
  const deletesLength = newView.deletesLength();
  for (let d = 0; d < deletesLength; d++) {
    const del = newView.deletes(d);
    if (del !== null) _deletesBuf.push(del);
  }

  _groupDeletesBuf.length = 0;
  const groupDeletesLength = newView.groupDeletesLength();
  for (let d = 0; d < groupDeletesLength; d++) {
    const gdel = newView.groupDeletes(d);
    if (gdel !== null) _groupDeletesBuf.push(gdel);
  }

  if (newView.worldSize() !== border.worldSize) {
    worldSize = newView.worldSize();
    border.updateWorldSize(newView.worldSize());
  }

  GameAudio.setState(
    Boolean(lastAliveState),
    isSpectating,
    ownFleetID,
    worldSize,
  );

  cache.update(
    _updatesBuf,
    _deletesBuf,
    _groupsBuf,
    _groupDeletesBuf,
    snapshotTime,
    fleetID,
  );
  _updatesBuf.length = 0;
  _deletesBuf.length = 0;
  _groupsBuf.length = 0;
  _groupDeletesBuf.length = 0;
  overlay.update(newView.customData());

  const livePlayerCount = newView.playerCount();
  hud.playerCount = livePlayerCount;
  updateCurrentWorldPlayerCount(livePlayerCount);
  hud.spectatorCount = newView.spectatorCount();

  if (view.isAlive) {
    cooldown.setCooldown(newView.cooldownShoot());
    if (ownFleetID) {
      const ownFleetGroup = cache.getGroup(ownFleetID);
      if (ownFleetGroup?.Caption) {
        if (
          selfNickContainer &&
          selfNickContainer.textContent !== ownFleetGroup.Caption
        ) {
          selfNickContainer.textContent = ownFleetGroup.Caption;
        }
      }
    }
  } else {
    cooldown.hide();
  }

  view.camera =
    bodyFromServer(cache, newView.camera(_fbCamera), snapshotTime) ?? undefined;

  if (spawnOnView) {
    spawnOnView = false;
    doSpawn();
  }
};

let lastControl: {
  angle: number | null;
  aimTarget: Vector2 | null;
  boost: boolean | null;
  shoot: boolean | null;
  chat: string | null;
} = {
  angle: null,
  aimTarget: null,
  boost: null,
  shoot: null,
  chat: null,
};

if (!replayMode) {
  setInterval(() => {
    if (
      angle !== lastControl.angle ||
      aimTarget.x !== lastControl.aimTarget?.x ||
      aimTarget.y !== lastControl.aimTarget?.y ||
      Controls.boost !== lastControl.boost ||
      Controls.shoot !== lastControl.shoot ||
      message.txt !== lastControl.chat
    ) {
      let spectateControl: string | undefined = undefined;
      if (isSpectating) {
        if (Controls.shoot) spectateControl = "action:next";
        else spectateControl = "spectating";
      }

      let customData: string | undefined = undefined;

      if (message.time + 3000 > Date.now())
        customData = JSON.stringify({ chat: message.txt });

      connection.sendControl(
        angle,
        Controls.boost,
        Controls.shoot,
        aimTarget.x,
        aimTarget.y,
        spectateControl,
        customData,
      );

      lastControl.angle = angle;
      if (!lastControl.aimTarget) {
        lastControl.aimTarget = new Vector2(aimTarget.x, aimTarget.y);
      } else {
        lastControl.aimTarget.x = aimTarget.x;
        lastControl.aimTarget.y = aimTarget.y;
      }
      lastControl.boost = Controls.boost;
      lastControl.shoot = Controls.shoot;
      lastControl.chat = message.txt;
    }
  }, 10);
}

LobbyCallbacks.onLobbyClose = function () {
  clearLeaderboards();
};

let spawnOnView = false;
LobbyCallbacks.onWorldJoin = function (worldKey: string, world?: WorldInfo) {
  console.log(`onWorldJoin: ${worldKey} ${world}`);
  if (joiningWorld) {
    joiningWorld = false;
    spawnOnView = true;
  }

  currentWorld = world ?? false;
  if (world) {
    const arenaId = world.arenaID ?? world.arenaKey;
    const canonicalKey =
      world.worldKey ||
      (world.world?.includes("/") ? world.world.split("/").pop() : world.world);
    arenaLink.generate(canonicalKey, arenaId, world.isPrivate);

    // Keep clean mode in URL hash if user arrived via hash or switched mode
    // For private worlds, preserve the private route in hash
    const currentRoute = arenaLink.parseArenaRouteFromURL();
    if (world.isPrivate && arenaId) {
      arenaLink.updateURLHash(`private:${arenaId}`);
    } else if (currentRoute?.raw) {
      if (canonicalKey && canonicalKey !== "default") {
        arenaLink.updateURLHash(canonicalKey);
      } else {
        arenaLink.clearURLHash();
      }
    }
  }

  connection.disconnect();
  resetArenaClosingUi();
  cache.empty();
  view = null;
  lastAliveState = false;
  if (spawnOnView) {
    isSpectating = false;
  }
  ownFleetID = 0;
  GameAudio.setState(false, isSpectating, 0, worldSize);
  WorldConfig.resetToDefaults();
  connection.connect(worldKey);
  serverTimeOffset = false;

  Controls.initializeWorld(world);
};

/**
 * Initiates local player fleet spawning request to the connected server.
 */
function doSpawn(): void {
  if (isSpawning) return;

  if (
    !connection.connected ||
    !connection.socket ||
    connection.socket.readyState !== WebSocket.OPEN
  ) {
    pendingSpawn = true;
    setSpawnButtonState("connecting");
    return;
  }

  pendingSpawn = false;
  isSpawning = true;
  setSpawnButtonState("spawning");

  isSpectating = false;
  Events.Spawn();
  aliveSince = gameTime;
  connection.sendSpawn(
    Controls.nick,
    Controls.ship,
    Controls.color ?? "gray",
    getToken() ?? "",
  );

  if (selfNickContainer) selfNickContainer.textContent = Controls.nick;

  if (spawnTimeout) clearTimeout(spawnTimeout);
  spawnTimeout = setTimeout(() => {
    if (isSpawning && !lastAliveState) {
      isSpawning = false;
      setSpawnButtonState("ready");
    }
  }, 5000);
}
document.getElementById("spawn")?.addEventListener("click", doSpawn);
document.getElementById("spawn-spectate")?.addEventListener("click", doSpawn);

/**
 * Transitions the client into spectator camera mode.
 *
 * @param hideButton - Whether to hide the spectate toggle button (e.g. when launched via URL query).
 */
function startSpectate(hideButton = false) {
  isSpawning = false;
  pendingSpawn = false;
  if (spawnTimeout) {
    clearTimeout(spawnTimeout);
    spawnTimeout = null;
  }
  setSpawnButtonState("ready");

  isSpectating = true;
  ownFleetID = 0;
  GameAudio.setState(false, true, 0, worldSize);
  Events.Spectate();
  const overlay = document.getElementById("overlay");
  if (overlay) overlay.style.opacity = "0";
  document.body.classList.add("spectating");
  document.body.classList.add("dead");
  canvas.style.visibility = "initial";
  hide(".visibility");
  show(".visibility2");
  hide(".visibility3");
  hide(".visibility4");

  if (hideButton) {
    document.body.classList.add("spectate_only");
  }
  hud.update();
}

document.getElementById("spectate")?.addEventListener("click", () => {
  startSpectate();
});

/**
 * Exits spectating mode and returns to dead/lobby state.
 */
function stopSpectate() {
  isSpectating = false;
  GameAudio.setState(Boolean(lastAliveState), false, ownFleetID, worldSize);
  isSpawning = false;
  pendingSpawn = false;
  if (spawnTimeout) {
    clearTimeout(spawnTimeout);
    spawnTimeout = null;
  }
  setSpawnButtonState("ready");
  document.body.classList.remove("spectating");
  document.body.classList.remove("spectate_only");
  document.body.classList.add("dead");
  fadeIn(".visibility", 500);
  animateOpacity("#overlay", 0.8, 500);
  hud.update();
}

document.getElementById("stop-spectating")?.addEventListener("click", () => {
  stopSpectate();
  const deathScreen = document.getElementById("death-screen");
  if (deathScreen) {
    deathScreen.classList.remove("death-screen--visible");
    deathScreen.hidden = true;
  }
});

document.addEventListener("keydown", (e) => {
  if (e.defaultPrevented || window.popupShowing) return;
  if (e.key === "Escape" || e.keyCode === 27 || e.which === 27) {
    if (lastAliveState) {
      connection.sendExit();
    } else if (isSpectating) {
      stopSpectate();
    } else if (document.body.classList.contains("lobby")) {
      toggleLobby();
    } else {
      startSpectate();
    }
  }
});

/**
 * Recalculates canvas dimensions and Pixi stage scaling to maintain a 16:9 aspect ratio.
 */
const sizeCanvas = () => {
  let width;
  let height;
  if ((window.innerWidth * 9) / 16 >= window.innerHeight) {
    width = window.innerWidth;
    height = (width * 9) / 16;
  } else {
    height = window.innerHeight;
    width = (height * 16) / 9;
  }

  size.width = Math.floor(width);
  size.height = Math.floor(height);
  minimap.size(size);
  app.renderer.resize(width, height);
  container.scale.set(width / zoom, width / zoom);
  Controls.invalidateCanvasRect();
};

sizeCanvas();

window.addEventListener("resize", () => {
  sizeCanvas();
});

let frameCounter = 0;
let viewCounter = 0;
let updateCounter = 0;
let lastCamera = new Vector2(0, 0);

/**
 * Periodically reports FPS, update rates, and round-trip latency to HUD and Connection models.
 */
function doPing() {
  hud.framesPerSecond = frameCounter;
  connection.framesPerSecond = frameCounter;
  connection.viewsPerSecond = viewCounter;
  connection.updatesPerSecond = updateCounter;

  hud.latency = connection.latency;

  if (frameCounter === 0) {
    window.Game.isBackgrounded = true;
  } else window.Game.isBackgrounded = false;
  frameCounter = 0;
  viewCounter = 0;
  updateCounter = 0;
}

window.Game.isBackgrounded = document.hidden;
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    window.Game.isBackgrounded = false;
  }
});
if (!replayMode) {
  setInterval(doPing, 1000);
}

const graphics = new PIXI.Graphics();
container.addChild(graphics);

const fleetSizeDisplay = document.getElementById("fleet-size");
const dangerZoneWarning = document.getElementById("danger-zone-warning");

let lastCustomData: string | null = null;
let spotSprites: PIXI.Sprite[] = [];

const currentCameraPosition = new Vector2(0, 0);
const mouseScreenPos = new Vector2(0, 0);
const mouseWorldPos = new Vector2(0, 0);
let currentFleetSize = -1;
let lastDangerZoneState: boolean | null = null;

function compareNumbersAsc(a: number, b: number): number {
  return a - b;
}

const cameraMedianXs: number[] = [];
const cameraMedianYs: number[] = [];

/**
 * Computes the per-axis median world position of the given fleet's rendered ships,
 * matching original Spaceone.io's `SolveCamera()` behavior so trailing outliers
 * do not pull the camera backward.
 *
 * @param ships - Fleet ship visual controllers.
 * @param time - Authoritative client render time in milliseconds.
 * @returns Median world position, or `null` if no ships have a body snapshot.
 */
function computeFleetMedianPosition(
  ships: ReadonlyArray<{ body?: BodyState | null }>,
  time: number,
): { x: number; y: number } | null {
  cameraMedianXs.length = 0;
  cameraMedianYs.length = 0;

  for (let i = 0; i < ships.length; i++) {
    const body = ships[i]?.body;
    if (!body) continue;
    const projected = interpolator.projectObject(body, time);
    cameraMedianXs.push(projected.x);
    cameraMedianYs.push(projected.y);
  }

  const count = cameraMedianXs.length;
  if (count === 0) return null;
  if (count === 1) {
    return { x: cameraMedianXs[0]!, y: cameraMedianYs[0]! };
  }

  cameraMedianXs.sort(compareNumbersAsc);
  cameraMedianYs.sort(compareNumbersAsc);

  const mid = count >> 1;
  if (count % 2 === 1) {
    return { x: cameraMedianXs[mid]!, y: cameraMedianYs[mid]! };
  }
  return {
    x: 0.5 * (cameraMedianXs[mid - 1]! + cameraMedianXs[mid]!),
    y: 0.5 * (cameraMedianYs[mid - 1]! + cameraMedianYs[mid]!),
  };
}

// Game Loop
app.ticker.add(() => {
  window.Game.isBackgrounded = false;
  const _latency = connection.minLatency || 0;
  gameTime = getCurrentGameTime();
  frameCounter++;

  const ownGroup = cache.getGroup(fleetID);
  if (ownGroup?.renderer?.ships) {
    const shipCount = ownGroup.renderer.ships.length;
    if (fleetSizeDisplay && currentFleetSize !== shipCount) {
      if (
        view?.isAlive &&
        currentFleetSize > 0 &&
        shipCount > currentFleetSize &&
        performance.now() > spawnGraceUntil
      ) {
        GameAudio.onShipGain();
      }
      currentFleetSize = shipCount;
      fleetSizeDisplay.innerText = String(shipCount);
    }
  } else if (!view?.isAlive) {
    currentFleetSize = -1;
  }

  const position = currentCameraPosition;

  const fleetShips = ownGroup?.renderer?.ships;
  const fleetTarget =
    fleetShips && fleetShips.length > 0
      ? computeFleetMedianPosition(fleetShips, gameTime)
      : null;

  if (fleetTarget || (view && view.camera)) {
    const positionA =
      fleetTarget ?? interpolator.projectObject(view!.camera!, gameTime);
    const frameDtMs = Math.min(100, Math.max(0, app.ticker.deltaMS));
    const effectiveCameraDrag = Math.pow(cameraDrag, frameDtMs / (1000 / 60));
    position.x =
      positionA.x * (1 - effectiveCameraDrag) +
      lastCamera.x * effectiveCameraDrag;
    position.y =
      positionA.y * (1 - effectiveCameraDrag) +
      lastCamera.y * effectiveCameraDrag;

    lastCamera.x = position.x;
    lastCamera.y = position.y;

    camera.setView(position, zoom);
  } else {
    position.x = 0;
    position.y = 0;
  }
  container.pivot.x = position.x - zoom / 2;
  container.pivot.y = position.y - (zoom / 2) * (9 / 16);

  renderer.draw(cache, interpolator, gameTime, ownFleetID, isSpectating);
  GameAudio.setListener(position.x, position.y, camera.viewport.width);
  GameAudio.setState(
    Boolean(lastAliveState),
    isSpectating,
    ownFleetID,
    worldSize,
  );
  background.updateFocus(position);
  background.draw();
  if (isArenaClosing) {
    background.updateClosingFade(app.ticker.deltaTime);
  }
  minimap.checkDisplay();
  leaderboard.renderLeaderArrow(position, cache, interpolator, gameTime);
  cooldown.update(performance.now());

  if (lastPosition) {
    lastPosition.x = position.x;
    lastPosition.y = position.y;
  } else {
    lastPosition = new Vector2(position.x, position.y);
  }

  if (dangerZoneWarning && !isArenaCollapseDangerShown) {
    const isOutOfBounds =
      (Math.abs(position.x) > worldSize || Math.abs(position.y) > worldSize) &&
      Boolean(lastAliveState);
    GameAudio.updateDangerZone(isOutOfBounds, performance.now());
    if (isOutOfBounds !== lastDangerZoneState) {
      lastDangerZoneState = isOutOfBounds;
      dangerZoneWarning.classList.toggle(
        "danger-zone-warning--visible",
        isOutOfBounds,
      );
    }
  }

  log.check();

  if (Controls.mouseX) {
    if (
      Controls.numUp ||
      Controls.numUpRight ||
      Controls.numRight ||
      Controls.numDownRight ||
      Controls.numDown ||
      Controls.numDownLeft ||
      Controls.numLeft ||
      Controls.numUpLeft ||
      keyboardSteering
    ) {
      let i = 0;
      if (Controls.numUp) {
        angle = mergeSet(angle, (3 * Math.PI) / 2, i);
        i++;
      }
      if (Controls.numUpRight) {
        angle = mergeSet(angle, (7 * Math.PI) / 4, i);
        i++;
      }
      if (Controls.numRight) {
        angle = mergeSet(angle, 0, i);
        i++;
      }
      if (Controls.numDownRight) {
        angle = mergeSet(angle, Math.PI / 4, i);
        i++;
      }
      if (Controls.numDown) {
        angle = mergeSet(angle, Math.PI / 2, i);
        i++;
      }
      if (Controls.numDownLeft) {
        angle = mergeSet(angle, (3 * Math.PI) / 4, i);
        i++;
      }
      if (Controls.numLeft) {
        angle = mergeSet(angle, Math.PI, i);
        i++;
      }
      if (Controls.numUpLeft) {
        angle = mergeSet(angle, (5 * Math.PI) / 4, i);
        i++;
      }
      aimTarget.x = d * Math.cos(angle);
      aimTarget.y = d * Math.sin(angle);
      keyboardSteering = true;
    } else {
      mouseScreenPos.x = Controls.mouseX;
      mouseScreenPos.y = Controls.mouseY;
      camera.screenToWorld(mouseScreenPos, mouseWorldPos);
      angle = Controls.angle;
      aimTarget.x = mouseWorldPos.x - position.x;
      aimTarget.y = mouseWorldPos.y - position.y;
    }
  }

  if (CustomData !== lastCustomData) {
    lastCustomData = CustomData;

    for (let i = 0; i < spotSprites.length; i++) {
      const sprite = spotSprites[i];
      if (sprite) container.removeChild(sprite);
    }

    spotSprites = [];
  }
});

document.body.classList.remove("loading");

/**
 * Parses URL query parameters from a search string into key-value map.
 *
 * @param queryString - Raw query string (e.g. `window.location.search`).
 * @returns Map of decoded parameter keys and values.
 */
function parseQuery(queryString: string): Record<string, string> {
  const query: Record<string, string> = {};
  const pairs = (
    queryString[0] === "?" ? queryString.substring(1) : queryString
  ).split("&");
  for (let i = 0; i < pairs.length; i++) {
    const pair = pairs[i]?.split("=");
    if (pair && pair[0]) {
      query[decodeURIComponent(pair[0])] = decodeURIComponent(pair[1] || "");
    }
  }
  return query;
}

const query = parseQuery(window.location.search);
if (query["spectate"] && query["spectate"] !== "0") {
  startSpectate(true);
}

canvas.onmousemove = function () {
  keyboardSteering = false;
};

// clicking enter in nick causes fleet spawn
document.getElementById("nick")?.addEventListener("keyup", function (e) {
  if (e.keyCode === 13) {
    doSpawn();
  }
});

// clicking enter in spectate mode causes fleet spawn
document.body.addEventListener("keydown", function (e) {
  if (document.body.classList.contains("spectating") && e.keyCode === 13) {
    doSpawn();
  }
});

// toggle worlds with W
const worlds = document.getElementById("worlds");
document.body.addEventListener("keydown", function (e) {
  if (
    document.body.classList.contains("dead") &&
    document.getElementById("nick") !== document.activeElement &&
    e.keyCode === 87 &&
    worlds
  ) {
    if (worlds.classList.contains("closed")) {
      worlds.classList.remove("closed");
    } else {
      worlds.classList.add("closed");
    }
  }
});

document.getElementById("wcancel")?.addEventListener("click", function () {
  worlds?.classList.add("closed");
});

/**
 * Computes an iterative weighted average angle across multiple keyboard directional inputs.
 *
 * @param a0 - Running accumulator angle in radians.
 * @param a - New target direction angle in radians.
 * @param i - Number of accumulated directions so far.
 * @returns Merged angle in radians.
 */
function mergeSet(a0: number, a: number, i: number): number {
  let ret = (a0 * i + a) / (i + 1);
  if (Math.abs(a - a0) > Math.PI) {
    ret += Math.PI;
  }
  return ret;
}

const shakingElements: HTMLElement[] = [];

/**
 * Animates a physical shake / vibration effect on a DOM element.
 *
 * @param element - Target HTML element to shake.
 * @param magnitude - Maximum displacement in pixels or degrees (default: 16).
 * @param angular - Whether to apply rotational shake instead of translational shake.
 */
export function shake(
  element: HTMLElement,
  magnitude = 16,
  angular = false,
): void {
  let tiltAngle = 1;
  let counter = 1;
  const numberOfShakes = 15;

  const startX = 0;
  const startY = 0;
  const startAngle = 0;
  const magnitudeUnit = magnitude / numberOfShakes;

  const randomInt = (min: number, max: number): number => {
    return Math.floor(Math.random() * (max - min + 1)) + min;
  };

  if (shakingElements.indexOf(element) === -1) {
    shakingElements.push(element);

    if (angular) {
      angularShake();
    } else {
      upAndDownShake();
    }
  }

  function upAndDownShake(): void {
    if (counter < numberOfShakes) {
      element.style.transform = "translate(" + startX + "px, " + startY + "px)";
      magnitude -= magnitudeUnit;

      const randomX = randomInt(-magnitude, magnitude);
      const randomY = randomInt(-magnitude, magnitude);

      element.style.transform =
        "translate(" + randomX + "px, " + randomY + "px)";
      counter += 1;

      requestAnimationFrame(upAndDownShake);
    }

    if (counter >= numberOfShakes) {
      element.style.transform = "translate(" + startX + ", " + startY + ")";
      shakingElements.splice(shakingElements.indexOf(element), 1);
    }
  }

  function angularShake(): void {
    if (counter < numberOfShakes) {
      element.style.transform = "rotate(" + startAngle + "deg)";
      magnitude -= magnitudeUnit;

      const angle = Number(magnitude * tiltAngle).toFixed(2);
      element.style.transform = "rotate(" + angle + "deg)";
      counter += 1;
      tiltAngle *= -1;

      requestAnimationFrame(angularShake);
    }

    if (counter >= numberOfShakes) {
      element.style.transform = "rotate(" + startAngle + "deg)";
      shakingElements.splice(shakingElements.indexOf(element), 1);
    }
  }
}

if (replayMode) {
  const replayController = new ReplayController({
    injectPacket: (payload: Uint8Array) => {
      connection.injectRawPacket(payload);
    },
    resetSession: () => {
      clearDeathUiTimeout();
      cache.empty();
      clearLeaderboards();
      view = null;
      fleetID = 0;
      ownFleetID = 0;
      lastAliveState = null;
      serverTimeOffset = false;
      lastOffset = 0;
      gameTime = 0;
      lastCamera.x = 0;
      lastCamera.y = 0;
      lastPosition = null;
      currentFleetSize = -1;
      lastDangerZoneState = null;
      isSpectating = !replayPovMode;
      document.body.classList.remove("alive");
      document.body.classList.add("dead");
      document.body.classList.toggle("spectating", !replayPovMode);
      const overlayEl = document.getElementById("overlay");
      if (overlayEl) {
        overlayEl.style.transition = "none";
        overlayEl.style.opacity = "0";
      }
      if (dangerZoneWarning) {
        dangerZoneWarning.classList.remove("danger-zone-warning--visible");
      }
      if (fleetSizeDisplay) {
        fleetSizeDisplay.innerText = "0";
      }
      GameAudio.setState(false, !replayPovMode, 0, worldSize);
      app.ticker.lastTime = performance.now() - 1000 / 60;
    },
    stepRenderFrame: (nowMs: number) => {
      app.ticker.update(nowMs);
    },
    setZoom: (nextZoom: number) => {
      if (nextZoom > 0) {
        zoom = nextZoom;
        sizeCanvas();
      }
    },
    setDeathMenuEnabled: (enabled: boolean) => {
      replayDeathMenuEnabled = enabled;
    },
    setPovMode: (pov: boolean) => {
      replayPovMode = pov;
      isSpectating = !pov;
    },
    getStateSnapshot: () => {
      const ownGroup = fleetID > 0 ? cache.getGroup(fleetID) : undefined;
      return {
        isAlive: Boolean(view?.isAlive),
        fleetID,
        shipCount:
          ownGroup?.renderer?.ships?.length ?? Math.max(0, currentFleetSize),
        cameraX: currentCameraPosition.x,
        cameraY: currentCameraPosition.y,
        serverTime: view?.time ?? 0,
        trackedName: ownGroup?.Caption ?? "",
      };
    },
    waitForAtlases: () => assetsReadyPromise,
  });

  (
    window as unknown as { __spaceoneReplay?: ReplayController }
  ).__spaceoneReplay = replayController;
}
