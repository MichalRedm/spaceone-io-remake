/**
 * @file Weapon shot cooldown progress bar UI controller.
 * @module ui/cooldown
 *
 * @remarks
 * Server `NetWorldView` snapshots carry `cooldownShoot` quantized to a byte
 * `[0, 255]` at network update rate (~20 Hz). This controller estimates the
 * linear recharge rate from incoming samples and extrapolates smoothly on
 * every render frame while capping predicted fill just below 100% until the
 * server confirms readiness (`prog >= 255`).
 */

const progress = document.getElementById("cooldown");
const progressVal = document.getElementById("cooldown-value");

const COOLDOWN_CONSTANTS = {
  MAX_BYTE: 255,
  MAX_PREDICTED_RATIO: 0.995,
  MAX_RATE_PER_MS: 0.01,
  MIN_SAMPLE_WINDOW_MS: 10,
  RENDER_EPSILON: 0.0005,
} as const;

/**
 * Controller managing the on-screen weapon shot cooldown charge meter.
 */
export class Cooldown {
  private isVisible: boolean | null = null;
  private lastServerProg: number | null = null;
  private isReady = false;
  private anchorRatio = 0;
  private anchorTimeMs = 0;
  private cycleStartRatio: number | null = null;
  private cycleStartTimeMs: number | null = null;
  private ratePerMs = 0;
  private displayRatio = 0;
  private lastRenderedRatio: number | null = null;
  private lastRenderedReady: boolean | null = null;

  /**
   * Records a server cooldown snapshot and snaps ready/reset states immediately.
   *
   * @param prog - Integer progress byte value $[0, 255]$.
   * @param now - Client timestamp in milliseconds (`performance.now()`).
   */
  setCooldown(prog: number, now: number = performance.now()): void {
    if (this.isVisible !== true) {
      this.isVisible = true;
      if (progress) {
        progress.classList.remove("is-hidden");
      }
    }

    const clampedProg = Math.min(
      COOLDOWN_CONSTANTS.MAX_BYTE,
      Math.max(0, prog),
    );
    const ratio = clampedProg / COOLDOWN_CONSTANTS.MAX_BYTE;

    if (clampedProg >= COOLDOWN_CONSTANTS.MAX_BYTE) {
      this.isReady = true;
      this.displayRatio = 1;
      this.anchorRatio = 1;
      this.anchorTimeMs = now;
      this.cycleStartRatio = null;
      this.cycleStartTimeMs = null;
      this.applyDom(1, true);
    } else {
      this.isReady = false;
      const isReset =
        this.lastServerProg === null || clampedProg < this.lastServerProg;

      if (isReset) {
        this.cycleStartRatio = ratio;
        this.cycleStartTimeMs = now;
        this.anchorRatio = ratio;
        this.anchorTimeMs = now;
        this.displayRatio = ratio;
        this.applyDom(ratio, false);
      } else {
        if (this.cycleStartRatio === null || this.cycleStartTimeMs === null) {
          this.cycleStartRatio = ratio;
          this.cycleStartTimeMs = now;
        } else {
          const sampleWindowMs = now - this.cycleStartTimeMs;
          if (
            sampleWindowMs >= COOLDOWN_CONSTANTS.MIN_SAMPLE_WINDOW_MS &&
            ratio > this.cycleStartRatio
          ) {
            const estimatedRate =
              (ratio - this.cycleStartRatio) / sampleWindowMs;
            this.ratePerMs = Math.min(
              COOLDOWN_CONSTANTS.MAX_RATE_PER_MS,
              estimatedRate,
            );
          }
        }

        this.anchorRatio = ratio;
        this.anchorTimeMs = now;
        this.displayRatio = Math.min(
          COOLDOWN_CONSTANTS.MAX_PREDICTED_RATIO,
          Math.max(this.displayRatio, ratio),
        );
        this.applyDom(this.displayRatio, false);
      }
    }

    this.lastServerProg = clampedProg;
  }

  /**
   * Advances the displayed cooldown fill smoothly between server snapshots.
   *
   * @param now - Client timestamp in milliseconds (`performance.now()`).
   */
  update(now: number = performance.now()): void {
    if (this.isVisible !== true || this.isReady || this.ratePerMs <= 0) {
      return;
    }

    const elapsed = Math.max(0, now - this.anchorTimeMs);
    const predicted = Math.min(
      COOLDOWN_CONSTANTS.MAX_PREDICTED_RATIO,
      this.anchorRatio + this.ratePerMs * elapsed,
    );

    if (predicted > this.displayRatio) {
      this.displayRatio = predicted;
      this.applyDom(this.displayRatio, false);
    }
  }

  /**
   * Hides the weapon shot cooldown meter and resets cycle state.
   */
  hide(): void {
    if (this.isVisible !== false) {
      this.isVisible = false;
      this.lastServerProg = null;
      this.isReady = false;
      this.cycleStartRatio = null;
      this.cycleStartTimeMs = null;
      this.displayRatio = 0;
      this.lastRenderedRatio = null;
      this.lastRenderedReady = null;
      if (progress) {
        progress.classList.add("is-hidden");
      }
    }
  }

  private applyDom(ratio: number, ready: boolean): void {
    if (!progressVal) return;

    if (
      this.lastRenderedRatio !== null &&
      Math.abs(ratio - this.lastRenderedRatio) <
        COOLDOWN_CONSTANTS.RENDER_EPSILON &&
      ready === this.lastRenderedReady
    ) {
      return;
    }

    progressVal.style.width = ready ? "100%" : `${(ratio * 100).toFixed(2)}%`;
    progressVal.classList.toggle("cooldown-bar__fill--ready", ready);
    this.lastRenderedRatio = ratio;
    this.lastRenderedReady = ready;
  }
}
