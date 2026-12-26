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
    0, 49.121, 40.934, 36.794, 34.114, 32.169, 30.663, 29.445, 28.429, 27.561,
    26.808, 26.144, 25.552, 25.02, 24.538, 24.097, 23.691, 23.316, 22.968,
    22.643, 22.34, 22.055, 21.788, 21.534, 21.294, 21.067, 20.851, 20.645,
    20.449, 20.26, 20.081, 19.908, 19.743, 19.584, 19.43, 19.283, 19.14, 19.004,
    18.871, 18.741, 18.618, 18.497, 18.381, 18.267, 18.157, 18.05, 17.946,
    17.844, 17.746, 17.65, 17.556, 17.465, 17.377, 17.289, 17.204, 17.122,
    17.041, 16.962, 16.884, 16.809, 16.735, 16.661, 16.591, 16.521, 16.453,
    16.386, 16.32, 16.255, 16.193, 16.131, 16.07, 16.01, 15.951, 15.894, 15.836,
    15.781, 15.726, 15.672, 15.619, 15.566, 15.515, 15.465, 15.414, 15.365,
    15.317, 15.269, 15.223, 15.176, 15.13, 15.086, 15.042, 14.999, 14.955,
    14.912, 14.87, 14.83, 14.789, 14.63, 14.457, 14.416, 14.377,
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
    const n1Val = table[1] ?? 49.121;
    let bestIdx = 1;
    let bestDiff = Math.abs(speed - n1Val);
    for (let i = 2; i < table.length; i++) {
      const val = table[i];
      if (val === undefined) continue;
      const diff = Math.abs(speed - val);
      if (diff < bestDiff) {
        bestDiff = diff;
        bestIdx = i;
      }
    }
    const lastVal = table[table.length - 1] ?? 14.377;
    if (speed < lastVal) {
      const estimatedN = Math.round(Math.pow(n1Val / speed, 3.7987));
      return Math.max(table.length - 1, estimatedN);
    }
    return bestIdx;
  }
}
