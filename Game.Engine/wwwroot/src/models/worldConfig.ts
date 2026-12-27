/**
 * @file Dynamic server world configuration and kinematic constants singleton.
 * @module models/worldConfig
 *
 * @remarks
 * Stores game balance parameters, boost duration phases, invulnerability periods, bullet lifetime lookup tables,
 * and shot thrust conversions pushed dynamically by the authoritative server via world hook updates.
 */

/**
 * Server-supplied world hook configuration schema.
 */
export interface WorldHookConfig {
  /** Speed / thrust values indexed by fleet ship count. */
  shotThrust: number[];
  /** Bullet lifetime in milliseconds indexed by fleet ship count. */
  bulletLifeTable: number[];
  /** Unit conversion factor for shot thrust calculation. */
  shotThrustConverter: number;
  /** Duration of invulnerability granted on player spawn in milliseconds. */
  spawnInvulnerabilityTime: number;
  /** Period of visual blinking during spawn invulnerability in milliseconds. */
  invulnerabilityBlinkPeriod: number;
  /** Total duration of ship boost action in milliseconds. */
  boostDuration: number;
  /** Duration of boost Phase 1 (surge / acceleration buildup) in milliseconds. */
  boostPhase1SurgeMs: number;
  /** Duration of boost Phase 2 (steady burn with particle flames) in milliseconds. */
  boostPhase2BurnMs: number;
  /** Duration of boost Phase 3 (cooldown fade-out) in milliseconds. */
  boostPhase3DurationMs: number;
}

/** Default world constants used before receiving custom server hook updates. */
export const DEFAULT_HOOK_CONFIG: Readonly<WorldHookConfig> = {
  shotThrust: [
    0, 45, 36, 32, 29, 27, 25, 24, 23, 22, 22, 21, 20, 20, 19, 19, 19, 18, 18,
    18, 17, 17, 17, 16, 16, 16, 16, 16, 15, 15, 15, 15, 15, 15, 15, 14, 14, 14,
    14, 14, 14, 14, 14, 14, 13, 13, 13, 13, 13, 13, 13, 13, 13, 13, 13, 12, 12,
    12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 11, 11, 11, 11,
    11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11,
    10, 10, 10, 10, 10, 10,
  ],
  bulletLifeTable: [
    0, 1560, 1760, 1840, 1960, 2040, 2160, 2160, 2240, 2280, 2240, 2320, 2400,
    2400, 2480, 2440, 2440, 2560, 2520, 2520, 2640, 2600, 2600, 2720, 2720,
    2680, 2680, 2680, 2840, 2800, 2800, 2800, 2760, 2760, 2760, 2920, 2920,
    2920, 2880, 2880, 2880, 2880, 2840, 2840, 3040, 3040, 3040, 3040, 3000,
    3000, 3000, 3040, 3040, 3040, 3040, 3080, 3080, 3080, 3080, 3120, 3120,
    3120, 3120, 3120, 3160, 3160, 3160, 3160, 3160, 3200, 3200, 3200, 3200,
    3200, 3240, 3240, 3240, 3240, 3240, 3240, 3280, 3280, 3280, 3280, 3280,
    3280, 3320, 3320, 3320, 3320, 3320, 3320, 3320, 3360, 3360, 3360, 3360,
    3360, 3360, 3400, 3400,
  ],
  shotThrustConverter: 0.0013021,
  spawnInvulnerabilityTime: 3000,
  invulnerabilityBlinkPeriod: 250,
  boostDuration: 1000,
  boostPhase1SurgeMs: 160,
  boostPhase2BurnMs: 360,
  boostPhase3DurationMs: 640,
};

/**
 * Singleton repository providing access to current world kinematics and timing configurations.
 */
export class WorldConfig {
  private static config: WorldHookConfig = { ...DEFAULT_HOOK_CONFIG };

  /** Current active world configuration snapshot. */
  public static get current(): WorldHookConfig {
    return this.config;
  }

  /** Speed values indexed by ship count. */
  public static get shotThrust(): number[] {
    return this.config.shotThrust;
  }

  /** Projectile lifetime table in milliseconds. */
  public static get bulletLifeTable(): number[] {
    return this.config.bulletLifeTable;
  }

  /** Scaled shot thrust conversion multiplier. */
  public static get shotThrustScale(): number {
    return this.config.shotThrustConverter * 10;
  }

  /** Total spawn invulnerability period in milliseconds. */
  public static get spawnInvulnerabilityDurationMs(): number {
    return this.config.spawnInvulnerabilityTime;
  }

  /** Invulnerability blink cycle period in milliseconds. */
  public static get invulnerabilityBlinkPeriodMs(): number {
    return this.config.invulnerabilityBlinkPeriod;
  }

  /** Total boost duration in milliseconds. */
  public static get boostDurationMs(): number {
    return this.config.boostDuration;
  }

  /** Duration of boost Phase 1 surge in milliseconds. */
  public static get boostPhase1SurgeMs(): number {
    return this.config.boostPhase1SurgeMs;
  }

  /** Duration of boost Phase 2 steady burn in milliseconds. */
  public static get boostPhase2BurnMs(): number {
    return this.config.boostPhase2BurnMs;
  }

  /** Duration of boost Phase 3 tail-off in milliseconds. */
  public static get boostPhase3DurationMs(): number {
    return this.config.boostPhase3DurationMs;
  }

  /** Resets all configuration settings back to defaults. */
  public static resetToDefaults(): void {
    this.config = { ...DEFAULT_HOOK_CONFIG };
  }

  /**
   * Updates world configuration values from a parsed server hook payload.
   *
   * @param serverHook - Deserialized JSON hook object from server.
   */
  public static updateFromHook(serverHook: unknown): void {
    if (!serverHook || typeof serverHook !== "object") return;
    const hook = serverHook as Record<string, unknown>;

    const shotThrust = Array.isArray(hook.ShotThrust)
      ? (hook.ShotThrust as number[])
      : this.config.shotThrust;

    const bulletLifeTable = Array.isArray(hook.BulletLifeTable)
      ? (hook.BulletLifeTable as number[])
      : this.config.bulletLifeTable;

    const shotThrustConverter =
      typeof hook.ShotThrustConverter === "number"
        ? hook.ShotThrustConverter
        : this.config.shotThrustConverter;

    const spawnInvulnerabilityTime =
      typeof hook.SpawnInvulnerabilityTime === "number"
        ? hook.SpawnInvulnerabilityTime
        : this.config.spawnInvulnerabilityTime;

    const invulnerabilityBlinkPeriod =
      typeof hook.InvulnerabilityBlinkPeriod === "number"
        ? hook.InvulnerabilityBlinkPeriod
        : this.config.invulnerabilityBlinkPeriod;

    const boostDuration =
      typeof hook.BoostDuration === "number"
        ? hook.BoostDuration
        : this.config.boostDuration;

    // Recalculate boost phase breakdowns proportionally if custom boostDuration is provided
    const boostRatio = boostDuration / 1000.0;
    const boostPhase1SurgeMs = Math.round(160 * boostRatio);
    const boostPhase2BurnMs = Math.round(360 * boostRatio);
    const boostPhase3DurationMs = boostDuration - boostPhase2BurnMs;

    this.config = {
      shotThrust,
      bulletLifeTable,
      shotThrustConverter,
      spawnInvulnerabilityTime,
      invulnerabilityBlinkPeriod,
      boostDuration,
      boostPhase1SurgeMs,
      boostPhase2BurnMs,
      boostPhase3DurationMs,
    };
  }

  /**
   * Estimates fleet ship count from observed kinematic velocity using table lookup and power-law inverse regression.
   *
   * @param speed - Observed fleet speed.
   * @returns Inferred ship count $N \ge 1$.
   */
  public static getShipCountFromSpeed(speed: number): number {
    const table = this.config.shotThrust;
    if (speed <= 0 || !table || table.length <= 1) return 1;
    const n1Val = table[1] ?? 45;
    let tieStart = 1;
    let tieEnd = 1;
    let bestDiff = Math.abs(speed - n1Val);
    for (let i = 2; i < table.length; i++) {
      const val = table[i];
      if (val === undefined) continue;
      const diff = Math.abs(speed - val);
      if (diff < bestDiff - 1e-6) {
        bestDiff = diff;
        tieStart = i;
        tieEnd = i;
      } else if (Math.abs(diff - bestDiff) <= 1e-6) {
        tieEnd = i;
      }
    }
    const lastVal = table[table.length - 1] ?? 10;
    if (speed < lastVal) {
      // Exact inverse of V(N) = 45 * N^(-0.32): 1 / 0.32 = 3.125
      const estimatedN = Math.round(Math.pow(n1Val / speed, 3.125));
      return Math.max(table.length - 1, estimatedN);
    }
    return Math.floor((tieStart + tieEnd) / 2);
  }
}
