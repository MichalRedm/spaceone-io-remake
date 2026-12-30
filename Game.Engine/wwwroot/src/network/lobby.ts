/**
 * @file Arena browser, lobby modal UI, and world discovery coordinator.
 * @module network/lobby
 */

import { escapeHtml } from "../ui/leaderboard";
import { pressPopup, closePopup } from "../ui/popupUtils";
import { ArenaLink } from "./arenaLink";
import { isReplayMode } from "../replay/virtualClock";
import {
  clearOwnedPrivateWorld,
  copyPrivateInviteUrl,
  deleteOwnedPrivateWorld,
  formatCountdown,
  getOwnedPrivateWorld,
  openCreateWorldModal,
} from "../ui/privateWorld";
import { showConnectionErrorToast } from "../ui/toast";

const arenaLinkHelper = new ArenaLink();

/**
 * Metadata descriptor for an active game world or custom arena.
 */
export interface WorldInfo {
  /** Fully qualified world key (e.g. `'us.spaceone.io/default'`). */
  world: string;
  /** Display title of the world. */
  name: string;
  /** World gameplay description. */
  description: string;
  /** Custom instructions or mode details. */
  instructions?: string;
  /** Current active player count. */
  players?: number;
  /** Thumbnail image asset key. */
  image?: string;
  /** Short shareable arena identifier. */
  arenaID?: string;
  /** Case-insensitive arena match key. */
  arenaKey?: string;
  /** Canonical world key (e.g. 'robo', 'ctf', 'default'). */
  worldKey?: string;
  /** Gameplay ruleset mode (e.g. 'robo', 'ctf', 'team', 'duel', 'ffa'). */
  gameMode?: string;
  /** Whether the arena is private or unlisted. */
  isPrivate?: boolean;
  /** Remaining seconds until the hard maximum lifetime expires (private arenas). */
  remainingSeconds?: number | null;
  /** Remaining seconds until the empty/idle timeout expires (private arenas). */
  emptyRemainingSeconds?: number | null;
  /** Whether zero human players are currently connected (private arenas). */
  isEmpty?: boolean | null;
  /** Idle timeout threshold in seconds (private arenas). */
  idleTimeoutSeconds?: number | null;
  /** Allowed ship skin color themes. */
  allowedColors?: string[];
  [key: string]: unknown;
}

/**
 * Event callbacks emitted by the lobby browser.
 */
export interface LobbyCallbacksType {
  /** Fired when the lobby dialog is dismissed. */
  onLobbyClose: (() => void) | null;
  /** Fired when a player selects a world to join. */
  onWorldJoin: ((worldKey: string, worldInfo?: WorldInfo) => void) | null;
  /** Direct callback to trigger world join. */
  joinWorld: ((worldKey: string) => void) | null;
}

let allWorlds: Record<string, WorldInfo> | null = null;
let lastKeys: string | null = null;
let currentJoinedWorldKey: string | null = null;

function getModeTheme(world: WorldInfo): {
  icon: string;
  defaultDesc: string;
} {
  const mode = (world.gameMode || world.worldKey || "ffa").toLowerCase();
  if (mode.includes("bothell")) {
    return {
      icon: "fa-fire",
      defaultDesc:
        "Battle against adaptive AI combat drones. Ideal for practicing aim, fleet steering, and dash mechanics.",
    };
  }
  if (mode.includes("robo")) {
    return {
      icon: "fa-robot",
      defaultDesc: "An empty world for training.",
    };
  }
  if (mode.includes("ctf")) {
    return {
      icon: "fa-flag",
      defaultDesc:
        "Team-based tactical warfare. Infiltrate the enemy base, steal their flag, and defend your own. First to 5 wins!",
    };
  }
  if (mode.includes("team")) {
    return {
      icon: "fa-users",
      defaultDesc:
        "Two teams clash in deep space. Coordinate with teammates (Blue vs. Red) to wipe out the opposition.",
    };
  }
  if (mode.includes("duel")) {
    return {
      icon: "fa-bolt",
      defaultDesc:
        "Intense 1v1 fleet duel. Test your combat reflexes and dogfighting skills in an enclosed arena.",
    };
  }
  return {
    icon: "fa-crosshairs",
    defaultDesc:
      "Classic free-for-all space combat. Destroy enemy fleets, collect stars, and dominate the leaderboard.",
  };
}

function cleanText(raw?: string): string {
  if (!raw) return "";
  return raw.replace(/<[^>]*>?/gm, "").trim();
}

let lastPillCount: number | null = null;
let countdownTimer: ReturnType<typeof setInterval> | null = null;
let lastSyncTimestampMs = Date.now();
let pendingCloseConfirmArenaId: string | null = null;

function getEffectiveRemaining(world: WorldInfo): number | null {
  const elapsedSec = Math.floor((Date.now() - lastSyncTimestampMs) / 1000);
  const maxRem =
    typeof world.remainingSeconds === "number"
      ? Math.max(0, world.remainingSeconds - elapsedSec)
      : null;
  const emptyRem =
    world.isEmpty && typeof world.emptyRemainingSeconds === "number"
      ? Math.max(0, world.emptyRemainingSeconds - elapsedSec)
      : null;

  if (maxRem !== null && emptyRem !== null) return Math.min(maxRem, emptyRem);
  return maxRem ?? emptyRem;
}

function formatTimerBadgeText(world: WorldInfo): string {
  const elapsedSec = Math.floor((Date.now() - lastSyncTimestampMs) / 1000);
  const maxRem =
    typeof world.remainingSeconds === "number"
      ? Math.max(0, world.remainingSeconds - elapsedSec)
      : null;
  const emptyRem =
    world.isEmpty && typeof world.emptyRemainingSeconds === "number"
      ? Math.max(0, world.emptyRemainingSeconds - elapsedSec)
      : null;

  if (emptyRem !== null && (maxRem === null || emptyRem <= maxRem)) {
    return `Empty · ${formatCountdown(emptyRem)}`;
  }
  if (maxRem !== null) {
    return formatCountdown(maxRem);
  }
  return "";
}

function tickPrivateCountdowns(): void {
  if (!allWorlds) return;
  for (const world of Object.values(allWorlds)) {
    if (!world.isPrivate || !world.arenaID) continue;
    const badge = document.getElementById(
      `world-timer-${escapeHtml(world.arenaID)}`,
    );
    if (badge) {
      const text = formatTimerBadgeText(world);
      badge.textContent = text;
      badge.classList.toggle(
        "world-card__timer--empty",
        Boolean(world.isEmpty && world.emptyRemainingSeconds != null),
      );
    }
  }

  const activeWorld = resolveWorldInfo(currentJoinedWorldKey);
  updateSelectorTimer(activeWorld);
}

function updateSelectorTimer(worldInfo?: WorldInfo): void {
  const timerEl = document.getElementById("world-selector-timer");
  if (!timerEl) return;
  if (!worldInfo?.isPrivate) {
    timerEl.hidden = true;
    timerEl.textContent = "";
    return;
  }
  const rem = getEffectiveRemaining(worldInfo);
  if (rem === null) {
    timerEl.hidden = true;
    return;
  }
  timerEl.textContent = formatCountdown(rem);
  timerEl.hidden = false;
}

function startCountdownTick(): void {
  if (!countdownTimer) {
    countdownTimer = setInterval(tickPrivateCountdowns, 1000);
  }
}

function stopCountdownTick(): void {
  if (countdownTimer) {
    clearInterval(countdownTimer);
    countdownTimer = null;
  }
}

/**
 * Resolves WorldInfo from allWorlds by full URL, worldKey, arenaID, or suffix match.
 */
export function resolveWorldInfo(
  worldKey: string | null,
): WorldInfo | undefined {
  if (!allWorlds || !worldKey) return undefined;
  if (allWorlds[worldKey]) return allWorlds[worldKey];
  const lower = worldKey.toLowerCase();
  return Object.values(allWorlds).find(
    (w) =>
      w.world?.toLowerCase() === lower ||
      w.worldKey?.toLowerCase() === lower ||
      w.arenaID?.toLowerCase() === lower ||
      w.arenaKey?.toLowerCase() === lower ||
      w.world?.toLowerCase().endsWith("/" + lower),
  );
}

/**
 * Live updates the player count badge for the current world from WebSocket view frames.
 */
export function updateCurrentWorldPlayerCount(count: number): void {
  if (lastPillCount === count) {
    return;
  }
  lastPillCount = count;

  const worldInfo = resolveWorldInfo(currentJoinedWorldKey);
  if (worldInfo) {
    worldInfo.players = count;
  }

  const playersEl = document.getElementById("world-selector-players");
  if (playersEl) {
    playersEl.textContent = `${count} Online`;
    playersEl.classList.toggle("world-selector__badge--has-players", count > 0);
  }

  if (worldInfo) {
    const safeWorld = escapeHtml(worldInfo.world);
    const countEl = document.getElementById(`world-count-${safeWorld}`);
    if (countEl) countEl.textContent = String(count);

    const card = document.getElementById(`world-card-${safeWorld}`);
    if (card) {
      const hasPlayers = count > 0;
      card.classList.toggle("world-card--empty", !hasPlayers);
      const playersContainer = card.querySelector(".world-card__players");
      if (playersContainer) {
        playersContainer.classList.toggle(
          "world-card__players--active",
          hasPlayers,
        );
      }
    }
  }
}

function updateSelectorPill(worldInfo?: WorldInfo): void {
  const nameEl = document.getElementById("world-selector-name");
  const playersEl = document.getElementById("world-selector-players");
  const iconEl = document.querySelector(".world-selector__icon");
  if (!nameEl || !playersEl) return;

  if (iconEl) {
    iconEl.innerHTML = worldInfo?.isPrivate
      ? '<i class="fas fa-lock"></i>'
      : '<i class="fas fa-globe-americas"></i>';
  }

  if (worldInfo) {
    nameEl.textContent =
      worldInfo.name ||
      worldInfo.worldKey?.toUpperCase() ||
      (worldInfo.isPrivate ? "Private Arena" : "FFA");
    const count = worldInfo.players ?? 0;
    lastPillCount = count;
    playersEl.textContent = `${count} Online`;
    playersEl.classList.toggle("world-selector__badge--has-players", count > 0);
  }
  updateSelectorTimer(worldInfo);
}

function highlightSelectedCard(selectedWorldKey: string | null): void {
  if (!allWorlds) return;
  for (const wKey in allWorlds) {
    const safeKey = escapeHtml(wKey);
    const card = document.getElementById(`world-card-${safeKey}`);
    const statusEl = document.getElementById(`world-status-${safeKey}`);
    if (card) {
      const isSelected = wKey === selectedWorldKey;
      card.classList.toggle("world-card--selected", isSelected);
      if (statusEl) {
        statusEl.innerHTML = isSelected
          ? '<i class="fas fa-check"></i> ACTIVE'
          : "JOIN &rarr;";
        statusEl.classList.toggle("world-card__status--current", isSelected);
      }
    }
  }
}

function buildList(response: WorldInfo[]): void {
  lastSyncTimestampMs = Date.now();
  const owned = getOwnedPrivateWorld();
  const hasActiveOwned = Boolean(
    owned &&
    response.some(
      (w) =>
        w.isPrivate &&
        w.arenaID &&
        w.arenaID.toLowerCase() === owned.arenaId.toLowerCase(),
    ),
  );

  let keys = hasActiveOwned ? "owned:" : "create:";
  response.forEach((w) => (keys += ":" + w.world));

  if (allWorlds != null) {
    if (lastKeys === keys) return updateList(response);
  }
  lastKeys = keys;

  allWorlds = {};
  lastPillCount = null;

  let html = "";
  for (const world of response) {
    allWorlds[world.world] = world;

    const safeWorld = escapeHtml(world.world);
    const safeName = escapeHtml(world.name);
    const safeArenaId = escapeHtml(world.arenaID ?? "");
    const isOwned = Boolean(
      owned &&
      world.isPrivate &&
      world.arenaID &&
      world.arenaID.toLowerCase() === owned.arenaId.toLowerCase(),
    );
    const { icon, defaultDesc } = getModeTheme(world);
    const cleanedDesc = cleanText(world.description);
    const displayDesc =
      cleanedDesc &&
      cleanedDesc.length > 15 &&
      !cleanedDesc.toLowerCase().startsWith("blue vs. red") &&
      cleanedDesc !== "FFA Arena"
        ? cleanedDesc
        : defaultDesc;

    const playersCount = world.players ?? 0;
    const isSelected = world.world === currentJoinedWorldKey;
    const timerText = world.isPrivate ? formatTimerBadgeText(world) : "";
    const isEmptyWarning = Boolean(
      world.isPrivate && world.isEmpty && world.emptyRemainingSeconds != null,
    );

    html += `
      <div id="world-card-${safeWorld}" class="world-card ${world.isPrivate ? "world-card--private" : ""} ${isSelected ? "world-card--selected" : ""} ${playersCount === 0 ? "world-card--empty" : ""}" data-world="${safeWorld}">
        <div class="world-card__header">
          <div class="world-card__title">
            <i class="fas ${world.isPrivate ? "fa-lock" : icon}"></i> ${safeName}
          </div>
          ${world.isPrivate ? `<span id="world-timer-${safeArenaId}" class="world-card__timer ${isEmptyWarning ? "world-card__timer--empty" : ""}">${escapeHtml(timerText)}</span>` : ""}
        </div>
        <div class="world-card__body">
          <p class="world-card__desc">${escapeHtml(displayDesc)}</p>
          ${
            isOwned
              ? `
            <div class="world-card__actions">
              <button type="button" class="world-card__action-btn" data-pw-copy="${safeArenaId}">Copy Link</button>
              <button type="button" class="world-card__action-btn world-card__action-btn--danger" data-pw-close="${safeArenaId}">${pendingCloseConfirmArenaId === world.arenaID ? "Confirm Close" : "Close"}</button>
            </div>
          `
              : ""
          }
        </div>
        <div class="world-card__footer">
          <span class="world-card__players ${playersCount > 0 ? "world-card__players--active" : ""}">
            <i class="fas fa-users"></i> <span id="world-count-${safeWorld}">${playersCount}</span> online
          </span>
          <span id="world-status-${safeWorld}" class="world-card__status ${isSelected ? "world-card__status--current" : ""}">
            ${isSelected ? '<i class="fas fa-check"></i> ACTIVE' : "JOIN &rarr;"}
          </span>
        </div>
      </div>
    `;
  }

  if (!hasActiveOwned) {
    html += `
      <div id="world-card-create-private" class="world-card world-card--create" role="button" tabindex="0">
        <div class="world-card__create-icon"><i class="fas fa-plus"></i></div>
        <div class="world-card__create-title">Create Private Arena</div>
        <p class="world-card__create-desc">Host a temporary room and share an invite link.</p>
      </div>
    `;
  }

  const container = document.getElementById("worlds-grid");
  if (container) {
    container.innerHTML = html;

    container.querySelectorAll(".world-card[data-world]").forEach((card) => {
      card.addEventListener("click", () => {
        const worldKey = card.getAttribute("data-world");
        if (worldKey) {
          joinWorld(worldKey);
        }
      });
    });

    const createCard = document.getElementById("world-card-create-private");
    if (createCard) {
      createCard.addEventListener("click", () => {
        openCreateWorldModal();
      });
      createCard.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openCreateWorldModal();
        }
      });
    }

    container
      .querySelectorAll<HTMLButtonElement>("[data-pw-copy]")
      .forEach((btn) => {
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          const arenaId = btn.dataset.pwCopy;
          if (!arenaId) return;
          void copyPrivateInviteUrl(arenaId).then((ok) => {
            if (ok) {
              btn.textContent = "Copied!";
              setTimeout(() => {
                btn.textContent = "Copy Link";
              }, 2000);
            }
          });
        });
      });

    container
      .querySelectorAll<HTMLButtonElement>("[data-pw-close]")
      .forEach((btn) => {
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          const arenaId = btn.dataset.pwClose;
          if (!arenaId) return;
          if (pendingCloseConfirmArenaId !== arenaId) {
            pendingCloseConfirmArenaId = arenaId;
            btn.textContent = "Confirm Close";
            setTimeout(() => {
              if (pendingCloseConfirmArenaId === arenaId) {
                pendingCloseConfirmArenaId = null;
                btn.textContent = "Close";
              }
            }, 4000);
            return;
          }
          pendingCloseConfirmArenaId = null;
          void deleteOwnedPrivateWorld(arenaId);
        });
      });
  }

  const activeWorld = resolveWorldInfo(currentJoinedWorldKey);
  if (activeWorld) {
    updateSelectorPill(activeWorld);
  }
}

function updateList(response: WorldInfo[]): void {
  lastSyncTimestampMs = Date.now();
  for (const world of response) {
    if (allWorlds) allWorlds[world.world] = world;
    const safeWorld = escapeHtml(world.world);
    const countEl = document.getElementById(`world-count-${safeWorld}`);
    if (countEl) countEl.textContent = String(world.players ?? 0);

    const card = document.getElementById(`world-card-${safeWorld}`);
    if (card) {
      const hasPlayers = (world.players ?? 0) > 0;
      card.classList.toggle("world-card--empty", !hasPlayers);
      const playersContainer = card.querySelector(".world-card__players");
      if (playersContainer) {
        playersContainer.classList.toggle(
          "world-card__players--active",
          hasPlayers,
        );
      }
    }

    if (world.isPrivate && world.arenaID) {
      const timerEl = document.getElementById(
        `world-timer-${escapeHtml(world.arenaID)}`,
      );
      if (timerEl) {
        timerEl.textContent = formatTimerBadgeText(world);
        timerEl.classList.toggle(
          "world-card__timer--empty",
          Boolean(world.isEmpty && world.emptyRemainingSeconds != null),
        );
      }
    }
  }

  const activeWorld = resolveWorldInfo(currentJoinedWorldKey);
  if (activeWorld) {
    updateSelectorPill(activeWorld);
  }
}

const controls = document.querySelector(".controls");
const social = document.querySelector(".social");
let showing = false;
let firstLoad = true;
let hostName = window.location.host || "localhost:5000";
let worldConnect = "default";
let manualHostSet = false;
let manualWorldSet = false;

if (firstLoad) {
  const url = new URL(window.location.href);
  const hostParam = url.searchParams.get("host");

  if (hostParam != null) {
    manualHostSet = true;
    hostName = hostParam;
  }

  const worldParam = url.searchParams.get("world");

  if (worldParam != null) {
    manualWorldSet = true;
    worldConnect = worldParam;
  }
}

export const LobbyCallbacks: LobbyCallbacksType = {
  onLobbyClose: null,
  onWorldJoin: null,
  joinWorld: null,
};

LobbyCallbacks.joinWorld = function (worldKey: string) {
  refreshList(worldKey);
};

function handleInvalidArenaFallback(response: WorldInfo[]): void {
  // Truly invalid or expired private arena
  pressPopup("invalidArena");

  // Fallback to preferred world from localStorage, or default
  let preferredWorld: string | null = null;
  try {
    preferredWorld = localStorage.getItem("spaceone_preferred_world");
  } catch {
    // ignore localStorage errors
  }

  let fallbackWorld: WorldInfo | undefined;
  if (preferredWorld) {
    fallbackWorld = response.find(
      (w: WorldInfo) =>
        w.world === preferredWorld ||
        w.worldKey === preferredWorld ||
        w.world?.endsWith("/" + preferredWorld),
    );
  }

  if (!fallbackWorld) {
    const defaultWorldKey = hostName + "/" + worldConnect;
    fallbackWorld =
      response.find(
        (w: WorldInfo) =>
          w.world === defaultWorldKey || w.world?.endsWith("/" + worldConnect),
      ) || response[0];
  }

  if (fallbackWorld) {
    joinWorld(fallbackWorld.world);
  }
}

function refreshList(autoJoinWorld?: string | boolean): void {
  const isMenuVisible =
    document.querySelector(".view-state--menu:not([hidden])") !== null;
  if (!showing && !firstLoad && !autoJoinWorld && !isMenuVisible) return;

  const autoJoin = firstLoad || !!autoJoinWorld;
  const targetWorldParam =
    typeof autoJoinWorld === "string" ? autoJoinWorld : null;

  firstLoad = false;

  const includeIds = new Set<string>();
  const owned = getOwnedPrivateWorld();
  if (owned?.arenaId) includeIds.add(owned.arenaId);
  const currentInfo = resolveWorldInfo(currentJoinedWorldKey);
  if (currentInfo?.isPrivate && currentInfo.arenaID) {
    includeIds.add(currentInfo.arenaID);
  }
  const includeParam =
    includeIds.size > 0
      ? `&includePrivate=${encodeURIComponent(Array.from(includeIds).join(","))}`
      : "";

  const cacheBuster = `_t=${Date.now()}`;
  fetch(`/api/v1/world/all?${cacheBuster}${includeParam}`, {
    method: "GET",
    cache: "no-store",
    headers: {
      "Content-Type": "application/json; charset=utf-8",
    },
  })
    .then((r) => r.json())
    .then(
      ({ success, response }: { success: boolean; response: WorldInfo[] }) => {
        const world = worldConnect;
        if (success) {
          if (
            owned?.arenaId &&
            !response.some(
              (w) =>
                w.isPrivate &&
                w.arenaID &&
                w.arenaID.toLowerCase() === owned.arenaId.toLowerCase(),
            )
          ) {
            clearOwnedPrivateWorld(owned.arenaId);
          }
          buildList(response);

          if (autoJoin) {
            if (targetWorldParam) {
              joinWorld(targetWorldParam);
            } else {
              const parsedRoute = arenaLinkHelper.parseArenaRouteFromURL();

              if (parsedRoute && parsedRoute.raw) {
                // Tier 1: Search for world by exact arenaID if specified
                let matchedWorld: WorldInfo | undefined;
                if (parsedRoute.arenaId) {
                  matchedWorld = response.find(
                    (w: WorldInfo) =>
                      (w.arenaID &&
                        w.arenaID.toLowerCase() ===
                          parsedRoute.arenaId?.toLowerCase()) ||
                      (w.arenaKey &&
                        w.arenaKey.toLowerCase() ===
                          parsedRoute.arenaId?.toLowerCase()),
                  );
                }

                // Tier 2: If exact arena not found or not specified, search by mode / worldKey
                if (!matchedWorld && parsedRoute.worldKey) {
                  const targetKey = parsedRoute.worldKey.toLowerCase();
                  matchedWorld = response.find(
                    (w: WorldInfo) =>
                      (w.worldKey && w.worldKey.toLowerCase() === targetKey) ||
                      (w.gameMode && w.gameMode.toLowerCase() === targetKey) ||
                      w.world?.toLowerCase().endsWith("/" + targetKey) ||
                      w.world?.toLowerCase() === targetKey,
                  );

                  // If we had a specific arenaId that expired, notify the user gracefully and update hash
                  if (matchedWorld && parsedRoute.arenaId) {
                    console.info(
                      `Arena ${parsedRoute.arenaId} has expired. Connecting to active ${matchedWorld.name} world.`,
                    );
                    arenaLinkHelper.updateURLHash(
                      matchedWorld.worldKey &&
                        matchedWorld.worldKey !== "default"
                        ? matchedWorld.worldKey
                        : "",
                    );
                  }
                }

                // Tier 3: If still not matched, check if raw matches a world
                if (!matchedWorld) {
                  const rawLower = parsedRoute.raw.toLowerCase();
                  matchedWorld = response.find(
                    (w: WorldInfo) =>
                      w.world?.toLowerCase() === rawLower ||
                      w.world?.toLowerCase().endsWith("/" + rawLower),
                  );
                }

                if (matchedWorld) {
                  joinWorld(matchedWorld.world);
                } else {
                  // If not found in public list, attempt targeted direct query
                  // (allows joining unlisted / private worlds via direct link or arena ID)
                  const queryCandidate = parsedRoute.arenaId || parsedRoute.raw;
                  fetch(
                    `/api/v1/world/all?worldName=${encodeURIComponent(queryCandidate)}&_t=${Date.now()}`,
                    {
                      method: "GET",
                      cache: "no-store",
                      headers: {
                        "Content-Type": "application/json; charset=utf-8",
                      },
                    },
                  )
                    .then((r) => r.json())
                    .then(
                      ({
                        success: targetSuccess,
                        response: targetResponse,
                      }: {
                        success: boolean;
                        response: WorldInfo[];
                      }) => {
                        if (
                          targetSuccess &&
                          targetResponse &&
                          targetResponse.length > 0
                        ) {
                          const directMatch = targetResponse[0];
                          if (allWorlds) {
                            allWorlds[directMatch.world] = directMatch;
                          }
                          joinWorld(directMatch.world);
                        } else {
                          handleInvalidArenaFallback(response);
                        }
                      },
                    )
                    .catch(() => {
                      handleInvalidArenaFallback(response);
                    });
                }
              } else {
                // No URL route provided: Check localStorage for preferred world, else default
                let targetWorldKey: string | undefined;
                let preferredWorld: string | null = null;
                try {
                  preferredWorld = localStorage.getItem(
                    "spaceone_preferred_world",
                  );
                } catch {
                  // ignore localStorage errors
                }

                let targetWorld: WorldInfo | undefined;
                if (preferredWorld) {
                  targetWorld = response.find(
                    (w: WorldInfo) =>
                      w.world === preferredWorld ||
                      w.worldKey === preferredWorld ||
                      w.world?.endsWith("/" + preferredWorld),
                  );
                }

                if (!targetWorld) {
                  const defaultWorldKey = hostName + "/" + world;
                  targetWorld =
                    response.find(
                      (w: WorldInfo) =>
                        w.world === defaultWorldKey ||
                        w.world?.endsWith("/" + world),
                    ) || response[0];
                }

                if (targetWorld) {
                  targetWorldKey = targetWorld.world;
                } else {
                  targetWorldKey = hostName + "/" + world;
                }

                joinWorld(targetWorldKey);
              }
            }
          }
        }
      },
    );
}

let pollTimer: ReturnType<typeof setInterval> | null = null;
let idleMenuTimer: ReturnType<typeof setInterval> | null = null;

function startPolling(): void {
  if (!pollTimer) {
    pollTimer = setInterval(refreshList, 2000);
  }
}

function stopPolling(): void {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function startIdlePolling(): void {
  if (!idleMenuTimer) {
    idleMenuTimer = setInterval(() => {
      if (!showing && !document.hidden) {
        refreshList(false);
      }
    }, 20000);
  }
}

function hide(): void {
  closePopup("worlds");
  controls?.classList.remove("blur");
  social?.classList.remove("blur");
  document.body.classList.remove("lobby");
  showing = false;
  stopPolling();
  stopCountdownTick();

  if (LobbyCallbacks.onLobbyClose) LobbyCallbacks.onLobbyClose();
}

function show(): void {
  controls?.classList.add("blur");
  social?.classList.add("blur");
  document.body.classList.add("lobby");
  showing = true;
  pressPopup("worlds");
  refreshList(false);
  startPolling();
  startCountdownTick();
}

function joinWorld(worldKey: string): void {
  currentJoinedWorldKey = worldKey;
  lastPillCount = null;
  const worldInfo = resolveWorldInfo(worldKey);
  if (worldInfo?.world) {
    currentJoinedWorldKey = worldInfo.world;
  }
  const canonicalKey =
    worldInfo?.worldKey ||
    (worldKey.includes("/") ? worldKey.split("/").pop() : worldKey);
  if (canonicalKey && !worldInfo?.isPrivate) {
    try {
      localStorage.setItem("spaceone_preferred_world", canonicalKey);
    } catch {
      // ignore localStorage write errors
    }
  }

  updateSelectorPill(worldInfo);
  highlightSelectedCard(currentJoinedWorldKey);

  if (LobbyCallbacks.onWorldJoin)
    LobbyCallbacks.onWorldJoin(worldKey, worldInfo);
  hide();
}

/**
 * Toggles visibility of the worlds lobby modal overlay.
 */
export function toggleLobby(): void {
  if (!showing) show();
  else hide();
}

/**
 * Registers and immediately joins a newly created private arena.
 */
export function selectCreatedPrivateWorld(world: WorldInfo): void {
  if (!allWorlds) allWorlds = {};
  allWorlds[world.world] = world;
  lastKeys = null;
  lastSyncTimestampMs = Date.now();
  joinWorld(world.world);
  refreshList(false);
}

/**
 * Handles clean server-side closure or expiration of the currently joined private arena.
 */
export function handlePrivateWorldClosed(reason?: string): void {
  const currentInfo = resolveWorldInfo(currentJoinedWorldKey);
  if (currentInfo?.arenaID) {
    clearOwnedPrivateWorld(currentInfo.arenaID);
  }
  arenaLinkHelper.clearURLHash();
  lastKeys = null;

  showConnectionErrorToast(
    reason === "Private arena not found or expired"
      ? "This private arena does not exist or has expired."
      : "This private arena has closed.",
    5000,
    true,
  );

  let fallbackTarget = "default";
  try {
    const preferred = localStorage.getItem("spaceone_preferred_world");
    if (preferred && !preferred.includes("private")) {
      fallbackTarget = preferred;
    }
  } catch {
    // ignore storage errors
  }

  refreshList(fallbackTarget);
}

window.addEventListener("spaceone:popup-opened", (e: Event) => {
  const customEvent = e as CustomEvent<{ popup?: string }>;
  if (customEvent.detail?.popup === "worlds") {
    if (!showing) {
      controls?.classList.add("blur");
      social?.classList.add("blur");
      document.body.classList.add("lobby");
      showing = true;
      refreshList(false);
      startPolling();
      startCountdownTick();
    }
  }
});

window.addEventListener("spaceone:popup-closed", (e: Event) => {
  const customEvent = e as CustomEvent<{ popup?: string }>;
  if (customEvent.detail?.popup === "worlds") {
    if (showing) {
      controls?.classList.remove("blur");
      social?.classList.remove("blur");
      document.body.classList.remove("lobby");
      showing = false;
      stopPolling();
      stopCountdownTick();
      if (LobbyCallbacks.onLobbyClose) LobbyCallbacks.onLobbyClose();
    }
  }
});

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    refreshList(false);
  }
});

window.addEventListener("focus", () => {
  refreshList(false);
});

if (!isReplayMode()) {
  startIdlePolling();
  refreshList(false);
}
