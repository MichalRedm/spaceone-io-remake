/**
 * @file Private world creation modal, owner-token persistence, and invite sharing helpers.
 * @module ui/privateWorld
 */

import { closePopup, pressPopup } from "./popupUtils";
import { showConnectionErrorToast } from "./toast";
import type { WorldInfo } from "../network/lobby";

/** Game modes supported when creating a temporary private world. */
export type PrivateWorldMode = "ffa" | "duel" | "team" | "ctf";

/** Arena size presets supported by the backend private world API. */
export type PrivateWorldSize = "small" | "medium" | "large" | "dynamic";

/** Persisted ownership credentials stored in `localStorage`. */
export interface OwnedPrivateWorld {
  arenaId: string;
  worldKey: string;
  ownerToken: string;
}

interface SizeOption {
  value: PrivateWorldSize;
  label: string;
  detail: string;
}

interface ModeConfig {
  label: string;
  defaultSize: PrivateWorldSize;
  sizes: SizeOption[];
  supportsBots: boolean;
}

interface PrivateWorldApiResponse {
  success?: boolean;
  statusCode?: number;
  response?: Partial<WorldInfo> & {
    ownerToken?: string;
    invitePath?: string;
    error?: string;
    nextSlotInSeconds?: number | null;
    deleted?: boolean;
  };
}

const OWNED_STORAGE_KEY = "spaceone_owned_private_world";

const MODE_CONFIGS: Record<PrivateWorldMode, ModeConfig> = {
  ffa: {
    label: "FFA",
    defaultSize: "medium",
    supportsBots: true,
    sizes: [
      { value: "small", label: "Small", detail: "750" },
      { value: "medium", label: "Medium", detail: "1500" },
      { value: "large", label: "Large", detail: "2500" },
      { value: "dynamic", label: "Dynamic", detail: "1500–4000" },
    ],
  },
  duel: {
    label: "Duel",
    defaultSize: "small",
    supportsBots: true,
    sizes: [
      { value: "small", label: "Small", detail: "750" },
      { value: "medium", label: "Medium", detail: "1500" },
    ],
  },
  team: {
    label: "Team",
    defaultSize: "medium",
    supportsBots: false,
    sizes: [
      { value: "small", label: "Small", detail: "1000" },
      { value: "medium", label: "Medium", detail: "1500" },
      { value: "large", label: "Large", detail: "2500" },
    ],
  },
  ctf: {
    label: "CTF",
    defaultSize: "medium",
    supportsBots: false,
    sizes: [
      { value: "medium", label: "Medium", detail: "1500" },
      { value: "large", label: "Large", detail: "2500" },
    ],
  },
};

let selectedMode: PrivateWorldMode = "ffa";
let selectedSize: PrivateWorldSize = "medium";
let selectedDuration = 60;
let selectedBots = 0;
let isSubmitting = false;
let initialized = false;
let lastCreatedWorld: WorldInfo | null = null;
let onWorldCreatedCallback: ((world: WorldInfo) => void) | null = null;
let onWorldDeletedCallback: ((arenaId: string) => void) | null = null;

/**
 * Reads the player's persisted owned private world record from `localStorage`.
 */
export function getOwnedPrivateWorld(): OwnedPrivateWorld | null {
  try {
    const raw = localStorage.getItem(OWNED_STORAGE_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    if (
      parsed &&
      typeof parsed === "object" &&
      "arenaId" in parsed &&
      "worldKey" in parsed &&
      "ownerToken" in parsed
    ) {
      const rec = parsed as OwnedPrivateWorld;
      if (rec.arenaId && rec.worldKey && rec.ownerToken) {
        return rec;
      }
    }
  } catch {
    // ignore storage parse errors
  }
  return null;
}

/**
 * Persists ownership credentials for a newly created private world.
 */
export function saveOwnedPrivateWorld(owned: OwnedPrivateWorld): void {
  try {
    localStorage.setItem(OWNED_STORAGE_KEY, JSON.stringify(owned));
  } catch {
    // ignore storage write errors
  }
}

/**
 * Clears the persisted owned private world record. If `arenaId` is provided,
 * clears only when it matches the stored arena.
 */
export function clearOwnedPrivateWorld(arenaId?: string): void {
  try {
    if (arenaId) {
      const existing = getOwnedPrivateWorld();
      if (
        existing &&
        existing.arenaId.toLowerCase() !== arenaId.toLowerCase()
      ) {
        return;
      }
    }
    localStorage.removeItem(OWNED_STORAGE_KEY);
  } catch {
    // ignore storage errors
  }
}

/**
 * Formats a duration in seconds into a concise human-readable countdown string.
 */
export function formatCountdown(totalSeconds: number): string {
  const clamped = Math.max(0, Math.floor(totalSeconds));
  if (clamped <= 0) return "Closing...";
  const hours = Math.floor(clamped / 3600);
  const minutes = Math.floor((clamped % 3600) / 60);
  const seconds = clamped % 60;

  if (hours > 0) {
    return `${hours}h ${minutes}m`;
  }
  if (minutes > 0) {
    return `${minutes}m ${String(seconds).padStart(2, "0")}s`;
  }
  return `${seconds}s`;
}

/**
 * Copies a private arena invite URL (`#private:<arenaId>`) to the clipboard.
 */
export function copyPrivateInviteUrl(arenaId: string): Promise<boolean> {
  const url = `${window.location.origin}/#private:${arenaId}`;
  return copyTextToClipboard(url);
}

/**
 * Copies arbitrary text to the clipboard using Clipboard API with `execCommand` fallback.
 */
export function copyTextToClipboard(text: string): Promise<boolean> {
  if (!text) return Promise.resolve(false);

  if (navigator.clipboard && navigator.clipboard.writeText) {
    return navigator.clipboard
      .writeText(text)
      .then(() => true)
      .catch(() => fallbackCopyText(text));
  }
  return Promise.resolve(fallbackCopyText(text));
}

function fallbackCopyText(text: string): boolean {
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "true");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  textarea.remove();
  return ok;
}

/**
 * Deletes the player's owned private world on the server using the stored `ownerToken`.
 */
export async function deleteOwnedPrivateWorld(
  arenaId?: string,
): Promise<boolean> {
  const owned = getOwnedPrivateWorld();
  const targetId = arenaId ?? owned?.arenaId;
  if (!owned || !targetId) return false;
  if (owned.arenaId.toLowerCase() !== targetId.toLowerCase()) return false;

  try {
    const res = await fetch(
      `/api/v1/world/private/${encodeURIComponent(targetId)}`,
      {
        method: "DELETE",
        headers: {
          "X-Owner-Token": owned.ownerToken,
        },
      },
    );

    if (res.ok || res.status === 404) {
      clearOwnedPrivateWorld(targetId);
      onWorldDeletedCallback?.(targetId);
      return true;
    }

    const payload = (await res
      .json()
      .catch(() => null)) as PrivateWorldApiResponse | null;
    const msg = payload?.response?.error ?? "Failed to close private arena.";
    showConnectionErrorToast(msg, 4000);
    return false;
  } catch {
    showConnectionErrorToast("Network error closing private arena.", 4000);
    return false;
  }
}

/**
 * Opens the Create Private Arena modal reset to the Configure view.
 */
export function openCreateWorldModal(): void {
  const formView = document.getElementById("create-world-form-view");
  const shareView = document.getElementById("create-world-share-view");
  if (formView) formView.hidden = false;
  if (shareView) shareView.hidden = true;
  setFormError("");
  syncFormUI();
  closePopup("worlds");
  pressPopup("createWorld");
}

function setFormError(message: string): void {
  const errorEl = document.getElementById("create-world-error");
  if (!errorEl) return;
  errorEl.textContent = message;
  errorEl.hidden = message.length === 0;
}

function formatCapacityHint(nextSlotInSeconds?: number | null): string {
  if (typeof nextSlotInSeconds !== "number" || nextSlotInSeconds <= 0) {
    return "Try again in a few minutes.";
  }
  const minutes = Math.ceil(nextSlotInSeconds / 60);
  if (minutes <= 1) {
    return "Earliest slot may open in ~1m.";
  }
  return `Earliest slot may open in ~${minutes}m.`;
}

function syncFormUI(): void {
  const modeCfg = MODE_CONFIGS[selectedMode];

  document
    .querySelectorAll<HTMLButtonElement>("[data-pw-mode]")
    .forEach((btn) => {
      const m = btn.dataset.pwMode as PrivateWorldMode | undefined;
      btn.classList.toggle("create-world__chip--active", m === selectedMode);
      btn.setAttribute("aria-pressed", String(m === selectedMode));
    });

  const validSizes = new Set(modeCfg.sizes.map((s) => s.value));
  if (!validSizes.has(selectedSize)) {
    selectedSize = modeCfg.defaultSize;
  }

  const sizeContainer = document.getElementById("create-world-size-options");
  if (sizeContainer) {
    sizeContainer.innerHTML = modeCfg.sizes
      .map(
        (opt) => `
        <button
          type="button"
          class="create-world__chip ${opt.value === selectedSize ? "create-world__chip--active" : ""}"
          data-pw-size="${opt.value}"
          aria-pressed="${opt.value === selectedSize}"
        >
          <span class="create-world__chip-label">${opt.label}</span>
          <span class="create-world__chip-detail">${opt.detail}</span>
        </button>
      `,
      )
      .join("");

    sizeContainer
      .querySelectorAll<HTMLButtonElement>("[data-pw-size]")
      .forEach((btn) => {
        btn.addEventListener("click", () => {
          const val = btn.dataset.pwSize as PrivateWorldSize | undefined;
          if (val) {
            selectedSize = val;
            syncFormUI();
          }
        });
      });
  }

  document
    .querySelectorAll<HTMLButtonElement>("[data-pw-duration]")
    .forEach((btn) => {
      const d = Number(btn.dataset.pwDuration);
      btn.classList.toggle(
        "create-world__chip--active",
        d === selectedDuration,
      );
      btn.setAttribute("aria-pressed", String(d === selectedDuration));
    });

  const botsSection = document.getElementById("create-world-bots-section");
  if (botsSection) {
    botsSection.hidden = !modeCfg.supportsBots;
  }
  if (!modeCfg.supportsBots) {
    selectedBots = 0;
  }

  document
    .querySelectorAll<HTMLButtonElement>("[data-pw-bots]")
    .forEach((btn) => {
      const b = Number(btn.dataset.pwBots);
      btn.classList.toggle("create-world__chip--active", b === selectedBots);
      btn.setAttribute("aria-pressed", String(b === selectedBots));
    });

  const submitBtn = document.getElementById(
    "create-world-submit",
  ) as HTMLButtonElement | null;
  if (submitBtn) {
    submitBtn.disabled = isSubmitting;
    submitBtn.textContent = isSubmitting ? "Creating..." : "Create Arena";
  }
}

async function handleCreateSubmit(): Promise<void> {
  if (isSubmitting) return;
  isSubmitting = true;
  setFormError("");
  syncFormUI();

  const nameInput = document.getElementById(
    "create-world-name",
  ) as HTMLInputElement | null;
  const rawName = nameInput?.value.trim() ?? "";

  try {
    const res = await fetch("/api/v1/world/private", {
      method: "POST",
      headers: {
        "Content-Type": "application/json; charset=utf-8",
      },
      body: JSON.stringify({
        mode: selectedMode,
        size: selectedSize,
        durationMinutes: selectedDuration,
        bots: MODE_CONFIGS[selectedMode].supportsBots ? selectedBots : 0,
        name: rawName,
      }),
    });

    const payload = (await res
      .json()
      .catch(() => null)) as PrivateWorldApiResponse | null;
    const data = payload?.response;

    if (!res.ok || !data || !data.arenaID || !data.ownerToken || !data.world) {
      const baseError = data?.error ?? "Could not create private arena.";
      if (res.status === 429 && data?.nextSlotInSeconds != null) {
        setFormError(
          `${baseError} ${formatCapacityHint(data.nextSlotInSeconds)}`,
        );
      } else {
        setFormError(baseError);
      }
      return;
    }

    const worldInfo: WorldInfo = {
      ...(data as WorldInfo),
      isPrivate: true,
    };

    saveOwnedPrivateWorld({
      arenaId: data.arenaID,
      worldKey: data.worldKey ?? `private-${data.arenaID}`,
      ownerToken: data.ownerToken,
    });

    lastCreatedWorld = worldInfo;
    onWorldCreatedCallback?.(worldInfo);

    showShareView(worldInfo);
  } catch {
    setFormError("Network error while creating private arena.");
  } finally {
    isSubmitting = false;
    syncFormUI();
  }
}

function showShareView(worldInfo: WorldInfo): void {
  const formView = document.getElementById("create-world-form-view");
  const shareView = document.getElementById("create-world-share-view");
  const urlInput = document.getElementById(
    "private-world-invite-url",
  ) as HTMLInputElement | null;
  const summaryEl = document.getElementById("private-world-share-summary");
  const copyBtn = document.getElementById("private-world-copy-btn");

  if (formView) formView.hidden = true;
  if (shareView) shareView.hidden = false;

  const inviteUrl = `${window.location.origin}/#private:${worldInfo.arenaID}`;
  if (urlInput) {
    urlInput.value = inviteUrl;
  }
  if (copyBtn) {
    copyBtn.textContent = "Copy Link";
    copyBtn.classList.remove("create-world__copy-btn--copied");
  }
  if (summaryEl) {
    const modeLabel =
      MODE_CONFIGS[selectedMode]?.label ?? selectedMode.toUpperCase();
    const expiryText =
      typeof worldInfo.remainingSeconds === "number"
        ? formatCountdown(worldInfo.remainingSeconds)
        : `${selectedDuration}m`;
    summaryEl.textContent = `${worldInfo.name} · ${modeLabel} · Closes in ${expiryText} (or after 10 min empty)`;
  }
}

/**
 * Initializes event listeners for the Create Private Arena modal.
 */
export function initPrivateWorld(options: {
  onWorldCreated: (world: WorldInfo) => void;
  onWorldDeleted: (arenaId: string) => void;
}): void {
  onWorldCreatedCallback = options.onWorldCreated;
  onWorldDeletedCallback = options.onWorldDeleted;

  if (initialized) return;
  initialized = true;

  document
    .querySelectorAll<HTMLButtonElement>("[data-pw-mode]")
    .forEach((btn) => {
      btn.addEventListener("click", () => {
        const m = btn.dataset.pwMode as PrivateWorldMode | undefined;
        if (m && MODE_CONFIGS[m]) {
          selectedMode = m;
          selectedSize = MODE_CONFIGS[m].defaultSize;
          syncFormUI();
        }
      });
    });

  document
    .querySelectorAll<HTMLButtonElement>("[data-pw-duration]")
    .forEach((btn) => {
      btn.addEventListener("click", () => {
        const d = Number(btn.dataset.pwDuration);
        if (Number.isFinite(d) && d > 0) {
          selectedDuration = d;
          syncFormUI();
        }
      });
    });

  document
    .querySelectorAll<HTMLButtonElement>("[data-pw-bots]")
    .forEach((btn) => {
      btn.addEventListener("click", () => {
        const b = Number(btn.dataset.pwBots);
        if (Number.isFinite(b) && b >= 0) {
          selectedBots = b;
          syncFormUI();
        }
      });
    });

  document
    .getElementById("create-world-submit")
    ?.addEventListener("click", () => {
      void handleCreateSubmit();
    });

  const copyBtn = document.getElementById("private-world-copy-btn");
  copyBtn?.addEventListener("click", () => {
    const urlInput = document.getElementById(
      "private-world-invite-url",
    ) as HTMLInputElement | null;
    const text = urlInput?.value ?? "";
    void copyTextToClipboard(text).then((ok) => {
      if (ok && copyBtn) {
        copyBtn.textContent = "Copied!";
        copyBtn.classList.add("create-world__copy-btn--copied");
        setTimeout(() => {
          copyBtn.textContent = "Copy Link";
          copyBtn.classList.remove("create-world__copy-btn--copied");
        }, 2500);
      }
    });
  });

  document
    .getElementById("private-world-enter-btn")
    ?.addEventListener("click", () => {
      closePopup("createWorld");
      if (lastCreatedWorld) {
        lastCreatedWorld = null;
      }
    });

  syncFormUI();
}
