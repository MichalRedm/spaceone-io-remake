/**
 * @file Localized featured YouTube gameplay video embed in main menu.
 * @module ui/featuredVideo
 */

import featuredVideosData from "../data/featuredVideos.json";

interface FeaturedVideoEntry {
  id: string;
  channel?: string;
  note?: string;
}

interface FeaturedVideosConfig {
  default: FeaturedVideoEntry[];
  localized: Record<string, FeaturedVideoEntry[]>;
}

const LAST_VIDEO_STORAGE_KEY = "featuredVideoLastId";

/**
 * Initializes the localized featured YouTube gameplay video in the main menu.
 *
 * @remarks
 * Selects a gameplay showcase video from `data/featuredVideos.json` matching the user's browser
 * language (`de`, `es`, or fallback default pool), dynamically mounts an `<iframe>`, and attaches
 * it inside `#player`.
 */
export function initFeaturedVideo(): void {
  const config = featuredVideosData as FeaturedVideosConfig;
  const featuredVideosIDs: string[] = config.default.map((v) => v.id);

  const lang = (navigator.language || "").split("-")[0]?.toLowerCase() ?? "";
  const localizedEntries = config.localized[lang];
  if (localizedEntries) {
    featuredVideosIDs.push(...localizedEntries.map((v) => v.id));
  }

  let pool = featuredVideosIDs;
  let lastId: string | null = null;
  try {
    lastId = sessionStorage.getItem(LAST_VIDEO_STORAGE_KEY);
  } catch {
    lastId = null;
  }

  if (lastId && featuredVideosIDs.length > 1) {
    const filtered = featuredVideosIDs.filter((id) => id !== lastId);
    if (filtered.length > 0) {
      pool = filtered;
    }
  }

  const index = Math.floor(pool.length * Math.random());
  const selectedId = pool[index];
  if (!selectedId) return;

  try {
    sessionStorage.setItem(LAST_VIDEO_STORAGE_KEY, selectedId);
  } catch {
    // Ignore storage quota or privacy mode errors
  }

  const playerEl = document.getElementById("player");
  if (playerEl) {
    const iframe = document.createElement("iframe");
    iframe.id = "playerIframe";
    iframe.width = "336";
    iframe.height = "189";
    iframe.src = `https://www.youtube.com/embed/${encodeURIComponent(selectedId)}`;
    iframe.setAttribute("frameborder", "0");
    iframe.setAttribute(
      "allow",
      "accelerometer; autoplay; encrypted-media; gyroscope; picture-in-picture",
    );
    iframe.allowFullscreen = true;

    playerEl.replaceChildren(iframe);
  }
}
